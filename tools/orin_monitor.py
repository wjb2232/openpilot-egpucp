#!/usr/bin/env python3
"""Orin/DriveOS hardware + openpilot monitor with a dark dashboard.

  python3 orin_monitor.py [--port 5000] [--host 0.0.0.0] [--alarm 100]

GET /            dashboard (single HTML page, no external assets)
GET /api/stats   JSON snapshot + 1 Hz history (last 60 s or 600 s with ?span=600)
"""
import argparse
import glob
import json
import math
import os
import re
import subprocess
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HIST = 600  # seconds of 1 Hz history kept in memory
SWAG = '/applog/op_logs/swaglog'
CRASH = '/applog/op_logs/process_crashes'
MODEL_REGISTRY = Path(__file__).resolve().parents[1] / 'openpilot/selfdrive/modeld/models/local_models.json'
TRT_READY = 'big model TRT backend ready: plan='
GPU_WARP_FAILED = 'GPU warp failed, falling back to CPU warp'


# ----------------------------------------------------------------------------- helpers
def read(path, default=''):
  try:
    with open(path) as f:
      return f.read().strip()
  except OSError:
    return default


def readlines(path):
  try:
    with open(path) as f:
      return f.readlines()
  except OSError:
    return []


def run(cmd, timeout=3):
  try:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout
  except Exception:  # noqa
    return ''


def cmd_version(lib_prefix):
  """Full version of a shared lib: libnvinfer.so.8 -> libnvinfer.so.8.6.15 gives 8.6.15."""
  out = run(['ldconfig', '-p'])
  m = re.search(r'%s\.so\.(\d+(?:\.\d+)*) \S+ => (\S+)' % re.escape(lib_prefix), out)
  if not m:
    return ''
  best = m.group(1)
  for cand in glob.glob(os.path.join(os.path.dirname(m.group(2)), lib_prefix + '.so.*')):
    v = re.fullmatch(re.escape(lib_prefix) + r'\.so\.(\d+(?:\.\d+)+)', os.path.basename(cand))
    if v and len(v.group(1)) > len(best):
      best = v.group(1)
  return best


def cuda_version():
  dirs = sorted(glob.glob('/usr/local/cuda-*'))
  vs = [d.rsplit('-', 1)[1] for d in dirs if re.search(r'-\d+\.\d+$', d)]
  return vs[-1] if vs else cmd_version('libcudart')


def uptime_str(sec):
  sec = int(sec)
  d, sec = divmod(sec, 86400)
  h, sec = divmod(sec, 3600)
  m, _ = divmod(sec, 60)
  return f'{d}天 {h}小时 {m}分' if d else (f'{h}小时 {m}分' if h else f'{m}分')


def tcp_open(port):
  import socket
  s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
  s.settimeout(0.3)
  try:
    return s.connect_ex(('127.0.0.1', port)) == 0
  finally:
    s.close()


def newest_swaglog_files(n=2):
  best = []
  try:
    for e in os.scandir(SWAG):
      m = re.match(r'swaglog\.(\d+)$', e.name)
      if m:
        best.append((int(m.group(1)), e.path))
  except OSError:
    return []
  best.sort()
  return [p for _, p in (best if n is None else best[-n:])]


def swaglog_tail(n=2, nbytes=262144):
  out = []
  for path in newest_swaglog_files(n):
    try:
      with open(path, 'rb') as f:
        f.seek(0, 2)
        size = f.tell()
        f.seek(max(0, size - nbytes))
        out.append(f.read().decode('utf-8', 'replace'))
    except OSError:
      pass
  return '\n'.join(out)


def swaglog_info(active_window=60):
  """Daemons that logged within `active_window` s + modeld timing, from the newest swaglog records."""
  now = time.time()
  active, md = {}, {'fps': None, 'inference_ms': None, 'loop_ms': None, 'dropped': None, 'pid': None, 'backend': None}
  for line in reversed(swaglog_tail(3).splitlines()):
    if '"daemon"' not in line:
      continue
    try:
      r = json.loads(line)
    except ValueError:
      continue
    d = (r.get('ctx') or {}).get('daemon')
    age = now - r.get('created', 0)
    if not d:
      continue
    if age <= active_window:
      active.setdefault(d, r.get('process'))
    if d != 'modeld' or md['fps'] is not None or age > 3 or 'runtimeTiming' not in line:
      continue
    m = r.get('msg') or {}
    fr, se, mt = m.get('frames$i'), m.get('seconds$f'), m.get('metrics') or {}
    if fr and se:
      md['fps'] = round(fr / se, 1)
      md['pid'] = m.get('pid$i')
      md['backend'] = m.get('backend$s')
      md['usbgpu'] = m.get('usbgpu$b')
      md['inference_ms'] = (mt.get('inference_ms') or {}).get('max$f')
      md['loop_ms'] = (mt.get('loop_ms') or {}).get('max$f')
      md['dropped'] = (mt.get('dropped_frames') or {}).get('mean$f')
  return sorted(active), md


def modeld_started(pid):
  """Return the process start time in the same clock as the swaglog records."""
  stat = read(f'/proc/{pid}/stat').rpartition(')')[2].split()
  boot = next((line.split()[1] for line in readlines('/proc/stat') if line.startswith('btime ')), None)
  if len(stat) > 19 and boot is not None:
    return int(boot) + int(stat[19]) / os.sysconf('SC_CLK_TCK')
  return None


def trt_log_details(pid, started):
  """Recover the active plan and warp from the retained logs of this modeld run."""
  files = []
  for path in newest_swaglog_files(None):
    try:
      if os.stat(path).st_mtime >= started - 1:
        files.append(path)
    except OSError:
      continue
  plan, warp = None, None
  for i in range(0, len(files), 24):
    records = run(['grep', '-haF', '-e', TRT_READY, '-e', GPU_WARP_FAILED, *files[i:i + 24]], timeout=5)
    for line in records.splitlines():
      try:
        record = json.loads(line)
      except ValueError:
        continue
      if record.get('process') != pid or record.get('created', 0) < started - 1:
        continue
      message = record.get('msg$s') or ''
      ready = re.fullmatch(re.escape(TRT_READY) + r'(.+?) skip=\d+ .* warp=(.+)', message)
      if ready:
        plan, warp = ready.groups()
      elif plan and message == GPU_WARP_FAILED:
        warp = 'CPU warp (GPU failed)'
    if plan and warp.startswith('CPU warp'):
      break

  try:
    models = json.loads(read(MODEL_REGISTRY, '{}')).get('models', [])
  except ValueError:
    models = []
  model = next((m['label'] for m in models if os.path.basename(m.get('file', '')) == plan and m.get('label')), plan)
  return {'model': model, 'warp': warp}


def swaglog_slow(nfiles=30):
  """Recent modeld restarts, runtime warp fallbacks and exceptions."""
  now = time.time()
  out = {'pids': [], 'error': None, 'error_age': None, 'restarts': 0, 'warp_failures': {}}
  files = newest_swaglog_files(nfiles)
  if not files:
    return out
  recent = run(['grep', '-haF', '-e', '"daemon": "modeld"', '-e', GPU_WARP_FAILED, *files], timeout=5).splitlines()
  for line in recent:
    if 'runtimeTiming' in line:
      m = re.search(r'"pid\$i": (\d+)', line)
      if m and int(m.group(1)) not in out['pids']:
        out['pids'].append(int(m.group(1)))
      continue
    try:
      record = json.loads(line)
    except ValueError:
      continue
    message = record.get('msg$s') or ''
    if message == GPU_WARP_FAILED:
      out['warp_failures'][record.get('process')] = record.get('created', 0)
    if (record.get('ctx') or {}).get('daemon') == 'modeld' and record.get('exc_info'):
      out['error'] = message
      out['error_age'] = round(now - record.get('created', 0))
  out['restarts'] = max(0, len(out['pids']) - 1)
  return out


def manager_tree():
  """(manager_pid or None, number of processes in its tree). The fork's manager forks daemons, so
  every child carries the same cmdline — only the parent/child graph tells them apart."""
  ppid, cmd = {}, {}
  for pid in os.listdir('/proc'):
    if not pid.isdigit():
      continue
    try:
      with open(f'/proc/{pid}/stat') as f:
        s = f.read()
      with open(f'/proc/{pid}/cmdline', 'rb') as f:
        cmd[int(pid)] = f.read().replace(b'\0', b' ').decode('utf-8', 'replace')
      ppid[int(pid)] = int(s.rsplit(')', 1)[1].split()[1])
    except (OSError, IndexError, ValueError):
      continue
  cands = {p for p, c in cmd.items() if 'manager.py' in c}
  tops = [p for p in cands if ppid.get(p) not in cands]
  if not tops:
    return None, 0
  root = tops[0]
  kids = {}
  for p, pp in ppid.items():
    kids.setdefault(pp, []).append(p)
  n, stack = 0, [root]
  while stack:
    p = stack.pop()
    for k in kids.get(p, []):
      n += 1
      stack.append(k)
  return root, n


def crash_counts(seconds=600):
  now, cnt = time.time(), {}
  try:
    for e in os.scandir(CRASH):
      if not e.name.endswith('.json') or now - e.stat().st_mtime > seconds:
        continue
      m = re.search(r'"name": "([^"]+)"', read(e.path))
      if m:
        cnt[m.group(1)] = cnt.get(m.group(1), 0) + 1
  except OSError:
    pass
  return cnt


# ----------------------------------------------------------------------------- sampler
# Maximum accepted age in seconds for each live cereal topic.
SENSOR_MAX_AGE = {
  'accelerometer': 1.0,
  'gyroscope': 1.0,
  'gpsLocation': 3.0,
  'roadCameraState': 1.0,
  'wideRoadCameraState': 1.0,
  'driverCameraState': 1.0,
}
CAMERA_TOPICS = {'roadCameraState', 'wideRoadCameraState', 'driverCameraState'}
IMU_TOPICS = {'accelerometer', 'gyroscope'}


class SensorMonitor:
  def __init__(self):
    self.messaging = None
    self.sockets = {}
    self.sample_at = None
    self.rate_samples = deque(maxlen=4)
    self.retry_at = 0.0
    self.readings = None

  def loop(self):
    while True:
      started_at = time.monotonic()
      self.sample()
      time.sleep(max(0, 0.5 - (time.monotonic() - started_at)))

  def sample(self):
    now = time.monotonic()
    if now < self.retry_at:
      return
    try:
      if not self.sockets:
        from openpilot.cereal import messaging
        self.messaging = messaging
        self.sockets = {topic: messaging.sub_sock(topic) for topic in SENSOR_MAX_AGE}

      period = now - self.sample_at if self.sample_at is not None else None
      readings = dict(self.readings or {})
      counts = {}
      for topic, sock in self.sockets.items():
        # Count queued messages for the rate, and decode only the latest one.
        messages = self.messaging.drain_sock_raw(sock)
        counts[topic] = len(messages)
        if not messages:
          continue
        msg = self.messaging.log_from_bytes(messages[-1])
        data = getattr(msg, topic)
        measurement_ns = msg.logMonoTime
        reading = {'valid': msg.valid}
        if topic in IMU_TOPICS:
          measurement_ns = data.timestamp
        elif topic in CAMERA_TOPICS:
          measurement_ns = data.timestampEof
          reading['frame_id'] = data.frameId
        else:
          reading['has_fix'] = data.hasFix
          if msg.valid and data.hasFix:
            reading['source'] = str(data.source)
            reading['satellites'] = data.satelliteCount if data.satelliteCount > 0 else None
            accuracy = data.horizontalAccuracy
            reading['horizontal_accuracy_m'] = round(accuracy, 2) if math.isfinite(accuracy) and accuracy > 0 else None
        # Use the older stamp so queued messages or repeated camera frames
        # cannot make an old measurement look fresh.
        reading['measured_at'] = min(measurement_ns, msg.logMonoTime) / 1e9 if measurement_ns > 0 else None
        readings[topic] = reading
      if period:
        self.rate_samples.append((period, counts))
      # A two-second window keeps the 1 Hz GPS rate stable between samples.
      duration = sum(seconds for seconds, _ in self.rate_samples)
      for topic, reading in readings.items():
        received = sum(count[topic] for _, count in self.rate_samples)
        readings[topic] = {**reading, 'rate_hz': round(received / duration, 1) if duration else None}
      self.sample_at = now
      self.readings = readings
    except Exception as exc:
      print('sensor monitor error:', exc, flush=True)
      self.readings = None
      self.sockets = {}
      self.sample_at = None
      self.rate_samples.clear()
      self.retry_at = now + 5

  def snapshot(self):
    readings = self.readings
    if readings is None:
      return {'available': False, 'topics': {}}
    now = time.monotonic()
    topics = {}
    for topic, max_age in SENSOR_MAX_AGE.items():
      reading = readings.get(topic)
      if reading is None:
        topics[topic] = {'status': 'no_data'}
        continue
      fields = dict(reading)
      measured_at = fields.pop('measured_at')
      age = now - measured_at if measured_at is not None else None
      if age is None or age < -0.1:
        status = 'invalid'
      elif age > max_age:
        status = 'stale'
        fields['rate_hz'] = 0.0
      elif topic == 'gpsLocation' and not fields['has_fix']:
        status = 'no_fix'
      else:
        status = 'ok' if fields['valid'] else 'invalid'
      topics[topic] = {**fields, 'status': status, 'age_s': round(max(0, age), 3) if age is not None else None}
    return {'available': True, 'topics': topics}


class Sampler:
  def __init__(self, alarm):
    self.alarm = alarm
    self.last = None
    self.sensors = SensorMonitor()
    self.lock = threading.Lock()
    self.hist = {'t': [], 'tj': [], 'gt': [], 'ct': [], 'gpu': [], 'cpu': [], 'mem': []}
    self.prev_cpu = None
    self.prev_net = {}
    self.prev_core = None
    self.slow = {}
    self.slow_at = 0
    self.modeld_run = None
    self.modeld_details = {}
    self.modeld_retry_at = 0
    self.platform = {
      'hostname': os.uname().nodename,
      'kernel': os.uname().release,
      'arch': os.uname().machine,
      'cuda': cuda_version(),
      'trt': cmd_version('libnvinfer'),
      'power': (re.search(r'power_profile=(\S+)', read('/proc/cmdline')) or [None, ''])[1],
      'cores': os.cpu_count(),
    }

  def slow_stats(self):
    """Things that fork a process: refresh every 5 s."""
    if time.time() - self.slow_at < 5 and self.slow:
      return self.slow
    self.slow_at = time.time()
    out = run(['systemctl', 'list-units', '--type=service', '--state=running', '--no-legend', '--no-pager',
               'com.byd*', 'mmt*'], timeout=5)
    vendor = len([l for l in out.splitlines() if l.strip()])
    ips = {}
    for line in run(['ip', '-o', '-4', 'addr'], timeout=3).splitlines():
      p = line.split()
      if len(p) >= 4 and p[1] != 'lo':
        ips.setdefault(p[1], []).append(p[3].split('/')[0])
    fake_cam = run(['systemctl', 'show', 'openpilot-fake-camerad.service', '-p', 'ActiveState', '--value'], timeout=3).strip()
    disks = {}
    for mnt in ('/userdata', '/applog'):
      try:
        st = os.statvfs(mnt)
        total, free = st.f_blocks * st.f_frsize, st.f_bavail * st.f_frsize
        disks[mnt] = {'total': total, 'free': free, 'used_pct': round(100 * (total - free) / total, 1)}
      except OSError:
        pass
    self.slow = {'vendor_units': vendor, 'ips': ips, 'fake_cam': fake_cam, 'disks': disks,
                 'sshd': tcp_open(22), 'carrot': tcp_open(7000), 'recovery': tcp_open(6999),
                 'crashes': crash_counts(600), 'modeld_hist': swaglog_slow()}
    return self.slow

  def modeld_status(self, md, history, now):
    pid, backend = md['pid'], md['backend']
    usbgpu = md.pop('usbgpu', None)
    started = modeld_started(pid) if pid is not None else None
    run_id = (pid, started, backend, usbgpu)
    if run_id != self.modeld_run:
      self.modeld_run = run_id
      self.modeld_details = {}
      self.modeld_retry_at = 0
    if started is not None and backend == 'TrtModelState':
      if not self.modeld_details.get('model') and now >= self.modeld_retry_at:
        self.modeld_details = trt_log_details(pid, started)
        self.modeld_retry_at = now + 60
      if history['warp_failures'].get(pid, 0) >= started - 1:
        self.modeld_details['warp'] = 'CPU warp (GPU failed)'
    elif started is not None and backend == 'ModelState' and usbgpu is False:
      self.modeld_details = {'model': 'cd210 · 内置 (tinygrad)'}
    return {**md, 'model': None, 'warp': None, **self.modeld_details,
            **{key: value for key, value in history.items() if key != 'warp_failures'}}

  def sample(self):
    now = time.time()
    zones = []
    for zt, zp in zip(sorted(glob.glob('/sys/class/thermal/thermal_zone*/type')),
                      sorted(glob.glob('/sys/class/thermal/thermal_zone*/temp'))):
      t = read(zp)
      if t.lstrip('-').isdigit():
        zones.append({'type': read(zt) or os.path.basename(os.path.dirname(zt)), 'temp': int(t) / 1000})
    tj = max((z['temp'] for z in zones), default=None)
    hottest = max(zones, key=lambda z: z['temp'])['type'] if zones else '-'
    gpu_zone = next((z['temp'] for z in zones if 'gpu' in z['type'].lower()), None)
    cpu_zone = max((z['temp'] for z in zones if 'cpu' in z['type'].lower()), default=None)
    gpu_load = read('/sys/devices/gpu.0/load')
    gpu = int(gpu_load) / 10 if gpu_load.isdigit() else None
    ecc = 0
    for f in glob.glob('/sys/devices/gpu.0/*ecc*uncorrected*'):
      v = read(f)
      if v.isdigit():
        ecc += int(v)
    # cpu totals + per core
    total = [0] * 8
    cores = []
    for line in readlines('/proc/stat'):
      if not line.startswith('cpu'):
        continue
      v = [int(x) for x in line.split()[1:9]]
      if line.startswith('cpu '):
        total = v
      else:
        cores.append(v)
    cpu_pct = None
    per_core = []
    cur = (total, cores)
    if self.prev_core:
      pt, pc = self.prev_core
      d = [a - b for a, b in zip(total, pt)]
      s = sum(d) or 1
      cpu_pct = round(100 * (s - d[3] - d[4]) / s, 0)
      for c, p in zip(cores, pc):
        dc = [a - b for a, b in zip(c, p)]
        sc = sum(dc) or 1
        per_core.append(round(100 * (sc - dc[3] - dc[4]) / sc, 0))
    self.prev_core = cur
    freqs = [int(read(f)) / 1e6 for f in sorted(glob.glob('/sys/devices/system/cpu/cpufreq/policy*/scaling_cur_freq')) if read(f).isdigit()]
    core_freqs = [int(read(f'/sys/devices/system/cpu/cpu{i}/cpufreq/scaling_cur_freq')) / 1e6 if read(f'/sys/devices/system/cpu/cpu{i}/cpufreq/scaling_cur_freq').isdigit() else None for i in range(len(cores))]
    load = read('/proc/loadavg').split()
    mi = {}
    for line in readlines('/proc/meminfo'):
      k, _, v = line.partition(':')
      mi[k] = int(v.split()[0]) * 1024
    mem_total, mem_avail = mi.get('MemTotal', 0), mi.get('MemAvailable', 0)
    mem_used = mem_total - mem_avail
    mem_pct = round(100 * mem_used / mem_total, 0) if mem_total else None
    net = {}
    for ifn in os.listdir('/sys/class/net'):
      if ifn == 'lo':
        continue
      rx = read(f'/sys/class/net/{ifn}/statistics/rx_bytes')
      tx = read(f'/sys/class/net/{ifn}/statistics/tx_bytes')
      state = read(f'/sys/class/net/{ifn}/operstate')
      if not rx.isdigit():
        continue
      p = self.prev_net.get(ifn)
      self.prev_net[ifn] = (now, int(rx), int(tx))
      rx_s = tx_s = None
      if p:
        dt = now - p[0]
        rx_s, tx_s = max(0, int(rx) - p[1]) / dt, max(0, int(tx) - p[2]) / dt
      net[ifn] = {'rx_bps': rx_s, 'tx_bps': tx_s, 'state': state}
    slow = self.slow_stats()
    mgr_pid, tree_n = manager_tree()
    active, md = swaglog_info(60)
    md = self.modeld_status(md, slow['modeld_hist'], now)
    snap = {
      'now': now, 'zones': zones, 'tj': tj, 'hottest': hottest, 'gpu_temp': gpu_zone, 'cpu_temp': cpu_zone,
      'alarm': self.alarm, 'gpu': gpu, 'gpu_ecc': ecc, 'cpu': cpu_pct, 'per_core': per_core,
      'core_freqs': core_freqs, 'freq_avg': round(sum(freqs) / len(freqs), 2) if freqs else None,
      'load': load[:3], 'mem_total': mem_total, 'mem_avail': mem_avail, 'mem_used': mem_used, 'mem_pct': mem_pct,
      'mem_cached': mi.get('Cached', 0), 'uptime': float(read('/proc/uptime').split()[0]), 'net': net,
      'daemons': active, 'manager': int(mgr_pid is not None), 'manager_pid': mgr_pid, 'tree': tree_n,
      'modeld': md, **slow, **self.platform,
    }
    snap.pop('modeld_hist', None)
    with self.lock:
      h = self.hist
      h['t'].append(now)
      h['tj'].append(tj)
      h['gt'].append(gpu_zone)
      h['ct'].append(cpu_zone)
      h['gpu'].append(gpu)
      h['cpu'].append(cpu_pct)
      h['mem'].append(mem_pct)
      if len(h['t']) > HIST:
        for k in h:
          h[k] = h[k][-HIST:]
    return snap

  def history(self, span):
    with self.lock:
      h = self.hist
      i = max(0, len(h['t']) - span)
      return {k: v[i:] for k, v in h.items()}

  def loop(self):
    while True:
      t0 = time.time()
      try:
        self.last = self.sample()
      except Exception as e:  # noqa
        print('sample error:', e, flush=True)
      time.sleep(max(0.05, 1.0 - (time.time() - t0)))


# ----------------------------------------------------------------------------- http
HTML = r'''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Orin 硬件监控</title>
<style>
:root{--bg:#0d141f;--card:#121a27;--card2:#0f1b29;--line:#2d3645;--fg:#e5ede7;--muted:#9ea4a6;--dim:#545963;
--green:#22a164;--teal:#2d9d8f;--amber:#d9a53a;--red:#d64545;--blue:#5aa7d6;--lime:#a9d65c;--cyan:#adcfd6}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Noto Sans CJK SC","Microsoft YaHei",sans-serif}
.wrap{max-width:1500px;margin:0 auto;padding:18px 22px 30px}
header{display:flex;flex-wrap:wrap;align-items:baseline;gap:8px 18px;margin-bottom:16px}
header h1{font-size:20px;margin:0;font-weight:600;letter-spacing:.3px}
header .sub{color:var(--muted);font-size:13px}
header .right{margin-left:auto;color:var(--muted);font-size:12px;display:flex;gap:14px;align-items:center}
.livedot{width:8px;height:8px;border-radius:50%;background:var(--green);display:inline-block;margin-right:6px;box-shadow:0 0 6px var(--green)}
.tiles{display:grid;grid-template-columns:repeat(4,1fr);gap:14px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px}
.tile .t{color:var(--muted);font-size:12px;letter-spacing:.5px}
.tile .v{font-size:34px;font-weight:600;margin:6px 0 2px;font-variant-numeric:tabular-nums}
.tile .v small{font-size:16px;color:var(--muted);font-weight:500;margin-left:3px}
.tile .s{color:var(--muted);font-size:12px}
.tile .s b{color:var(--fg);font-weight:600}
.ok{color:var(--green)}.warn{color:var(--amber)}.bad{color:var(--red)}
.row2{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin-top:14px}
.sensor-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px;margin-top:14px}
.sensor-row{padding:6px 0;font-size:13px}
.sensor-row+.sensor-row{border-top:1px dashed #1d2633}
.sensor-line{display:flex;justify-content:space-between;align-items:baseline;gap:10px}
.sensor-detail{color:var(--muted);font-size:12px;line-height:1.6;font-variant-numeric:tabular-nums}
.chart canvas{width:100%;height:190px;display:block}
.card h2{font-size:14px;font-weight:600;margin:0 0 10px;color:var(--fg)}
.card h2 span{color:var(--muted);font-weight:400;font-size:12px;margin-left:8px}
.legend{display:flex;gap:14px;flex-wrap:wrap;font-size:12px;color:var(--muted);margin-top:6px}
.legend i{display:inline-block;width:14px;height:3px;border-radius:2px;margin-right:5px;vertical-align:middle}
.cores{display:grid;grid-template-columns:repeat(6,1fr);gap:8px;margin-top:10px}
.core{background:var(--card2);border:1px solid var(--line);border-radius:8px;padding:7px 9px;font-size:12px;color:var(--muted)}
.core b{display:block;color:var(--fg);font-size:15px;font-variant-numeric:tabular-nums}
.core .f{font-size:11px;color:var(--dim)}
.svc{display:grid;grid-template-columns:1fr 1fr;gap:10px 18px}
.svc .it{display:flex;align-items:center;gap:10px;padding:6px 0;border-bottom:1px dashed #1d2633;font-size:13px}
.svc .it:last-child{border-bottom:0}
.dot{width:9px;height:9px;border-radius:50%;flex:none;background:var(--dim)}
.dot.on{background:var(--green);box-shadow:0 0 6px var(--green)}
.dot.off{background:var(--red);box-shadow:0 0 6px var(--red)}
.dot.mid{background:var(--amber);box-shadow:0 0 6px var(--amber)}
.svc .nm{flex:1}
.svc .st{color:var(--muted);font-size:12px;font-variant-numeric:tabular-nums}
.kv{display:grid;grid-template-columns:auto 1fr;gap:4px 14px;font-size:13px}
.kv .k{color:var(--muted)}.kv .v{font-variant-numeric:tabular-nums}
.ifc{margin-top:6px}.ifc .nm{font-weight:600}
.bar{height:6px;background:#1a2333;border-radius:3px;overflow:hidden;margin-top:4px}
.bar i{display:block;height:100%;background:var(--teal);border-radius:3px}
.bar i.warnb{background:var(--amber)}.bar i.badb{background:var(--red)}
.disk{margin-top:8px;font-size:12px;color:var(--muted);display:flex;gap:10px;align-items:center}
.disk .nm{width:84px}.disk .bar{flex:1;margin:0}.disk .pc{width:44px;text-align:right;color:var(--fg)}
table{border-collapse:collapse;width:100%;font-size:12px}
td{padding:3px 6px;border-bottom:1px dashed #1d2633;color:var(--muted)}
td:nth-child(even){color:var(--fg);text-align:right;font-variant-numeric:tabular-nums}
@media(max-width:1100px){.tiles{grid-template-columns:repeat(2,1fr)}.row2{grid-template-columns:1fr}.svc{grid-template-columns:1fr}.cores{grid-template-columns:repeat(4,1fr)}}
@media(max-width:850px){.sensor-grid{grid-template-columns:1fr}}
</style></head><body><div class="wrap">
<header><h1 id="host">NVIDIA DRIVE Orin</h1><span class="sub" id="plat">加载中…</span>
<div class="right"><span><span class="livedot"></span>每秒刷新</span><span id="clock"></span><span id="spanbtn" style="cursor:pointer;user-select:none"></span></div></header>
<div class="tiles">
 <div class="card tile"><div class="t">核心最高温度</div><div class="v" id="tjv">--<small>°C</small></div><div class="s" id="tjs"></div></div>
 <div class="card tile"><div class="t">GPU 负载</div><div class="v" id="gpuv">--<small>%</small></div><div class="s" id="gpus"></div></div>
 <div class="card tile"><div class="t">CPU 占用</div><div class="v" id="cpuv">--<small>%</small></div><div class="s" id="cpus"></div></div>
 <div class="card tile"><div class="t">内存</div><div class="v" id="memv">--<small>%</small></div><div class="s" id="mems"></div></div>
</div>
<section class="sensor-grid" aria-label="传感器状态">
 <div class="card"><h2>IMU</h2><div id="sensor-imu" class="sensor-detail">等待数据…</div></div>
 <div class="card"><h2>GPS</h2><div id="sensor-gps" class="sensor-detail">等待数据…</div></div>
 <div class="card"><h2>摄像头</h2><div id="sensor-camera" class="sensor-detail">等待数据…</div></div>
</section>
<div class="row2">
 <div class="card chart"><h2>温度趋势<span id="spanl1">最近 60 秒</span></h2><canvas id="c1"></canvas><div class="legend"><span><i style="background:#d6a84a"></i>最高温度</span><span><i style="background:#5aa7d6"></i>GPU</span><span><i style="background:#22a164"></i>CPU</span><span><i style="background:#d64545"></i>警戒线</span></div></div>
 <div class="card chart"><h2>负载趋势<span id="spanl2">最近 60 秒</span></h2><canvas id="c2"></canvas><div class="legend"><span><i style="background:#22a164"></i>GPU %</span><span><i style="background:#5aa7d6"></i>CPU %</span><span><i style="background:#a9d65c"></i>内存 %</span></div></div>
</div>
<div class="card" style="margin-top:14px"><h2>各核心状态<span id="coresub"></span></h2><div class="cores" id="cores"></div>
<div style="display:grid;grid-template-columns:1fr 1fr;gap:18px;margin-top:12px">
 <div><h2 style="margin-bottom:6px">温度传感器</h2><table id="zones"></table></div>
 <div><h2 style="margin-bottom:6px">平台信息</h2><div class="kv" id="plat2"></div></div>
</div></div>
<div class="row2">
 <div class="card"><h2>AI 推理引擎 <span>modeld / TensorRT</span></h2><div class="kv" id="md"></div></div>
 <div class="card"><h2>核心服务</h2><div class="svc" id="svc"></div></div>
</div>
<div class="card" style="margin-top:14px"><h2>网络与磁盘</h2><div id="net"></div><div id="disks"></div></div>
<footer style="color:var(--dim);font-size:11px;margin-top:16px;text-align:right" id="foot"></footer>
</div>
<script>
let SPAN=60;
const $=id=>document.getElementById(id);
const fmt=(v,d=0)=>v==null?'--':Number(v).toFixed(d);
const gib=b=>(b/1073741824).toFixed(1);
const kbs=b=>b==null?'--':b>=1048576?(b/1048576).toFixed(2)+' MB/s':b>=1024?(b/1024).toFixed(1)+' KB/s':b.toFixed(0)+' B/s';
const spanbtn=()=>{$('spanbtn').textContent='窗口: '+(SPAN===60?'60 秒':'10 分钟')+' ▸';$('spanl1').textContent=$('spanl2').textContent=SPAN===60?'最近 60 秒':'最近 10 分钟';};
$('spanbtn').onclick=()=>{SPAN=SPAN===60?600:60;spanbtn();poll();};spanbtn();
function cls(v){return v?'ok':'bad'}
function tile(id,v,unit,sub,cls_){$(id+'v').innerHTML=(v==null?'--':v)+'<small>'+unit+'</small>';$(id+'v').className='v '+(cls_||'');$(id+'s').innerHTML=sub;}
const SENSOR_GROUPS = {
 'sensor-imu': [['accelerometer','加速度计'],['gyroscope','陀螺仪']],
 'sensor-gps': [['gpsLocation','定位接收机']],
 'sensor-camera': [['roadCameraState','前窄'],['wideRoadCameraState','左广'],['driverCameraState','驾驶员摄像头']],
};
const SENSOR_STATUS = {
 ok: ['正常','ok'], stale: ['数据过期','warn'], no_data: ['无数据','warn'],
 no_fix: ['无定位','warn'], invalid: ['数据无效','bad'],
};
function renderSensors(sensors, unavailable='采集不可用', simulated=false){
 for(const [id,items] of Object.entries(SENSOR_GROUPS)){
  const card=$(id);
  if(!sensors?.available){card.textContent=unavailable;continue;}
  card.replaceChildren();
  for(const [topic,label] of items){
   const value=sensors.topics[topic];
   const row=document.createElement('div'), line=document.createElement('div');
   const name=document.createElement('span'), state=document.createElement('b');
   row.className='sensor-row';line.className='sensor-line';name.textContent=label;
   const [status,color]=SENSOR_STATUS[value.status];
   state.textContent=value.status==='ok' && topic==='gpsLocation'?'已定位':status;
   if(simulated && id==='sensor-camera' && value.status==='ok'){state.textContent='模拟帧';}
   state.className=simulated && id==='sensor-camera' && value.status==='ok'?'warn':color;
   line.append(name,state);row.append(line);
   const detail=[];
   if(value.rate_hz!=null && value.status!=='stale')detail.push(fmt(value.rate_hz,1)+(id==='sensor-camera'?' fps':' Hz'));
   if(value.age_s!=null)detail.push('时龄 '+fmt(value.age_s*1000)+' ms');
   if(value.frame_id!=null)detail.push('帧 '+value.frame_id);
   if(topic==='gpsLocation' && value.status==='ok'){
    if(value.source)detail.push(value.source);
    if(value.satellites!=null)detail.push(value.satellites+' 星');
    if(value.horizontal_accuracy_m!=null)detail.push('水平估计精度 '+fmt(value.horizontal_accuracy_m,2)+' m');
   }
   if(detail.length){
    const small=document.createElement('div');
    small.className='sensor-detail';small.textContent=detail.join(' · ');row.append(small);
   }
   card.append(row);
  }
 }
}
function draw(cv,series,opts){
 const dpr=window.devicePixelRatio||1,W=cv.clientWidth,H=cv.clientHeight;
 if(cv.width!==W*dpr){cv.width=W*dpr;cv.height=H*dpr;}
 const c=cv.getContext('2d');c.setTransform(dpr,0,0,dpr,0,0);c.clearRect(0,0,W,H);
 const padL=38,padR=10,padT=10,padB=22,ih=H-padT-padB;
 let ymin=opts.min,ymax=opts.max;
 if(opts.auto){ymax=0;for(const s of series)for(const p of s.pts)if(p!=null&&p>ymax)ymax=p;ymax=Math.max(ymax,opts.floor||1);ymax*=1.15;ymin=0;}
 const X=i=>padL+(W-padL-padR)*i/(Math.max(1,series[0].pts.length-1)),Y=v=>padT+ih-(v-ymin)/(ymax-ymin)*ih;
 c.font='11px sans-serif';c.textAlign='right';c.textBaseline='middle';
 for(let k=0;k<=4;k++){const v=ymin+(ymax-ymin)*k/4,y=Y(v);c.strokeStyle='#1d2633';c.lineWidth=1;c.beginPath();c.moveTo(padL,y);c.lineTo(W-padR,y);c.stroke();c.fillStyle='#545963';c.fillText(opts.fmt?opts.fmt(v):v.toFixed(0),padL-6,y);}
 c.textAlign='center';c.textBaseline='top';c.fillStyle='#545963';
 const n=series[0].pts.length;for(let k=0;k<=4;k++){const i=Math.round((n-1)*k/4);c.fillText('-'+Math.round(SPAN*(1-k/4))+'s',X(i),H-padB+6);}
 if(opts.threshold!=null){const y=Y(opts.threshold);c.strokeStyle='#d64545';c.setLineDash([5,4]);c.beginPath();c.moveTo(padL,y);c.lineTo(W-padR,y);c.stroke();c.setLineDash([]);c.textAlign='left';c.fillStyle='#d64545';c.fillText(opts.threshold+(opts.unit||'')+' 警戒',padL+4,y-12);}
 for(const s of series){c.strokeStyle=s.color;c.lineWidth=1.8;c.beginPath();let started=false;for(let i=0;i<s.pts.length;i++){const p=s.pts[i];if(p==null){started=false;continue;}const x=X(i),y=Y(p);if(!started){c.moveTo(x,y);started=true;}else c.lineTo(x,y);}c.stroke();}
}
function poll(){
 fetch('/api/stats?span='+SPAN).then(r=>r.json()).then(d=>{
  renderSensors(d.sensors,'采集不可用',d.fake_cam==='active');
  if(!d.now)return;
  const h=d.hist,tj=d.tj,al=d.alarm;
  $('host').textContent='NVIDIA DRIVE Orin · '+d.hostname;
  $('plat').textContent=d.kernel+' · '+(d.arch==='aarch64'?'ARM64':d.arch)+(d.cuda?' · CUDA '+d.cuda:'')+(d.trt?' · TensorRT '+d.trt:'')+(d.power?' · '+d.power:'');
  const up=d.uptime,dd=Math.floor(up/86400),hh=Math.floor(up%86400/3600),mm=Math.floor(up%3600/60);
  $('clock').textContent='运行 '+dd+'天 '+hh+'小时 '+mm+'分 · '+new Date(d.now*1000).toLocaleTimeString('zh-CN',{hour12:false});
  const margin=tj!=null?al-tj:null,mcls=margin==null?'':margin>30?'ok':margin>15?'warn':'bad';
  tile('tj',fmt(tj,1),'°C','最热: <b>'+d.hottest+'</b> · 警戒线 <b>'+al+'°C</b> · 余量 <b class="'+mcls+'">'+fmt(margin,1)+'°C</b>',margin!=null&&margin<=15?'bad':margin!=null&&margin<=30?'warn':'');
  tile('gpu',fmt(d.gpu,1),'%','GA10B · 温度 <b>'+fmt(d.gpu_temp,1)+'°C</b> · ECC 错误 <b class="'+(d.gpu_ecc?'bad':'ok')+'">'+d.gpu_ecc+'</b>',d.gpu!=null&&d.gpu>90?'warn':'');
  tile('cpu',fmt(d.cpu,0),'%',d.cores+' 核 Carmel · 平均 <b>'+fmt(d.freq_avg,2)+' GHz</b> · 负载 <b>'+d.load.join(' / ')+'</b>');
  tile('mem',fmt(d.mem_pct,0),'%','<b>'+gib(d.mem_used)+' / '+gib(d.mem_total)+' GiB</b> · 可用 <b>'+gib(d.mem_avail)+' GiB</b> · 缓存 '+gib(d.mem_cached)+' GiB');
  draw($('c1'),[{color:'#d6a84a',pts:h.tj},{color:'#5aa7d6',pts:h.gt},{color:'#22a164',pts:h.ct}],{min:30,max:Math.max(120,al+10),threshold:al,unit:'°C'});
  draw($('c2'),[{color:'#22a164',pts:h.gpu},{color:'#5aa7d6',pts:h.cpu},{color:'#a9d65c',pts:h.mem}],{auto:true,floor:100});
  let ch='';d.per_core.forEach((p,i)=>{const f=d.core_freqs[i];ch+='<div class="core"><b>'+fmt(p,0)+'%</b>CPU '+i+'<div class="f">'+(f?fmt(f,2)+' GHz':'--')+'</div></div>';});
  $('cores').innerHTML=ch;$('coresub').textContent=' · 各核心占用 / 当前频率';
  $('zones').innerHTML=d.zones.map(z=>'<tr><td>'+z.type+'</td><td>'+fmt(z.temp,1)+' °C</td></tr>').join('');
  const pj=(k,v)=>'<span class="k">'+k+'</span><span class="v">'+v+'</span>';
  $('plat2').innerHTML=pj('主机',d.hostname)+pj('内核',d.kernel)+pj('架构',d.arch+' · '+d.cores+' 核')+pj('CUDA',d.cuda||'--')+pj('TensorRT',d.trt||'--')+pj('电源配置',d.power||'--')+pj('运行时间',Math.floor(up/3600)+' 小时 '+Math.floor(up%3600/60)+' 分');
  const md=d.modeld;
  const err=md.error?'<span class="warn">'+md.error+'</span> ('+md.error_age+' s 前)':'<span class="ok">无</span>';
  $('md').innerHTML=pj('当前模型','<b id="md-model"></b>')+pj('warp 路径','<b id="md-warp"></b>')+pj('modeld 帧率',md.fps==null?'<span class="bad">无数据</span>':'<b class="ok">'+md.fps+' fps</b> · 推理 '+fmt(md.inference_ms,1)+' ms · 循环 '+fmt(md.loop_ms,1)+' ms · 丢帧 '+fmt(md.dropped,2)+(md.backend?' · '+md.backend:''))+pj('modeld 重启','<span class="'+(md.restarts?'warn':'ok')+'">'+(md.restarts||0)+' 次</span> (10 分钟内, pid '+(md.pids||[]).join(' → ')+')')+pj('最近异常',err)+pj('进程树','manager '+(d.manager?'<span class="ok">pid '+d.manager_pid+'</span>':'<span class="bad">未运行</span>')+' · 子进程 <b>'+d.tree+'</b> 个')+pj('活跃守护进程','<b>'+d.daemons.length+'</b> 个 (60 s 内有日志): '+(d.daemons.join(', ')||'--'))+pj('近 10 分钟崩溃',Object.keys(d.crashes).length?Object.entries(d.crashes).map(([k,v])=>'<span class="warn">'+k+'×'+v+'</span>').join(' '):'<span class="ok">无</span>');
  $('md-model').textContent=md.model||'--';
  $('md-warp').textContent=md.warp||'--';
  const it=(on,txt,nm,st,mid)=>'<div class="it"><span class="dot '+(on?'on':mid?'mid':'off')+'"></span><span class="nm">'+nm+'</span><span class="st '+cls(on)+'">'+st+'</span></div>';
  $('svc').innerHTML=it(d.manager,d.manager,'openpilot manager'+(d.manager?' (pid '+d.manager_pid+', '+d.tree+' 子进程)':''),d.manager?'运行中':'已停止')+it(d.modeld.fps!=null,d.modeld.fps!=null,'modeld 模型推理',d.modeld.fps!=null?d.modeld.fps+' fps':'无数据')+it(d.fake_cam==='active',d.fake_cam==='active','fake_camerad (假摄像头)',d.fake_cam==='active'?'运行中':d.fake_cam||'未安装')
   +it(d.carrot,d.carrot,'carrot 网页面板 :7000',d.carrot?'运行中':'未监听')+it(d.recovery,d.recovery,'startup_recovery :6999',d.recovery?'运行中':'未监听')
   +it(d.sshd,d.sshd,'sshd :22',d.sshd?'运行中':'未监听')+it(d.vendor_units===0,d.vendor_units===0,'BYD 原厂栈',d.vendor_units===0?'已停 (0 单元)':'运行中 '+d.vendor_units+' 单元',d.vendor_units>0);
  let nh='';for(const[n,v]of Object.entries(d.net)){const ips=(d.ips[n]||[]).join(', ');nh+='<div class="ifc"><span class="nm">'+n+'</span> <span style="color:var(--muted)">'+(ips||'无 IPv4')+' · '+v.state+'</span><span style="float:right">↓ <b>'+kbs(v.rx_bps)+'</b> &nbsp; ↑ <b>'+kbs(v.tx_bps)+'</b></span></div>';}
  $('net').innerHTML=nh||'<div style="color:var(--muted)">无网络接口</div>';
  $('disks').innerHTML=Object.entries(d.disks).map(([m,v])=>'<div class="disk"><span class="nm">'+m+'</span><div class="bar"><i class="'+(v.used_pct>90?'badb':v.used_pct>75?'warnb':'')+'" style="width:'+v.used_pct+'%"></i></div><span class="pc">'+v.used_pct+'%</span><span>剩余 '+gib(v.free)+' GiB / '+gib(v.total)+' GiB</span></div>').join('');
  $('foot').textContent='orin_monitor · 采样 1 Hz · 数据来自 sysfs / procfs / swaglog / cereal';
 }).catch(e=>{renderSensors(null,'连接失败');$('foot').textContent='连接失败: '+e;});
}
poll();setInterval(poll,1000);
</script></body></html>'''


class Handler(BaseHTTPRequestHandler):
  sampler = None
  log_message = lambda self, *a: None  # quiet

  def do_GET(self):
    if self.path.startswith('/api/stats'):
      span = 600 if 'span=600' in self.path else 60
      snap = self.sampler.last
      hist = self.sampler.history(span)
      body = json.dumps({**(snap or {}), 'hist': hist, 'sensors': self.sampler.sensors.snapshot()}).encode()
      ctype = 'application/json; charset=utf-8'
    elif self.path in ('/', '/index.html'):
      body = HTML.encode('utf-8')
      ctype = 'text/html; charset=utf-8'
    else:
      self.send_error(404)
      return
    self.send_response(200)
    self.send_header('Content-Type', ctype)
    self.send_header('Content-Length', str(len(body)))
    self.send_header('Cache-Control', 'no-store')
    self.end_headers()
    self.wfile.write(body)


def main():
  ap = argparse.ArgumentParser()
  ap.add_argument('--host', default='0.0.0.0')
  ap.add_argument('--port', type=int, default=5000)
  ap.add_argument('--alarm', type=float, default=float(os.environ.get('MON_ALARM_C', 100)), help='temperature warning line, °C')
  a = ap.parse_args()
  s = Sampler(a.alarm)
  threading.Thread(target=s.loop, daemon=True).start()
  threading.Thread(target=s.sensors.loop, daemon=True).start()
  Handler.sampler = s
  srv = ThreadingHTTPServer((a.host, a.port), Handler)
  print(f'orin_monitor on http://{a.host}:{a.port}  alarm={a.alarm}°C', flush=True)
  srv.serve_forever()


if __name__ == '__main__':
  main()
