"""Receive D9 MapProvider's JSON TBT carried in a standard MFR Header."""

import argparse
import ctypes
import json
import os
import signal
import time
from pathlib import Path

from openpilot.selfdrive.navd.byd_guidance import MAX_AGE_NS, MAX_FRAME_BYTES, STATE_PATH, decode_guidance


TOPIC = "/hmi/mff/navi_info"
MFR_CLOCK_SKEW_NS = 250_000_000


def receive(topic, state_path):
  import mfrpy
  from google.protobuf.message import DecodeError
  from mfrpy.core.machine.subscriber import MFRSubscriberCallback
  from std_mfrmsgs.std_mfrmsgs import MFRMessageHeader

  header = MFRMessageHeader()
  subscribers = []
  callback = MFRSubscriberCallback()

  def on_init(raw_handle):
    manager = mfrpy.MFRNodeHandle(ctypes.c_void_p(raw_handle)).get_communication_manager()
    config = mfrpy.MFRSubscriberConfig.from_obj({
      "topic_name": topic,
      "queue_size": 4,
      "thread_tag": "byd_guidance",
      "message_define": header.static_message_define(),
      "md5sum": header.static_md5sum(),
      "type": header.static_type(),
      "callback": callback,
    })
    subscribers.append(manager.subscribe(config))

  machine = mfrpy.MFRNodeMachine()
  node = mfrpy.MFRNode.from_obj({"on_init": on_init})
  name = "openpilot_byd_guidance"
  machine.register_node({"node": node, "node_name": name, "node_param_yaml": "{}"})
  machine.init({
    "machine_url": os.environ["MFR_MASTER_URI"],
    "machine_name": name + "_machine",
    "is_simulation": False,
    "machine_param_yaml": "{}",
    "enable_kv_data_sync": False,
  })
  state_path.unlink(missing_ok=True)
  machine.run()
  if len(subscribers) != 1:
    raise RuntimeError("Failed to subscribe to " + topic)
  print("Subscribed to", topic, flush=True)
  subscriber = subscribers[0]
  last_stamp = 0
  active = False
  stopping = False
  tmp = state_path.with_suffix(".tmp")

  def stop(signum, frame):
    nonlocal stopping
    stopping = True

  signal.signal(signal.SIGTERM, stop)
  signal.signal(signal.SIGINT, stop)
  try:
    while not stopping:
      if subscriber.empty():
        time.sleep(0.05)
        continue
      packet = subscriber.fetch_newest_and_clear()
      data = packet["data"]["buffer"]
      publish_ns, receive_ns = packet["time_ns"]
      age_ns = receive_ns - publish_ns
      guidance = None
      if len(data) <= MAX_FRAME_BYTES and publish_ns and -MFR_CLOCK_SKEW_NS <= age_ns < MAX_AGE_NS:
        try:
          header.deserialize(data)
          stamp = header.stamp()
          if stamp > last_stamp:
            last_stamp = stamp
            guidance = decode_guidance(header.frame_id())
          elif stamp == last_stamp and stamp:
            continue
        except DecodeError:
          pass
      if guidance is None:
        state_path.unlink(missing_ok=True)
        if active:
          print("Native navigation inactive", flush=True)
      else:
        guidance["received_ns"] = time.monotonic_ns() - max(0, age_ns)
        tmp.write_text(json.dumps(guidance), encoding="utf-8")
        tmp.replace(state_path)
        if not active:
          print("Native navigation active", flush=True)
      active = guidance is not None
  finally:
    state_path.unlink(missing_ok=True)
    tmp.unlink(missing_ok=True)
    if stopping:
      # The vendor MFR shutdown can hang without a publisher. This process
      # owns the receiver, so let the OS close its descriptors after cleanup.
      os._exit(0)
    machine.stop()
    machine.join()
    machine.reset()


def main():
  parser = argparse.ArgumentParser()
  parser.add_argument("--topic", default=TOPIC)
  parser.add_argument("--state-path", type=Path, default=STATE_PATH)
  args = parser.parse_args()
  receive(args.topic, args.state_path)


if __name__ == "__main__":
  main()
