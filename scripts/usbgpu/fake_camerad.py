#!/usr/bin/env python3
"""合成 camerad: 无真实相机的链路验证用临时进程。

以 1928x1208 VENUS NV12 布局向 "camerad" VisionIPC 服务发布
road + wide road 两个流, 并以 20Hz 发布 roadCameraState/wideRoadCameraState,
让 modeld(小模型/大模型) 在 DRIVE Orin 无相机环境下完成完整推理链路。
用法: source launch_env.sh && python3 fake_camerad.py  (与 manager 同环境)
"""
import os

import numpy as np

from msgq.visionipc import VisionIpcServer, VisionStreamType
from openpilot.cereal import messaging
from openpilot.common.realtime import Ratekeeper

# 与 tools/webcam/camera.py 相同的 VENUS(NV12) 对齐布局, modeld 免 repack 快路径
TARGET_W, TARGET_H = 1928, 1208
VENUS_STRIDE, Y_HEIGHT, UV_HEIGHT = 2048, 1216, 608
FRAME_SIZE = 4804608          # get_nv12_info(1928,1208) 总字节数
Y_PLANE = VENUS_STRIDE * Y_HEIGHT   # UV 平面起点 (uv_offset)
UV_BYTES = VENUS_STRIDE * UV_HEIGHT
UV_VALID_ROWS = TARGET_H // 2

FPS = int(os.getenv("FAKE_CAM_FPS", "20"))
N_BUFFERS = int(os.getenv("FAKE_CAM_BUFFERS", "10"))
N_CACHE = 8                   # 预生成 8 帧循环使用, 避免每帧 numpy 重算

STREAMS = [
  (VisionStreamType.VISION_STREAM_ROAD, "roadCameraState"),
  (VisionStreamType.VISION_STREAM_WIDE_ROAD, "wideRoadCameraState"),
]


def pack_venus(y: np.ndarray, uv: np.ndarray) -> np.ndarray:
  # 与 tools/webcam/camera.py._pack_venus 相同: UV 区按 UV_BYTES 切片, 尾部 padding 置零
  out = np.zeros(FRAME_SIZE, dtype=np.uint8)
  dst_y = out[:Y_PLANE].reshape(Y_HEIGHT, VENUS_STRIDE)
  dst_y[:TARGET_H, :TARGET_W] = y
  dst_uv = out[Y_PLANE:Y_PLANE + UV_BYTES].reshape(UV_HEIGHT, VENUS_STRIDE)
  dst_uv[:UV_VALID_ROWS, :TARGET_W] = uv
  return out


def make_frame(fid: int) -> np.ndarray:
  # 内容不影响链路验证: 随帧号平移的水平条纹 + 纵向灰度渐变, UV 恒 128(灰)
  x = (np.arange(TARGET_W, dtype=np.uint8) // 4) + np.uint8(fid & 0xFF)
  y = np.tile(x, (TARGET_H, 1))
  y += (np.arange(TARGET_H, dtype=np.uint8) // 8)[:, None]
  uv = np.full((UV_VALID_ROWS, TARGET_W), 128, dtype=np.uint8)
  return pack_venus(y, uv)


def main():
  pm = messaging.PubMaster([name for _, name in STREAMS])
  vipc = VisionIpcServer("camerad")
  for stream_type, _ in STREAMS:
    vipc.create_buffers_with_sizes(
      stream_type, N_BUFFERS, TARGET_W, TARGET_H, FRAME_SIZE, VENUS_STRIDE, Y_PLANE)
  vipc.start_listener()
  print(f"fake_camerad: 1928x1208 VENUS NV12, {FPS}Hz, buffers={N_BUFFERS}, "
        f"streams={[name for _, name in STREAMS]}", flush=True)

  frames = [make_frame(i) for i in range(N_CACHE)]

  rk = Ratekeeper(FPS, None)
  fid = 0
  while True:
    data = frames[fid % N_CACHE].tobytes()
    eof = int(fid / FPS * 1e9)
    for stream_type, name in STREAMS:
      vipc.send(stream_type, data, fid, eof, eof)
      dat = messaging.new_message(name, valid=True)
      setattr(dat, name, {
        "frameId": fid,
        "transform": [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0],
      })
      pm.send(name, dat)
    fid += 1
    rk.keep_time()


if __name__ == "__main__":
  main()
