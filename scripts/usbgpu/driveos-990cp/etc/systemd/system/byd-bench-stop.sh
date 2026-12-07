#!/bin/bash
set -euo pipefail
export LC_ALL=C
list=/etc/systemd/system/byd-bench-stop.list
running() { systemctl list-units --type=service --state=running --plain --no-legend --no-pager 'com.byd*' 'mmt*' | awk '{print $1}' | sort -u; }
[[ $(wc -l < "$list") -eq 51 && $(sort -u "$list" | wc -l) -eq 51 ]]
if grep -qEv '^(com\.byd\.|mmt\.)[A-Za-z0-9_.@:-]+\.service$' "$list"; then exit 1; fi
for u in cameraAccess imageCodec ioxRoudi memdb memdbSocNode someipd thermalMgr gnssAccess rtk_someipd planetTimeMgr dataplanetimesync; do
  if grep -Fxq "com.byd.systemd.$u.service" "$list"; then exit 1; fi
done
for i in 1 2; do
  hit=$(comm -12 <(sort "$list") <(running))
  if [[ -z "$hit" ]]; then echo 'No running units from the 51-unit bench stop list'; exit 0; fi
  for g in com.byd.systemd.statemgr.service com.byd.systemd.execMgr.service; do
    if grep -Fxq "$g" <<< "$hit"; then systemctl stop "$g"; fi
  done
  hit=$(comm -12 <(sort "$list") <(running))
  if [[ -n "$hit" ]]; then mapfile -t units <<< "$hit"; systemctl stop "${units[@]}"; fi
  sleep 5
done
hit=$(comm -12 <(sort "$list") <(running))
if [[ -n "$hit" ]]; then printf 'Listed units still running:\n%s\n' "$hit" >&2; exit 1; fi
echo 'Verified no listed units running'
