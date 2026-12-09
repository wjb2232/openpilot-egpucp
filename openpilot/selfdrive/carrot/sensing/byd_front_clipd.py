"""Save paired D9 front camera clips around fusion, avoidance and intersection events."""

import argparse
from collections import deque
from dataclasses import dataclass, field
from fractions import Fraction
from hashlib import sha256
from itertools import pairwise
import json
from pathlib import Path
import re
import shutil
import signal
from tempfile import TemporaryDirectory
import time

import av
import numpy as np
from msgq.visionipc import VisionIpcClient, VisionStreamType

from openpilot.cereal import messaging
from openpilot.common.params import Params
from openpilot.common.swaglog import cloudlog

NS = 1_000_000_000
PRE_NS = POST_NS = 8 * NS
MAX_EVENT_SPAN_NS = 6 * NS
MAX_PAIR_GAP_NS = 350_000_000
MAX_SKEW_NS = 10_000_000
MAX_CAPTURE_AGE_NS = 400_000_000
INTERSECTION_GAP_NS = 5 * NS
INTERSECTION_REPEAT_NS = 20 * NS
FPS = 10
SAMPLE_NS = NS // FPS - 5_000_000
WIDTH, HEIGHT = 1280, 800
TIME_BASE = Fraction(1, 1000)
RING_NS = PRE_NS + MAX_EVENT_SPAN_NS + POST_NS + 3 * NS
RING_BYTES = 48 * 1024 * 1024
CLIP_BYTES = 256 * 1024 * 1024
RESERVE_BYTES = 512 * 1024 * 1024
OUTPUT_ROOT = Path("/userdata/media/0/byd-front-clips")
CLIP_NAME = re.compile(r"clip-[0-9a-f]{32}-[0-9]+")
CAMERAS = {
  "front_narrow": VisionStreamType.VISION_STREAM_ROAD,
  "front_wide": VisionStreamType.VISION_STREAM_WIDE_ROAD,
}


@dataclass(frozen=True)
class FramePair:
  timestamp_ns: int
  frame_id: int
  sof_ns: tuple[int, int]
  eof_ns: tuple[int, int]
  encoded: tuple[bytes, bytes]
  keyframe: bool


@dataclass
class ClipWindow:
  first_ns: int
  end_ns: int
  route: str | None
  events: list = field(default_factory=list)


class IntersectionReview:
  def __init__(self):
    self.last_stop_line_ns = None
    self.recorded = {}

  def event(self, event, timestamp):
    status = event.get("status")
    localization = event.get("localization_status")
    if localization is None:
      return None
    stop_lines = event.get("ordinary_stop_line_count", 0)
    near_stop_line = self.last_stop_line_ns is not None and timestamp - self.last_stop_line_ns <= INTERSECTION_GAP_NS
    lost_geometry = near_stop_line and status in ("no_source", "no_fresh_geometry")
    if not stop_lines and not lost_geometry:
      return None
    if stop_lines:
      self.last_stop_line_ns = timestamp

    flags = []
    if lost_geometry:
      flags.append("road_geometry_unavailable")
    if localization != "aligned_map_match":
      flags.append(localization)
    else:
      comparison = event.get("localization_comparison") or {}
      match = comparison.get("items", {}).get("road_lane_match") or {}
      lane_id = match.get("lane_id")
      if not lane_id or not lane_id[0]:
        flags.append("map_lane_unavailable")
    if stop_lines and not event.get("perception_path_lane_ids"):
      flags.append("visual_path_unavailable")
    if status in ("ambiguous_stop_line", "no_bound_stop_line", "unconfirmed_color"):
      flags.append(status)

    signature = tuple(flags)
    last_recorded = self.recorded.get(signature)
    if last_recorded is not None and (near_stop_line or timestamp - last_recorded < INTERSECTION_REPEAT_NS):
      return None
    self.recorded = {key: stamp for key, stamp in self.recorded.items()
                     if timestamp - stamp < INTERSECTION_REPEAT_NS}
    self.recorded[signature] = timestamp
    return {**event, "monotonic_ns": timestamp, "intersection_review_flags": flags}


def clip_event(message, now_ns, intersection_review=None):
  if not message.valid:
    return None
  try:
    event = json.loads(message.logMessage).get("msg")
  except (ValueError, AttributeError):
    return None
  if not isinstance(event, dict):
    return None
  name, timestamp = event.get("event"), event.get("monotonic_ns")
  if name == "byd_signal_planner" and intersection_review is not None:
    # Use the same boot clock as VisionIPC and rlog, while retaining both sensor timestamps.
    timestamp = message.logMonoTime
    if 0 <= now_ns - timestamp <= PRE_NS:
      return intersection_review.event(event, timestamp)
    return None
  if type(timestamp) is not int or not 0 <= now_ns - timestamp <= PRE_NS:
    return None
  if name == "byd_avoidance_interrupted":
    return event
  if name == "byd_fusion_source_change" and event.get("previous") and event.get("previous") != event.get("current"):
    return event
  return None


def make_encoder():
  encoder = av.CodecContext.create("libx264", "w")
  encoder.width, encoder.height, encoder.pix_fmt = WIDTH, HEIGHT, "yuv420p"
  encoder.time_base, encoder.framerate = TIME_BASE, Fraction(FPS)
  encoder.thread_count, encoder.gop_size = 1, FPS
  encoder.options = {
    "preset": "ultrafast", "tune": "zerolatency", "crf": "24",
    "x264-params": "scenecut=0:repeat-headers=1",
  }
  return encoder


def copy_frame(buffer):
  width, height, stride = buffer.width, buffer.height, buffer.stride
  pixels = np.empty((height * 3 // 2, width), dtype=np.uint8)
  y = np.frombuffer(buffer.data, dtype=np.uint8, count=stride * height)
  uv = np.frombuffer(buffer.data, dtype=np.uint8, count=stride * height // 2, offset=buffer.uv_offset)
  pixels[:height] = y.reshape(height, stride)[:, :width]
  pixels[height:] = uv.reshape(height // 2, stride)[:, :width]
  return av.VideoFrame.from_ndarray(pixels, format="nv12")


class FrontCameras:
  def __init__(self):
    self.clients = [VisionIpcClient("camerad", stream, conflate=True) for stream in CAMERAS.values()]
    self.encoders = [make_encoder() for _ in self.clients]
    self.last_ns = 0
    self.epoch_ns = None
    self.buffered = [None, None]

  def read(self):
    for index, client in enumerate(self.clients):
      if not client.is_connected() and not client.connect(False):
        self.buffered[index] = None
        continue
      buffer = client.recv(timeout_ms=5)
      if buffer is not None:
        self.buffered[index] = (buffer, int(client.frame_id), int(client.timestamp_sof), int(client.timestamp_eof))
    if any(record is None for record in self.buffered):
      return None
    buffers, frame_ids, sof_ns, eof_ns = zip(*self.buffered, strict=True)
    if frame_ids[0] != frame_ids[1] or abs(sof_ns[0] - sof_ns[1]) > MAX_SKEW_NS:
      return None
    self.buffered = [None, None]
    timestamp = sum(sof_ns) // 2
    if timestamp - self.last_ns < SAMPLE_NS:
      return None
    now_ns = time.monotonic_ns()
    if any(not 0 < start <= end <= now_ns or now_ns - end > MAX_CAPTURE_AGE_NS for start, end in zip(sof_ns, eof_ns, strict=True)):
      return None
    frames = [copy_frame(buffer) for buffer in buffers]
    if any(int(buffer.frame_id) != frame_id for buffer, frame_id in zip(buffers, frame_ids, strict=True)):
      return None
    if self.epoch_ns is None:
      self.epoch_ns = timestamp
    packets = []
    for frame, encoder in zip(frames, self.encoders, strict=True):
      frame = frame.reformat(width=WIDTH, height=HEIGHT, format=encoder.pix_fmt)
      frame.time_base, frame.pts = TIME_BASE, (timestamp - self.epoch_ns) // 1_000_000
      packet, = encoder.encode(frame)
      packets.append(packet)
    self.last_ns = timestamp
    return FramePair(timestamp, frame_ids[0], sof_ns, eof_ns, tuple(bytes(packet) for packet in packets),
                     all(packet.is_keyframe for packet in packets))


def write_video(path, pairs, index):
  start_ns = pairs[0].timestamp_ns
  with av.open(str(path), "w", format="mp4", options={"movflags": "+faststart"}) as output:
    stream = output.add_stream("h264", rate=FPS)
    stream.width, stream.height = WIDTH, HEIGHT
    for pair in pairs:
      packet = av.Packet(pair.encoded[index])
      packet.pts = packet.dts = (pair.timestamp_ns - start_ns) // 1_000_000
      packet.time_base, packet.is_keyframe = TIME_BASE, pair.keyframe
      packet.stream = stream
      output.mux(packet)


class ClipRecorder:
  def __init__(self, output, params):
    self.output = output
    self.output.mkdir(parents=True, exist_ok=True, mode=0o700)
    self.params = params
    self.boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip().replace("-", "")
    self.version = sha256(Path(__file__).read_bytes()).hexdigest()
    self.pairs = deque()
    self.size = 0
    self.pending = deque()

  def add_pair(self, pair):
    self.pairs.append(pair)
    self.size += sum(map(len, pair.encoded))
    while self.size > RING_BYTES or pair.timestamp_ns - self.pairs[0].timestamp_ns > RING_NS:
      self.size -= sum(map(len, self.pairs.popleft().encoded))

  def trigger(self, event):
    timestamp = event["monotonic_ns"]
    for window in self.pending:
      first = min(window.first_ns, timestamp)
      end = max(window.end_ns, timestamp + POST_NS)
      if end - POST_NS - first <= MAX_EVENT_SPAN_NS:
        if event not in window.events:
          window.events.append(event)
          window.first_ns = first
          window.end_ns = end
        return
    self.pending.append(ClipWindow(timestamp, timestamp + POST_NS, self.params.get("CurrentRoute"), [event]))

  def finish_ready(self, now_ns, stopping=False):
    for window in tuple(self.pending):
      if not stopping and now_ns < window.end_ns + MAX_CAPTURE_AGE_NS:
        continue
      self.pending.remove(window)
      try:
        self.save(window)
      except (OSError, ValueError, av.FFmpegError):
        cloudlog.exception("byd_front_clip_write_failed", event_ns=window.first_ns)

  def save(self, window):
    lower = window.first_ns - PRE_NS
    pairs = [pair for pair in self.pairs if pair.timestamp_ns <= window.end_ns + MAX_PAIR_GAP_NS]
    keyframes = [i for i, pair in enumerate(pairs) if pair.keyframe]
    if keyframes:
      first = next((i for i in reversed(keyframes) if pairs[i].timestamp_ns <= lower), keyframes[0])
      pairs = pairs[first:]
      # End at the first paired exposure at or after the requested boundary.
      last = next((i + 1 for i, pair in enumerate(pairs) if pair.timestamp_ns >= window.end_ns), len(pairs))
      pairs = pairs[:last]
    else:
      pairs = []

    destination = self.output / f"clip-{self.boot}-{window.first_ns}"
    if destination.exists():
      return
    required = sum(len(data) for pair in pairs for data in pair.encoded) + 2 * 1024 * 1024
    self.make_space(required)
    max_gap = max((b.timestamp_ns - a.timestamp_ns for a, b in pairwise(pairs)), default=0)
    complete = (bool(pairs) and lower - NS * 2 <= pairs[0].timestamp_ns <= lower
                and pairs[-1].timestamp_ns >= window.end_ns and max_gap <= MAX_PAIR_GAP_NS)
    status = "complete" if complete else "partial" if pairs else "unavailable"
    manifest = {
      "status": status, "boot_id": self.boot, "route": window.route,
      "openpilot_commit": self.params.get("GitCommit"), "recorder_sha256": self.version,
      "requested_start_ns": lower, "requested_end_ns": window.end_ns,
      "max_pair_gap_ns": max_gap, "events": sorted(window.events, key=lambda event: event["monotonic_ns"]),
      "cameras": list(CAMERAS),
      "frames": [{"timestamp_ns": pair.timestamp_ns, "frame_id": pair.frame_id,
                  "sof_ns": pair.sof_ns, "eof_ns": pair.eof_ns} for pair in pairs],
    }
    with TemporaryDirectory(prefix=".clip-", dir=self.output) as temporary:
      directory = Path(temporary)
      if pairs:
        for index, name in enumerate(CAMERAS):
          write_video(directory / (name + ".mp4"), pairs, index)
      (directory / "event.json").write_text(json.dumps(manifest, indent=2) + "\n")
      directory.rename(destination)
    cloudlog.event("byd_front_clip_saved", first_event_ns=window.first_ns, status=status,
                   pair_count=len(pairs), directory=destination.name)

  def make_space(self, required):
    completed = [path for path in self.output.iterdir()
                 if CLIP_NAME.fullmatch(path.name) and not path.is_symlink() and (path / "event.json").is_file()]
    completed.sort(key=lambda path: path.stat().st_mtime_ns)
    sizes = [sum(file.stat().st_size for file in path.iterdir() if file.is_file()) for path in completed]
    total = sum(sizes)
    free = shutil.disk_usage(self.output).free
    if free + total < required + RESERVE_BYTES:
      raise OSError("Insufficient free space for D9 front clip")
    for path, size in zip(completed, sizes, strict=True):
      if total + required <= CLIP_BYTES and free >= required + RESERVE_BYTES:
        break
      shutil.rmtree(path)
      total -= size
      free += size


def main():
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument("--output", type=Path, default=OUTPUT_ROOT)
  args = parser.parse_args()
  cameras = FrontCameras()
  recorder = ClipRecorder(args.output, Params())
  intersection_review = IntersectionReview()
  log = messaging.sub_sock("logMessage")
  stopping = False

  def stop(*_):
    nonlocal stopping
    stopping = True

  signal.signal(signal.SIGINT, stop)
  signal.signal(signal.SIGTERM, stop)
  cloudlog.event("byd_front_clip_started", output=str(args.output), resolution=[WIDTH, HEIGHT], fps=FPS)
  while not stopping:
    pair = cameras.read()
    if pair is not None:
      recorder.add_pair(pair)
    now = time.monotonic_ns()
    for message in messaging.drain_sock(log):
      event = clip_event(message, now, intersection_review)
      if event is not None:
        recorder.trigger(event)
    recorder.finish_ready(now)
    time.sleep(.01)
  recorder.finish_ready(time.monotonic_ns(), stopping=True)


if __name__ == "__main__":
  main()
