"""D9 lane-bound signal observations for longitudinal planning logs."""

import json
import math
from collections import Counter
from pathlib import Path

from openpilot.selfdrive.carrot.sensing.byd_perception import LIGHT_COLORS, STATE_PATH, read_state


VEHICLE_GEOMETRY_PATH = Path("/userdata/byd-vehicle-geometry.json")


def read_vehicle_geometry(path=VEHICLE_GEOMETRY_PATH):
  try:
    data = json.loads(path.read_bytes())
    model = data["vehicle_model"]
    wheelbase, front, rear = (data[key] for key in ("wheelbase_mm", "front_overhang_mm", "rear_overhang_mm"))
    if isinstance(model, str) and model.strip() and all(type(value) is int and value > 0 for value in (wheelbase, front, rear)):
      return {"vehicle_model": model, "wheelbase_mm": wheelbase, "front_overhang_mm": front,
              "rear_overhang_mm": rear, "rear_axle_to_front_bumper_mm": wheelbase + front}
  except (OSError, ValueError, KeyError, TypeError):
    return None
  return None


def select_signal(pair):
  path = pair.get("selected_path")
  if not path:
    return "no_selected_path", None

  groups = pair["light_groups"]
  group_counts = Counter(tuple(group["track_id"]) for group in groups)
  current_lane_groups = {
    tuple(group["track_id"]): group for group in groups
    if group["current_lane_valid"] and group["observed_by_current_lane_code"] == 1
    and group_counts[tuple(group["track_id"])] == 1
  }
  lane_links = {
    (tuple(link["start_track_id"]), tuple(link["end_track_id"]))
    for link in pair["items"] if link["kind"] == "lane_to_light"
  }
  candidates = []
  for crossing in path["stop_line_crossings"]:
    distance = crossing["distance_from_lane_geometry_start_m"]
    point = crossing["point_bv_xy_m"]
    if (crossing["stop_line_type_code"] != 1 or not math.isfinite(distance) or distance < 0
        or len(point) != 2 or not all(map(math.isfinite, point)) or point[0] <= 0):
      continue
    lane_id = tuple(crossing["lane_track_id"])
    for track in crossing["stop_line_light_group_ids"]:
      group_id = tuple(track)
      if group_id in current_lane_groups and (lane_id, group_id) in lane_links:
        candidates.append((crossing, current_lane_groups[group_id]))

  if len(candidates) != 1:
    return ("ambiguous_stop_line" if candidates else "no_bound_stop_line"), None

  crossing, group = candidates[0]
  codes = set(group["status_codes"])
  color = LIGHT_COLORS.get(next(iter(codes))) if group["status_valid"] and len(codes) == 1 else None
  return ("candidate" if color else "unconfirmed_color"), {
    "color": color,
    "lane_track_id": crossing["lane_track_id"],
    "stop_line_track_id": crossing["stop_line_track_id"],
    "light_group_track_id": group["track_id"],
    "point_bv_xy_m": crossing["point_bv_xy_m"],
    "distance_from_lane_geometry_start_m": crossing["distance_from_lane_geometry_start_m"],
  }


class BydSignalPlanner:
  def __init__(self, state_path=STATE_PATH):
    self.state_path = state_path
    self.last_key = None
    self.last_logged_s = 0.0
    self.source_seen = False

  def update(self, now_s):
    state = read_state(self.state_path)
    source_online = state.get("source") == "byd_ebm"
    if not source_online and not self.source_seen:
      return None
    self.source_seen = source_online
    pair = state.get("road_associations") if source_online else None
    geometry = state.get("road_geometry") if source_online else None
    stamp = None
    lane_count = stop_count = 0
    if not source_online:
      status = "no_source"
    else:
      status = "geometry_only" if geometry else "no_fresh_geometry"
    candidate = None
    try:
      if geometry:
        stamp = geometry["sensor_timestamp_us"]
        lane_count = sum(item["kind"] == "lane_center" for item in geometry["items"])
        stop_count = sum(item["kind"] == "stop_line" and item["type_code"] == 1 for item in geometry["items"])
      if pair and stamp is not None and pair["sensor_timestamp_us"] == stamp:
        status, candidate = select_signal(pair)
    except (KeyError, TypeError, ValueError):
      # Old bridge JSON and invalid observations cannot bind a light.
      status = "missing_signal_fields"

    identity = None if candidate is None else (candidate["light_group_track_id"], candidate["color"])
    comparison = state.get("localization_comparison") if source_online else None
    latest_pose = state.get("localization") if source_online else None
    pose = latest_pose["items"] if latest_pose else {}
    if comparison and comparison["geometry_timestamp_us"] != stamp:
      comparison = None
    selected_path = pair.get("selected_path") if pair and pair["sensor_timestamp_us"] == stamp else None
    comparison_status = "no_pose"
    if comparison:
      aligned_pose = comparison["items"]
      comparison_status = ("unusable_pose" if aligned_pose["position_llh"] is None else
                           "aligned_map_match" if aligned_pose["road_lane_match"] else "aligned_pose")
    elif latest_pose:
      comparison_status = "no_aligned_pose"
    key = (status, identity, comparison_status, pose.get("common_status"))
    if key == self.last_key and (geometry is None or now_s - self.last_logged_s < 1.0):
      return None
    self.last_key, self.last_logged_s = key, now_s
    return {"status": status, "sensor_timestamp_us": stamp, "lane_count": lane_count,
            "ordinary_stop_line_count": stop_count, "candidate": candidate,
            "localization_status": comparison_status, "localization_common_status": pose.get("common_status"),
            "localization_comparison": comparison,
            "perception_path_lane_ids": selected_path["lane_track_ids"] if selected_path else [],
            "vehicle_geometry": read_vehicle_geometry()}
