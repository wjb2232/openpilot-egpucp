"""Expose fresh bench GNSS and the matching road origin through Carrot's static handler."""

import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from openpilot.cereal import messaging


DIRECTORY = Path("/run/carrot-byd-nav-live")
ANCHOR = Path("/userdata/carrot-byd-road-refresh/state/anchor.json")


def sample(subscriber):
    gps = subscriber["gpsLocation"]
    timestamp = gps.unixTimestampMillis
    lon, lat = gps.longitude, gps.latitude
    if (not subscriber.valid["gpsLocation"] or not gps.hasFix
            or not -500 <= time.time_ns() // 1_000_000 - timestamp <= 2000
            or not math.isfinite(lat) or not math.isfinite(lon)
            or abs(lat) > 90 or abs(lon) > 180 or not (lat or lon)):
        return None
    return {"position": [lon, lat], "stampMs": timestamp}


def publish(data):
    try:
        anchor = json.loads(ANCHOR.read_bytes())
        if "roadOrigin" in anchor and "roadFetchedAtMs" in anchor:
            data.update(roadOrigin=anchor["roadOrigin"], roadFetchedAtMs=anchor["roadFetchedAtMs"])
    except (OSError, ValueError):
        pass
    fd, name = tempfile.mkstemp(prefix=".state.", dir=DIRECTORY)
    path = Path(name)
    try:
        with os.fdopen(fd, "w") as file:
            json.dump(data, file, allow_nan=False, separators=(",", ":"))
            os.fchmod(file.fileno(), 0o644)
        path.replace(DIRECTORY / "state.json")
    finally:
        path.unlink(missing_ok=True)


def stream_fixes():
    subscriber = messaging.SubMaster(["gpsLocation"])
    last_stamp = 0
    while True:
        subscriber.update(1000)
        if subscriber.updated["gpsLocation"]:
            value = sample(subscriber)
            if value and value["stampMs"] > last_stamp:
                print(json.dumps(value, allow_nan=False, separators=(",", ":")), flush=True)
                last_stamp = value["stampMs"]


if __name__ == "__main__":
    if sys.argv[1:] == ["--sample"]:
        stream_fixes()
    else:
        command = ["/usr/bin/setpriv", "--reuid=nvidia", "--regid=nvidia", "--init-groups",
                   sys.executable, __file__, "--sample"]
        with subprocess.Popen(command, cwd="/userdata/openpilot", stdout=subprocess.PIPE, text=True) as process:
            for line in process.stdout:
                publish(json.loads(line))
        raise SystemExit(process.returncode or 1)
