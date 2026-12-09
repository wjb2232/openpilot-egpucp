"""Read-only D9 perception data for the openpilot developer overlay."""

import json
import math
import time
from pathlib import Path


STATE_PATH = Path("/run/openpilot-byd-perception/status.json")
MAX_AGE_NS = 500_000_000
LIGHT_COLORS = {0: "red", 1: "yellow", 2: "green"}
FRONT_CAMERAS = (0, 1, 2, 23, 24)
SMALL_BARRIERS = {1: "cone", 2: "warning_triangle", 3: "bollard_sleeve", 18: "cone", 19: "paper_box"}
FLOAT32_MAX = float.fromhex("0x1.fffffep127")


def box_of(box):
  bbox = [box.left, box.top, box.right, box.bottom]
  if all(map(math.isfinite, bbox)) and 0 <= bbox[0] < bbox[2] and 0 <= bbox[1] < bbox[3]:
    return bbox
  return None


def light_candidates(message):
  items = {}
  for light in message.landmarks.traffic_light_single_frame_2d_info:
    camera = light.camera_source.value
    bbox = box_of(light.bounding_box_2d)
    if camera not in FRONT_CAMERAS or bbox is None or not 0 <= light.score <= 1:
      continue
    if light.reserved_info:
      try:
        attrs = json.loads(light.reserved_info)
        kind = attrs["bbox_type"]["value"]
        color = attrs["status"]["value"]
        pattern = attrs["pattern"]["value"]
      except (ValueError, TypeError, KeyError):
        continue
    elif light.HasField("bbox_type"):
      kind = light.bbox_type.value
      color = light.status.value if light.HasField("status") else None
      pattern = light.pattern.value if light.HasField("pattern") else None
    else:
      continue
    if kind not in (0, 1) or (color is not None and type(color) is not int) or (pattern is not None and type(pattern) is not int):
      continue
    state = LIGHT_COLORS.get(color) if kind == 1 else None
    key = (camera, *bbox, kind, state)
    existing = items.get(key)
    if existing is None or existing["score"] < light.score:
      items[key] = {"camera": camera, "bbox": bbox, "kind": "unit" if kind == 1 else "housing",
                    "color": state, "pattern_code": pattern, "score": light.score}
  return sorted(items.values(), key=lambda item: -item["score"])[:48]


def small_objects(message):
  items = []
  for obj in message.objects:
    if obj.camera_source.value not in FRONT_CAMERAS or not 0 <= obj.score <= 1:
      continue
    info = obj.type_info
    bbox = box_of(obj.bounding_box_2d)
    if info.HasField("type") and info.type.value == 3 and info.HasField("traffic_barrier_type"):
      kind = SMALL_BARRIERS.get(info.traffic_barrier_type.value)
    elif info.type.value == 0 and info.HasField("general_object_type") and info.general_object_type.value == 2:
      kind = "general_obstacle"
    else:
      kind = None
    if kind and bbox is not None:
      item = {"kind": kind, "camera": obj.camera_source.value, "bbox": bbox, "score": obj.score}
      if obj.HasField("location_bv") and obj.HasField("shape_3d"):
        position = [obj.location_bv.x, obj.location_bv.y, obj.location_bv.z]
        dimensions = [obj.shape_3d.length, obj.shape_3d.width, obj.shape_3d.height]
        if all(map(math.isfinite, position + dimensions)) and all(d > 0 for d in dimensions):
          item["oem_geometry"] = {"position_bv_m": position, "dimensions_lwh_m": dimensions}
      if obj.HasField("track_info") and obj.track_info.track_id > 0:
        item["oem_track_id"] = obj.track_info.track_id
      items.append(item)
  return sorted(items, key=lambda item: -item["score"])[:48]


def fused_small_objects(message):
  items = []
  for obj in message.perception_fusion_objects_data:
    if not obj.available or not obj.track_id or not 0 <= obj.score <= 1:
      continue
    info = obj.type_info
    if info.type.value == 3 and info.HasField("traffic_barrier_type"):
      kind = SMALL_BARRIERS.get(info.traffic_barrier_type.value)
    elif info.type.value == 0 and info.HasField("general_object_type") and info.general_object_type.value == 2:
      kind = "general_obstacle"
    else:
      kind = None
    if not kind or not obj.HasField("relative_position") or not obj.HasField("shape"):
      continue
    position = [obj.relative_position.x, obj.relative_position.y, obj.relative_position.z]
    dimensions = [obj.shape.length, obj.shape.width, obj.shape.height]
    if all(map(math.isfinite, position + dimensions)) and all(d > 0 for d in dimensions):
      item = {"kind": kind, "score": obj.score, "oem_track_id": obj.track_id,
              "position_relative_m": position, "dimensions_lwh_m": dimensions}
      if obj.HasField("relative_velocity"):
        velocity = obj.relative_velocity
        components = [velocity.x, velocity.y, velocity.z]
        if all(abs(component) <= FLOAT32_MAX for component in components):
          item["velocity_relative_mps"] = components
      items.append(item)
  return sorted(items, key=lambda item: -item["score"])[:48]


def read_state(state_path=STATE_PATH):
  try:
    state = json.loads(state_path.read_bytes())
    now = time.monotonic_ns()
    for name in ("lights", "objects", "barriers", "fused_objects", "road_geometry", "road_associations",
                 "localization", "localization_comparison"):
      entry = state.get(name)
      if entry is not None and not 0 <= now - entry["received_ns"] < MAX_AGE_NS:
        state[name] = None
  except (OSError, ValueError, TypeError, KeyError, AttributeError):
    return {}
  return state
