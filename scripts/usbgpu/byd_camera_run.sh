#!/bin/sh
# BYD 6G 双路真实相机 -> VisionIPC:
#   两路 relay 各自订阅 imageCodec DDS YuvMsg, 把紧凑 NV12 写入
#   /dev/shm 共享内存; sender 把同一份内存注册为 VisionIPC 缓冲区(零拷贝),
#   只发 packet 并发布相机状态。按 topic 分进程, 避免单进程 DDS 串行瓶颈。
set -u
DIR=/userdata/openpilot/scripts/usbgpu
cd "$DIR" || exit 1
export LD_LIBRARY_PATH=/dimw/lib

./byd_camera_direct relay /dios/dimw/mediaProcess/imageCodec/cameraFrontNarrow /dev/shm/byd_narrow &
PID_N=$!
./byd_camera_direct relay /dios/dimw/mediaProcess/imageCodec/cameraFrontWideLeft /dev/shm/byd_wideleft &
PID_W=$!

cleanup() {
  kill "$PID_N" "$PID_W" 2>/dev/null
  wait
}
trap cleanup INT TERM

sleep 1
./byd_camera_direct sender /dev/shm/byd_narrow /dev/shm/byd_wideleft
RC=$?
cleanup
exit $RC
