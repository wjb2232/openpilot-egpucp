"""Arbitrate partitioned D9 fusion frames and publish their original geometry."""
from dataclasses import dataclass, field
import json
import re
import secrets
from typing import Mapping

MAX_AGE_NS = 300_000_000
# Two missed 10 Hz updates plus 50 ms of jitter. Leave one plan cycle for failover.
FAILOVER_NS = 250_000_000
TOPIC = "/perception/fusion/smooth_object"
TRACKS = "bydSmallObjectTracks"
CORRIDOR_HALF_WIDTH_M = 1.15
OBJECT_CLASS = {"cone": 5, "bollard_sleeve": 5, "warning_triangle": 5, "paper_box": 6, "general_obstacle": 6}


def validate_partitions(partitions):
  if not partitions or len(partitions) != len(set(partitions)):
    raise ValueError("MFR fusion partitions must be distinct")
  if any(not re.fullmatch(r"(?:partition_[A-Za-z0-9_-]+)?", part) for part in partitions):
    raise ValueError("Invalid MFR fusion partition")
  return tuple(partitions)


@dataclass
class FusionFrame:
  partition: str
  writer: int
  timestamp_ns: int
  sensor_us: int
  targets: list
  observation: list


@dataclass
class Partition:
  writers: set[int] = field(default_factory=set)
  membership_ns: int = 0
  watermarks: dict[int, int] = field(default_factory=dict)
  last_packet_ns: int = 0
  frame: FusionFrame | None = None
  track_ids: dict[int, int] = field(default_factory=dict)


class FusionSources:
  def __init__(self, partitions):
    self.sources = {name: Partition() for name in validate_partitions(partitions)}
    self.active = None
    self.next_track_id = secrets.randbelow(1 << 30) + 1

  def consume(self, event: Mapping, now_ns, decode):
    part = event["subscription_partition"]
    source = self.sources[part]
    kind = event["event"]
    if kind in ("matched", "removed"):
      writers = source.writers.copy()
      if kind == "matched":
        source.writers.add(event["id"])
      else:
        source.writers.discard(event["id"])
      if writers != source.writers:
        source.membership_ns = event["monotonic_ns"]
        source.last_packet_ns = 0
        source.frame = None
        source.track_ids.clear()
      return

    if kind != "packet" or len(source.writers) != 1 or "payload" not in event:
      return
    expected_topic = f"/{part}{TOPIC}" if part else TOPIC
    real_topic = bytes.fromhex(event["real_topic_hex"]).decode("ascii")
    if event["partition_hex"] != part.encode().hex():
      return
    if real_topic != expected_topic and (part or real_topic):
      return
    stamp, recv = event["pub_ns"], event["recv_ns"]
    if not (0 < source.membership_ns < stamp <= recv <= now_ns and 0 <= now_ns - stamp <= MAX_AGE_NS):
      return
    if stamp <= source.last_packet_ns:
      return
    sensor_us, raw_count, items = decode(bytes.fromhex(event["payload"]))
    writer, = source.writers
    if sensor_us <= source.watermarks.get(writer, 0):
      return
    source.watermarks[writer] = sensor_us
    if len(source.watermarks) > 16:
      del source.watermarks[next(key for key in source.watermarks if key != writer)]
    source.last_packet_ns = stamp
    if raw_count == 0 and source.frame and source.frame.targets and stamp - source.frame.timestamp_ns <= MAX_AGE_NS:
      return

    targets = []
    track_ids = {}
    for item in items:
      x, y, _ = item["position_relative_m"]
      _, width, height = item["dimensions_lwh_m"]
      if not (x > 0 and abs(y) - width / 2 < CORRIDOR_HALF_WIDTH_M):
        continue
      oem_id = item["oem_track_id"]
      track_id = source.track_ids.get(oem_id)
      if track_id is None:
        self.next_track_id = self.next_track_id % 0xFFFFFFFF + 1
        track_id = self.next_track_id
      track_ids[oem_id] = track_id
      targets.append((track_id, oem_id, OBJECT_CLASS[item["kind"]], x, y, item["score"], height,
                      item.get("velocity_relative_mps")))
    source.track_ids = track_ids
    source.frame = FusionFrame(part, writer, stamp, sensor_us, targets, items)

  def select(self, now_ns):
    available = {}
    for key, source in self.sources.items():
      frame = source.frame
      if frame and 0 <= now_ns - frame.timestamp_ns <= MAX_AGE_NS:
        available[key] = frame
    # Keep the active source sticky while its last usable frame is recent.
    frame = available.get(self.active)
    if frame and now_ns - frame.timestamp_ns < FAILOVER_NS:
      return frame
    standby = next((name for name, candidate in available.items()
                    if name != self.active and now_ns - candidate.timestamp_ns < FAILOVER_NS), None)
    if standby is not None:
      self.active = standby
    return available.get(self.active)


def publish_frame(pm, messaging, frame):
  msg = messaging.new_message(TRACKS, valid=frame is not None)
  if frame:
    msg.logMonoTime = frame.timestamp_ns
    state = msg.bydSmallObjectTracks
    state.bydMfrPublisher = frame.writer
    state.bydMfrSourceTimeUs = frame.sensor_us
    state.bydMfrPartition = frame.partition
    tracks = state.init("tracks", len(frame.targets))
    for track, (ident, oem_id, kind, x, y, score, height, velocity) in zip(tracks, frame.targets, strict=True):
      track.trackId, track.cls, track.x, track.y = ident, kind, x, y
      track.score, track.scoreFused, track.confirmed = score, score, True
      track.source, track.tExposureNs = 2, frame.timestamp_ns
      track.bydMfrTrackId = oem_id
      track.detPxH = max(1, min(65535, round(1372 * height / x)))
      if velocity is not None:
        track.vx, track.vy = velocity[:2]
        track.relativeVelocityValid = True
  pm.send(TRACKS, msg)


class FusionPipe:
  """Frame the native callback stream without blocking the receiver on a partial write."""
  MAX_LINE = 4 * 1024 * 1024 + 4096

  def __init__(self):
    self.pending = b""

  def feed(self, data):
    *lines, self.pending = (self.pending + data).split(b"\n")
    if len(self.pending) > self.MAX_LINE:
      raise RuntimeError("Overlong MFR fusion callback")
    return [json.loads(line) for line in lines if line.startswith(b'{"event":')]
