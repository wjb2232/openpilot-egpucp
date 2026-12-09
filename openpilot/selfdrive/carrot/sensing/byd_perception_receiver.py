"""Subscribe to the existing D9 camera perception publishers over MFR."""

import argparse
import ctypes
import json
import os
import selectors
import signal
import subprocess
import time
from collections import deque
from pathlib import Path

from openpilot.selfdrive.carrot.sensing.byd_localization import TOPIC as POSE_TOPIC, align_pose, localization_observation
from openpilot.selfdrive.carrot.sensing.byd_perception import (
  MAX_AGE_NS, STATE_PATH, fused_small_objects, light_candidates, small_objects,
)
from openpilot.selfdrive.carrot.sensing.byd_fusion import FusionPipe, FusionSources, TOPIC, TRACKS, publish_frame
from openpilot.selfdrive.carrot.sensing.byd_road_geometry import GEOMETRY_TOPIC, LIGHT_TOPIC, RoadFrames, road_geometry


def receive(state_path, fusion_tap=None, partitions=("",)):
  import mfrpy
  from google.protobuf.message import DecodeError
  from landmark_mfrmsgs.landmark_mfrmsgs import MFRMessageLandmarkNavi
  from mla_localization_mfrmsgs.mla_localization_mfrmsgs import MFRMessageMLALocalization
  from mfrpy.core.machine.subscriber import MFRSubscriberCallback
  from perception_interface_mfrmsgs.perception_interface_mfrmsgs import (
    MFRMessageObjectPerception, MFRMessagePerceptionFusionObjectResult,
  )

  inputs = (
    ("lights", LIGHT_TOPIC, MFRMessageLandmarkNavi(), light_candidates),
    ("road_geometry", GEOMETRY_TOPIC, MFRMessageLandmarkNavi(), road_geometry),
    ("objects", "/perception/vision/object", MFRMessageObjectPerception(), small_objects),
    ("barriers", "/perception/vision/traffic_barrier", MFRMessageObjectPerception(), small_objects),
    ("localization", POSE_TOPIC, MFRMessageMLALocalization(), localization_observation),
    ("fused_objects", "/perception/fusion/smooth_object", MFRMessagePerceptionFusionObjectResult(), fused_small_objects),
  )
  if fusion_tap:
    fusion_message = inputs[-1][2]
    inputs = inputs[:-1]
    sources = FusionSources(partitions)
    pipe = FusionPipe()
  subscribers = {}
  callback = MFRSubscriberCallback()

  def on_init(raw_handle):
    manager = mfrpy.MFRNodeHandle(ctypes.c_void_p(raw_handle)).get_communication_manager()
    for name, topic, message, _ in inputs:
      config = mfrpy.MFRSubscriberConfig.from_obj({
        "topic_name": topic, "queue_size": 4, "thread_tag": "byd_perception",
        "message_define": message.static_message_define(),
        "md5sum": message.static_md5sum(), "type": message.static_type(), "callback": callback,
      })
      subscribers[name] = manager.subscribe(config)

  machine = mfrpy.MFRNodeMachine()
  node = mfrpy.MFRNode.from_obj({"on_init": on_init})
  machine.register_node({"node": node, "node_name": "openpilot_byd_perception", "node_param_yaml": "{}"})
  machine.init({
    "machine_url": os.environ["MFR_MASTER_URI"], "machine_name": "openpilot_byd_perception_machine",
    "is_simulation": False, "machine_param_yaml": "{}", "enable_kv_data_sync": False,
  })
  machine.run()
  if len(subscribers) != len(inputs) or any(s is None for s in subscribers.values()):
    raise RuntimeError("BYD perception subscriptions failed")
  stopping = False

  def stop(signum, frame):
    nonlocal stopping
    stopping = True

  signal.signal(signal.SIGTERM, stop)
  signal.signal(signal.SIGINT, stop)
  state = {name: None for name, _, _, _ in inputs}
  state["fused_objects"] = None
  state["road_associations"] = None
  state["localization_comparison"] = None
  poses = deque(maxlen=32)
  road_frames = RoadFrames(MAX_AGE_NS)
  tmp = state_path.with_suffix(".tmp")
  last_sensor_stamp = {}
  tap = None
  selector = None
  previous_frame = None
  previous_source = None
  next_overlay = 0

  def decode(payload):
    fusion_message.proto.ParseFromString(payload)
    proto = fusion_message.proto
    return proto.meta.sensor_timestamp_us, len(proto.perception_fusion_objects_data), fused_small_objects(proto)

  print("Subscribed to", ", ".join(topic for _, topic, _, _ in inputs), flush=True)
  try:
    if fusion_tap:
      from openpilot.cereal import messaging
      from openpilot.common.swaglog import cloudlog
      pm = messaging.PubMaster([TRACKS])
      tap = subprocess.Popen([str(fusion_tap), "openpilot_byd_fusion", *partitions], stdout=subprocess.PIPE)
      selector = selectors.DefaultSelector()
      selector.register(tap.stdout, selectors.EVENT_READ)
    while not stopping:
      events = []
      if selector:
        if selector.select(0.010):
          data = os.read(tap.stdout.fileno(), 256 * 1024)
          if not data:
            raise RuntimeError("D9 fusion subscriber exited")
          events = pipe.feed(data)
      else:
        time.sleep(0.05)
      now = time.monotonic_ns()
      changed = not state_path.exists()
      if selector:
        for event in events:
          try:
            sources.consume(event, now, decode)
          except (DecodeError, ValueError):
            continue
        frame = sources.select(now)
        if frame is not previous_frame:
          # A plain timeout is represented by the prior observation's unchanged
          # timestamp. A membership change invalidates it immediately.
          expired = (frame is None and previous_frame is not None
                     and sources.sources[previous_frame.partition].frame is previous_frame)
          if not expired:
            publish_frame(pm, messaging, frame)
          source = (frame.partition, frame.writer) if frame else None
          if source != previous_source:
            cloudlog.event("byd_fusion_source_change", previous=previous_source, current=source,
                           monotonic_ns=now, sensor_us=frame.sensor_us if frame else None,
                           published_ns=frame.timestamp_ns if frame else None,
                           targets=frame.targets[:8] if frame else [],
                           previous_targets=previous_frame.targets[:8] if previous_frame else [])
          state["fused_objects"] = ({"topic": TOPIC, "received_ns": frame.timestamp_ns,
                                     "sensor_timestamp_us": frame.sensor_us, "items": frame.observation} if frame else None)
          previous_frame, previous_source = frame, source
          changed = True
      if not changed and now < next_overlay:
        continue
      next_overlay = now + 50_000_000
      association = state["road_associations"]
      if association is not None and now - association["received_ns"] >= MAX_AGE_NS:
        state["road_associations"] = None
        changed = True
      for name, topic, message, convert in inputs:
        subscriber = subscribers[name]
        entry = state[name]
        if entry is not None and now - entry["received_ns"] >= MAX_AGE_NS:
          state[name] = None
          changed = True
        if subscriber.empty():
          continue
        packet = subscriber.fetch_newest_and_clear()
        data = packet["data"]["buffer"]
        publish_ns, receive_ns = packet["time_ns"]
        age_ns = receive_ns - publish_ns
        if not publish_ns or not -250_000_000 <= age_ns < MAX_AGE_NS or not 0 < len(data) <= 2 * 1024 * 1024:
          continue
        try:
          message.proto.ParseFromString(data)
        except DecodeError:
          continue
        sensor_stamp = message.proto.meta.timestamp_us if topic == POSE_TOPIC else message.proto.meta.sensor_timestamp_us
        if sensor_stamp <= last_sensor_stamp.get(name, 0):
          continue
        last_sensor_stamp[name] = sensor_stamp
        state[name] = {"topic": topic, "received_ns": now - max(age_ns, 0),
                       "sensor_timestamp_us": sensor_stamp, "items": convert(message.proto)}
        if topic == POSE_TOPIC:
          poses.append(state[name])
        if topic in (GEOMETRY_TOPIC, LIGHT_TOPIC):
          association = road_frames.add(topic, message.proto, state[name], now)
          if association is not None:
            state["road_associations"] = association
        changed = True
      if changed:
        state["localization_comparison"] = align_pose(poses, state["road_geometry"], now, MAX_AGE_NS)
        tmp.write_text(json.dumps({"source": "byd_ebm", **state}, allow_nan=False), encoding="utf-8")
        tmp.replace(state_path)
  finally:
    if selector:
      selector.close()
    if tap:
      tap.terminate()
      try:
        tap.wait(timeout=1)
      except subprocess.TimeoutExpired:
        tap.kill()
        tap.wait()
      tap.stdout.close()
    state_path.unlink(missing_ok=True)
    tmp.unlink(missing_ok=True)
    if stopping:
      os._exit(0)
    machine.stop()
    machine.join()
    machine.reset()


def main():
  parser = argparse.ArgumentParser()
  parser.add_argument("--state-path", type=Path, default=STATE_PATH)
  parser.add_argument("--fusion-tap", type=Path)
  parser.add_argument("--fusion-partitions", default=os.environ.get("BYD_FUSION_PARTITIONS", ",partition_alpha,partition_beta"))
  args = parser.parse_args()
  receive(args.state_path, args.fusion_tap, tuple(part.strip() for part in args.fusion_partitions.split(",")))


if __name__ == "__main__":
  main()
