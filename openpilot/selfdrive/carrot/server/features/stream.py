import asyncio
import json
import time
from pathlib import Path

import numpy as np
from aiohttp import ClientSession, ClientTimeout, web

from ..config import WEBRTCD_URL
from ..services.vision_diag import record_stream_proxy_event


WEBRTCD_CAMERAS_URL = WEBRTCD_URL.rsplit("/", 1)[0] + "/cameras"


def _request_summary(body: bytes) -> dict:
  try:
    payload = json.loads(body.decode("utf-8", errors="replace"))
    return {
      "cameras": payload.get("cameras"),
      "bridge_services_in": payload.get("bridge_services_in"),
      "bridge_services_out": payload.get("bridge_services_out"),
      "client_id": str(payload.get("client_id") or "")[:128],
      "takeover": bool(payload.get("takeover")),
      "carrot_state": bool(payload.get("carrot_state")),
      "sdp_bytes": len(str(payload.get("sdp") or "")),
    }
  except Exception:
    return {}


async def proxy_stream(request: web.Request) -> web.StreamResponse:
  body = await request.read()
  ct = request.headers.get("Content-Type", "application/json")
  started_at = time.monotonic()
  base_event = {
    "client": request.remote or "",
    "content_type": ct,
    "request_bytes": len(body),
    **_request_summary(body),
  }

  sess: ClientSession = request.app["http"]

  try:
    # answer build waits for gather(2s) + visionipc track setup (~3-5s);
    # the old 5s proxy timeout 504ed before the browser ever got an answer
    async with sess.post(WEBRTCD_URL, data=body, headers={"Content-Type": ct},
                         timeout=ClientTimeout(total=15)) as resp:
      resp_body = await resp.read()
      out = web.Response(body=resp_body, status=resp.status)
      rct = resp.headers.get("Content-Type")
      if rct:
        out.headers["Content-Type"] = rct
      record_stream_proxy_event({
        **base_event,
        "ok": 200 <= resp.status < 300,
        "status": resp.status,
        "response_bytes": len(resp_body),
        "elapsed_ms": round((time.monotonic() - started_at) * 1000, 1),
      })
      return out
  except asyncio.CancelledError:
    raise
  except TimeoutError:
    record_stream_proxy_event({
      **base_event,
      "ok": False,
      "status": 504,
      "error": "webrtcd timeout",
      "elapsed_ms": round((time.monotonic() - started_at) * 1000, 1),
    })
    return web.json_response({"ok": False, "error": "webrtcd timeout"}, status=504)
  except Exception as e:
    record_stream_proxy_event({
      **base_event,
      "ok": False,
      "status": 502,
      "error": str(e),
      "elapsed_ms": round((time.monotonic() - started_at) * 1000, 1),
    })
    return web.json_response({"ok": False, "error": str(e)}, status=502)


async def proxy_cameras(request: web.Request) -> web.Response:
  sess: ClientSession = request.app["http"]
  try:
    async with sess.get(WEBRTCD_CAMERAS_URL, timeout=ClientTimeout(total=5)) as resp:
      body = await resp.read()
      out = web.Response(body=body, status=resp.status)
      content_type = resp.headers.get("Content-Type")
      if content_type:
        out.headers["Content-Type"] = content_type
      return out
  except asyncio.CancelledError:
    raise
  except Exception as e:
    return web.json_response({"ok": False, "error": str(e)}, status=502)


def _byd_camera_profiles() -> dict:
  def rot_from_axis_angle(vector):
    x, y, z = vector
    skew = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
    angle = np.linalg.norm(vector)
    return np.eye(3) + np.sinc(angle / np.pi) * skew + (0.5 * np.sinc(angle / (2 * np.pi))**2) * (skew @ skew)

  codec_path = Path('/dimw/config/imageCodec/cameraImageCodec_config_mr_x2.json')
  topics = {'road': 'cameraFrontNarrow', 'wideRoad': 'cameraFrontWideLeft'}

  def objects(value):
    if isinstance(value, dict):
      yield value
      for child in value.values():
        yield from objects(child)
    elif isinstance(value, list):
      for child in value:
        yield from objects(child)

  configurations = {item['ImageCodecTopicName'].rsplit('/', 1)[-1]: item
                    for item in objects(json.loads(codec_path.read_text())) if item.get('enableFlag') and 'ImageCodecTopicName' in item}
  roi_keys = ['outputTailerX0', 'outputTailerY0', 'outputTailerX1', 'outputTailerY1', 'outputWidth', 'outputHeight']
  if any([configurations.get(topic, {}).get(k) for k in roi_keys] != [956, 476, 2884, 1684, 1928, 1208]
         or configurations[topic].get('encodeFormat') != 'yuv' for topic in topics.values()):
    return {}

  def read(path):
    values = {}
    key = ''
    for line in path.read_text().splitlines():
      line = line.partition('#')[0].strip()
      if ':' in line:
        key, _, value = line.partition(':')
        values[key] = value.strip()
      elif line.startswith('['):
        values[key] = line
    for k, v in values.items():
      try:
        values[k] = json.loads(v)
      except ValueError:
        pass
    return values

  factory = Path('/appdata/algorithm/D9_X2/calibration')
  eeprom = Path('/osdata/dimwcfg/camera_inner_para')
  narrow = read(factory / 'camera_front_far.yaml')
  right = read(factory / 'camera_front_wide.yaml')
  left = read(eeprom / 'camera_front_wideleft.yaml')
  stereo = read(eeprom / 'camera_front_wideleft_extrinsics.yaml')
  if stereo['sn'] != left['sn'] or any(p['camera_model'] != 'polyn' or (p['width'], p['height']) != (3840, 2160)
                                      for p in (narrow, right, left)):
    return {}

  # 左光心在右相机光学坐标的负 X 侧；双目平移以毫米为单位。
  right_from_left = rot_from_axis_angle(np.array([stereo[f'R{i}'] for i in (1, 2, 3)]))
  right_from_left_t = np.array([stereo[f'T{i}'] for i in (1, 2, 3)]) / 1000
  if not -0.2 < right_from_left_t[0] < -0.05:
    return {}
  body_from_right = rot_from_axis_angle(np.array(right['r_s2b']))
  body_from_narrow = rot_from_axis_angle(np.array(narrow['r_s2b']))
  body_from_left = body_from_right @ right_from_left
  left_position = np.array(right['t_s2b']) + body_from_right @ right_from_left_t

  # FRD 模型坐标原点沿用窄角光心；渲染层按当前相机高度转换地面轨迹。
  model_origin = np.array(narrow['t_s2b'])
  body_from_model = np.diag([1., -1., -1.])
  profiles = {}
  for camera, p, body_from_sensor, position in (
    ('road', narrow, body_from_narrow, model_origin), ('wideRoad', left, body_from_left, left_position),
  ):
    profiles[camera] = {k: p[k] for k in ('fx', 'fy', 'cx', 'cy')}
    profiles[camera].update(rotation=(body_from_sensor.T @ body_from_model).tolist(),
                            translation=(body_from_sensor.T @ (model_origin - position)).tolist(),
                            height=float(model_origin[2]), distortion=[p[f'kc{i}'] for i in range(2, 6)])
  return profiles


async def camera_projection(request: web.Request) -> web.Response:
  try:
    return web.json_response(await asyncio.to_thread(_byd_camera_profiles))
  except (OSError, ValueError, KeyError, TypeError):
    return web.json_response({})


def register(app: web.Application) -> None:
  app.router.add_post("/stream", proxy_stream)
  app.router.add_get("/cameras", proxy_cameras)
  app.router.add_get("/camera-projection", camera_projection)
