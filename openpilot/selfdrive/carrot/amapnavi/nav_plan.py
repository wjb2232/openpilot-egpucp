"""Route preview for the amapnavi Web page (served by :8088, no carrot_server).

The page can preview a route without a GPS fix: the origin is either the live
``LastGPSPosition`` or a place the user searched. Requests are made from this
process with urllib, so ``carrot_server`` and ``navd`` stay untouched.

AMap is preferred (it already has the Web service key used by the search page);
Mapbox is the fallback. Both return WGS84 points, which is what the browser
canvas draws.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import socket
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from openpilot.selfdrive.navd import amap_route

# 部分网络环境 IPv6 出口黑洞（有全局 v6 地址但无路由），而 Web 服务域名普遍
# 同时返回 AAAA+A；urllib 串行尝试每个地址，每个 v6 都烧满一次连接超时
# （实测朔州台架 restapi.amap.com 2×AAAA ≈ 16s，curl 因 Happy Eyeballs 无此
# 问题）。导入本模块的进程只出访高德/百度/Mapbox 等 Web API，全部有 IPv4，
# 故限定 AF_INET（无 v4 结果时退回原列表），与 curl 同速。
_original_getaddrinfo = socket.getaddrinfo

def _ipv4_getaddrinfo(*args, **kwargs):
  infos = _original_getaddrinfo(*args, **kwargs)
  ipv4 = [info for info in infos if info[0] == socket.AF_INET]
  return ipv4 or infos

socket.getaddrinfo = _ipv4_getaddrinfo

AMAP_DRIVING_URL = amap_route.AMAP_URL
MAPBOX_DRIVING_URL = 'https://api.mapbox.com/directions/v5/mapbox/driving-traffic/'
MAX_RESPONSE = 4 * 1024 * 1024
PREVIEW_POINTS = 512  # the canvas does not need more than this
MAX_LATITUDE = 85.05112878

# Static basemap for the Web preview: one AMap request draws the roads, the
# route line and the start/end markers, and auto-fits the whole polyline.
STATIC_MAP_URL = 'https://restapi.amap.com/v3/staticmap'
STATIC_MAP_CACHE_DIR = '/userdata/carrot/state/nav_preview'
STATIC_MAP_MAX_POINTS = 60
STATIC_MAP_MAX_BYTES = 2 * 1024 * 1024
# 预览页 .frame 是正方形；高德 / Mapbox / OSM 离线三种底图统一这个尺寸，
# 否则 object-fit: contain 会在上下留黑边、路线比例看起来不对。
STATIC_MAP_SIZE = '720*720'


class PlanError(Exception):
  """A route that cannot be planned; the message is shown on the page."""


def parse_point(text: Any) -> tuple[float, float] | None:
  """'lat,lon' as used in the page URL -> (longitude, latitude), or None."""
  try:
    latitude, longitude = (float(value) for value in str(text).split(',')[:2])
  except (TypeError, ValueError):
    return None
  if not (math.isfinite(latitude) and math.isfinite(longitude)):
    return None
  if abs(latitude) > MAX_LATITUDE or abs(longitude) > 180:
    return None
  return longitude, latitude


def live_position(params) -> tuple[float, float] | None:
  """Current (longitude, latitude) from /dev/shm/params, or None without a fix."""
  try:
    value = params.get('LastGPSPosition')
  except Exception:
    return None
  if not value:
    return None
  try:
    data = json.loads(value)
    latitude, longitude = float(data['latitude']), float(data['longitude'])
  except (ValueError, TypeError, KeyError):
    return None
  if not (math.isfinite(latitude) and math.isfinite(longitude)):
    return None
  return longitude, latitude


def _get_json(url: str, timeout: float) -> dict[str, Any]:
  request = urllib.request.Request(url, method='GET')
  try:
    with urllib.request.urlopen(request, timeout=timeout) as response:
      body = response.read(MAX_RESPONSE + 1)
  except urllib.error.HTTPError as error:
    raise PlanError(f'服务返回 HTTP {error.code}') from None
  except OSError:
    raise PlanError('路线服务不可达（检查网络）') from None
  if len(body) > MAX_RESPONSE:
    raise PlanError('路线服务返回内容过大')
  try:
    parsed = json.loads(body)
  except ValueError:
    raise PlanError('路线服务返回格式错误') from None
  if not isinstance(parsed, dict):
    raise PlanError('路线服务返回格式错误')
  return parsed


def preview_points(points: list) -> list:
  """Sample at most PREVIEW_POINTS while retaining both route endpoints."""
  if len(points) <= PREVIEW_POINTS:
    return points
  last = len(points) - 1
  return [points[round(index * last / (PREVIEW_POINTS - 1))] for index in range(PREVIEW_POINTS)]


def _payload(provider: str, coordinates, distance: float, duration: float, steps: int) -> dict[str, Any]:
  points = [(float(point[0]), float(point[1])) for point in coordinates]
  points = preview_points(points)
  return {'provider': provider, 'steps': int(steps), 'distance': float(distance), 'duration': float(duration),
          'points': [[round(lon, 6), round(lat, 6)] for lon, lat in points]}


def _amap(origin, destination, key: str, timeout: float) -> dict[str, Any]:
  query = amap_route.request_params([origin, destination], key)
  body = _get_json(AMAP_DRIVING_URL + '?' + urllib.parse.urlencode(query), timeout)
  route = amap_route.parse(body)
  if route is None:
    raise PlanError(str(body.get('info') or '高德没有规划出这条路线'))
  steps = route['routes'][0]['legs'][0]['steps']
  coordinates = [point for step in steps for point in step['geometry']['coordinates']]
  return _payload('amap', coordinates,
                  sum(step['distance'] for step in steps), sum(step['duration'] for step in steps), len(steps))


def _mapbox(origin, destination, token: str, timeout: float) -> dict[str, Any]:
  coordinates = ';'.join(f'{lon},{lat}' for lon, lat in (origin, destination))
  query = urllib.parse.urlencode({'geometries': 'geojson', 'overview': 'full', 'steps': 'true',
                                  'access_token': token})
  body = _get_json(MAPBOX_DRIVING_URL + coordinates + '?' + query, timeout)
  routes = body.get('routes') or []
  if not routes:
    raise PlanError('Mapbox 没有规划出这条路线（检查 key 和网络）')
  route = routes[0]
  legs = route.get('legs') or [{}]
  return _payload('mapbox', route['geometry']['coordinates'],
                  float(route['distance']), float(route['duration']), len(legs[0].get('steps') or []))


def static_map_params(points, key: str) -> dict[str, str]:
  """WGS84 (lon, lat) points -> AMap static map query with the route and markers.

  AMap tiles are GCJ-02, so the polyline is shifted before it reaches the API.
  center/zoom are deliberately omitted: AMap auto-fits the whole route.
  """
  coordinates = [(float(point[0]), float(point[1])) for point in points]
  if len(coordinates) < 2:
    raise PlanError('路线点太少，无法生成地图')
  sampled = coordinates[::max(1, len(coordinates) // 45)]
  shifted = [amap_route.wgs84_to_gcj02(lon, lat) for lon, lat in sampled]
  line = ';'.join(f'{lon:.6f},{lat:.6f}' for lon, lat in shifted)
  start, end = shifted[0], shifted[-1]
  return {
    'size': STATIC_MAP_SIZE,
    'scale': '1',
    'key': key,
    # 高德静态图 paths 的样式字段是逗号分隔：weight,color,alpha,fillcolor,fillalpha
    'paths': f'6,0x1a73e8,1,,:{line}',
    'markers': (f'mid,0x00c853,S:{start[0]:.6f},{start[1]:.6f}'
                f'|mid,0xff5252,E:{end[0]:.6f},{end[1]:.6f}'),
  }


def static_map_png(points, key: str, cache_dir: str = STATIC_MAP_CACHE_DIR, timeout: float = 15.) -> bytes:
  """Download and cache the basemap PNG; the same route never costs a second request."""
  query = static_map_params(points, key)
  digest_source = urllib.parse.urlencode({name: value for name, value in query.items() if name != 'key'})
  digest = hashlib.sha256(digest_source.encode('ascii')).hexdigest()[:32]
  try:
    with open(os.path.join(cache_dir, digest + '.png'), 'rb') as cached:
      return cached.read()
  except OSError:
    pass

  url = STATIC_MAP_URL + '?' + urllib.parse.urlencode(query)
  try:
    with urllib.request.urlopen(urllib.request.Request(url, method='GET'), timeout=timeout) as response:
      body = response.read(STATIC_MAP_MAX_BYTES + 1)
  except (OSError, urllib.error.HTTPError):
    raise PlanError('底图服务不可达（检查网络）') from None
  if len(body) > STATIC_MAP_MAX_BYTES or not body.startswith(b'\x89PNG'):
    raise PlanError('底图服务没有返回图片（检查高德 Key 与配额）')

  try:
    os.makedirs(cache_dir, exist_ok=True)
    cached = os.path.join(cache_dir, digest + '.png')
    temporary = cached + '.tmp'
    with open(temporary, 'wb') as handle:
      handle.write(body)
    os.replace(temporary, cached)
  except OSError:  # 缓存写不了也要能显示
    pass
  return body


def plan(origin, destination, *, amap_key: str = '', mapbox_key: str = '', timeout: float = 8.) -> dict[str, Any]:
  """A preview route between two WGS84 (longitude, latitude) points."""
  if origin is None or destination is None:
    raise PlanError('缺少起点或终点')
  errors = []
  if amap_key:
    try:
      return _amap(origin, destination, amap_key, timeout)
    except PlanError as error:
      errors.append(f'高德：{error}')
  if mapbox_key:
    try:
      return _mapbox(origin, destination, mapbox_key, timeout)
    except PlanError as error:
      errors.append(f'Mapbox：{error}')
  if not errors:
    raise PlanError('没有可用的路线服务，请先在参数页填写高德 Web 服务 Key 或 Mapbox key')
  raise PlanError('；'.join(errors))


def candidates(origin, destination, *, amap_key: str, timeout: float = 8., pref: str = '') -> list[dict[str, Any]]:
  """Up to three alternative routes for the selection cards (WGS84 in/out).

  默认走高德 strategy=11 一次请求返回多条路径（最快/最短/躲避拥堵，paths 顺序
  即 ROUTE_LABELS）；传入 pref（见 amap_route.ROUTE_PREFS）时按对应偏好策略
  规划。卡片展示 distance/duration/tolls；下导航指令时把 strategy + route_index
  随目的地下发，navd 用同参数重规划取同一条路径。
  """
  if origin is None or destination is None:
    raise PlanError('缺少起点或终点')
  if not amap_key:
    raise PlanError('没有可用的高德 Web 服务 Key，请先在参数页填写')
  pref_meta = amap_route.ROUTE_PREFS.get(pref or '')
  strategy = pref_meta[0] if pref_meta else amap_route.ROUTE_STRATEGY
  query = amap_route.request_params([origin, destination], amap_key, strategy)
  body = _get_json(AMAP_DRIVING_URL + '?' + urllib.parse.urlencode(query), timeout)
  if not isinstance(body, dict) or str(body.get('status', '0')) != '1':
    raise PlanError(str(body.get('info') or '高德没有规划出这条路线'))

  paths = (body.get('route') or {}).get('paths') or []
  result, seen = [], set()
  for index, raw in enumerate(paths[:len(amap_route.ROUTE_LABELS)]):
    if not isinstance(raw, dict):
      continue
    distance, duration = amap_route._number(raw.get('distance')), amap_route._number(raw.get('duration'))
    if distance is None or duration is None:
      continue
    coordinates: list[list[float]] = []
    for step in raw.get('steps') or []:
      coordinates.extend(amap_route._polyline(step.get('polyline', '')))
    if len(coordinates) < 2:
      continue
    # 同一 OD 不同策略可能给同一条路；去重后卡片自然少一张
    signature = (round(distance), round(duration))
    if signature in seen:
      continue
    seen.add(signature)
    # _polyline 已经把 GCJ-02 换算回 WGS84，这里只做抽稀（与预览同一坐标系）
    points = preview_points(coordinates)
    if pref_meta:
      label = pref_meta[1] if index == 0 else f'备选{index}'
    else:
      label = amap_route.ROUTE_LABELS[index] if index < len(amap_route.ROUTE_LABELS) else f'备选{index}'
    result.append({
      'route_index': index,
      'strategy': int(strategy),
      'label': label,
      'distance': distance, 'duration': duration, 'tolls': amap_route._number(raw.get('tolls')),
      'points': [[round(lon, 6), round(lat, 6)] for lon, lat in points],
    })
  if not result:
    raise PlanError(str(body.get('info') or '高德没有规划出这条路线'))
  return result
