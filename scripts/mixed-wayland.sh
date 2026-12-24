#!/bin/bash
# Run inside a private dbus-run-session. Only the headless compositor is controlled.
set -euo pipefail
runtime=$(mktemp -d)
export XDG_RUNTIME_DIR="$runtime" WLR_BACKENDS=headless WLR_HEADLESS_OUTPUTS=4 WLR_RENDERER=pixman
export GDK_BACKEND=wayland GTK_MODULES=gail:atk-bridge
unset DISPLAY WAYLAND_DISPLAY SWAYSOCK
cat >"$runtime/sway.conf" <<'CONF'
output HEADLESS-1 mode 1280x800 pos 0 0 scale 1
output HEADLESS-2 mode 2560x1600 pos 1280 0 scale 2
output HEADLESS-3 mode 1600x1000 pos 2560 0 scale 1.25
output HEADLESS-4 mode 1920x1200 pos 3840 0 scale 1.5
default_border none
for_window [title="^StudioDemo$"] floating enable, move to output HEADLESS-1
for_window [title="^Options$"] floating enable, move to output HEADLESS-2
CONF
sway -c "$runtime/sway.conf" >"$runtime/sway.log" 2>&1 &
pid=$!
cleanup() {
    kill "$pid" 2>/dev/null || true
    wait "$pid" || true
    rm -rf -- "$runtime"
}
trap cleanup EXIT
for i in {1..60}; do
    for socket in "$runtime"/wayland-*; do
        if test -S "$socket"; then
            export WAYLAND_DISPLAY="${socket##*/}"
            break 2
        fi
    done
    sleep .1
done
export SWAYSOCK="$runtime/sway-ipc.$UID.$pid.sock"
if [[ ! -S "$SWAYSOCK" || -z "${WAYLAND_DISPLAY:-}" ]]; then
    tail -20 "$runtime/sway.log"
    exit 1
fi
swaymsg -r -t get_outputs | python3 -c 'import json,sys
outputs = {s["name"]: s["scale"] for s in json.load(sys.stdin)}
print(outputs)
assert outputs == {"HEADLESS-1": 1, "HEADLESS-2": 2, "HEADLESS-3": 1.25, "HEADLESS-4": 1.5}'
MAGISTER_MIXED_TEST=1 python3 -u scripts/verify_live.py mixed "$@"
