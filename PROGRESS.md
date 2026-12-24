# Magister 0.1 implementation progress

24 December 2026 • Code Pro Quo Ltd

## Current milestone

Stock GNOME and KDE window sharing passed in nested Debian 13 Wayland sessions. Both checks used a human selection in the desktop picker. See [Wayland capture](#wayland-capture) for the exact scope. The new large canvas and Chromium tests passed on all three OS families. The [measurements](docs/Benchmarks.md) separate forced refreshes of unchanged pixels from edits that require inference.

With three CPU competitors on four virtual CPUs, the large unchanged refresh fell from 463.53 to 17.71 ms p95. Changed frames took 220.01 ms p95. Large cold starts missed 500 ms p95 on the loaded VM (723.27 ms) and Mac (512.53 ms). Windows and the VM without added load reached 383.49 and 251.27 ms. The four-thread detector remained faster at cold p95 than the two-thread trial in these runs.

### Larger interfaces and multiple processes

StudioDemo now draws a 1200 × 720 client with 24 labelled controls, a chart and a progress track. An edit adds Project JSON. The live tests compared every OCR label before and after, checked stable IDs and replayed the delta exactly. All three platform paths passed. The original worker sometimes read the bars as a word and returned a resync on this edit. Low-confidence solid multicolour columns on a common baseline are now filtered. An unnamed container can retain its previous bounds when unique descendant labels, overlap and an unchanged crop agree. Coverage remains partial.

A separate test launches Chrome or Chromium with an empty temporary profile and a local page with 66 buttons. It requires a separate renderer and looks up the browser PID through native accessibility. A local resource appearing on disk triggers a DOM rename. The renamed button and its sibling retained their IDs, subtree lookup succeeded and the returned changes replayed exactly. Application capture was disabled.

| Environment | Provider | Tree nodes | Reported limits |
| --- | --- | ---: | --- |
| Chrome on macOS | AX | 86 | Some bounds unavailable |
| Chrome on Windows | UIA | 258 | Foreign subtree excluded |
| Chromium on Linux X11 | AT-SPI2 | 79 | None reported |
| Chromium on GNOME Wayland | AT-SPI2 | 83 | Some bounds unavailable |
| Chromium on KDE Wayland | AT-SPI2 | 79 | None reported |

The browser exposed renderer content through its own accessible tree. Magister did not grant access to arbitrary child PIDs. Node counts include browser UI and do not measure recall.

### Previous complex canvas and native results

Cold complex canvas inspection met the 500 ms p95 goal on four tested paths. [Benchmarks](docs/Benchmarks.md) include startup, live pixels, both local models and shutdown. Each row covers 30 CLI launches. The timed Wayland row used a private compositor and a modified test backend. A separate run under load exceeded the budget.

| Desktop | Complex cold p95 | Stable named controls with bounds / total nodes | Nodes read after one label changed |
| --- | ---: | --- | --- |
| macOS 26.7 ARM64 | 420.36 ms | Calculator 54/67, Grapher 5/27 | 2 of 3 |
| Windows x64, interactive RDP | 378.13 ms | Character Map 19/28, IExpress 20/39 | 1 of 3 |
| Debian 13 ARM64, Xvfb | 360.47 ms | Mousepad 6/284, Zenity 7/17 | 1 of 4 plus 2 rectangle checks |
| Debian 13 ARM64, Sway | 274.85 ms | Mousepad 6/284, Zenity 7/17 | 1 of 4 plus 2 rectangle checks |

Each application check launched a separate process, compared two forced native reads, found a named control and retrieved its subtree. Character Map and Mousepad had some unavailable bounds. Counts describe the inspected trees and do not measure recall. No user document, application pixels outside StudioDemo or injected input was required.

The popup test bound a PID without publisher metadata. It opened and closed an AppKit child panel, WinForms owned form and GTK transient window twice each. The inspector preserved the main control, returned one copy of the dialog button in a separate space, sent resync on each transition, rejected the closed ID and assigned a fresh ID on reopening. Windows now separates owned windows even if UI Automation also nests them under the main root. The GTK check passed under X11 and across two different Wayland output scales.

The last column is a separate StudioDemo test. A control changes its name without a publisher update. The client checks the notification, unchanged sibling, exact delta replay and equality with a forced full snapshot. AX always rechecks the window. UIA uses cached runtime IDs and refreshes the affected elements. AT-SPI2 verifies redundant ancestor bounds events before deciding which branches to read. Unknown, retired or ambiguous event sources trigger a full read. During a stream of changes the worker forces a full traversal at least once per second on the next query. The worker still assembles a full tree for Rust when a revision changes.

### Display qualification

* On two headless Sway outputs the same GTK window moved from 1× to 2× and back. Export moved from [50, 40, 210, 56] to [100, 80, 420, 112] in surface pixels and back. Its ID survived both moves. The client received resync twice. Only the PID was granted. The inspector matched Sway geometry to AT-SPI client sizes. The popup check kept the main surface at 540 pixels wide on 1× and verified the 300-unit dialog as 600 pixels wide on 2×.
* X11 compares the PID-owned client pixel dimensions against both AT-SPI axes. Weston uses GDK when all monitor scales agree. Both independently detected 2×. Ambiguous mappings, including indistinguishable same-sized windows on different Sway scales, report `unverified_scale` and assume 1×. Fractional Wayland scaling is unqualified.
* On macOS the fixture moved between two physical 2× display origins and back. The transform reset on both moves with stable IDs and correct local bounds. All available displays had the same scale. On Windows the interactive session exposed a single 1× output.
* Synthetic checks exercised the production AX and UIA transforms with straddling windows, negative origins, 1× and 2× displays, 120 and 144 DPI and fractional clipping. A live mixed-scale pair remains unverified on Mac and Windows. No display settings were changed.

### Wayland capture

The worker requests a single window through the [XDG ScreenCast portal](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.ScreenCast.html). It reuses the session grant and acquires one fresh RGB frame per query over the restricted PipeWire connection. This avoids keeping pre-edit buffers in an idle queue. The desktop path rejected monitor-only sharing. Separate checks rejected incorrect geometry and use after close. Portal callbacks now run on a private GLib context after a worker crashed while dispatching the shared context during GNOME consent. The canvas polls for paint changes and checks for session closure. The picker waits up to 150 seconds. The initial Wayland StudioDemo worker deadline is 170 seconds, with a 15-second ceiling for normal reads.

The following tests used unmodified distro portal backends and compositors nested on private virtual displays. They exercised the complex canvas at 1×. Each grant covered the initial frame, a forced identical read and a changed frame. Both returned the expected OCR labels, reused inference on the identical frame, preserved IDs and replayed the edit exactly. The client then closed the session.

* GNOME Shell 48.7 with xdg-desktop-portal-gnome 48.0 supplied an 800 × 600 backing buffer for a 540 × 290 client during diagnosis. Strict buffer equality initially rejected it.
* KWin 6.3.6 with xdg-desktop-portal-kde 6.3.5 needed OpenGL compositing for streaming. A cloned VM used Debian's generic ARM64 kernel, vgem, Mesa llvmpipe and an X11 parent with DRI3 on the primary virtual DRM device. The cloud kernel lacked a render device.

Both tests required the current StudioDemo corner colours at the expected client dimensions. A missing or mismatched mark blocks analysis. A separate test checks offsets, padded stride, 1× and 2×, an incorrect token and damage at the far corner. These marks are specific to this fixture and provide no OS authentication. The two stock runs preceded the final checks for absent or malformed marks and the restoration of four detector threads. They did not exercise physical GPUs, fractional scale, interactive cancellation, revocation or a live wrong-window selection.

The integration script starts a private session bus, PipeWire, WirePlumber, portal and single headless Sway output. Only this test mode requests that output. The worker requires exactly one visible PID-owned fixture window filling it and checks scope before and after acquisition. The GPU-less VM's stock xdg-desktop-portal-wlr could not negotiate DMA-BUF. A test-local 0.7.1 build used screencopy v2, shared memory and unconditional frame copies for static scenes. This backend is neither installed globally nor shipped. Both live canvas modes passed capture, OCR, the edit and exact replay. No interactive chooser delay is included.

### Reproduce

After [platform setup](README.md), use disposable desktops for the application checks. Linux requires Mousepad and Zenity for the real applications. The display check requires two Mac screens. The last two commands require Sway. The portal script expects Debian service paths and a compatible wlr backend. Set `MAGISTER_WLR_PORTAL` to its binary if needed.

```sh
python scripts/verify_live.py geometry branch application extra popup
python scripts/browser.py  # Chrome or Chromium, override with MAGISTER_BROWSER
python scripts/exercise.py large  # allow room for the client and window frame
python3 scripts/verify_live.py portal_bounds  # Linux with PyGObject
python3 scripts/exercise.py complex  # in each stock Wayland session, share only StudioDemo
python scripts/verify_live.py displays  # macOS
dbus-run-session -- bash scripts/mixed-wayland.sh branch application extra popup
bash scripts/portal-wayland.sh python3 scripts/exercise.py canvas complex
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
* Linux clears stale AT-SPI caches before traversal, omits hidden descendants, recognises both button spellings and scales window-relative coordinates. Native scale discovery is independent of StudioDemo. The status transform identifies the scale source.
* A forced snapshot refresh always reads the provider. The changes path coalesces reads for up to 200 ms when no notification or fixture change is pending. The status tool reports a cumulative notification count and traversal reads, reuse and optional rectangle checks. A coalesced request has no traversal. Live workers retain local models once loaded. The canvas worker overlaps both model loads with the first window query. It tracks identities through nested detections to avoid spurious revisions.
* Unknown states remain null. Transactions use exact bases, ordered edits and a bounded history. The schema is unchanged. Additional service envelopes distinguish no change, expired revisions, status and compact views.

## Next implementation steps

1. Test interactive denial, external revocation, wrong-window selection, fractional scaling and physical GPU paths on GNOME and KDE. Test physical mixed-DPI moves on Windows and Mac, resizes, system menus and renderer replacement.
2. Reduce cold tail latency under CPU contention and measure first installation and concurrent clients. Improve stale-frame detection during geometry changes and avoid encoding unchanged branches over the private pipe. Add cancellation during blocked provider calls.
3. Add authenticated publisher registration, scoped capture grants, redaction masks and protected large-result handles. General live pixel fallback and multi-client service isolation are still pending.
4. Keep automation, input leases, scenarios and recording out of the inspector until the permission and safety model has been validated. The supplied scenario and action examples are offline compatibility checks only.

Additional interactive desktop architectures, wider application coverage, packaging, code signing and distribution remain separate qualification work. The CI matrix runs build and contract checks on x64 and ARM64 across three OS families. A compiler pass does not qualify an interactive desktop.
