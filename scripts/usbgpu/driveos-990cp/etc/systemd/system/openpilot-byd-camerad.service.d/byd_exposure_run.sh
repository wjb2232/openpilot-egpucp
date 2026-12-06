#!/bin/bash
set -eu
D=/userdata/openpilot/scripts/usbgpu
P=/etc/systemd/system/openpilot-byd-camerad.service.d
B=$D/byd_camera_direct
[[ $(sha256sum "$B" | cut -d' ' -f1) = 7c6f161f746c050fc45ab9a4e38ee16177a41b578b0c1885161c9d2c42574558 ]]
for n in can0 can1; do [[ $(</sys/class/net/$n/operstate) == down ]]; done
R=$(mktemp -d /dev/shm/byd-exposure.XXXXXX)
cleanup(){ trap - EXIT; kill ${a:-} ${b:-} ${s:-} 2>/dev/null || :; wait || :; rm -rf -- "$R"; }
trap cleanup EXIT
trap 'exit 0' TERM INT
export LD_LIBRARY_PATH=/dimw/lib
base=/dios/dimw/mediaProcess/imageCodec
BYD_META_TAP="$R/narrow.meta" LD_PRELOAD="$P/byd_relay_exposure.so" "$B" relay "$base/cameraFrontNarrow" "$R/narrow" & a=$!
BYD_META_TAP="$R/wide.meta" LD_PRELOAD="$P/byd_relay_exposure.so" "$B" relay "$base/cameraFrontWideLeft" "$R/wide" & b=$!
for i in {1..80}; do
 if [[ -s $R/narrow.meta && -s $R/wide.meta && -s $R/narrow.ctl && -s $R/wide.ctl && -s $R/narrow.3 && -s $R/wide.3 ]]; then break; fi
 kill -0 "$a" "$b"; sleep .1
done
cd /userdata/openpilot
export PYTHONPATH=/userdata/openpilot/pydeps:/userdata/openpilot
/applog/op_deps/venv/bin/python -u "$P/byd_exposure_sender.py" "$R" & s=$!
wait -n "$a" "$b" "$s"
exit 1
