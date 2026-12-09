#!/usr/bin/env bash
# 只检查台架迁移前置条件，不写入文件，不启动服务。
set -u
here=$(cd -- "$(dirname -- "$0")" && pwd)
status=0
check() {
  if ! "$@"; then
    printf '未通过：%s\n' "$*" >&2
    status=1
  fi
}
check test "$(uname -m)" = aarch64
check test "$(tr -d '\000' </proc/device-tree/model 2>/dev/null)" = p3663-0001
check test "$(< /etc/nvidia/version-ubuntu-rootfs.txt)" = 6.0.11.0-37191679
check /bin/grep -qF '4.10.08_2026-04-23_0' /app/version.json
for bus in can0 can1; do
  check test "$(/bin/cat "/sys/class/net/$bus/operstate" 2>/dev/null)" = down
 done
check test -d /sys/class/input/imu330ba-accel
check test -r /dimw/lib/librrservice.so
check test -x /userdata/openpilot/.venv/bin/python3
check test -d /userdata/openpilot/pydeps
check test -d /userdata/params
check test -d /userdata/media/0/carrot/models
check sha256sum --check --quiet "$here/runtime.sha256"
if [ "$status" -eq 0 ]; then
  printf '%s\n' '硬件、固件与清单中的运行资产检查通过；仍需验证实际启动、相机、IMU 与 GNSS。'
fi
exit "$status"
