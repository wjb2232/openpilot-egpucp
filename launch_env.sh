#!/usr/bin/env bash

export OMP_NUM_THREADS=1
export MKL_NUM_THREADS=1
export NUMEXPR_NUM_THREADS=1
export OPENBLAS_NUM_THREADS=1
export VECLIB_MAXIMUM_THREADS=1

# models get lower priority than ui
# - ui is ~5ms
# - modeld is 20ms
# - DM is 10ms
# in order to run ui at 60fps (16.67ms), we need to allow
# it to preempt the model workloads. we have enough
# headroom for this until ui is moved to the CPU.
export QCOM_PRIORITY=12

if [ -z "$AGNOS_VERSION" ]; then
  export AGNOS_VERSION="19.8-carrot-bt1"
fi

export STAGING_ROOT="/userdata/safe_staging"
export UPDATER_STAGING_ROOT="$STAGING_ROOT"

# --- egpucp UI scaling for 132 touch panel (1024x600) ---
# canvas 2160x1080 x 0.474 = 1024x512; fonts hardcoded for 2160
export BIG=1
export SCALE=0.474
export UI_WIDTH=2160
export UI_HEIGHT=1080
# window joins bottom margin: 1024x600 -> 1024x512 @ y=32 (56px free below)
export UI_OFFSET_X=0
export UI_OFFSET_Y=32
# X display for the UI process (gnome session on :0); ssh-launched stacks
# inherit neither DISPLAY nor XAUTHORITY, leaving UI windowless & spin-locked
_OP_ORIGINAL_DISPLAY=${DISPLAY-}
_OP_ORIGINAL_XAUTHORITY=${XAUTHORITY-}
export DISPLAY="${DISPLAY:-:0}"
export XAUTHORITY="${XAUTHORITY:-/run/user/1000/gdm/Xauthority}"

# scons shim for launcher/manager (system python has no scons)
export PATH="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/.local/bin:$PATH"

# venv python 必须优先: manager/UI/modeld 等需要 py3.12 语法(`X | None` 等),
# 系统 python3.8 会在任何 openpilot 进程上直接崩溃并触发启动恢复循环。
# 工具链(arm-none-eabi-gcc 等)也来自该 venv。
export PATH="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/.venv/bin:$PATH"

# --- IMU ---
# BYD: resolve the evdev node from the IMU sysfs parent, not its boot-dependent number.
_op_imu_evdev=""
for _op_imu_entry in /sys/class/input/imu330ba-accel/event*; do
  [ -d "$_op_imu_entry" ] || continue
  [ -c "/dev/input/${_op_imu_entry##*/}" ] || continue
  _op_imu_evdev="/dev/input/${_op_imu_entry##*/}"
  break
done
if [ -n "$_op_imu_evdev" ]; then
  export IMU_EVDEV_PATH="$_op_imu_evdev"
  unset IMU_UART_PATH IMU_UART_BAUD
else
  export IMU_UART_PATH=/dev/ttyTHS2
  export IMU_UART_BAUD=115200
  unset IMU_EVDEV_PATH
fi
unset _op_imu_evdev _op_imu_entry

# --- 无 /data/media 的平台(如 DRIVE OS): carrot_man 的 tmux 日志重定向 ---
if [ ! -d /data/media ] || [ ! -w /data/media ]; then
  mkdir -p /applog/op_logs 2>/dev/null
  export CARROT_TMUX_LOG="${CARROT_TMUX_LOG:-/userdata/media/tmux.log}"
fi

# --- DriveOS runtime directories and hardware configuration ---
# (缺失此段时 Params/swaglog/loggerd 会因 errno 30 直接崩溃)
if [ ! -d /data ] || [ ! -w /data ]; then
  export CARROT_DATA_DIR="${CARROT_DATA_DIR:-/userdata/carrot}"
  export PARAMS_ROOT=/userdata/params
  # BYD DriveOS: CPU warp avoids nonfinite N16 inputs; TensorRT still runs on Orin GPU.
  export MODEL_GPU_WARP="${MODEL_GPU_WARP:-0}"
  export TMPDIR=/applog/op_deps/tmp
  export SCONS_CACHE_DIR=/applog/op_deps/scons_cache
  export LOG_ROOT=/userdata/media/0/realdata
  export SWAGLOG_ROOT=/userdata/log
  export STATS_ROOT=/userdata/stats
  export LOCALTIME_PATH=/userdata/etc/localtime
  export CARROT_BIG_MODEL_DIR=/userdata/media/0/carrot/models
  export CARROT_TOGGLE_VALUES_PATH=/userdata/toggle_values.json
  export CARROT_REPO_LOCK_PATH=/tmp/carrot_repo_update.lock
  # BYD 台架 VNC 由 dummy Xorg :99 提供。保留 DISPLAY/RAYLIB_BACKEND 显式覆盖；无 X99 时仍 headless。
  if [ -S /tmp/.X11-unix/X99 ] && [ "${_OP_ORIGINAL_DISPLAY:-:99}" = :99 ]; then
    export DISPLAY=:99
    export XAUTHORITY="${_OP_ORIGINAL_XAUTHORITY:-/dev/null}"
    export RAYLIB_BACKEND="${RAYLIB_BACKEND:-desktop}"
    export LIBGL_ALWAYS_SOFTWARE="${LIBGL_ALWAYS_SOFTWARE:-1}"
  else
    export RAYLIB_BACKEND="${RAYLIB_BACKEND:-headless}"
  fi
  mkdir -p "$PARAMS_ROOT" "$TMPDIR" "$SCONS_CACHE_DIR" "$LOG_ROOT" \
           "$SWAGLOG_ROOT" "$STATS_ROOT" "$(dirname "$LOCALTIME_PATH")" \
           "$CARROT_BIG_MODEL_DIR" 2>/dev/null
fi
