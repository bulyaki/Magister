# Magister 0.1 implementation progress

24 December 2026 • Code Pro Quo Ltd

## Current milestone

A read-only Rust CLI and stdio MCP server share one revision store. The native inspector now passes the same StudioDemo exercise on macOS, Windows and Linux. No publisher or pixel fallback is used in the native acceptance test. [Build instructions](README.md) and [benchmark results](docs/Benchmarks.md) cover the tested setup.

| Environment | Observed result |
| --- | --- |
| macOS 26.7 ARM64, interactive | AXUIElement reads and AXObserver notifications. Native widgets, ScreenCaptureKit canvas, SDK and watch passed. |
| Windows x64, interactive | UI Automation cache and event handlers, MSAA menu role, PrintWindow canvas, SDK and watch passed. |
| Debian 13 ARM64, X11 | GTK 3 and AT-SPI2 passed in an isolated Xvfb display at 1× and 2×. |
| Debian 13 ARM64, Wayland | GTK 3 and AT-SPI2 passed in a headless Weston compositor at 1× and 2×. No physical input seat. |

The native test checks the original Export button, newly visible Project JSON menu item, source, role, local bounds, actual event receipt, stable identity, exact replay and handle rejection after close. Three OS families passed the five Rust contract test groups. The original contract includes nine schema admissions, six schema rejections, sixteen replay rejections and the exact revision 41 to 42 transition.

Run `MAGISTER_REQUIRE_NATIVE=1 python scripts/exercise.py native` to fail on visual fallback or missing notifications. On Linux, after building and setting the environment from the README, the following isolates the display and accessibility bus.

```sh
export MAGISTER_REQUIRE_NATIVE=1 GTK_MODULES=gail:atk-bridge
dbus-run-session -- xvfb-run -a env GDK_BACKEND=x11 python3 scripts/exercise.py native
dbus-run-session -- sh -ec '
  export XDG_RUNTIME_DIR=$(mktemp -d)
  weston --backend=headless --socket=magister --idle-time=0 &
  compositor=$!
  trap "kill $compositor" EXIT
  for i in $(seq 1 60); do test -S "$XDG_RUNTIME_DIR/magister" && break; sleep 0.1; done
  WAYLAND_DISPLAY=magister GDK_BACKEND=wayland python3 scripts/exercise.py native
'
```

Use GDK_SCALE=2 for the X11 scale test. For Wayland use Weston --scale=2 --width=1600 --height=1000. The headless run may report absent cursor themes and keyboard seats. Neither condition constitutes input coverage.

## Implementation notes

* The macOS bridge in platform/ax.m batches AX attributes, retains provider identity with an object map, subscribes to application and window events and translates point geometry to pixels using display scale. The worker initializes AppKit before creating a ScreenCaptureKit filter. This prevents a window-server assertion found in the original prototype.
* The Windows provider uses UIAutomationCore directly through comtypes. Starting the CLR is deferred to pixel capture. A process handle and HWND owner check guard against target replacement. Some WinForms menu items require the system accessibility role.
* Linux clears stale AT-SPI caches before traversal, omits hidden descendants, recognises both button spellings and scales window-relative coordinates. The scale in this exercise comes from StudioDemo's surface metadata.
* A forced snapshot refresh always reads the provider. The changes path coalesces reads for up to 200 ms when no notification or fixture change is pending. The status tool reports a cumulative notification count. Live workers retain local models once loaded. The canvas worker overlaps model initialization with the first window query.
* Unknown states remain null. Transactions use exact bases, ordered edits and a bounded history. The schema is unchanged. Additional service envelopes distinguish no change, expired revisions, status and compact views.

## Next implementation steps

1. Verify native geometry across mixed-density displays and live resizes, owned popup windows and multiple processes. Test actual desktop Linux compositors and more toolkits. StudioDemo currently exposes a second control with menu-item semantics. It does not create a separate system menu window.
2. Reduce first canvas latency further. Replace whole-window invalidation with measured subtree updates and improve stale-frame detection during rapid geometry changes. Add cancellation during a blocked provider call. The current per-call ceiling is 15 seconds.
3. Add authenticated publisher registration, scoped capture grants, redaction masks and protected large-result handles. General live pixel fallback, Wayland portal capture and multi-client service isolation are still pending. GTK inspection does not require portal capture.
4. Keep automation, input leases, scenarios and recording out of the inspector until the permission and safety model has been validated. The supplied scenario and action examples are offline compatibility checks only.

Additional desktop architectures, real application coverage, packaging, code signing and distribution remain separate qualification work. The CI matrix runs build and contract checks on x64 and ARM64 across three OS families. A compiler pass does not qualify an interactive desktop.
