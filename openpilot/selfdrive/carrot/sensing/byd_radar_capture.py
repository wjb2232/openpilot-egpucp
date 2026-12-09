"""Record receive-only Panda CAN windows around Toyota radar review scenes."""

import argparse
from collections import Counter, deque
from dataclasses import dataclass, field
import gzip
import json
from pathlib import Path
import shutil
import signal
from tempfile import TemporaryDirectory
import time

from openpilot.cereal import messaging
from openpilot.common.params import Params
from openpilot.common.swaglog import cloudlog

NS = 1_000_000_000
PRE_NS = POST_NS = 6 * NS
MERGE_NS = 4 * NS
RING_NS = PRE_NS + MERGE_NS + POST_NS + NS
FRESH_NS = NS
MIB = 1024 * 1024
MAX_WINDOW_BYTES = 8 * MIB
FREE_RESERVE_BYTES = 512 * MIB
MAX_PER_CATEGORY = 3
TOPICS = ("can", "carState", "radarState", "liveTracks", "pandaStates", "carParams")
OUTPUT_ROOT = Path("/userdata/media/0/byd-radar-captures")


@dataclass
class Window:
  route: str | None
  category: str
  start_ns: int
  end_ns: int
  events: list = field(default_factory=list)


class SceneDetector:
  def __init__(self):
    self.state = {}
    self.raw_bsm = (0, (False, False))
    self.can_stamp = None
    self.previous_gear = None
    self.previous_lead = None
    self.previous_bsm = (False, False)
    self.previous_blinker = (False, False)

  def update(self, kind, message):
    if kind == "can":
      for frame in message.can:
        if frame.src < 128:
          self.can_stamp = message.logMonoTime
        if frame.src == 0 and frame.address == 0x3F6 and len(frame.dat) == 8:
          # Toyota reference DBC's L/R ADJACENT and APPROACHING bits.
          first, second = frame.dat[:2]
          self.raw_bsm = (message.logMonoTime, (bool((first | second) & 1), bool(first & 2 or second & 4)))
    elif message.valid and kind in ("carState", "radarState", "carParams"):
      self.state[kind] = (message.logMonoTime, getattr(message, kind))

  def fresh(self, kind, now_ns):
    stamp, value = self.state.get(kind, (0, None))
    return value if 0 <= now_ns - stamp <= FRESH_NS else None

  def scenes(self, now_ns):
    if self.can_stamp is None or not 0 <= now_ns - self.can_stamp <= FRESH_NS:
      self.previous_lead = None
      return []
    scenes = [("baseline", "panda_can_visible", 0)]
    car = self.fresh("carState", now_ns)
    if car is None:
      return scenes

    gear = str(car.gearShifter)
    if gear == "reverse":
      if self.previous_gear != "reverse":
        scenes.append(("parking", "reverse_enter", 20))
      else:
        scenes.append(("parking", "reverse_sample", 20))
    elif gear != "unknown" and self.previous_gear == "reverse":
      scenes.append(("parking", "reverse_exit", 20))
    if gear != "unknown":
      self.previous_gear = gear

    radar = self.fresh("radarState", now_ns)
    driving = gear in ("drive", "sport", "low", "eco") and car.vEgo >= 3.0
    if driving:
      if radar is None:
        scenes.append(("front", "forward_radar_state_unavailable", 180))
        self.previous_lead = None
      else:
        lead = bool(radar.leadOne.status and radar.leadOne.radar)
        if self.previous_lead is not None and lead != self.previous_lead:
          scenes.append(("front", "radar_lead_acquired" if lead else "radar_lead_lost", 45))
        else:
          scenes.append(("front", "forward_with_radar_lead" if lead else "forward_without_radar_lead", 180))
        self.previous_lead = lead
    else:
      self.previous_lead = None

    raw_stamp, raw_bsm = self.raw_bsm
    if 0 <= now_ns - raw_stamp <= FRESH_NS:
      bsm = raw_bsm
    else:
      bsm = (car.leftBlindspotOem, car.rightBlindspotOem) if car.blindspotSplitSourcesValid else (
        car.leftBlindspot, car.rightBlindspot)
    blinker = (car.leftBlinker, car.rightBlinker)
    for index, side in enumerate(("left", "right")):
      if bsm[index] != self.previous_bsm[index]:
        edge = "on" if bsm[index] else "off"
        scenes.append((side, f"{side}_blindspot_{edge}", 45))
      if driving and blinker[index] and not blinker[1 - index] and not self.previous_blinker[index]:
        scenes.append((side, f"{side}_turn_signal_sample", 120))
    self.previous_bsm = bsm
    self.previous_blinker = blinker
    return scenes


class RadarCapture:
  def __init__(self, output, params):
    self.output = output
    self.output.mkdir(parents=True, exist_ok=True, mode=0o700)
    self.params = params
    self.boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    self.detector = SceneDetector()
    self.ring = deque()
    self.ring_size = 0
    self.windows = []
    self.last_recorded = {}

  def add(self, kind, raw, now_ns):
    message = messaging.log_from_bytes(raw)
    if not 0 <= now_ns - message.logMonoTime <= FRESH_NS:
      return
    self.detector.update(kind, message)
    if kind == "carParams":
      return
    self.ring.append((now_ns, message.logMonoTime, kind, raw))
    self.ring_size += len(raw)

  def tick(self, now_ns, stopping=False):
    while self.ring and (self.ring_size > MAX_WINDOW_BYTES or now_ns - self.ring[0][0] > RING_NS):
      self.ring_size -= len(self.ring.popleft()[3])
    for window in self.windows[:]:
      if stopping or now_ns >= window.end_ns + FRESH_NS:
        self.windows.remove(window)
        try:
          self.save(window)
        except OSError:
          cloudlog.exception("byd_radar_capture_write_failed", category=window.category)
    if stopping:
      return
    for category, reason, cooldown in self.detector.scenes(now_ns):
      if reason in self.last_recorded and (cooldown == 0 or now_ns - self.last_recorded[reason] < cooldown * NS):
        continue
      window = next((item for item in reversed(self.windows)
                     if item.category == category and now_ns - item.start_ns <= MERGE_NS), None)
      if window is None:
        window = Window(self.params.get("CurrentRoute"), category, now_ns, now_ns + POST_NS)
        self.windows.append(window)
      self.last_recorded[reason] = now_ns
      window.events.append({"reason": reason, "monotonic_ns": now_ns})
      window.end_ns = now_ns + POST_NS

  def save(self, window):
    lower = window.start_ns - PRE_NS
    records = sorted((stamp, kind, raw) for _, stamp, kind, raw in self.ring if lower <= stamp <= window.end_ns)
    addresses = {}
    counts = Counter(kind for _, kind, _ in records)
    first_can = last_can = None
    for stamp, kind, raw in records:
      if kind != "can":
        continue
      for frame in messaging.log_from_bytes(raw).can:
        if frame.src >= 128:
          continue
        first_can = stamp if first_can is None else first_can
        last_can = stamp
        key = f"{frame.src}:0x{frame.address:X}"
        after = int(stamp >= window.start_ns)
        addresses.setdefault(key, [0, 0])[after] += 1
    if first_can is None:
      return

    required = sum(len(raw) for _, _, raw in records) + MIB
    if shutil.disk_usage(self.output).free < required + FREE_RESERVE_BYTES:
      raise OSError("Insufficient space for Toyota radar capture")
    _, cp = self.detector.state.get("carParams", (0, None))
    fingerprint = cp.carFingerprint if cp is not None else None
    manifest = {
      "version": 1, "category": window.category, "route": window.route or self.params.get("CurrentRoute"),
      "boot_id": self.boot, "openpilot_commit": self.params.get("GitCommit"), "fingerprint": fingerprint,
      "events": window.events, "requested_start_ns": lower, "requested_end_ns": window.end_ns,
      "first_rx_can_ns": first_can, "last_rx_can_ns": last_can, "messages": counts,
      "can_rx_counts_before_and_after": dict(sorted(addresses.items())),
      "reference_front_radar_ids": [key for key in addresses if key.startswith("1:") and 0x180 <= int(key[2:], 16) <= 0x19F],
      "reference_bsm_seen": "0:0x3F6" in addresses,
      "status": "complete" if first_can <= lower + FRESH_NS and last_can >= window.end_ns - FRESH_NS else "partial",
    }
    prefix = f"capture-{window.category}-"
    destination = self.output / f"{prefix}{time.time_ns()}-{self.boot}"
    existing = sorted(path for path in self.output.glob(f"{prefix}*")
                      if not path.is_symlink() and (path / "event.json").is_file())
    with TemporaryDirectory(prefix=".capture-", dir=self.output) as work:
      directory = Path(work)
      with gzip.open(directory / "rlog.gz", "wb", compresslevel=1) as output:
        for _, _, raw in records:
          output.write(raw)
      (directory / "event.json").write_text(json.dumps(manifest, indent=2) + "\n")
      directory.rename(destination)
    for old in existing[:max(0, len(existing) + 1 - MAX_PER_CATEGORY)]:
      shutil.rmtree(old)
    cloudlog.event("byd_radar_capture_saved", category=window.category, directory=destination.name,
                   route=manifest["route"], status=manifest["status"], rx_addresses=len(addresses))


def main():
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument("--output", type=Path, default=OUTPUT_ROOT)
  parser.add_argument("--list", action="store_true", help="List saved windows and their CAN summaries")
  args = parser.parse_args()
  if args.list:
    for path in sorted(args.output.glob("capture-*/event.json")):
      print(json.dumps({"directory": path.parent.name, **json.loads(path.read_bytes())}))
    return

  capture = RadarCapture(args.output, Params())
  sockets = {kind: messaging.sub_sock(kind, conflate=kind != "can") for kind in TOPICS}
  stopping = False

  def stop(*_):
    nonlocal stopping
    stopping = True

  signal.signal(signal.SIGTERM, stop)
  signal.signal(signal.SIGINT, stop)
  while not stopping:
    for kind, sock in sockets.items():
      for raw in messaging.drain_sock_raw(sock):
        capture.add(kind, raw, time.monotonic_ns())
    capture.tick(time.monotonic_ns())
    time.sleep(.04)
  capture.tick(time.monotonic_ns(), stopping=True)


if __name__ == "__main__":
  main()
