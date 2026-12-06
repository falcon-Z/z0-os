#!/usr/bin/env bash
set -u
export LC_ALL=C

serial=@MONITOR_SERIAL@
monitor=(timeout --kill-after=1s 10s ddcutil --sn "$serial")
title='Dell Monitor Brightness'
action=${1:-slider}
step=${2:-5}
runtime=${XDG_RUNTIME_DIR:-${XDG_STATE_HOME:-$HOME/.local/state}}/z0-os

fail() {
    printf '%s\n' "$1" >&2
    timeout 2s notify-send --icon=display-brightness-symbolic "$title" "$1" || true
    exit 1
}

find_bus() {
    python3 - "$serial" <<'PY'
from pathlib import Path
import os
import re
import sys

serial = sys.argv[1].encode('ascii')
buses = set()
active = set()
for connector in Path('/sys/class/drm').glob('card*-*'):
    try:
        if (connector / 'status').read_text().strip() != 'connected':
            continue
        edid = (connector / 'edid').read_bytes()
        if not any(edid[offset:offset + 5] == b'\x00\x00\x00\xff\x00'
                   and edid[offset + 5:offset + 18].strip() == serial
                   for offset in range(54, 126, 18)):
            continue
        match = re.fullmatch(r'i2c-([0-9]+)', (connector / 'ddc').resolve(strict=True).name)
        if not match or not os.access(f'/dev/{match[0]}', os.R_OK | os.W_OK):
            continue
        buses.add(match[1])
        if (connector / 'enabled').read_text().strip() == 'enabled':
            active.add(match[1])
    except OSError:
        continue

candidates = active or buses
if len(candidates) != 1:
    raise SystemExit(1)
print(candidates.pop())
PY
}

if bus=$(find_bus); then
    monitor=(timeout --kill-after=1s 4s ddcutil --bus "$bus")
else
    bus=''
fi

read_brightness() {
    local reply
    if ! reply=$("${monitor[@]}" --terse getvcp 10); then
        fail 'Could not read brightness over DDC/CI.'
    fi
    if [[ ! $reply =~ ^VCP[[:space:]]+10[[:space:]]+C[[:space:]]+([0-9]+)[[:space:]]+([0-9]+)$ ]]; then
        fail "Unexpected monitor brightness: $reply"
    fi
    current=$((10#${BASH_REMATCH[1]}))
    maximum=$((10#${BASH_REMATCH[2]}))
    if (( maximum < 1 || current > maximum )); then
        fail 'The monitor returned an invalid brightness range.'
    fi
}

lock_monitor() {
    mkdir -p -m 0700 "$runtime" || fail 'Could not create the monitor lock directory.'
    exec 9>"$runtime/dell-brightness.lock"
    flock -x -w 3 9 || fail 'The monitor is still handling an earlier command.'
}

case "$action" in
    input)
        lock_monitor
        shift
        if [[ -n $bus ]]; then
            set -- --bus "$bus" "$@"
        fi
        exec timeout --kill-after=1s 15s bash "${BASH_SOURCE[0]%/*}/dell-monitor-input-toggle" "$@"
        ;;
    slider)
        read_brightness
        if ! target=$(zenity --scale --title="$title" --text='Set the monitor brightness' \
            --min-value=0 --max-value="$maximum" --value="$current" --step=1); then
            exit 0
        fi
        [[ $target =~ ^[0-9]+$ ]] || fail 'Expected a whole brightness value.'
        lock_monitor
        ;;
    up|down|status)
        lock_monitor
        read_brightness
        if [[ $action == status ]]; then
            printf '%d/%d\n' "$current" "$maximum"
            exit 0
        fi
        [[ $step == 1 || $step == 5 ]] || fail 'Expected a 1% or 5% brightness step.'
        delta=$(( (maximum * step + 50) / 100 ))
        (( delta > 0 )) || delta=1
        if [[ $action == up ]]; then
            target=$((current + delta))
        else
            target=$((current - delta))
        fi
        (( target >= 0 )) || target=0
        (( target <= maximum )) || target=$maximum
        ;;
    *) fail 'Expected up, down, slider, status, or input.' ;;
esac

if (( target != current )); then
    "${monitor[@]}" setvcp 10 "$target" || fail 'Could not set brightness over DDC/CI.'
fi

if [[ $action != slider ]]; then
    previous=0
    id_file="$runtime/dell-brightness.notification"
    if [[ -r $id_file ]]; then
        read -r previous <"$id_file" || previous=0
    fi
    [[ $previous =~ ^[0-9]+$ ]] || previous=0
    percent=$(( (target * 100 + maximum / 2) / maximum ))
    if id=$(timeout 2s notify-send --transient --expire-time=1500 --print-id --replace-id="$previous" \
        --icon=display-brightness-symbolic "$title" "Brightness $percent%"); then
        printf '%s\n' "$id" >"$id_file"
    fi
fi
