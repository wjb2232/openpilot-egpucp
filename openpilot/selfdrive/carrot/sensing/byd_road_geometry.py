"""D9 lane and stop-line geometry with same-frame OEM traffic-light links."""

import json
import math
from collections import Counter, defaultdict
from itertools import pairwise


GEOMETRY_TOPIC = "/ddld/landmark"
LIGHT_TOPIC = "/ddld/tflr_tsr"
TRACK_FIELDS = ("id", "linked_id", "map_id", "area_id", "count", "is_visible")
RELATION_TYPES = {(15, 1, 12): "lane_to_light", (56, 12, 5): "light_to_stop_line"}
LIGHT_STATUS_VALID = 1 << 2
LIGHT_CURRENT_LANE_VALID = 1 << 24


def track_key(track):
  return tuple(getattr(track, field) for field in TRACK_FIELDS)


def line_items(nodes, kind):
  items = []
  for node in nodes:
    if not node.available or not 0 <= node.score <= 1 or not 2 <= len(node.line_points) <= 256:
      continue
    points = [[point.x, point.y, point.z] for point in node.line_points]
    if not all(math.isfinite(value) for point in points for value in point):
      continue
    type_code = node.type.value if kind == "stop_line" else node.flow_type.value
    items.append({"kind": kind, "track_id": track_key(node.track_id), "points_bv_m": points,
                  "score": node.score, "type_code": type_code, "virtual": node.is_virtual})
  return items


def road_geometry(message):
  landmarks = message.landmarks
  return line_items(landmarks.lane_centers, "lane_center") + line_items(landmarks.stop_lines, "stop_line")


def traffic_light_groups(message):
  return [{"track_id": track_key(light.track_id), "score": light.score,
           "type_code": light.type.value, "status_codes": [status.value for status in light.status],
           "status_valid": bool(light.available & LIGHT_STATUS_VALID),
           "current_lane_valid": bool(light.available & LIGHT_CURRENT_LANE_VALID),
           "observed_by_current_lane_code": light.observed_by_current_lane.value}
          for light in message.landmarks.traffic_lights if light.available and 0 <= light.score <= 1]


def frame_key(message):
  meta = message.meta
  return (meta.sensor_timestamp_us, meta.sequence, message.header.frame_id, meta.algorithm_name,
          meta.instance_name, meta.task_tag, tuple(frame.SerializeToString() for frame in meta.relevant_frames))


def associations(geometry, lights, groups, geometry_items):
  endpoints = Counter((item["kind"], item["track_id"]) for item in geometry_items)
  endpoints.update(("light", group["track_id"]) for group in groups)
  matches = []
  unresolved = Counter()
  for message in (geometry, lights):
    for relation in message.landmark_relations.relations:
      start, end = relation.start_node, relation.end_node
      kind = RELATION_TYPES.get((relation.type.value, start.node_type.value, end.node_type.value))
      if not relation.available or kind is None:
        continue
      start_kind, end_kind = ("lane_center", "light") if kind == "lane_to_light" else ("light", "stop_line")
      start_key, end_key = track_key(start.track_id), track_key(end.track_id)
      # Type 56 has the observed endpoint types in this firmware. Keep its numeric code.
      if any(start_key) and any(end_key) and endpoints[start_kind, start_key] == endpoints[end_kind, end_key] == 1:
        matches.append({"kind": kind, "type_code": relation.type.value, "start_track_id": start_key, "end_track_id": end_key})
      else:
        unresolved[kind] += 1
  return matches, dict(unresolved)


def selected_lane_ids(lane_paths):
  selected = []
  for path in lane_paths:
    if not path.reserved_info:
      continue
    try:
      attrs = json.loads(path.reserved_info)
    except ValueError:
      continue
    if isinstance(attrs, dict) and attrs.get("is_selected") is True:
      selected.append([track_key(segment.lane_id) for segment in path.lane_in_lane_path])
  if len(selected) == 1:
    lane_ids = selected[0]
    if lane_ids and all(map(any, lane_ids)) and len(set(lane_ids)) == len(lane_ids):
      return lane_ids
  return []


def path_crossings(path, line):
  crossings = set()
  travelled = 0.0
  for start, end in pairwise(path):
    dx, dy = end[0] - start[0], end[1] - start[1]
    length = math.hypot(dx, dy)
    for first, last in pairwise(line):
      ex, ey = last[0] - first[0], last[1] - first[1]
      cross = dx * ey - dy * ex
      if abs(cross) < 1e-9:
        continue
      px, py = first[0] - start[0], first[1] - start[1]
      u = (px * ey - py * ex) / cross
      v = (px * dy - py * dx) / cross
      if 0 <= u <= 1 and 0 <= v <= 1:
        crossings.add((round(travelled + u * length, 6), round(start[0] + u * dx, 6), round(start[1] + u * dy, 6)))
    travelled += length
  return sorted(crossings)


def selected_path_observation(lane_paths, geometry_items, links):
  lane_ids = selected_lane_ids(lane_paths)
  lanes = defaultdict(list)
  stops = []
  for item in geometry_items:
    if item["kind"] == "lane_center":
      lanes[item["track_id"]].append(item["points_bv_m"])
    elif item["kind"] == "stop_line":
      stops.append(item)
  if not lane_ids or any(len(lanes[lane_id]) != 1 for lane_id in lane_ids):
    return None

  lane_set = set(lane_ids)
  linked_groups = {link["end_track_id"] for link in links if link["kind"] == "lane_to_light" and link["start_track_id"] in lane_set}
  groups_by_stop = defaultdict(set)
  for link in links:
    if link["kind"] == "light_to_stop_line":
      groups_by_stop[link["end_track_id"]].add(link["start_track_id"])
  crossings = []
  for lane_id in lane_ids:
    path, = lanes[lane_id]
    for stop in stops:
      stop_id = stop["track_id"]
      for distance, x, y in path_crossings(path, stop["points_bv_m"]):
        crossings.append({"lane_track_id": lane_id, "stop_line_track_id": stop_id, "stop_line_type_code": stop["type_code"],
                          "distance_from_lane_geometry_start_m": distance, "point_bv_xy_m": [x, y],
                          "stop_line_light_group_ids": sorted(groups_by_stop[stop_id])})
  return {"lane_track_ids": lane_ids, "linked_light_group_ids": sorted(linked_groups), "stop_line_crossings": crossings}


class RoadFrames:
  def __init__(self, max_age_ns):
    self.max_age_ns = max_age_ns
    self.pending = {GEOMETRY_TOPIC: {}, LIGHT_TOPIC: {}}
    self.last_paired_stamp = 0

  def add(self, topic, message, entry, now):
    key = frame_key(message)
    for frames in self.pending.values():
      for pending_key, (_, pending_entry) in tuple(frames.items()):
        if now - pending_entry["received_ns"] >= self.max_age_ns:
          del frames[pending_key]
    if key[0] <= self.last_paired_stamp or now - entry["received_ns"] >= self.max_age_ns:
      return None

    # The receiver reuses each protobuf instance for the next wire packet.
    snapshot = type(message)()
    snapshot.CopyFrom(message)
    own = self.pending[topic]
    other_topic = LIGHT_TOPIC if topic == GEOMETRY_TOPIC else GEOMETRY_TOPIC
    other = self.pending[other_topic]
    mate = other.pop(key, None)
    if mate is None:
      own[key] = snapshot, entry
      if len(own) > 8:
        del own[next(iter(own))]
      return None

    geometry, lights = ((snapshot, entry), mate) if topic == GEOMETRY_TOPIC else (mate, (snapshot, entry))
    groups = traffic_light_groups(lights[0])
    geometry_items = geometry[1]["items"]
    items, unresolved = associations(geometry[0], lights[0], groups, geometry_items)
    selected_path = selected_path_observation(geometry[0].lane_paths, geometry_items, items)
    self.last_paired_stamp = key[0]
    return {"received_ns": min(geometry[1]["received_ns"], lights[1]["received_ns"]),
            "sensor_timestamp_us": key[0], "sequence": key[1], "items": items,
            "light_groups": groups, "unresolved": unresolved, "selected_path": selected_path}
