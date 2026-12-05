#!/bin/sh
# 启动 BYD 6G 双路真实相机 -> VisionIPC 全链路:
#   byd_yuv_dump x2 (DDS NV12 -> /dev/shm) + byd_camerad.py (NV12 -> VisionIPC)
set -u
DIR=/userdata/openpilot/scripts/usbgpu
cd "$DIR" || exit 1
export LD_LIBRARY_PATH=/dimw/lib

rm -f /dev/shm/byd_wideleft.nv12 /dev/shm/byd_narrow.nv12

./byd_yuv_dump /dios/dimw/mediaProcess/imageCodec/cameraFrontWideLeft /dev/shm/byd_wideleft.nv12 &
PID_W=$!
./byd_yuv_dump /dios/dimw/mediaProcess/imageCodec/cameraFrontNarrow /dev/shm/byd_narrow.nv12 &
PID_N=$!

cleanup() {
  kill "$PID_W" "$PID_N" 2>/dev/null
  wait
}
trap cleanup INT TERM

/userdata/openpilot/.venv/bin/python3 "$DIR/byd_camerad.py"
RC=$?
cleanup
exit $RC
