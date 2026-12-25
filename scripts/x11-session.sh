#!/bin/bash
# A fresh session bus alone still lets two AT-SPI launchers reuse the
# same per-user socket. Give each test its own directory before activation.
set -euo pipefail
runtime=$(mktemp -d /tmp/magister-x11.XXXXXXXX)
cleanup() {
    # Portal activation can finish between mountpoint and rm during a short
    # browser test. Recheck our own temporary mount after the bus exits.
    for attempt in 1 2 3; do
        if mountpoint -q "$runtime/doc"; then
            fusermount3 -u "$runtime/doc" 2>/dev/null || { sleep .1; continue; }
        fi
        rm -rf --one-file-system -- "$runtime" 2>/dev/null && return 0
        sleep .1
    done
    if mountpoint -q "$runtime/doc"; then
        fusermount3 -u "$runtime/doc" || return
    fi
    rm -rf --one-file-system -- "$runtime"
}
trap cleanup EXIT
export XDG_RUNTIME_DIR="$runtime" XDG_SESSION_TYPE=x11 GDK_BACKEND=x11
export GTK_MODULES=gail:atk-bridge
unset WAYLAND_DISPLAY AT_SPI_BUS_ADDRESS DBUS_SESSION_BUS_ADDRESS
xvfb-run -a dbus-run-session -- "$@"
