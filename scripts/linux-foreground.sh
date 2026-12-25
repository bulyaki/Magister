#!/bin/sh
# Opt-in Linux/glibc launcher. See docs/Benchmarks.md for the scheduling
# prerequisite. Keep long-lived workers and the calling shell unchanged.
set -eu
binary=${MAGISTER_RELEASE_BIN:-"$PWD/target/release/magister"}
if [ "${1:-}" = snapshot ]; then
    # Let the short-lived inference worker reuse large allocations until
    # it exits. These settings would retain too much memory in a server.
    export MALLOC_MMAP_THRESHOLD_=33554432 MALLOC_TRIM_THRESHOLD_=134217728
    exec /usr/bin/nice -n -10 "$binary" "$@"
fi
exec "$binary" "$@"
