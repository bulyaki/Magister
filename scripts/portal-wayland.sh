#!/bin/bash
# A disposable session bus, compositor, portal, and PipeWire server. Never
# change a logged-in user's chooser configuration or capture their desktop.
set -euo pipefail
if [[ "${1:-}" != --private ]]; then
    exec dbus-run-session -- bash "$0" --private "$@"
fi
shift
runtime=$(mktemp -d)
export XDG_RUNTIME_DIR="$runtime" XDG_CONFIG_HOME="$runtime/config" XDG_STATE_HOME="$runtime/state"
export XDG_CURRENT_DESKTOP=sway XDG_SESSION_TYPE=wayland WLR_BACKENDS=headless WLR_HEADLESS_OUTPUTS=1
export WLR_RENDERER=pixman GTK_MODULES=gail:atk-bridge GDK_BACKEND=wayland
unset DISPLAY WAYLAND_DISPLAY SWAYSOCK PIPEWIRE_REMOTE PIPEWIRE_RUNTIME_DIR
mkdir -p "$XDG_CONFIG_HOME"/{xdg-desktop-portal,xdg-desktop-portal-wlr}
printf '[preferred]\ndefault=wlr\n' >"$XDG_CONFIG_HOME/xdg-desktop-portal/portals.conf"
printf '[screencast]\noutput_name=HEADLESS-1\nmax_fps=20\nchooser_type=none\n' >"$XDG_CONFIG_HOME/xdg-desktop-portal-wlr/config"
cat >"$runtime/sway.conf" <<'CONF'
output HEADLESS-1 mode 540x290 pos 0 0 scale 1
default_border none
CONF
case ${MAGISTER_TEST_SCALE:-1} in
    1) ;;
    1.25) echo 'output HEADLESS-1 mode 1500x900 scale 1.25' >>"$runtime/sway.conf" ;;
    1.5) echo 'output HEADLESS-1 mode 810x435 scale 1.5' >>"$runtime/sway.conf" ;;
    *) echo "Unsupported test scale" >&2; exit 2 ;;
esac
pids=()
cleanup() {
    for pid in "${pids[@]}"; do kill "$pid" 2>/dev/null || true; done
    sleep .2
    for pid in "${pids[@]}"; do kill -KILL "$pid" 2>/dev/null || true; done
    wait || true
    if [[ "${MAGISTER_FIXTURE_DEBUG:-}" ]]; then tail -n 48 "$runtime"/*.log; fi
    if mountpoint -q "$runtime/doc"; then fusermount3 -u "$runtime/doc" || return; fi
    rm -rf --one-file-system -- "$runtime"
}
trap cleanup EXIT
sway -c "$runtime/sway.conf" >"$runtime/sway.log" 2>&1 &
swaypid=$!
pids+=("$swaypid")
pipewire >"$runtime/pipewire.log" 2>&1 &
pids+=("$!")
for i in {1..80}; do
    for socket in "$runtime"/wayland-*; do
        if [[ -S "$socket" && -S "$runtime/pipewire-0" ]]; then
            export WAYLAND_DISPLAY="${socket##*/}"
            break 2
        fi
    done
    sleep .05
done
export SWAYSOCK="$runtime/sway-ipc.$UID.$swaypid.sock"
[[ -S "$SWAYSOCK" && -n "${WAYLAND_DISPLAY:-}" ]]
wireplumber >"$runtime/wire.log" 2>&1 &
pids+=("$!")
dbus-update-activation-environment XDG_CURRENT_DESKTOP XDG_RUNTIME_DIR XDG_CONFIG_HOME XDG_SESSION_TYPE WAYLAND_DISPLAY
"${MAGISTER_WLR_PORTAL:-/usr/libexec/xdg-desktop-portal-wlr}" -l INFO -c "$XDG_CONFIG_HOME/xdg-desktop-portal-wlr/config" >"$runtime/wlr.log" 2>&1 &
pids+=("$!")
backend=$!
/usr/libexec/xdg-desktop-portal >"$runtime/portal.log" 2>&1 &
pids+=("$!")
portal=$!
export MAGISTER_WAYLAND_CAPTURE=isolated-sway
gdbus wait --session --timeout 8 org.freedesktop.portal.Desktop
if [[ ${1:-} == --stop-portal || ${1:-} == --stop-backend ]]; then
    # Terminate only our own child after the first successful cached read.
    python3 -u scripts/verify_live.py portal_stop >"$runtime/probe" &
    probe=$!
    pids+=("$probe")
    for i in {1..200}; do
        if grep -qs 'Sharing active' "$runtime/probe"; then break; fi
        kill -0 "$probe" || { cat "$runtime/probe"; exit 1; }
        sleep .1
    done
    grep -q 'Sharing active' "$runtime/probe"
    if [[ $1 == --stop-backend ]]; then
        kill "$backend"
        kill -0 "$portal"
    else
        kill "$portal"
    fi
    wait "$probe"
    cat "$runtime/probe"
else
    "$@"
fi
