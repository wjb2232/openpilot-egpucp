"""Read-only D9 ego pose and map matching observations."""

import math

from openpilot.selfdrive.carrot.sensing.byd_road_geometry import track_key


TOPIC = "/mla/egopose"
MAX_POSE_SKEW_US = 100_000
POSITION_GLOBAL = 1
STATUS_INFO = 1
EULER_GLOBAL = 1
PILOT_LOCALIZATION = 2
USABLE_POSITION_STATES = (4, 5, 6)  # RTK fixed, RTK float, GNSS single point


def localization_observation(message):
  status = message.status
  info = status.status_info
  common = info.common if status.available & STATUS_INFO and status.HasField("status_info") else None
  observation = {"common_status": common, "mode": message.meta.type, "position_llh": None,
                 "yaw_enu_rad": None, "road_lane_match": None, "link_matches": []}
  if message.meta.type != PILOT_LOCALIZATION or common not in USABLE_POSITION_STATES or info.type not in (1, 2):
    return observation

  position = message.position
  llh = position.position_global
  coords = [llh.latitude, llh.longitude, llh.altitude]
  if (not position.available & POSITION_GLOBAL or not position.HasField("position_global")
      or not all(map(math.isfinite, coords)) or not any(coords)
      or not (-90 <= llh.latitude <= 90 and -180 <= llh.longitude <= 180)):
    return observation
  observation["position_llh"] = coords  # deg, deg, m

  orientation = message.orientation
  yaw = orientation.euler_global.yaw
  if orientation.available & EULER_GLOBAL and orientation.HasField("euler_global") and -math.pi <= yaw <= math.pi:
    observation["yaw_enu_rad"] = yaw

  match = message.road_lane_id_info
  if match.status == 1 and (match.lane_id.id or match.road_id.id):
    observation["road_lane_match"] = {"road_id": track_key(match.road_id), "lane_id": track_key(match.lane_id),
                                      "offset_cm": match.offset}
  for link in message.link_offset_infos:
    if link.status == 1 and link.link_id.id and link.source in (b"mlni", b"sdpro", b"tbt", b"adasis"):
      observation["link_matches"].append({"source": link.source.decode("ascii"), "link_id": track_key(link.link_id),
                                          "offset_cm": link.offset})
      if len(observation["link_matches"]) == 8:
        break
  return observation


def align_pose(poses, geometry, now_ns, max_age_ns):
  if geometry is None or not 0 <= now_ns - geometry["received_ns"] < max_age_ns:
    return None
  stamp = geometry["sensor_timestamp_us"]
  closest = min((pose for pose in poses if 0 <= now_ns - pose["received_ns"] < max_age_ns),
                key=lambda pose: abs(pose["sensor_timestamp_us"] - stamp), default=None)
  if closest is None:
    return None
  skew = closest["sensor_timestamp_us"] - stamp
  if abs(skew) > MAX_POSE_SKEW_US:
    return None
  return {**closest, "received_ns": min(closest["received_ns"], geometry["received_ns"]),
          "geometry_timestamp_us": stamp, "pose_minus_geometry_us": skew}
