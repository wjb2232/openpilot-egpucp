"""Read turn-by-turn guidance from the DriveOS MFR receiver."""

import json
import time
from pathlib import Path


STATE_PATH = Path("/run/openpilot-byd-guidance/state.json")
MAX_AGE_NS = 1_500_000_000
MAX_FRAME_BYTES = 64 * 1024
TURN_DIRECTIONS = {1: ("left", "左转"), 2: ("right", "右转")}


def decode_guidance(payload):
  if not payload or len(payload) > MAX_FRAME_BYTES:
    return None
  try:
    fields = json.loads(payload)
  except (ValueError, RecursionError):
    return None
  if not isinstance(fields, dict) or type(fields.get("navi_status")) is not int or fields["navi_status"] != 1:
    return None
  action = fields.get("guide_action")
  distance = fields.get("distance_to_next_guidance")
  if type(action) is not int or action not in TURN_DIRECTIONS or type(distance) is not int or not 0 <= distance <= 2000:
    return None
  remaining = fields.get("distance_to_destination")
  if type(remaining) is not int or not 0 <= remaining < 65535:
    remaining = None
  return {"action": action, "distance": distance, "remaining": remaining}


def read_guidance(path=STATE_PATH, now_ns=None):
  try:
    with path.open("rb") as file:
      data = json.loads(file.read(1024))
  except (OSError, ValueError, RecursionError):
    return None
  if not isinstance(data, dict):
    return None
  now_ns = time.monotonic_ns() if now_ns is None else now_ns
  stamp = data.get("received_ns")
  if type(stamp) is not int or not 0 <= now_ns - stamp < MAX_AGE_NS:
    return None
  action, distance, remaining = data.get("action"), data.get("distance"), data.get("remaining")
  if type(action) is not int or action not in TURN_DIRECTIONS or type(distance) is not int or not 0 <= distance <= 2000:
    return None
  direction, text = TURN_DIRECTIONS[action]
  fields = {"maneuverPrimaryText": text, "maneuverType": "turn", "maneuverModifier": direction,
            "maneuverDistance": distance, "showFull": True,
            "allManeuvers": [{"distance": distance, "type": "turn", "modifier": direction}]}
  if type(remaining) is int and 0 <= remaining < 65535:
    fields["distanceRemaining"] = remaining
  return fields
