"""Publish the BYD GnssAccess DDS navigation fix on the bench cereal bus."""
import datetime as dt
import json
import math
import os
from pathlib import Path
import subprocess
import time

from openpilot.cereal import messaging

SERVICE = "gpsLocation"
PPS_STATUS = Path("/run/byd-pps-sync/status.json")
FIX_QUALITIES = {1, 2, 4, 5}  # Single, code differential, RTK fixed, RTK float.


def build_message(fields, now_ms):
  quality, satellites = map(int, fields[:2])
  lat, lon, hae, speed, heading, north, east, up, e_acc, n_acc, u_acc, ve_acc, vn_acc, vu_acc = map(float, fields[2:16])
  year, month, day, hour, minute, msec = map(int, fields[16:22])
  if quality not in FIX_QUALITIES:
    return messaging.new_message(SERVICE, valid=False), None
  if not 0 <= msec < 60000:
    return messaging.new_message(SERVICE, valid=False), None

  minute_utc = dt.datetime(year, month, day, hour, minute, tzinfo=dt.timezone.utc)
  epoch_ms = int(minute_utc.timestamp()) * 1000 + msec
  if not -500 <= now_ms - epoch_ms <= 2000:
    return messaging.new_message(SERVICE, valid=False), None

  if not (abs(lat) <= 90 and abs(lon) <= 180 and 0 < satellites <= 127
          and all(math.isfinite(v) for v in (hae, north, east, up, speed))
          and speed >= 0 and all(0 < v < 65535 for v in (e_acc, n_acc, u_acc, ve_acc, vn_acc, vu_acc))):
    return messaging.new_message(SERVICE, valid=False), None

  msg = messaging.new_message(SERVICE, valid=True)
  gps = msg.gpsLocation
  gps.flags = 1  # Position fix present. The cereal flags do not encode RTK quality.
  gps.hasFix = True
  gps.source = "unicore"
  gps.satelliteCount = satellites
  gps.latitude = lat
  gps.longitude = lon
  gps.altitude = hae
  gps.unixTimestampMillis = epoch_ms
  gps.speed = speed
  gps.vNED = [north, east, -up]
  gps.horizontalAccuracy = math.hypot(e_acc, n_acc)
  gps.verticalAccuracy = u_acc
  gps.speedAccuracy = math.hypot(ve_acc, vn_acc, vu_acc)
  horizontal_speed_error = math.hypot(ve_acc, vn_acc)
  # The receiver reports NaN at rest. Keep the unavailable course explicit.
  if math.isfinite(heading) and speed > horizontal_speed_error:
    gps.bearingDeg = heading % 360
    gps.bearingAccuracyDeg = math.degrees(math.asin(horizontal_speed_error / speed))
  else:
    gps.bearingDeg = math.nan
    gps.bearingAccuracyDeg = 180.
  return msg, epoch_ms



def reference_time_ms():
  now_mono = time.monotonic_ns()
  try:
    status = json.loads(PPS_STATUS.read_text())
    pulse = status["pulseMonotonicNs"]
    updated = status["updatedMonotonicNs"]
    utc = status["pulseUtcNs"]
    if (status["locked"] is True and 0 <= now_mono - updated <= 1_000_000_000
        and 0 <= now_mono - pulse <= 1_500_000_000 and utc > 0 and utc % 1_000_000_000 == 0):
      return (utc + now_mono - pulse) // 1_000_000, "pps"
  except (OSError, ValueError, KeyError, TypeError):
    pass
  return time.time_ns() // 1_000_000, "realtime"

def main():
  publisher = messaging.PubMaster([SERVICE])
  helper = Path(__file__).with_name("byd_gnss_dds")
  env = dict(os.environ, LD_LIBRARY_PATH="/dimw/lib")
  last_second = None
  last_fix_second = None
  last_state = None
  last_reference = None
  with subprocess.Popen([helper], env=env, stdout=subprocess.PIPE, text=True,
                        encoding="utf-8", errors="replace") as reader:
    for line in reader.stdout:
      fields = line.split()
      if len(fields) != 24 or fields[0] != "BYD_GNSS":
        continue
      now_ms, reference = reference_time_ms()
      if reference != last_reference:
        print(f"GNSS time reference={reference}", flush=True)
        last_reference = reference
      try:
        msg, epoch_ms = build_message(fields[1:], now_ms)
      except (ValueError, OverflowError):
        msg, epoch_ms = messaging.new_message(SERVICE, valid=False), None
      second = (epoch_ms if epoch_ms is not None else now_ms) // 1000
      if epoch_ms is not None and last_fix_second == second:
        continue
      if last_second == second and last_state is not None and last_state[0] == msg.valid:
        continue
      publisher.send(SERVICE, msg)
      if msg.valid:
        last_fix_second = second
      last_second = second
      state = (msg.valid, fields[1], fields[-1])
      if state != last_state:
        print(f"gpsLocation valid={state[0]} quality={state[1]} diff_age={state[2]}", flush=True)
        last_state = state
  raise SystemExit("BYD GNSS DDS reader exited")


if __name__ == "__main__":
  main()
