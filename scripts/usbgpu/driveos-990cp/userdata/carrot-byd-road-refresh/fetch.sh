set -euo pipefail
output=${1:?capture directory required}
umask 022
probe=$(mktemp -d /run/carrot-map-online.XXXXXX)
cleanup_bundle() {
    rm -rf -- "$probe"
}
trap cleanup_bundle EXIT
trap 'exit 124' TERM INT HUP
cat > "$probe/sample.py" <<'CARROT_FILE'
"""Read fresh position samples from the existing openpilot GNSS bridge."""
import json
import math
import sys
import time
from pathlib import Path

from openpilot.cereal import messaging


output = Path(sys.argv[1])
temporary = output.with_suffix(".new")
subscriber = messaging.SubMaster(["gpsLocation"])
last_timestamp = 0
samples = 0
received = 0
end = time.monotonic() + 120
while time.monotonic() < end:
    subscriber.update(500)
    if not subscriber.updated["gpsLocation"]:
        continue
    received += 1
    if not subscriber.valid["gpsLocation"]:
        continue
    fix = subscriber["gpsLocation"]
    now_ms = time.time_ns() // 1_000_000
    stamp_ms = fix.unixTimestampMillis
    if not (fix.hasFix and stamp_ms > last_timestamp and -500 <= now_ms - stamp_ms <= 2000):
        continue
    lat, lon, alt = fix.latitude, fix.longitude, fix.altitude
    if not (abs(lat) <= 90 and abs(lon) <= 180 and (lat or lon) and math.isfinite(alt)):
        continue
    last_timestamp = stamp_ms
    sample = {
        "stamp_ms": stamp_ms,
        "latitude": lat,
        "longitude": lon,
        "altitude": alt,
        "horizontal_accuracy": fix.horizontalAccuracy,
        "vertical_accuracy": fix.verticalAccuracy,
    }
    temporary.write_text(json.dumps(sample, allow_nan=False))
    temporary.replace(output)
    if not samples:
        print("Received live GNSS on gpsLocation", flush=True)
    samples += 1
    if samples % 5 == 0:
        print(f"Live GNSS sampler accepted {samples} of {received} messages", flush=True)

CARROT_FILE
cat > "$probe/probe.py" <<'CARROT_FILE'
"""Send a live GNSS-only position to an isolated map process."""
import ctypes
import json
import math
import os
import re
import socket
import sys
import time
from collections import Counter
from pathlib import Path

import mfrpy
from lane_navi_info_mfrmsgs.lane_navi_info_mfrmsgs import MFRMessageLaneNaviInfo
from mfrpy.core.machine.subscriber import MFRSubscriberCallback
from mla_localization_mfrmsgs.mla_localization_mfrmsgs import MFRMessageMLALocalization


def map_counts(frame):
    lanes = [lane for group in frame.lane_groups for lane in group.lanes]
    return {
        "frames": 1,
        "roads": len(frame.roads),
        "road_polylines": sum(len(road.polyline.points) >= 2 for road in frame.roads),
        "lane_groups": len(frame.lane_groups),
        "lane_polylines": sum(len(lane.polyline.points) >= 2 for lane in lanes),
        "path_roads": len(frame.path.road_ids),
        "sd_paths": len(frame.sd_paths),
    }


def capture_lane_frame(frame, path):
    def points(polyline):
        if not 2 <= len(polyline.points) <= 4096:
            return []
        return [[point.x, point.y] for point in polyline.points]

    lines = []
    for group in frame.lane_groups:
        for lane in group.lanes:
            for polyline in (lane.polyline, *(item.polyline for item in lane.lb_left),
                             *(item.polyline for item in lane.lb_right)):
                line = points(polyline)
                if line:
                    lines.append(line)
                if len(lines) >= 128:
                    break
            if len(lines) >= 128:
                break
        if len(lines) >= 128:
            break
    if not lines:
        return
    references = [points(road.polyline) for road in frame.roads[:32]]
    try:
        data = json.dumps({"lanes": lines, "roads": references}, allow_nan=False)
    except ValueError:
        return
    if len(data) <= 2_000_000:
        path.write_text(data)


def run(sample_path, seconds, prefix=""):
    if prefix:
        if not re.fullmatch(r"/carrot_map_gnss_[A-Za-z0-9]+", prefix):
            raise ValueError("A unique map-probe topic prefix is required")
        for iface in ("can0", "can1"):
            if int(Path(f"/sys/class/net/{iface}/flags").read_text(), 16) & 1:
                raise RuntimeError("Map probe requires CAN interfaces down")
    elif {name for _, name in socket.if_nameindex()} != {"lo"}:
        raise RuntimeError("Map probe requires a private network namespace")
    pose = MFRMessageMLALocalization()
    lanes = MFRMessageLaneNaviInfo()
    subscribers = {}
    publishers = []
    topic_names = ("/landtopo/mdata", "/landtopo/mdata/sdmap")

    def message_fields(message):
        return {
            "queue_size": 16,
            "message_define": message.static_message_define(),
            "md5sum": message.static_md5sum(),
            "type": message.static_type(),
        }

    def on_init(raw_handle):
        handle = mfrpy.MFRNodeHandle(ctypes.c_void_p(raw_handle))
        manager = handle.get_communication_manager()
        config = mfrpy.MFRPublisherConfig.from_obj({
            **message_fields(pose),
            "topic_name": prefix + "/mla/egopose",
            "is_latch": False,
        })
        publishers.append(manager.advertise(config))
        for topic in topic_names:
            config = mfrpy.MFRSubscriberConfig.from_obj({
                **message_fields(lanes),
                "topic_name": prefix + topic,
                "thread_tag": "oem_map_probe",
                "callback": MFRSubscriberCallback(),
            })
            subscribers[topic] = manager.subscribe(config)

    name = prefix.removeprefix("/") or "carrot_gnss_map_probe"
    node = mfrpy.MFRNode.from_obj({"on_init": on_init})
    machine = mfrpy.MFRNodeMachine()
    machine.register_node({"node": node, "node_name": name, "node_param_yaml": "{}"})
    machine.init({
        "machine_url": os.environ["MFR_MASTER_URI"],
        "machine_name": name + "_machine",
        "is_simulation": False,
        "machine_param_yaml": "{}",
        "enable_kv_data_sync": False,
    })
    machine.run()
    try:
        if len(publishers) != 1 or set(subscribers) != set(topic_names):
            raise RuntimeError("Probe MFR endpoints failed to initialize")
        report = pose.proto
        report.header.frame_id = b"bench_live_gnss"
        report.meta.type = 2
        report.position.available = 1
        report.status.available = 1
        report.status.status_info.type = 1
        report.status.status_info.common = 6  # Native status enum for GNSS single-point position.
        report.status.status_info.extended = 8  # GNSS availability bit.
        last_stamp = 0
        published = 0
        counts = {topic: Counter() for topic in topic_names}
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            fix = json.loads(sample_path.read_text())
            stamp_ms = fix["stamp_ms"]
            now_ns = time.time_ns()
            if stamp_ms > last_stamp and -500 <= now_ns // 1_000_000 - stamp_ms <= 2000:
                report.header.seq = published
                report.header.stamp = now_ns
                report.meta.seq = published
                report.meta.timestamp_us = stamp_ms * 1000
                report.position.position_global.latitude = fix["latitude"]
                report.position.position_global.longitude = fix["longitude"]
                report.position.position_global.altitude = fix["altitude"]
                if all(math.isfinite(fix[key]) and fix[key] > 0 for key in ("horizontal_accuracy", "vertical_accuracy")):
                    report.position_std.available = 1
                    report.position_std.pos_std_global.std_pe = fix["horizontal_accuracy"]
                    report.position_std.pos_std_global.std_pn = fix["horizontal_accuracy"]
                    report.position_std.pos_std_global.std_pu = fix["vertical_accuracy"]
                data = pose.serialize()
                buffer = mfrpy.MFRMessageDataBuffer.from_obj({"buffer": data, "size": len(data)})
                packet = mfrpy.MFRMessageData.from_obj({"buffer": buffer})
                if not published:
                    Path(sample_path.parent, "first-position-epoch").write_text(str(time.time()))
                publishers[0].publish(mfrpy.MFRPublishedMessageData.from_obj({"data": packet}))
                last_stamp = stamp_ms
                published += 1
            for topic, subscriber in subscribers.items():
                while not subscriber.empty():
                    data = subscriber.pop()["data"]["buffer"]
                    lanes.deserialize(data)
                    summary = map_counts(lanes.proto)
                    counts[topic].update(summary)
                    if topic == "/landtopo/mdata" and summary["lane_groups"]:
                        capture_lane_frame(lanes.proto, sample_path.parent.parent / "lane-frame.json")
            time.sleep(0.025)
        print(f"Published {published} fresh real GNSS positions", flush=True)
        for topic, summary in counts.items():
            print("Map output", topic, dict(summary), flush=True)
        if not published:
            raise RuntimeError("Probe received no fresh position")
    finally:
        machine.stop()
        machine.join()
        machine.reset()


if __name__ == "__main__":
    run(Path(sys.argv[1]), int(sys.argv[2]), *sys.argv[3:])

CARROT_FILE
cat > "$probe/online.sh" <<'CARROT_FILE'
#!/bin/bash
set -euo pipefail

probe=$1
output=$2
root=/app/algorithm/deploy
common=$root/common
map_unit=mmt.maf.map_provider.service
config_unit=mmt.mpf.config_service.service
launch="$root/modules/map_provider/launch/map_provider_mfr_node.yaml"
prefix="/carrot_map_gnss_${probe##*.}"
dropin=97-carrot-map-gps-probe.conf
map_file=/run/systemd/system/$map_unit.d/$dropin
config_file=/run/systemd/system/$config_unit.d/$dropin
started=0
overridden=0
sampler=

systemctl is-active --quiet com.byd.systemd.gnssAccess.service
systemctl is-active --quiet openpilot-byd-gnssd.service
systemctl is-active --quiet mmt.mfr.prestart.service
for iface in can0 can1; do
  flags=$(<"/sys/class/net/$iface/flags")
  (( !(flags & 1) )) || exit 9
done
for unit in "$map_unit" "$config_unit"; do
  case $(systemctl show -p ActiveState --value "$unit") in
    inactive|failed) ;;
    *) printf '%s already active\n' "$unit"; exit 8 ;;
  esac
done
test ! -e "$map_file"
test ! -e "$config_file"

cleanup() {
  if [ -n "$sampler" ]; then
    kill "$sampler" 2>/dev/null || true
    wait "$sampler" 2>/dev/null || true
  fi
  if (( started )); then
    timeout -k 2 17 systemctl stop "$map_unit" "$config_unit" || true
  fi
  if (( overridden )); then
    rm -f -- "$map_file" "$config_file"
    rmdir -- "${map_file%/*}" "${config_file%/*}" 2>/dev/null || true
    systemctl daemon-reload
  fi
  if (( started )); then systemctl reset-failed "$map_unit" "$config_unit" || true; fi
  systemctl show -p Id,ActiveState,MainPID "$map_unit" "$config_unit" com.byd.systemd.gnssAccess.service openpilot-byd-gnssd.service
  for iface in can0 can1; do ip -br link show "$iface"; done
}
trap cleanup EXIT
trap 'exit 124' TERM INT HUP

mkdir -p "$probe/cache/geojson" "$probe/alclog" "$probe/maplogs" "$probe/version"
cp -a -- /appdata/map/. "$probe/version/"
chmod 0711 "$probe"
install -d -o nvidia -g nvidia -m 0700 "$probe/gnss"
cp -a -- /applog/map/alclog/opt "$probe/alclog/"
cp -a -- /mapdata/ehpdata/{globalmaps,maps,res,log} "$probe/cache/"
mkdir -p "$probe/cache/alclog" "$probe/cache/vsomeip"
cp -a -- /mapdata/ehpdata/alclog/{opt,tra.cfg} "$probe/cache/alclog/"
if [ -f /applog/map/alclog/tra.cfg ]; then
    cp -a -- /applog/map/alclog/tra.cfg "$probe/alclog/"
fi
cp -- /dev/stdin "$probe/launch-with-map-path.sh" <<'NATIVE_LAUNCH'
#!/bin/bash
set -eu
probe=$1
original_root=$(stat -Lc '%d:%i' /mapdata/ehpdata)
copy_root=$(stat -Lc '%d:%i' "$probe/cache")
test "$original_root" = "$copy_root"
printf 'CARROT_MAP_CALL original_map_path_clone_confirmed\n'
source /app/algorithm/deploy/modules/startup_config/script/env/env_map_provider.sh > "$probe/oem-env.log" 2>&1
test "$EHPDATA_PATH" = /mapdata/ehpdata
version_root=${MP_AMAP_EHP_VERSION_PATH:-}
if [ -n "$version_root" ]; then
    test "$version_root" = /appdata/map
    test "$(stat -Lc '%d:%i' "$version_root")" = "$(stat -Lc '%d:%i' "$probe/version")"
fi
printf 'CARROT_MAP_CALL production_map_env variant=%s uuid=%s ldtp=%s version_path_set=%d\n'     "${MSD_PLATFORM:-unset}" "$UUID_STATE" "$USE_MPP_LDTP" "$([ -n "$version_root" ] && echo 1 || echo 0)"
export DUMP_GEOJSON=ON DUMP_GEOJSON_PTAH="$EHPDATA_PATH/geojson/"
exec /usr/bin/env LD_PRELOAD="$probe/trace.so:$probe/config.so:${LD_PRELOAD:-}:${LD_PRELOAD_MM:-}"     "$MFR_TOOLS_BIN_PATH/mfrlaunch" --wait file -c "$mfrlaunch_yaml_file_map_provider" -m mfrrpc://127.0.0.1:11300
NATIVE_LAUNCH
gcc -std=c11 -Wall -Wextra -Werror -fPIC -shared -o "$probe/trace.so" "$probe/trace.c" -ldl
g++ -std=c++17 -Wall -Wextra -Werror -fPIC -shared -o "$probe/config.so" "$probe/config.cpp" -ldl

python3 - "$prefix" "$launch" "$probe/map.yaml" <<'PY'
from pathlib import Path
import re
import sys

prefix, original, isolated = sys.argv[1:]
selected = {"sub_mla_egopose_topic", "sub_mla_egopose_secondary_topic"}
matched = set()

def remap(match):
    line, key, topic = match.groups()
    if key.startswith("pub_") or key in selected:
        matched.add(key)
        return line + prefix + topic
    return match.group(0)

text = Path(original).read_text()
result = re.sub(r"(^[ \t]*([a-z0-9_]+):[ \t]+)(/[a-z0-9_./]+)", remap, text, flags=re.M)
assert selected <= matched and {"pub_hdmap_mlni_topic", "pub_sdmap_mlni_topic"} <= matched
Path(isolated).write_text(result)
print("Map topics remapped:", len(matched))
PY

cd /userdata/openpilot
setpriv --reuid=nvidia --regid=nvidia --init-groups env PYTHONPATH=/userdata/openpilot PYTHONDONTWRITEBYTECODE=1 \
  /userdata/openpilot/.venv/bin/python3 "$probe/sample.py" "$probe/gnss/live.json" > "$probe/sample.log" 2>&1 &
sampler=$!
for count in {1..32}; do
  [ ! -s "$probe/gnss/live.json" ] || break
  kill -0 "$sampler" 2>/dev/null || break
  sleep .25
done
if [ ! -s "$probe/gnss/live.json" ]; then
  echo 'Unable to receive fresh GNSS from openpilot'
  grep -E 'Traceback|Error:|Exception' "$probe/sample.log" | cut -c1-155 || true
  exit 10
fi

overridden=1
mkdir -p -- "${map_file%/*}" "${config_file%/*}"
cat > "$map_file" <<EOF
[Service]
Restart=no
TimeoutStopSec=10s
LimitCORE=0
UnsetEnvironment=CARROT_MAP_TRY_TILE_UPDATE
Environment=CARROT_MAP_REQUEST_EXTRA_PACKAGE=1
Environment=GNSS_RTK_MODE=1
Environment=CARROT_MAP_QUERY_NEARBY=1
Environment=CARROT_MAP_GEOMETRY_CAPTURE=$probe/downloaded-road-points.tsv
Environment=CARROT_MAP_QUERY_POSITION=$probe/accepted-query.tsv
Environment=LOGS_DIR=$probe/maplogs
Environment=GAODE_HDMAP_DIR=/mapdata/ehpdata
Environment=ANDM_GEOJSON_ON=ON
Environment=UPDATEMANAGER_SWITCH=OFF
BindPaths=$probe/cache:/mapdata/ehpdata
BindPaths=$probe/alclog:/applog/map/alclog
BindPaths=$probe/version:/appdata/map
BindReadOnlyPaths=$probe/map.yaml:$launch
StandardOutput=journal
StandardError=journal
ExecStart=
ExecStart=/bin/bash $probe/launch-with-map-path.sh $probe
EOF
cat > "$config_file" <<EOF
[Service]
TimeoutStopSec=8s
EOF
systemctl daemon-reload
install -m 0600 /dev/null "$probe/downloaded-road-points.tsv"
stamp=$(date '+%Y-%m-%d %H:%M:%S')
started=1
timeout -k 1 20 systemctl start "$config_unit" "$map_unit"
sleep 4

export LD_LIBRARY_PATH="$common/lib:/dimw/lib:/dimw/lib/obs"
export PYTHONPATH="$common/python:$common/python/momenta_mfr_messages"
export PYTHONDONTWRITEBYTECODE=1 PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION=python
export MFR_IP=192.168.195.3 MFR_MASTER_URI=mfrrpc://127.0.0.1:11300
export MFR_DISTRIBUTED_MODE=1 MFR_DISABLE_MASTER=1 MFR_ENABLE_SHARED_MEMORY=2
publisher_status=0
timeout -k 2 85 /applog/op_deps/venv/bin/python "$probe/probe.py" "$probe/gnss/live.json" 45 "$prefix" \
  > "$probe/publisher.log" 2>&1 || publisher_status=$?
grep -E '^(Published|Map output)|Traceback|Error:|Exception' "$probe/publisher.log" | cut -c1-330 || true
printf 'Publisher exit status: %s\n' "$publisher_status"
timeout -k 2 12 systemctl stop "$map_unit" || true
journalctl -q --no-pager -u "$map_unit" --since "$stamp" -o cat > "$probe/map.journal"
awk '
/sdk_geometry_payload/ {
    if ($0 ~ /class=topology_spatial/) type = "spatialLink"; else if ($0 ~ /class=topology_link_info/) type = "linkInfo"; else next
    responses[type]++
    for (i = 1; i <= NF; i++) {
        split($i, field, "=")
        if (field[1] == "roads") roads[type] += field[2]
        if (field[1] == "lane_geometry_records") lanes[type] += field[2]
    }
}
END {
    for (type in responses)
        printf("%s responses=%d roads=%d lane_geometry_records=%d\n", type, responses[type], roads[type], lanes[type])
}' "$probe/map.journal"
grep -aEc 'sdk_http_response class=topology_spatial .*http=200 timeout=0' "$probe/map.journal" || exit 20
test "$publisher_status" -eq 0
test -s "$probe/downloaded-road-points.tsv" && test -s "$probe/accepted-query.tsv" || exit 21
install -m 0600 "$probe/downloaded-road-points.tsv" "$output/roads.tsv"
install -m 0600 "$probe/accepted-query.tsv" "$output/query.tsv"
if [ -s "$probe/lane-frame.json" ]; then
    install -m 0600 "$probe/lane-frame.json" "$output/lane-frame.json"
fi

CARROT_FILE
cat > "$probe/trace.c" <<'CARROT_FILE'
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdbool.h>
#include <stdatomic.h>
#include <time.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define TRACE_FUNCTION(result, library, label, symbol, signature, args) \
    result symbol signature {                                  \
        void *handle = dlopen(library, RTLD_NOLOAD | RTLD_NOW);  \
        result (*original) signature = handle ? dlsym(handle, #symbol) : NULL; \
        if (!original) {                                       \
            fprintf(stderr, "CARROT_MAP_RESOLVE_FAILED %s\n", label); \
            abort();                                           \
        }                                                      \
        fprintf(stderr, "CARROT_MAP_CALL %s\n", label);        \
        result value = original args;                          \
        dlclose(handle);                                       \
        return value;                                          \
    }

#define MAP_PROVIDER "/app/algorithm/deploy/modules/map_provider/lib/libmap_provider_mfr_node.so"

TRACE_FUNCTION(uintptr_t, MAP_PROVIDER, "map_feed_egopose",
    _ZN5hdmap11mapprovider14MapManagerImpl11feedEgoPoseERKN20maf_mla_localization15MLALocalizationE,
    (void *self, const void *pose), (self, pose))

TRACE_FUNCTION(uintptr_t, MAP_PROVIDER, "sdpro_feed_egopose",
    _ZN18map_provider_sdpro15SDProApiAdaptor11feedEgoposeERKSt10shared_ptrIN5hdmap11mapprovider7EgoPoseEE,
    (void *self, const void *pose), (self, pose))


static void *resolve_from(const char *library, const char *symbol) {
    void *handle = dlopen(library, RTLD_NOLOAD | RTLD_NOW);
    void *function = handle ? dlsym(handle, symbol) : dlsym(RTLD_NEXT, symbol);
    if (handle) dlclose(handle);
    if (!function) {
        fprintf(stderr, "CARROT_MAP_RESOLVE_FAILED %s\n", symbol);
        abort();
    }
    return function;
}

struct map_point {
    int32_t x;
    int32_t y;
    int32_t z_level;
};

static _Thread_local bool reading_position;
static _Thread_local bool position_inside;
static _Thread_local struct map_point checked_position;
static _Atomic(void *) topo_service;
static atomic_bool queried;
static atomic_bool map_authorized;

void *carrot_authorized_topology_service(void) {
    if (!atomic_load(&map_authorized)) return NULL;
    return atomic_load(&topo_service);
}

void carrot_map_update_activation(bool authorized) {
    atomic_store(&map_authorized, authorized);
}

void _ZN5hdmap7service14GHDMainService12setLocSignalERK12LocSignDataT(const void *pos) {
    void (*original)(const void *) = resolve_from("libGAdasSDK.so", __func__);
    const unsigned char *bytes = pos;
    uint32_t signal;
    memcpy(&signal, pos, sizeof(signal));
    fprintf(stderr, "CARROT_MAP_CALL sdk_set_loc_signal type=%u header4=%u flag14=%u\n",
            signal, bytes[4], bytes[14]);
    reading_position = true;
    position_inside = false;
    original(pos);
    reading_position = false;
}

bool _ZN5hdmap7service14GHDMainService4initERKNS0_11HDMapConfigEPNS0_13ISystemDeviceEPNS0_23IHDMapDiagnosisReceiverEPNS0_13IDOTAReceiverE(
        const void *config, void *device, void *diagnosis, void *dota) {
    bool (*original)(const void *, void *, void *, void *) = resolve_from("libGAdasSDK.so", __func__);
    bool ready = original(config, device, diagnosis, dota);
    fprintf(stderr, "CARROT_MAP_CALL sdk_init ready=%d device=%d diagnosis=%d dota=%d\n",
            ready, device != NULL, diagnosis != NULL, dota != NULL);
    return ready;
}

int _ZN18map_provider_sdpro22MISystemDeviceReceiver15getNetworkStateEv(void *self) {
    int (*original)(void *) = resolve_from(MAP_PROVIDER, __func__);
    int state = original(self);
    fprintf(stderr, "CARROT_MAP_CALL sdk_device_network_state value=%d\n", state);
    return state;
}

void _ZN4adas6mapapi7service14GMapAPIService12setPosSignalERKNS0_13MapAPILocInfoE(
        void *self, const void *pos) {
    void (*original)(void *, const void *) = resolve_from("libGAdasEngine.so", __func__);
    fprintf(stderr, "CARROT_MAP_CALL sdk_mapapi_set_position\n");
    original(self, pos);
}

void updatePosInfo(const void *pos) {
    void (*original)(const void *) = resolve_from("libGAdasUtils.so", __func__);
    struct map_point shared = {0};
    memcpy(&shared, pos, 2 * sizeof(int32_t));
    const bool shared_has_coordinates = shared.x != 0 && shared.y != 0;
    const bool matches_checked = shared.x == checked_position.x && shared.y == checked_position.y;
    const bool reversed = shared.x == checked_position.y && shared.y == checked_position.x;
    fprintf(stderr, "CARROT_MAP_CALL sdk_shared_position nonzero=%d matches_region_input=%d reversed=%d\n",
            shared_has_coordinates, matches_checked, reversed);
    original(pos);
    void (*request_pending)(void) = dlsym(RTLD_DEFAULT, "carrot_request_pending_road_packages");
    if (getenv("CARROT_MAP_REQUEST_EXTRA_PACKAGE") && request_pending && reading_position && position_inside && shared_has_coordinates && reversed)
        request_pending();
    void *topo = atomic_load(&topo_service);
    if (topo && reading_position && position_inside && shared_has_coordinates && reversed
        && atomic_load(&map_authorized) && getenv("CARROT_MAP_QUERY_NEARBY")
        && !atomic_exchange(&queried, true)) {
        const struct map_point query = {shared.x / 10, shared.y / 10, 0};
        const char *symbol = "_ZN4adas6mapapi7service18GMapAPITopoService11getLocalMapERKNS_17TPoint2WithZlevelIiEEi";
        bool (*get_map)(void *, const struct map_point *, int) = resolve_from("libGAdasEngine.so", symbol);
        struct timespec now;
        const bool have_time = timespec_get(&now, TIME_UTC) == TIME_UTC;
        bool accepted = get_map(topo, &query, 500);
        const char *query_file = getenv("CARROT_MAP_QUERY_POSITION");
        if (accepted && query_file && have_time) {
            FILE *file = fopen(query_file, "wx");
            if (file) {
                const long long now_ms = (long long)now.tv_sec * 1000 + now.tv_nsec / 1000000;
                fprintf(file, "%d %d %lld\n", query.x, query.y, now_ms);
                fclose(file);
            }
        }
        fprintf(stderr, "CARROT_MAP_CALL sdk_query_local_map accepted=%d radius_m=500\n", accepted);
    }
}

void _ZN8adastile17TileUpdateService13updatePosInfoERKN4adas17TPoint2WithZlevelIiEEj(
        void *self, const void *pos, unsigned int sequence) {
    void (*original)(void *, const void *, unsigned int) = resolve_from("libGAdasEngine.so", __func__);
    struct map_point point = {0};
    memcpy(&point, pos, 2 * sizeof(int32_t));
    fprintf(stderr, "CARROT_MAP_CALL sdk_tile_position nonzero=%d\n", point.x != 0 && point.y != 0);
    original(self, pos, sequence);
}

static _Thread_local bool checking_tile_position;

void _ZN8adastile17TileUpdateService18innerUpdatePosInfoERKN4adas17TPoint2WithZlevelIiEE(
        void *self, const void *pos) {
    void (*original)(void *, const void *) = resolve_from("libGAdasEngine.so", __func__);
    bool (*initialized)(void *) = resolve_from("libGAdasEngine.so", "_ZNK8adastile17TileUpdateService13isInitializedEv");
    bool (*online)(void *) = resolve_from("libGAdasEngine.so", "_ZNK8adastile17TileUpdateService8isOnlineEv");
    const void *data_service = NULL;
    memcpy(&data_service, (const char *)self + 24, sizeof(data_service));
    fprintf(stderr, "CARROT_MAP_CALL sdk_inner_tile_position ready=%d online=%d data_service=%d\n",
            initialized(self), online(self), data_service != NULL);
    static atomic_bool reported_provider;
    if (data_service && !atomic_exchange(&reported_provider, true)) {
        const void *vtable = NULL;
        memcpy(&vtable, data_service, sizeof(vtable));
        const void *download = NULL;
        if (vtable) memcpy(&download, (const char *)vtable + 40, sizeof(download));
        Dl_info library;
        if (download && dladdr(download, &library) && library.dli_fbase) {
            bool (*parked)(void *) = resolve_from("libGAdasEngine.so", "_ZN8adastile17TileUpdateService12isParkStatusEv");
            fprintf(stderr, "CARROT_MAP_CALL sdk_data_service library=%s offset=0x%lx parked=%d\n",
                    strrchr(library.dli_fname, '/') ? strrchr(library.dli_fname, '/') + 1 : library.dli_fname,
                    (unsigned long)((uintptr_t)download - (uintptr_t)library.dli_fbase), parked(self));
        }
    }
    checking_tile_position = true;
    original(self, pos);
    checking_tile_position = false;
}

int _ZN4adas6mapapi20GMapAPITileConvertor9getTileIdEiiRj(int first, int second, unsigned int *tile_id) {
    int (*original)(int, int, unsigned int *) = resolve_from("libGAdasEngine.so", __func__);
    int result = original(first, second, tile_id);
    if (checking_tile_position)
        fprintf(stderr, "CARROT_MAP_CALL sdk_tile_id result=%d\n", result);
    return result;
}

bool _ZN8adastile17TileUpdateService20calUpdateTileIdInfosERKN4adas17TPoint2WithZlevelIiEERKjRNS_10DriveStateESt10shared_ptrINSt7__cxx114listINS_6TileIdESaISD_EEEE(
        void *self, const void *position, const unsigned int *tile_id, void *drive_state, void *tile_list) {
    bool (*original)(void *, const void *, const unsigned int *, void *, void *) = resolve_from("libGAdasEngine.so", __func__);
    const void *list = NULL;
    memcpy(&list, tile_list, sizeof(list));
    bool selected = original(self, position, tile_id, drive_state, tile_list);
    const void *first_entry = NULL;
    if (list) memcpy(&first_entry, list, sizeof(first_entry));
    fprintf(stderr, "CARROT_MAP_CALL sdk_select_tiles result=%d nonempty=%d\n",
            selected, first_entry != NULL && first_entry != list);
    return selected;
}

void _ZN5ehpv37service15GAdasOTAService13updatePosInfoERKN5hdota5intfc10OTALocInfoE(
        void *self, const void *pos) {
    void (*original)(void *, const void *) = resolve_from("libGAdasEngine.so", __func__);
    fprintf(stderr, "CARROT_MAP_CALL sdk_ota_position\n");
    original(self, pos);
}

void _ZN4adas6mapapi7service18GMapAPITopoService26setNearFieldFunctionEnableEb(
        void *self, bool enable) {
    void (*original)(void *, bool) = resolve_from("libGAdasEngine.so", __func__);
    fprintf(stderr, "CARROT_MAP_CALL sdk_topology_near_field enabled=%d\n", enable);
    original(self, enable);
    atomic_store(&topo_service, enable ? self : NULL);
}

void _ZN4adas6mapapi7service18GMapAPITopoService15updateHDLocInfoERKNS_17TPoint2WithZlevelIiEE(
        void *self, const void *pos) {
    void (*original)(void *, const void *) = resolve_from("libGAdasEngine.so", __func__);
    fprintf(stderr, "CARROT_MAP_CALL sdk_topology_hd_position\n");
    original(self, pos);
}


void _ZN4adas6mapapi7service18GMapAPITopoService15updateSDLocInfoERKNS_14GAdasSDLocInfoE(
        void *self, const void *position) {
    void (*original)(void *, const void *) = resolve_from("libGAdasEngine.so", __func__);
    fprintf(stderr, "CARROT_MAP_CALL sdk_topology_sd_position\n");
    original(self, position);
}

static _Thread_local bool inside_http_constructor;

static void *observe_http_response(const char *constructor, void *response, const void *native) {
    void *(*original)(void *, const void *) = resolve_from("libGAdasUtils.so", constructor);
    if (inside_http_constructor) return original(response, native);
    inside_http_constructor = true;
    void *result = original(response, native);
    inside_http_constructor = false;
    int (*status)(const void *) = resolve_from("libGAdasUtils.so", "_ZNK4adas3net12HttpResponse9getStatusEv");
    int (*http_code)(const void *) = resolve_from("libGAdasUtils.so", "_ZNK4adas3net12HttpResponse11getHttpCodeEv");
    bool (*timed_out)(const void *) = resolve_from("libGAdasUtils.so", "_ZNK4adas3net12HttpResponse9isTimeOutEv");
    const char *(*category)(const void *) = dlsym(RTLD_DEFAULT, "carrot_map_http_category");
    fprintf(stderr, "CARROT_MAP_CALL sdk_http_response class=%s status=%d http=%d timeout=%d\n",
            category ? category(response) : "unknown", status(response), http_code(response), timed_out(response));
    return result;
}

void *_ZN4adas3net12HttpResponseC1ERKN2bl7network12HttpResponseE(void *response, const void *native) {
    return observe_http_response(__func__, response, native);
}

void *_ZN4adas3net12HttpResponseC2ERKN2bl7network12HttpResponseE(void *response, const void *native) {
    return observe_http_response(__func__, response, native);
}

void _ZN18map_provider_sdpro20MIMapAPITopoReceiver28receiveNearFieldRoadPackagesEjRKSt6vectorIN5hdmap7service11RoadPackageESaIS4_EE(
        void *self, unsigned int id, const void *packages) {
    void (*original)(void *, unsigned int, const void *) = resolve_from(MAP_PROVIDER, __func__);
    const void *range[2] = {0};
    memcpy(range, packages, sizeof(range));
    fprintf(stderr, "CARROT_MAP_CALL sdk_topology_road_packages nonempty=%d\n", range[0] != range[1]);
    original(self, id, packages);
}

int curl_easy_perform(void *curl) {
    int (*original)(void *) = resolve_from("libcurl.so", __func__);
    int (*getinfo)(void *, int, ...) = resolve_from("libcurl.so", "curl_easy_getinfo");
    int result = original(curl);
    long status = 0;
    /* CURLINFO_RESPONSE_CODE from curl.h. */
    getinfo(curl, 0x200002, &status);
    fprintf(stderr, "CARROT_MAP_CALL curl_easy_perform result=%d http=%ld\n", result, status);
    return result;
}

bool _ZN4adas7Utility10outOfChinaEii(int x, int y) {
    void *handle = dlopen("libGAdasUtils.so", RTLD_NOLOAD | RTLD_NOW);
    bool (*original)(int, int) = handle ? dlsym(handle, "_ZN4adas7Utility10outOfChinaEii") : NULL;
    if (!original) {
        fprintf(stderr, "CARROT_MAP_RESOLVE_FAILED sdk_region_check\n");
        abort();
    }
    bool outside = original(x, y);
    if (!outside && reading_position) {
        checked_position = (struct map_point){x, y, 0};
        position_inside = true;
    }
    fprintf(stderr, "CARROT_MAP_CALL sdk_region_%s\n", outside ? "outside" : "inside");
    dlclose(handle);
    return outside;
}

CARROT_FILE
cat > "$probe/config.cpp" <<'CARROT_FILE'
#include <cstring>
#include <dlfcn.h>

#include <cstdio>
#include <cstdlib>
#include <cstdint>
#include <atomic>
#include <string>

constexpr const char *map_provider = "/app/algorithm/deploy/modules/map_provider/lib/libmap_provider_mfr_node.so";

static void *resolve(const char *symbol, const char *library = "libGAdasUtils.so") {
    void *handle = dlopen(library, RTLD_NOLOAD | RTLD_NOW);
    void *function = handle ? dlsym(handle, symbol) : nullptr;
    if (handle) dlclose(handle);
    if (!function) {
        std::fprintf(stderr, "CARROT_MAP_RESOLVE_FAILED %s\n", symbol);
        std::abort();
    }
    return function;
}

static void log_config(void *self, bool try_update) {
    using Read = std::string (*)(void *);
    using Parse = void *(*)(const char *);
    using GetItem = const void *(*)(const void *, const char *);
    using Check = int (*)(const void *);
    using Free = void (*)(void *);
    using ReadInt = bool (*)(void *, const void *, int *);
    using Set = void (*)(void *, const void *);
    auto read = reinterpret_cast<Read>(resolve("_ZN4adas14GConfigManager27getUpdatedMainConfigContentB5cxx11Ev"));
    auto parse = reinterpret_cast<Parse>(resolve("asl_cJSON_Parse"));
    auto get_item = reinterpret_cast<GetItem>(resolve("asl_cJSON_GetObjectItem"));
    auto is_bool = reinterpret_cast<Check>(resolve("asl_cJSON_IsBool"));
    auto is_true = reinterpret_cast<Check>(resolve("asl_cJSON_IsTrue"));
    auto is_number = reinterpret_cast<Check>(resolve("asl_cJSON_IsNumber"));
    auto release = reinterpret_cast<Free>(resolve("asl_cJSON_Delete"));
    auto read_int = reinterpret_cast<ReadInt>(resolve("_ZN4adas14GConfigManager12getJsonValueIiEEbP5cJSONRT_"));
    const std::string json = read(self);
    void *root = parse(json.c_str());
    if (!root) {
        std::fprintf(stderr, "CARROT_MAP_CALL sdk_config_tree unavailable\n");
        return;
    }
    const char *paths[][4] = {
        {"mapapi", "enable", nullptr},
        {"mapapi", "dataType", nullptr},
        {"mapapi", "appScope", nullptr},
        {"mapapi", "tileUpdateEnable", nullptr},
        {"engine", "enable", nullptr},
        {"engine", "dataType", nullptr},
        {"engine", "tileUpdateEnable", nullptr},
        {"ota", "enable", nullptr},
        {"mapapiTopo", "enable"},
        {"mapapiTopo", "navi", "enable"},
        {"mapapiTopo", "cruise", "enable"},
        {"mapapiTopo", "nearField", "radiusM"},
        {"mapapiTopo", "nearField", "enable"},
        {"mapapiTopo", "nearField", "strategy"},
        {"mapapiTopo", "nearField", "requestRoadPackage", "enable"},
        {"mapapiTopo", "nearField", "requestRoadPackage", "limitIntervalMS"},
        {"mapapiTopo", "nearField", "posCheckIntervalMs"},
        {"mapapiTopo", "nearField", "posSourceType"},
        {"tileUpdate", "useVersionTimeoutS"},
        {"tileUpdate", "useVersionRequestS"},
        {"tileUpdate", "retryStrategies", "useVersionIncreIntervalS"},
        {"tileUpdate", "retryStrategies", "useVersionMaxIntervalS"},
        {"tileUpdate", "fixedVersion", "hd"},
        {"tileUpdate", "fixedVersion", "hdPB"},
        {"tileUpdate", "fixedVersion", "hq"},
    };
    for (const auto &path : paths) {
        std::string key = path[0];
        const void *item = get_item(root, path[0]);
        for (int i = 1; i < 4 && path[i]; ++i) {
            key += ".";
            key += path[i];
            item = item ? get_item(item, path[i]) : nullptr;
        }
        if (!item) item = get_item(root, key.c_str());
        if (item && is_bool(item)) {
            std::fprintf(stderr, "CARROT_MAP_CALL sdk_config %s=%d\n", key.c_str(), is_true(item));
        } else if (item && is_number(item)) {
            int value = 0;
            if (read_int(self, item, &value))
                std::fprintf(stderr, "CARROT_MAP_CALL sdk_config %s=%d\n", key.c_str(), value);
        } else {
            std::fprintf(stderr, "CARROT_MAP_CALL sdk_config %s %s\n", key.c_str(), item ? "defined" : "absent");
        }
    }
    const void *mapapi = get_item(root, "mapapi");
    const void *tile = mapapi ? get_item(mapapi, "tileUpdateEnable") : nullptr;
    const void *api_enabled = mapapi ? get_item(mapapi, "enable") : nullptr;
    const void *ota = get_item(root, "ota");
    const void *ota_enabled = ota ? get_item(ota, "enable") : nullptr;
    if (try_update && api_enabled && is_bool(api_enabled) && tile && is_bool(tile)
        && ota_enabled && is_bool(ota_enabled) && !is_true(ota_enabled)) {
        auto set = reinterpret_cast<Set>(resolve("_ZN4adas14GConfigManager3setEP5cJSON"));
        void *changes = parse(R"({"mapapi.enable":true,"mapapi.tileUpdateEnable":true,"tileUpdate.useVersionRequestS":20})");
        if (changes) {
            for (const char *option : {"mapapi.enable", "mapapi.tileUpdateEnable"}) {
                set(self, get_item(changes, option));
                std::fprintf(stderr, "CARROT_MAP_CALL sdk_config_requested %s=1\n", option);
            }
            set(self, get_item(changes, "tileUpdate.useVersionRequestS"));
            std::fprintf(stderr, "CARROT_MAP_CALL sdk_config_requested tileUpdate.useVersionRequestS=20\n");
            release(changes);
            log_config(self, false);
        }
    }
    release(root);
}

extern "C" bool _ZN4adas14GConfigManager4initERKNS_15ConfigInitParamE(void *self, const void *params) {
    using Init = bool (*)(void *, const void *);
    auto original = reinterpret_cast<Init>(resolve(__func__));
    bool result = original(self, params);
    if (result) {
        using Parse = void *(*)(const char *);
        using GetItem = const void *(*)(const void *, const char *);
        using Set = void (*)(void *, const void *);
        using Free = void (*)(void *);
        auto parse = reinterpret_cast<Parse>(resolve("asl_cJSON_Parse"));
        auto get_item = reinterpret_cast<GetItem>(resolve("asl_cJSON_GetObjectItem"));
        auto set = reinterpret_cast<Set>(resolve("_ZN4adas14GConfigManager3setEP5cJSON"));
        auto release = reinterpret_cast<Free>(resolve("asl_cJSON_Delete"));
        void *change = parse(R"({"mapapiTopo.nearField.strategy":2})");
        if (change) {
            const void *strategy = get_item(change, "mapapiTopo.nearField.strategy");
            if (strategy) set(self, strategy);
            release(change);
        }
        log_config(self, false);
    }
    return result;
}

static const char *classify_url(const std::string &url) {
    if (url.find("/auth-center/") != std::string::npos) return "auth";
    if (url.find("/distribution/") != std::string::npos) return "distribution";
    if (url.find("/topo/spatialLink") != std::string::npos) return "topology_spatial";
    if (url.find("/topo/mapapi") != std::string::npos) return "topology_mapapi";
    if (url.find("/topo/linkInfo") != std::string::npos) return "topology_link_info";
    if (url.find("/topo/pathrestoration") != std::string::npos) return "topology_path_restoration";
    if (url.find("/topo/") != std::string::npos) return "topology";
    if (url.find("version") != std::string::npos || url.find("Version") != std::string::npos) return "version";
    if (url.find("tile") != std::string::npos || url.find("Tile") != std::string::npos) return "tile";
    return "other";
}

extern "C" const char *carrot_map_http_category(const void *response) {
    using GetUrl = const std::string &(*)(const void *);
    auto get_url = reinterpret_cast<GetUrl>(resolve("_ZNK4adas3net12HttpResponse6getUrlB5cxx11Ev"));
    const char *category = classify_url(get_url(response));
    return category;
}



#include <string_view>
#include <unordered_set>
#include <mutex>
#include <vector>
#include <fcntl.h>
#include <unistd.h>

struct SpatialField {
    std::uint64_t number = 0;
    unsigned int wire = 0;
    std::uint64_t value = 0;
    std::string_view bytes;
};

static bool spatial_varint(std::string_view &input, std::uint64_t &value) {
    value = 0;
    for (unsigned int shift = 0; shift <= 63 && !input.empty(); shift += 7) {
        const auto byte = static_cast<unsigned char>(input.front());
        input.remove_prefix(1);
        if (shift == 63 && byte > 1) return false;
        value |= std::uint64_t(byte & 0x7f) << shift;
        if (byte < 0x80) return true;
    }
    return false;
}

static bool spatial_field(std::string_view &input, SpatialField &field) {
    std::uint64_t tag = 0;
    if (!spatial_varint(input, tag) || tag < 8) return false;
    field = {};
    field.number = tag >> 3;
    field.wire = tag & 7;
    if (field.wire == 0) return spatial_varint(input, field.value);
    std::uint64_t length = 0;
    switch (field.wire) {
        case 1: length = 8; break;
        case 2: if (!spatial_varint(input, length)) return false; break;
        case 5: length = 4; break;
        default: return false;
    }
    if (length > input.size()) return false;
    field.bytes = input.substr(0, length);
    input.remove_prefix(length);
    return true;
}

static bool spatial_submessage(std::string_view input, std::uint64_t number,
                               std::string_view &output, bool &found) {
    found = false;
    output = {};
    while (!input.empty()) {
        SpatialField field;
        if (!spatial_field(input, field)) return false;
        if (field.number == number && field.wire == 2) {
            if (found) return false;
            found = true;
            output = field.bytes;
        }
    }
    return true;
}

struct SpatialCounts {
    bool data_present = false;
    bool spatial_present = false;
    unsigned int mappings = 0;
    unsigned int empty_mappings = 0;
    unsigned int valid_ids = 0;
    unsigned int zero_ids = 0;
    std::unordered_set<std::uint64_t> tiles;
    std::unordered_set<std::uint64_t> ids;
};

static bool spatial_mapping(std::string_view input, SpatialCounts &counts) {
    unsigned int previous = counts.valid_ids;
    std::uint64_t tile = 0;
    const auto count_id = [&counts](std::uint64_t id) {
        if (id) {
            ++counts.valid_ids;
            counts.ids.insert(id);
        } else {
            ++counts.zero_ids;
        }
    };
    while (!input.empty()) {
        SpatialField field;
        if (!spatial_field(input, field)) return false;
        if (field.number == 1 && field.wire == 0) tile = field.value;
        if (field.number != 2) continue;
        if (field.wire == 0) count_id(field.value);
        if (field.wire == 2) {
            while (!field.bytes.empty()) {
                std::uint64_t id = 0;
                if (!spatial_varint(field.bytes, id)) return false;
                count_id(id);
            }
        }
    }
    if (tile) counts.tiles.insert(tile);
    ++counts.mappings;
    if (counts.valid_ids == previous) ++counts.empty_mappings;
    return true;
}

static bool spatial_counts(std::string_view body, SpatialCounts &counts) {
    // Field numbers from the descriptors embedded in this SDK.
    std::string_view data;
    if (!spatial_submessage(body, 6, data, counts.data_present)) return false;
    std::string_view spatial;
    if (!spatial_submessage(data, 3, spatial, counts.spatial_present)) return false;
    while (!spatial.empty()) {
        SpatialField field;
        if (!spatial_field(spatial, field)) return false;
        if (field.number == 1 && field.wire == 2 && !spatial_mapping(field.bytes, counts)) return false;
    }
    return true;
}

static std::mutex road_request_mutex;
static std::vector<unsigned long> pending_roads;
static bool road_request_sent = false;

static void store_spatial_roads(const SpatialCounts &counts) {
    if (counts.ids.empty()) return;
    std::lock_guard<std::mutex> guard(road_request_mutex);
    if (road_request_sent || !pending_roads.empty()) return;
    constexpr std::size_t max_test_roads = 8;
    for (const auto encoded : counts.ids) {
        // The SDK descriptor defines lids as sint64. Restore the native value.
        pending_roads.push_back((encoded >> 1) ^ (std::uint64_t(0) - (encoded & 1)));
        if (pending_roads.size() == max_test_roads) break;
    }
}

extern "C" void carrot_request_pending_road_packages() {
    using AuthorizedService = void *(*)();
    const auto get_service = reinterpret_cast<AuthorizedService>(
        dlsym(RTLD_DEFAULT, "carrot_authorized_topology_service"));
    void *service = get_service ? get_service() : nullptr;
    if (!service) return;
    std::vector<unsigned long> roads;
    {
        std::lock_guard<std::mutex> guard(road_request_mutex);
        if (road_request_sent || pending_roads.empty()) return;
        roads.swap(pending_roads);
        road_request_sent = true;
    }
    using Request = bool (*)(void *, unsigned long, const std::vector<unsigned long> &);
    const auto request = reinterpret_cast<Request>(resolve(
        "_ZN4adas6mapapi7service18GMapAPITopoService19requestRoadPackagesEmRKSt6vectorImSaImEE",
        "libGAdasEngine.so"));
    const bool accepted = request(service, 1, roads);
    std::fprintf(stderr, "CARROT_MAP_CALL sdk_request_current_road_packages count=%zu accepted=%d\n",
                 roads.size(), accepted);
}

static void report_spatial_counts(std::string_view body) {
    SpatialCounts counts;
    if (!spatial_counts(body, counts)) {
        std::fprintf(stderr, "CARROT_MAP_CALL sdk_spatial_links malformed=1\n");
        return;
    }
    std::fprintf(stderr,
                 "CARROT_MAP_CALL sdk_spatial_links data=%d spatial=%d mappings=%u tiles=%zu "
                 "links=%u unique_links=%zu empty_mappings=%u zero_links=%u\n",
                 counts.data_present, counts.spatial_present, counts.mappings, counts.tiles.size(),
                 counts.valid_ids, counts.ids.size(), counts.empty_mappings, counts.zero_ids);
    store_spatial_roads(counts);
}

static bool count_messages(std::string_view message, std::uint64_t number, unsigned int &count) {
    count = 0;
    while (!message.empty()) {
        SpatialField field;
        if (!spatial_field(message, field)) return false;
        if (field.number == number && field.wire == 2) ++count;
    }
    return true;
}

static std::mutex capture_mutex;

static std::int64_t signed_point_value(std::uint64_t encoded) {
    const auto low = static_cast<std::uint32_t>(encoded);
    return low <= INT32_MAX ? low : std::int64_t(low) - (std::int64_t(1) << 32);
}

static void capture_road_points(std::string_view link, std::string_view base) {
    const char *path = std::getenv("CARROT_MAP_GEOMETRY_CAPTURE");
    if (!path || !*path) return;
    std::uint64_t id = 0;
    while (!link.empty()) {
        SpatialField field;
        if (!spatial_field(link, field)) return;
        if (field.number == 1 && field.wire == 0) id = field.value;
    }
    if (!id) return;
    std::string record = std::to_string(id);
    unsigned int points = 0;
    while (!base.empty()) {
        SpatialField field;
        if (!spatial_field(base, field)) return;
        if (field.number != 11 || field.wire != 2) continue;
        std::int64_t x = 0, y = 0;
        bool has_x = false, has_y = false;
        while (!field.bytes.empty()) {
            SpatialField coord;
            if (!spatial_field(field.bytes, coord)) return;
            if (coord.number == 1 && coord.wire == 0) {
                x = signed_point_value(coord.value);
                has_x = true;
            }
            if (coord.number == 2 && coord.wire == 0) {
                y = signed_point_value(coord.value);
                has_y = true;
            }
        }
        if (!has_x || !has_y) return;
        record += '\t' + std::to_string(x) + '\t' + std::to_string(y);
        ++points;
    }
    if (points < 2) return;
    record += '\n';
    std::lock_guard<std::mutex> guard(capture_mutex);
    const int fd = open(path, O_WRONLY | O_APPEND | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0) {
        std::fprintf(stderr, "CARROT_MAP_CALL sdk_capture_road_open_failed\n");
        return;
    }
    const auto written = write(fd, record.data(), record.size());
    close(fd);
    if (written < 0 || static_cast<std::size_t>(written) != record.size())
        std::fprintf(stderr, "CARROT_MAP_CALL sdk_capture_road_write_failed\n");
}

static void report_link_info(std::string_view body, const char *category) {
    std::string_view data, link_info;
    bool data_present = false, link_info_present = false;
    bool parsed = spatial_submessage(body, 6, data, data_present)
        && spatial_submessage(data, 1, link_info, link_info_present);
    unsigned int road_records = 0, road_polylines = 0, lane_geometry_records = 0;
    while (parsed && !link_info.empty()) {
        SpatialField field;
        parsed = spatial_field(link_info, field);
        if (!parsed || field.number != 1 || field.wire != 2) continue;
        ++road_records;
        std::string_view base, lane, reverse_lane, geometry, boundary;
        bool present = false;
        unsigned int points = 0;
        parsed = spatial_submessage(field.bytes, 3, base, present)
            && count_messages(base, 11, points)
            && spatial_submessage(field.bytes, 6, lane, present)
            && spatial_submessage(field.bytes, 9, reverse_lane, present);
        if (!parsed) continue;
        if (points >= 2) {
            ++road_polylines;
            if (std::strcmp(category, "topology_spatial") == 0)
                capture_road_points(field.bytes, base);
        }
        for (const auto lane_data : {lane, reverse_lane}) {
            parsed = spatial_submessage(lane_data, 4, geometry, present)
                && spatial_submessage(lane_data, 5, boundary, present);
            if (!parsed) break;
            if (!geometry.empty() || !boundary.empty()) ++lane_geometry_records;
        }
    }
    std::fprintf(stderr,
                 "CARROT_MAP_CALL sdk_geometry_payload class=%s parsed=%d data=%d link_info=%d "
                 "roads=%u road_polylines=%u lane_geometry_records=%u\n",
                 category, parsed, data_present, link_info_present,
                 road_records, road_polylines, lane_geometry_records);
}

extern "C" void _ZN4adas3net12HttpResponse10setContentEPKcmRKNSt7__cxx1112basic_stringIcSt11char_traitsIcESaIcEEE(
        void *response, const char *body, std::size_t size, const std::string &encoding) {
    using Setter = void (*)(void *, const char *, std::size_t, const std::string &);
    auto original = reinterpret_cast<Setter>(resolve(__func__));
    original(response, body, size, encoding);
    const char *category = carrot_map_http_category(response);
    if (std::strncmp(category, "topology", 8) != 0) return;
    using Getter = const std::string &(*)(const void *);
    auto get_content = reinterpret_cast<Getter>(resolve("_ZNK4adas3net12HttpResponse10getContentB5cxx11Ev"));
    const std::string &content = get_content(response);
    std::fprintf(stderr, "CARROT_MAP_CALL sdk_topology_payload class=%s raw_bytes=%zu decoded_bytes=%zu\n",
                 category, size, content.size());
    if (std::strcmp(category, "topology_spatial") == 0) report_spatial_counts(content);
    report_link_info(content, category);
}

static void observe_packages(const char *symbol, const char *kind, void *self, unsigned int request,
                             const void *packages) {
    using Receive = void (*)(void *, unsigned int, const void *);
    auto receive = reinterpret_cast<Receive>(resolve(symbol, map_provider));
    std::uintptr_t bounds[2] = {};
    std::memcpy(bounds, packages, sizeof(bounds));
    std::fprintf(stderr, "CARROT_MAP_CALL sdk_topo_receiver kind=%s nonempty=%d\n",
                 kind, bounds[1] > bounds[0]);
    receive(self, request, packages);
}

extern "C" void _ZN18map_provider_sdpro20MIMapAPITopoReceiver28receiveNearFieldRoadPackagesEjRKSt6vectorIN5hdmap7service11RoadPackageESaIS4_EE(
        void *self, unsigned int request, const void *packages) {
    observe_packages(__func__, "near_field", self, request, packages);
}

extern "C" void _ZN18map_provider_sdpro20MIMapAPITopoReceiver19receiveRoadPackagesEjRKSt6vectorIN5hdmap7service11RoadPackageESaIS4_EE(
        void *self, unsigned int request, const void *packages) {
    observe_packages(__func__, "road", self, request, packages);
}

extern "C" const std::string &_ZNK8adastile10UseVersion13getEncodedVerB5cxx11Ev(const void *self) {
    using Getter = const std::string &(*)(const void *);
    auto getter = reinterpret_cast<Getter>(resolve(__func__, "libGAdasData.so"));
    const std::string &version = getter(self);
    std::fprintf(stderr, "CARROT_MAP_CALL sdk_use_version present=%d\n", !version.empty());
    return version;
}

extern "C" bool _ZN8adastile10UseVersion6encodeEv(void *self) {
    using Encode = bool (*)(void *);
    auto encode = reinterpret_cast<Encode>(resolve(__func__, "libGAdasData.so"));
    const bool result = encode(self);
    std::fprintf(stderr, "CARROT_MAP_CALL sdk_use_version_encode success=%d\n", result);
    return result;
}

extern "C" int _ZN4adas7Utility12genRandomNumEii(int low, int high) {
    using Random = int (*)(int, int);
    auto random = reinterpret_cast<Random>(resolve(__func__));
    const int value = random(low, high);
    const void *caller = __builtin_extract_return_addr(__builtin_return_address(0));
    Dl_info info{};
    if (dladdr(caller, &info) && info.dli_fname && std::string(info.dli_fname).find("libGAdasData.so") != std::string::npos) {
        const auto offset = reinterpret_cast<uintptr_t>(caller) - reinterpret_cast<uintptr_t>(info.dli_fbase);
        std::fprintf(stderr, "CARROT_MAP_CALL sdk_data_schedule offset=%#lx low_ms=%d high_ms=%d delay_ms=%d\n",
                     static_cast<unsigned long>(offset), low, high, value);
    }
    return value;
}

extern "C" bool _ZN8adastile10UseVersion10needEncodeEN4adas8AppScopeE(int scope) {
    using NeedEncode = bool (*)(int);
    auto original = reinterpret_cast<NeedEncode>(resolve(__func__, "libGAdasData.so"));
    const bool result = original(scope);
    std::fprintf(stderr, "CARROT_MAP_CALL sdk_use_version_encoding scope=%d required=%d\n", scope, result);
    return result;
}

extern "C" bool _ZN4adas16ALCLoggerManager7isLogOnEtm(void *self, unsigned short level, unsigned long module) {
    using IsLogOn = bool (*)(void *, unsigned short, unsigned long);
    auto original = reinterpret_cast<IsLogOn>(resolve(__func__));
    const void *caller = __builtin_extract_return_addr(__builtin_return_address(0));
    Dl_info info{};
    if (module == 0x800000d6 && dladdr(caller, &info) && info.dli_fname
        && std::string(info.dli_fname).find("libGAdasData.so") != std::string::npos) {
        const auto offset = reinterpret_cast<uintptr_t>(caller) - reinterpret_cast<uintptr_t>(info.dli_fbase);
        if (offset == 0x213fa4)
            std::fprintf(stderr, "CARROT_MAP_CALL sdk_wait_for_business_snapshot\n");
        if (offset >= 0x33e710 && offset < 0x33f990)
            std::fprintf(stderr, "CARROT_MAP_CALL sdk_version_manager_event offset=%#lx\n", static_cast<unsigned long>(offset));
    }
    if (module == 0x800000d4 && dladdr(caller, &info) && info.dli_fname
        && std::string(info.dli_fname).find("libGAdasSDK.so") != std::string::npos) {
        const auto offset = reinterpret_cast<uintptr_t>(caller) - reinterpret_cast<uintptr_t>(info.dli_fbase);
        if (offset >= 0x163490 && offset < 0x1649d0)
            std::fprintf(stderr, "CARROT_MAP_CALL sdk_authority_adapter_event offset=%#lx\n", static_cast<unsigned long>(offset));
    }
    return original(self, level, module);
}

extern "C" void _ZN8adastile17TileUpdateService17notifyBizSnapshotERKNSt7__cxx1112basic_stringIcSt11char_traitsIcESaIcEEE(
        void *self, const std::string &snapshot) {
    using Notify = void (*)(void *, const std::string &);
    auto original = reinterpret_cast<Notify>(resolve(__func__, "libGAdasEngine.so"));
    std::fprintf(stderr, "CARROT_MAP_CALL sdk_tile_business_snapshot present=%d\n", !snapshot.empty());
    original(self, snapshot);
}

extern "C" void _ZN4adas13AuthorityImpl19notifyAuthorityInfoENS_15AuthorityStatusERKNSt7__cxx1112basic_stringIcSt11char_traitsIcESaIcEEE(
        void *self, int status, const std::string &snapshot) {
    using Notify = void (*)(void *, int, const std::string &);
    auto original = reinterpret_cast<Notify>(resolve(__func__));
    std::fprintf(stderr, "CARROT_MAP_CALL sdk_authority_info status=%d payload=%d\n", status, !snapshot.empty());
    original(self, status, snapshot);
}

extern "C" bool _ZN4adas13AuthorityImpl16isReadyToRequestEv(void *self) {
    using Ready = bool (*)(void *);
    auto original = reinterpret_cast<Ready>(resolve(__func__));
    const bool result = original(self);
    std::fprintf(stderr, "CARROT_MAP_CALL sdk_authority_ready result=%d\n", result);
    return result;
}

extern "C" bool _ZN4adas13AuthorityImpl4initEv(void *self) {
    using Init = bool (*)(void *);
    auto original = reinterpret_cast<Init>(resolve(__func__));
    const bool result = original(self);
    std::fprintf(stderr, "CARROT_MAP_CALL sdk_authority_init result=%d\n", result);
    return result;
}

extern "C" void _ZN4adas13AuthorityImpl5startEv(void *self) {
    using Start = void (*)(void *);
    auto original = reinterpret_cast<Start>(resolve(__func__));
    std::fprintf(stderr, "CARROT_MAP_CALL sdk_authority_start\n");
    original(self);
}

extern "C" std::string _ZN4adas13AuthorityImpl13getServerCodeB5cxx11EPK5cJSON(void *self, const void *json) {
    using Getter = std::string (*)(void *, const void *);
    auto original = reinterpret_cast<Getter>(resolve(__func__));
    std::string code = original(self, json);
    const bool numeric = !code.empty() && code.size() <= 8 && code.find_first_not_of("0123456789") == std::string::npos;
    std::fprintf(stderr, "CARROT_MAP_CALL sdk_authority_server_code value=%s\n", numeric ? code.c_str() : "unreported");
    return code;
}

extern "C" int _ZN4adas13AuthorityImpl19getPermissionStatusEPK5cJSON(void *self, const void *json) {
    using Getter = int (*)(void *, const void *);
    using GetItem = const void *(*)(const void *, const char *);
    using ArraySize = int (*)(const void *);
    auto original = reinterpret_cast<Getter>(resolve(__func__));
    auto get_item = reinterpret_cast<GetItem>(resolve("asl_cJSON_GetObjectItem"));
    auto array_size = reinterpret_cast<ArraySize>(resolve("asl_cJSON_GetArraySize"));
    const void *permissions = json ? get_item(json, "permissions") : nullptr;
    const int status = original(self, json);
    std::fprintf(stderr, "CARROT_MAP_CALL sdk_authority_permission value=%d entries=%d\n",
                 status, permissions ? array_size(permissions) : -1);
    return status;
}


extern "C" std::string _ZN9parameter3GetINSt7__cxx1112basic_stringIcSt11char_traitsIcESaIcEEEEENSt16remove_referenceIT_E4typeERKS6_SC_RKNS_12DefaultValueIS8_EE(
        const std::string &path, const std::string &key, const void *fallback) {
    using Getter = std::string (*)(const std::string &, const std::string &, const void *);
    auto original = reinterpret_cast<Getter>(resolve(__func__, map_provider));
    std::string value = original(path, key, fallback);
    if (key == "anonymous_id.anonymous_id" || key == "common/real_vin")
        std::fprintf(stderr, "CARROT_MAP_CALL sdk_vehicle_config_identity kind=%s bytes=%zu\n",
                     key == "anonymous_id.anonymous_id" ? "anonymous" : "vin", value.size());
    return value;
}


extern "C" void _ZN18map_provider_sdpro22MISystemDeviceReceiver21receiveActivationInfoERKN5hdmap7service14ActivationInfoE(
        void *self, const void *info) {
    using Notify = void (*)(void *, const void *);
    auto notify = reinterpret_cast<Notify>(resolve(__func__, map_provider));
    const auto *fields = static_cast<const unsigned char *>(info);
    int state = 0;
    uintptr_t bounds[2] = {};
    std::memcpy(&state, fields, sizeof(state));
    std::memcpy(bounds, fields + 8, sizeof(bounds));
    auto size = bounds[1] >= bounds[0] ? bounds[1] - bounds[0] : 0;
    std::fprintf(stderr, "CARROT_MAP_CALL oem_activation_callback status=%d scope_count=%zu\n",
                 state, size / sizeof(std::string));
    notify(self, info);
    using SetActivation = void (*)(bool);
    auto set_activation = reinterpret_cast<SetActivation>(dlsym(RTLD_DEFAULT, "carrot_map_update_activation"));
    if (set_activation) set_activation(state == 2 && size != 0);
}

extern "C" const std::string &_ZN4adas23CommonParametersManager6getDiuB5cxx11Ev(void *self) {
    using Getter = const std::string &(*)(void *);
    auto original = reinterpret_cast<Getter>(resolve(__func__));
    const std::string &value = original(self);
    static std::atomic<bool> logged[2]{};
    const bool present = !value.empty();
    if (!logged[present].exchange(true))
        std::fprintf(stderr, "CARROT_MAP_CALL sdk_diu present=%d\n", present);
    return value;
}

extern "C" void _ZN4adas3net11HttpRequest6setUrlERKNSt7__cxx1112basic_stringIcSt11char_traitsIcESaIcEEEb(
        void *self, const std::string &url, bool option) {
    using SetUrl = void (*)(void *, const std::string &, bool);
    auto set_url = reinterpret_cast<SetUrl>(resolve(__func__));
    std::fprintf(stderr, "CARROT_MAP_CALL sdk_http_prepare class=%s\n", classify_url(url));
    set_url(self, url, option);
}
extern "C" void _ZN5hdmap11mapprovider15MdsGlobalStatus10setVinCodeERKNSt7__cxx1112basic_stringIcSt11char_traitsIcESaIcEEE(
        void *self, const std::string &value) {
    using Fn = void (*)(void *, const std::string &);
    const auto original = reinterpret_cast<Fn>(resolve(__func__, map_provider));
    original(self,value);
    std::fprintf(stderr, "CARROT_MAP_ORDER global_identity_set bytes=%zu\n", value.size());
}

extern "C" void _ZN18map_provider_sdpro13SDProProvider15loadSDProConfigEv(void *self) {
    using Fn = void (*)(void *);
    const auto original = reinterpret_cast<Fn>(resolve(__func__, map_provider));
    std::fprintf(stderr, "CARROT_MAP_ORDER sdpro_config_begin\n");
    original(self);
    std::fprintf(stderr, "CARROT_MAP_ORDER sdpro_config_end\n");
}

extern "C" std::string _ZN5hdmap11mapprovider7EnvUtil12getUUIDStateB5cxx11Ev(void *self) {
    using Fn = std::string (*)(void *);
    const auto original = reinterpret_cast<Fn>(resolve(__func__, map_provider));
    auto value = original(self);
    std::fprintf(stderr, "CARROT_MAP_ORDER uuid_state %s\n", value == "ON" ? "ON" : value == "OFF" ? "OFF" : "other");
    return value;
}

extern "C" const std::string &_ZNK5hdmap11mapprovider15MdsGlobalStatus10getVinCodeB5cxx11Ev(const void *self) {
    using Fn = const std::string &(*)(const void *);
    const auto original = reinterpret_cast<Fn>(resolve(__func__, map_provider));
    const auto &value = original(self);
    std::fprintf(stderr, "CARROT_MAP_ORDER global_identity_read bytes=%zu\n", value.size());
    return value;
}

CARROT_FILE
bash "$probe/online.sh" "$probe" "$output"
