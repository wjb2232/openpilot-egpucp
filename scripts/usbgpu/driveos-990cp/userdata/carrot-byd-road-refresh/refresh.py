"""Refresh Carrot's cached OEM road and lane geometry from a fresh openpilot fix."""

import argparse
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
from collections import defaultdict
import subprocess
import tempfile
import time


ASSET = Path("/userdata/openpilot/openpilot/selfdrive/carrot/web/byd-road-cache.json")
MIN_MOVEMENT_M = 150
RETRY_DELAY_S = 300
LANE_RECHECK_MS = 30 * 60 * 1000
FIX_MAX_AGE_MS = 2000
GEOMETRY_RADIUS_M = 2000


def separation_m(first, second):
    lon1, lat1 = first
    lon2, lat2 = second
    east = ((lon2 - lon1 + 180) % 360 - 180) * math.cos(math.radians((lat1 + lat2) / 2))
    return 111_320 * math.hypot(east, lat2 - lat1)


def valid_fix(fix, now_ms):
    return valid_position(fix["position"]) and -500 <= now_ms - fix["stamp_ms"] <= FIX_MAX_AGE_MS


def valid_position(point):
    return (len(point) == 2 and all(math.isfinite(value) for value in point)
            and abs(point[0]) <= 180 and abs(point[1]) <= 90 and any(point))


def get_fix():
    from openpilot.cereal import messaging

    subscriber = messaging.SubMaster(["gpsLocation"])
    end = time.monotonic() + 8
    while time.monotonic() < end:
        subscriber.update(500)
        if not subscriber.updated["gpsLocation"] or not subscriber.valid["gpsLocation"]:
            continue
        fix = subscriber["gpsLocation"]
        sample = {"stamp_ms": fix.unixTimestampMillis, "position": [fix.longitude, fix.latitude]}
        if fix.hasFix and valid_fix(sample, time.time_ns() // 1_000_000):
            return sample
    return None


def read_state(path):
    try:
        return json.loads(path.read_bytes())
    except (FileNotFoundError, ValueError):
        return {}


def encode(data):
    return (json.dumps(data, separators=(",", ":"), allow_nan=False) + "\n").encode()


def replace(path, data, mode, owner=None):
    fd, name = tempfile.mkstemp(prefix="." + path.name + ".", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "wb") as stream:
            if owner is not None:
                os.fchown(stream.fileno(), *owner)
            os.fchmod(stream.fileno(), mode)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)
        directory_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        temporary.unlink(missing_ok=True)


def make_preview(capture, position, fetched_ms):
    if capture.stat().st_size > 2_000_000:
        raise ValueError("capture exceeds size limit")
    if not valid_position(position):
        raise ValueError("invalid OEM query coordinates")
    roads = {}
    for line in capture.read_text().splitlines():
        road_id, *values = map(int, line.split("\t"))
        if road_id == 0 or not 4 <= len(values) <= 8192 or len(values) % 2:
            raise ValueError("invalid captured road record")
        x = y = 0
        points = []
        for px, py in zip(values[::2], values[1::2]):
            x += px
            y += py
            point = x / 1_000_000, y / 1_000_000
            if not valid_position(point) or separation_m(position, point) > GEOMETRY_RADIUS_M:
                raise ValueError("captured vertex is outside the query area")
            points.append(point)
        if len(set(points)) > 1:
            roads[road_id] = points
    if not 1 <= len(roads) <= 128:
        raise ValueError("capture has no usable road set")

    # Use a road point as origin so the asset excludes the query location.
    lines = [roads[road] for road in sorted(roads)]
    origin_x, origin_y = lines[0][0]
    east_scale = 111_320 * math.cos(math.radians(origin_y))
    local = [[[round((x - origin_x) * east_scale, 2), round((y - origin_y) * 111_320, 2)]
              for x, y in line] for line in lines]
    return {"coordinateSpace": "local-metres", "roads": local, "fetchedAtMs": fetched_ms}, [origin_x, origin_y]


def publish_lanes(frame, asset, roads, origin, position, now_ms):
    candidate = read_state(frame)
    if not candidate:
        print("OEM lane refresh retained the cache: no decoded lane geometry", flush=True)
        return
    references = candidate["roads"]
    east_scale = 111_320 * math.cos(math.radians(origin[1]))
    # The native frame has no datum field. Check its road vertices against the
    # downloaded GCJ-02 centerlines before displaying the frame's lane coordinates.
    vertices = defaultdict(list)
    for road in roads:
        for x, y in road:
            vertices[math.floor(x / 2), math.floor(y / 2)].append((x, y))
    matches = set()
    for road in references:
        for point in road:
            if not valid_position(point):
                continue
            x = (point[0] - origin[0]) * east_scale
            y = (point[1] - origin[1]) * 111_320
            col, row = math.floor(x / 2), math.floor(y / 2)
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for px, py in vertices.get((col + dx, row + dy), ()):
                        if math.hypot(x - px, y - py) <= 2:
                            matches.add((round(px / 5), round(py / 5)))
            if len(matches) >= 3:
                break
        if len(matches) >= 3:
            break
    if len(matches) < 3:
        print("OEM lane refresh retained the cache: road coordinate alignment unverified", flush=True)
        return

    lanes = {}
    for line in candidate["lanes"]:
        if (2 <= len(line) <= 4096 and all(valid_position(point)
                and separation_m(point, position) <= GEOMETRY_RADIUS_M for point in line)):
            points = tuple(map(tuple, line))
            if len(set(points)) > 1:
                lanes.setdefault(min(points, points[::-1]), line)
    if not lanes:
        print("OEM lane refresh retained the cache: no validated lane geometry", flush=True)
        return

    raw = encode({"coordinateSpace": "gcj02", "fetchedAtMs": now_ms, "lanes": list(lanes.values())})
    info = asset.stat() if asset.exists() else asset.parent.stat()
    replace(asset, raw, 0o644, (info.st_uid, info.st_gid))
    print(f"Published online OEM lane polylines={len(lanes)}", flush=True)


def publish(capture, query_file, asset, anchor, trigger_fix, started_ms, now_ms):
    fields = query_file.read_text().split()
    if len(fields) != 3:
        raise ValueError("expected one accepted OEM query")
    x, y, query_ms = map(int, fields)
    first = [x / 1_000_000, y / 1_000_000]
    second = first[::-1]
    position = min((first, second), key=lambda point: separation_m(trigger_fix["position"], point))
    if not started_ms <= query_ms <= now_ms or separation_m(trigger_fix["position"], position) > 2000:
        raise ValueError("OEM query does not correspond to the live trigger")
    preview, origin = make_preview(capture, position, now_ms)
    lane_asset = asset.parent / "assets" / "byd-lane-cache.json"
    try:
        publish_lanes(capture.with_name("lane-frame.json"), lane_asset, preview["roads"], origin, position, now_ms)
    except (KeyError, TypeError, ValueError, OSError) as error:
        print(f"OEM lane refresh retained the cache: {type(error).__name__}", flush=True)
    raw = encode(preview)
    info = asset.stat() if asset.exists() else asset.parent.stat()
    replace(asset, raw, 0o644, (info.st_uid, info.st_gid))
    replace(anchor, encode({"position": position, "sha256": hashlib.sha256(raw).hexdigest(),
                            "roadOrigin": origin, "roadFetchedAtMs": now_ms, "laneCheckedAtMs": now_ms}), 0o600)
    print(f"Published online OEM roads={len(preview['roads'])} points={sum(map(len, preview['roads']))}", flush=True)


def current_hash(asset):
    try:
        return hashlib.sha256(asset.read_bytes()).hexdigest()
    except FileNotFoundError:
        return None


def due(fix, anchor, attempt_ms, asset_hash, now_ms):
    if not valid_fix(fix, now_ms):
        return "no fresh GNSS fix"
    if (anchor.get("sha256") == asset_hash and asset_hash is not None
            and separation_m(anchor["position"], fix["position"]) < MIN_MOVEMENT_M
            and 0 <= now_ms - anchor.get("laneCheckedAtMs", 0) < LANE_RECHECK_MS):
        return "location remains within the cached area"
    if 0 <= now_ms - attempt_ms < RETRY_DELAY_S * 1000:
        return "waiting before retry"
    return None


def refresh(base, asset):
    with (base / "refresh.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("OEM road refresh already running")
            return 0
        result = subprocess.run([
            "setpriv", "--reuid=nvidia", "--regid=nvidia", "--init-groups",
            "env", "PYTHONPATH=/userdata/openpilot", "PYTHONDONTWRITEBYTECODE=1",
            "/userdata/openpilot/.venv/bin/python3", str(base / "refresh.py"), "--sample",
        ], cwd="/userdata/openpilot", check=True, capture_output=True, timeout=12)
        fix = json.loads(result.stdout)
        if fix is None:
            print("OEM road refresh skipped: no fresh GNSS fix")
            return 0
        now_ms = time.time_ns() // 1_000_000
        anchor = base / "state" / "anchor.json"
        attempt = base / "state" / "attempt.json"
        reason = due(fix, read_state(anchor), read_state(attempt).get("stamp_ms", 0), current_hash(asset), now_ms)
        if reason:
            print(f"OEM road refresh skipped: {reason}")
            return 0
        replace(attempt, encode({"stamp_ms": now_ms}), 0o600)
        with tempfile.TemporaryDirectory(prefix="query.", dir=base / "state") as work:
            path = Path(work)
            with (path / "probe.log").open("wb") as log:
                result = subprocess.run(
                    ["timeout", "-k", "15", "130", "bash", str(base / "fetch.sh"), work],
                    stdout=log, stderr=subprocess.STDOUT)
            if result.returncode:
                print(f"OEM road refresh retained the cache: capture exited {result.returncode}", flush=True)
                return 1
            try:
                publish(path / "roads.tsv", path / "query.tsv", asset, anchor, fix, now_ms,
                        time.time_ns() // 1_000_000)
            except (FileNotFoundError, ValueError):
                print("OEM road refresh retained the cache: no validated geometry", flush=True)
                return 1
        attempt.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--sample", action="store_true")
    parser.add_argument("--asset", type=Path, default=ASSET)
    args = parser.parse_args()
    if args.sample:
        print(json.dumps(get_fix(), allow_nan=False))
    else:
        raise SystemExit(refresh(Path(__file__).resolve().parent, args.asset))
