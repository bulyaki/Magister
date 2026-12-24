# Magister 0.1 implementation progress

24 December 2026 • Code Pro Quo Ltd

## Current milestone

Cold inspection of the flat StudioDemo canvas is below 500 ms at p95 on all three tested capture paths. The read-only CLI and stdio MCP server use the same Rust store. The [measurements](docs/Benchmarks.md) include process startup and distinguish this case from complex scenes. See the [build instructions](README.md) for prerequisites.

| Release build and desktop | Canvas cold p95 | Native application check | Nodes read after one label changed |
| --- | ---: | --- | --- |
| macOS 26.7 ARM64, interactive | 307.42 ms | Calculator, 54 stable named nodes with bounds out of 67 total nodes | 2 of 3 |
| Windows x64, interactive RDP | 252.25 ms | Character Map, 19 of 28 | 1 of 3 |
| Debian 13 ARM64, X11 under Xvfb | 250.91 ms | Mousepad, 6 of 284 | 1 of 4 plus 2 rectangle checks |
| Debian 13 ARM64, Wayland under Sway | No portal capture | Mousepad, 6 of 284 | 1 of 4 plus 2 rectangle checks |

The application checks used new processes and their native APIs. Each check compared two forced reads, found a named control and retrieved its subtree. Character Map and Mousepad had some unavailable bounds. Mousepad also reported unverified scale. Counts describe the inspected trees and do not measure recall. No user document, real application pixels or input was required.

The last column is a separate StudioDemo test. A control changes its name without a publisher update. The client checks the notification, unchanged sibling, exact delta replay and equality with a forced full snapshot. AX always rechecks the window. UIA uses cached runtime IDs and refreshes the affected elements. AT-SPI2 verifies redundant ancestor bounds events before deciding which branches to read. Unknown, retired or ambiguous event sources trigger a full read. During a stream of changes the worker forces a full traversal at least once per second on the next query. The worker still assembles a full tree for Rust when a revision changes.

### Display qualification

* On two headless Sway outputs the same GTK window moved from 1× to 2× and back. Export moved from [50, 40, 210, 56] to [100, 80, 420, 112] in surface pixels and back. Its ID survived both moves. The client received resync twice. The fixture supplies GTK's live surface scale. Other AT-SPI applications currently use a flagged 1× assumption when scale is unknown.
* On macOS the fixture moved between two physical 2× display origins and back. The transform reset on both moves with stable IDs and correct local bounds. All available displays had the same scale. On Windows the interactive session exposed a single 1× output.
* Synthetic checks exercised the production AX and UIA transforms with straddling windows, negative origins, 1× and 2× displays, 120 and 144 DPI and fractional clipping. A live mixed-scale pair remains unverified on Mac and Windows. No display settings were changed.

Run these commands after the [platform setup](README.md). The application check opens a disposable system utility or Mousepad. The displays check requires two Mac screens. The final command runs on Debian with Sway, GTK 3, AT-SPI2 and Mousepad installed.

```sh
python scripts/verify_live.py geometry branch application
python scripts/verify_live.py displays  # macOS
dbus-run-session -- bash scripts/mixed-wayland.sh branch application
```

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
* The Windows provider uses UIAutomationCore directly through comtypes. PrintWindow renders directly into a top-down GDI bitmap. The worker uses per-monitor DPI awareness and keeps physical UIA rectangles in pixels. A process handle and HWND owner check guard against target replacement. Some WinForms menu items require the system accessibility role.
* Linux clears stale AT-SPI caches before traversal, omits hidden descendants, recognises both button spellings and scales window-relative coordinates. The scale in this exercise comes from StudioDemo's surface metadata.
* A forced snapshot refresh always reads the provider. The changes path coalesces reads for up to 200 ms when no notification or fixture change is pending. The status tool reports a cumulative notification count and traversal reads, reuse and optional rectangle checks. A coalesced request has no traversal. Live workers retain local models once loaded. The canvas worker overlaps model initialization with the first window query.
* Unknown states remain null. Transactions use exact bases, ordered edits and a bounded history. The schema is unchanged. Additional service envelopes distinguish no change, expired revisions, status and compact views.

## Next implementation steps

1. Complete physical mixed-DPI moves on Windows and Mac, automatic scale discovery for uncooperative Linux applications, live resizes, owned popups and multi-process application checks. Test additional desktop toolkits. StudioDemo currently exposes a second control with menu-item semantics. It does not create a separate system menu window.
2. Measure and reduce detector startup on complex canvases and first-install variance. Improve stale-frame detection during rapid geometry changes and avoid encoding unchanged branches over the private pipe. Add cancellation during a blocked provider call. The current per-call ceiling is 15 seconds.
3. Add authenticated publisher registration, scoped capture grants, redaction masks and protected large-result handles. General live pixel fallback, Wayland portal capture and multi-client service isolation are still pending. GTK inspection does not require portal capture.
4. Keep automation, input leases, scenarios and recording out of the inspector until the permission and safety model has been validated. The supplied scenario and action examples are offline compatibility checks only.

Additional interactive desktop architectures, wider application coverage, packaging, code signing and distribution remain separate qualification work. The CI matrix runs build and contract checks on x64 and ARM64 across three OS families. A compiler pass does not qualify an interactive desktop.
