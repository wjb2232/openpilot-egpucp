#!/usr/bin/env python3
"""真实 BYD 6G 相机 camerad: 原始 NV12 -> VisionIPC。

由 byd_yuv_dump 把 imageCodec yuv 输出的两路 NV12 原子落盘到 /dev/shm,
本进程读取后按 openpilot VENUS NV12 布局打包, 以 20Hz 发布到 VisionIPC
"camerad" 服务的 ROAD(30°) / WIDE_ROAD(120°) 流, 并发布相机状态。

用法: /userdata/openpilot/.venv/bin/python3 byd_camerad.py
"""
import os
import time

import numpy as np

from msgq.visionipc import VisionIpcServer, VisionStreamType
from openpilot.cereal import messaging

TARGET_W, TARGET_H = 1928, 1208
VENUS_STRIDE, Y_HEIGHT, UV_HEIGHT = 2048, 1216, 608
FRAME_SIZE = 4804608          # 1928x1208 NV12 对齐后的总字节数
Y_PLANE = VENUS_STRIDE * Y_HEIGHT
UV_BYTES = VENUS_STRIDE * UV_HEIGHT
UV_VALID_ROWS = TARGET_H // 2
NV12_SIZE = TARGET_W * TARGET_H * 3 // 2

FPS = int(os.getenv("BYD_CAM_FPS", "20"))
N_BUFFERS = int(os.getenv("BYD_CAM_BUFFERS", "10"))

# (文件, VisionIPC 流, 状态 topic, 名称)
STREAMS = [
  ("/dev/shm/byd_narrow.nv12", VisionStreamType.VISION_STREAM_ROAD, "roadCameraState", "30deg"),
  ("/dev/shm/byd_wideleft.nv12", VisionStreamType.VISION_STREAM_WIDE_ROAD, "wideRoadCameraState", "120deg"),
]


def pack_venus(out: np.ndarray, data: bytes) -> bool:
  if len(data) != NV12_SIZE:
    return False
  raw = np.frombuffer(data, dtype=np.uint8)
  y = raw[:TARGET_W * TARGET_H].reshape(TARGET_H, TARGET_W)
  uv = raw[TARGET_W * TARGET_H:].reshape(UV_VALID_ROWS, TARGET_W)
  dst_y = out[:Y_PLANE].reshape(Y_HEIGHT, VENUS_STRIDE)
  dst_y[:TARGET_H, :TARGET_W] = y
  dst_uv = out[Y_PLANE:Y_PLANE + UV_BYTES].reshape(UV_HEIGHT, VENUS_STRIDE)
  dst_uv[:UV_VALID_ROWS, :TARGET_W] = uv
  return True


def main():
  pm = messaging.PubMaster([name for _, _, name, _ in STREAMS])
  vipc = VisionIpcServer("camerad")
  for _, stream_type, _, _ in STREAMS:
    vipc.create_buffers_with_sizes(
      stream_type, N_BUFFERS, TARGET_W, TARGET_H, FRAME_SIZE, VENUS_STRIDE, Y_PLANE)
  vipc.start_listener()
  print(f"byd_camerad: {TARGET_W}x{TARGET_H} VENUS NV12, {FPS}Hz, "
        f"streams={[(name, label) for _, _, name, label in STREAMS]}", flush=True)

  bufs = {st: np.zeros(FRAME_SIZE, dtype=np.uint8) for _, st, _, _ in STREAMS}
  mtimes = {path: 0 for path, _, _, _ in STREAMS}
  fids = {path: 0 for path, _, _, _ in STREAMS}
  sent = {path: 0 for path, _, _, _ in STREAMS}
  last_seen = {path: 0.0 for path, _, _, _ in STREAMS}
  last_report = time.monotonic()
  last_report_sent = dict(sent)
  debug = os.getenv("BYD_CAM_DEBUG") == "1"
  t_read = t_pack = t_send = t_pub = 0.0
  loops = 0

  while True:
    for path, stream_type, topic, label in STREAMS:
      try:
        st = os.stat(path)
      except OSError:
        continue
      if st.st_mtime_ns == mtimes[path]:
        continue
      t0 = time.monotonic()
      try:
        with open(path, "rb") as f:
          data = f.read()
      except OSError:
        continue
      t1 = time.monotonic()
      if not pack_venus(bufs[stream_type], data):
        continue
      t2 = time.monotonic()
      mtimes[path] = st.st_mtime_ns
      fid = fids[path]
      fids[path] += 1
      eof = int(time.monotonic() * 1e9)
      vipc.send(stream_type, bufs[stream_type].tobytes(), fid, eof, eof)
      t3 = time.monotonic()
      dat = messaging.new_message(topic, valid=True)
      setattr(dat, topic, {
        "frameId": fid,
        "transform": [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0],
      })
      pm.send(topic, dat)
      t4 = time.monotonic()
      t_read += t1 - t0
      t_pack += t2 - t1
      t_send += t3 - t2
      t_pub += t4 - t3
      sent[path] += 1
      last_seen[path] = t4

    loops += 1
    now = time.monotonic()
    # 出过帧后若长时间无新帧, 让 systemd 重启整条链路, 避免 openpilot 静默卡死
    for path, _, _, label in STREAMS:
      if sent[path] > 0 and now - last_seen[path] > 10.0:
        print(f"byd_camerad: {label} no new frame for {now - last_seen[path]:.1f}s, exit",
              flush=True)
        raise SystemExit(1)
    if now - last_report >= 5.0:
      parts = []
      for path, _, _, label in STREAMS:
        fps = (sent[path] - last_report_sent[path]) / (now - last_report)
        parts.append(f"{label}={fps:.1f}fps")
      print("byd_camerad: " + " ".join(parts), flush=True)
      if debug:
        print(f"  loops={loops / (now - last_report):.1f}/s "
              f"read={t_read * 1000:.1f}ms pack={t_pack * 1000:.1f}ms "
              f"send={t_send * 1000:.1f}ms pub={t_pub * 1000:.1f}ms", flush=True)
        t_read = t_pack = t_send = t_pub = 0.0
        loops = 0
      last_report = now
      last_report_sent = dict(sent)

    # 轮询周期需明显快于相机帧率, 否则与 20fps 的落盘节拍拍频会漏掉约一半帧
    time.sleep(0.004)


if __name__ == "__main__":
  main()
