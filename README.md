# Magister

[![Inspector build and tests](https://github.com/bulyaki/Magister/actions/workflows/inspect.yml/badge.svg)](https://github.com/bulyaki/Magister/actions/workflows/inspect.yml)

Magister gives AI agents **nested JSON documents describing a desktop application’s windows and controls**. Ask for a window tree, find a button by role or label, then ask what changed after a click. It runs locally on macOS, Windows and Linux through a CLI or an MCP server.

[**Download the developer preview**](https://github.com/bulyaki/Magister/releases/tag/preview-2026-12-28) · [75-second demo (MP4)](https://github.com/bulyaki/Magister/releases/download/preview-2026-12-28/Magister-demo.mp4) · [Benchmarks and limitations](docs/Benchmarks.md#developer-preview)

[![Magister running a scripted camera drag in Spherify, with the corresponding JSON command](docs/preview.png)](https://github.com/bulyaki/Magister/releases/download/preview-2026-12-28/Magister-demo.mp4)

## Try it in five minutes

Download and extract your archive. The sample needs Python 3.13 and runs offline with the standard library. You can try it without a Rust compiler, an AI account or permission to read your screen.

| Platform | Download | From the extracted folder |
| --- | --- | --- |
| macOS, Apple silicon | [tar.gz](https://github.com/bulyaki/Magister/releases/download/preview-2026-12-28/magister-macos-arm64.tar.gz) | `python3.13 demo/preview.py` |
| Windows, x64 | [zip](https://github.com/bulyaki/Magister/releases/download/preview-2026-12-28/magister-windows-x64.zip) | `py -3.13 demo/preview.py` |
| Linux, x64 | [tar.gz](https://github.com/bulyaki/Magister/releases/download/preview-2026-12-28/magister-linux-x64.tar.gz) | `python3.13 demo/preview.py` |
| Linux, ARM64 | [tar.gz](https://github.com/bulyaki/Magister/releases/download/preview-2026-12-28/magister-linux-arm64.tar.gz) | `python3.13 demo/preview.py` |

[Checksums](https://github.com/bulyaki/Magister/releases/download/preview-2026-12-28/SHA256SUMS) · [Setup and troubleshooting](docs/Preview.md) · [Build from source](#build-from-source)

Linux builds require glibc 2.39 or later. Use a standard user session on Windows. The archives have no publisher signature or notarization. System policies may require a source build.

The [Dispatch sample](demo/preview.py) publishes a small window through the SDK. The MCP server finds its Export button. When Dispatch starts a simulated export, the server reports two edits. Look for the same button ID in the snapshot and the update. These excerpts omit other fields.

```json
{
  "role": "group",
  "name": "Monthly report",
  "children": [
    {"id": "n5", "role": "button", "key": "export", "name": "Export", "enabled": true},
    {"id": "n6", "role": "text", "name": "Ready"}
  ]
}
```

```json
{
  "from": 1, "rev": 2,
  "ops": [
    {"op": "set", "id": "n5", "fields": {"enabled": false}},
    {"op": "set", "id": "n6", "fields": {"name": "Exporting"}}
  ]
}
```

A successful run prints `PASS` and revokes the temporary read-only grant. From a source checkout, pass `--bin target/release/magister` (add `.exe` on Windows).

## How Magister sees a window

For ordinary apps, Magister reads the operating system’s accessibility tree. With screen access it can resolve missing labels using local OCR on selected regions and fall back to full-window recognition. Apps can also [publish a surface directly](sdk/README.md) for read-only inspection. The [inspection strategy](#automatic-inspection-and-the-parallel-watchdog) explains the trade-offs.

**Read-only by default.** The operator grants input and capture separately for a specific window. A scripted test can click a control, wait for its state to change, and save a screenshot or record a walkthrough. Recording is experimental. The [published Mac build passed a short recording test](#spherify-performance-acceptance-test) with stereo app audio. Treat UI text as untrusted. Your agent may forward observations to a remote model.

| Source | What Magister reads |
| --- | --- |
| macOS | AXUIElement attributes and AXObserver notifications |
| Windows | UI Automation property caches, structure and property events, with MSAA role fallback |
| Linux | AT-SPI2 over the accessibility bus on X11 or Wayland |
| PNG or JPEG | Local CPU detection with Aether v6 Nano, Tesseract OCR and geometry heuristics |
| Cooperative applications | An authenticated [local publisher](sdk/README.md) with stable keys and incremental edits |

Return values include provider evidence, coverage and explicit unknown states. A session owns its node IDs. A change can be replayed only against its exact base. Missing history requests a resync. The [reference examples](docs/reference/v0.1/examples) illustrate the wire format, including future action and scenario messages.

## Build from source

Use Rust 1.94, a platform linker and Python 3.13. On macOS install Xcode command line tools. On Windows use the MSVC toolchain. Linux builds require a C compiler (cc or CC) for the CPU detector bridge. For native Linux inspection see the system dependencies below. The provider source is embedded at build time, so rebuild after editing the platform directory.

```sh
cargo build --release --locked
python3.13 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
export MAGISTER_BIN="$PWD/target/release/magister"
export MAGISTER_PYTHON="$PWD/.venv/bin/python"
export MAGISTER_MODELS="$PWD/models"
"$MAGISTER_BIN" doctor
```

On Windows the equivalent PowerShell setup is

```powershell
cargo build --release --locked
py -3.13 -m venv .venv
$env:MAGISTER_BIN = "$PWD\target\release\magister.exe"
$env:MAGISTER_PYTHON = "$PWD\.venv\Scripts\python.exe"
$env:MAGISTER_MODELS = "$PWD\models"
& $env:MAGISTER_PYTHON -m pip install -r requirements.txt
& $env:MAGISTER_BIN doctor
```

### Try an image

The provisioning script downloads and verifies the two model files. Inspection is offline. Use only images you are authorised to share with the calling agent. OCR cannot reliably identify every secret.

```sh
python scripts/models.py
python scripts/exercise.py images
python scripts/smoke.py
"$MAGISTER_BIN" inspect-image /absolute/path/to/screen.png --out image-tree.json
```

The first exercise draws two independent images, reads them back and checks their labels and positions. The smoke client uses one of these files to test the MCP allowlist and read-only session lifecycle. For OCR without the detector use scripts/models.py --ocr-only with an empty model directory.

### Inspect a native application

Choose a running process you have permission to inspect. In a trusted terminal, replace 12345 with its PID. The following grant allows read-only accessibility inspection of that process for ten minutes. Use the same absolute grant directory in the CLI and MCP host.

```sh
export MAGISTER_GRANTS="$HOME/.magister-grants"
"$MAGISTER_BIN" grant --app Editor --pid 12345 --ttl 600
"$MAGISTER_BIN" grants
"$MAGISTER_BIN" snapshot --app Editor --out tree.json
"$MAGISTER_BIN" snapshot --app Editor --outline
"$MAGISTER_BIN" watch --app Editor --out changes.jsonl
# In another terminal with the same environment, withdraw access
"$MAGISTER_BIN" revoke --app Editor
```

A watch stream starts with a complete baseline. Subsequent lines are ordered deltas or new snapshots after a reset. Use a new log filename each time. Omit --out for stdout. A snapshot file is replaced atomically. Use --subtree ID or --outline for compact views. Use MCP to retain references across requests.

* **macOS** requires Accessibility permission for the launching application. Screen recording permission is separate. Window capture uses ScreenCaptureKit on macOS 14 or later. The native bridge ships inside the binary. Installing the matching libmagister_ax.dylib beside the executable allows reuse of the validated library on the same filesystem.
* **Windows** requires an interactive desktop at a compatible integrity level. Native reads use comtypes. The WinForms fixture uses pythonnet. Window capture defaults to GDI. For an application that ignores posted button clicks, set `MAGISTER_WINDOWS_UIA_CLICK=1` before starting Magister. This permits UI Automation actions at the exact centre of a unique enabled button, checkbox or radio button in an unmasked window. Verify the state change after each action.
* **Linux** needs a running accessibility bus and PyGObject bindings for AT-SPI2. For StudioDemo install GTK 3 and Cairo bindings. On Debian use python3-gi, gir1.2-atspi-2.0, at-spi2-core, gir1.2-gtk-3.0 and python3-gi-cairo. Use the matching system Python or create a venv with --system-site-packages. For a known X11 window, Magister uses libxcb and libxcb-composite when available (Debian packages libxcb1 and libxcb-composite0). It uses python-xlib for window discovery and as a fallback when the native bindings cannot load. On Wayland, Magister queries Sway for each window or uses GDK's monitor scale when all outputs agree. Check `transform` and `unverified_scale` before relying on pixel coordinates.

For GPU surfaces on Windows, an optional Windows Graphics Capture bridge can capture the granted HWND. Build it in a trusted output directory from an x64 Visual Studio developer prompt with a recent Windows 11 SDK installed. Keep `windows_audio.h` next to `windows_capture.cpp`.

```bat
cl /std:c++20 /EHsc /W4 /O2 /LD path\to\platform\windows_capture.cpp /Fe:windows_capture.dll /link d3d11.lib dwmapi.lib windowsapp.lib user32.lib
set "MAGISTER_WINDOWS_CAPTURE_DLL=%CD%\windows_capture.dll"
```

The DLL path is an operator setting. Use only an absolute path to a trusted build. A capture failure stops the observation. A successful capture can still contain a blank child surface, so verify the pixels that matter to the scenario.

For a GPU child surface whose gestures belong to its top-level window, set `MAGISTER_WINDOWS_PARENT_DRAG=1` before starting Magister. This routes drags to the granted window in its own client coordinates. Hit testing still checks that each point belongs to the granted process and window. Leave this unset for applications that handle drags directly in the child control.

### Manage permissions

Only the local CLI can issue, list or revoke grants. MCP tools cannot change them. Choose an alias of up to 64 ASCII letters, digits, dots, underscores or hyphens, starting with a letter or digit. StudioDemo is reserved. The lifetime is 1–86,400 seconds, default 600. Revoke an existing alias before using it again, including after expiry. Replacing a grant never revives an old session. Magister rechecks the process start time, grant and expiry on reads, including cached MCP results. Previously exported data stays with its recipient.

Keep the parent directory private and trusted. Magister creates the grant directory if absent. On Unix it requires owner-only access. On Windows use a normal desktop account and a private profile directory with restricted inherited permissions. Magister checks ownership and rejects reparse points. It does not audit every Windows access rule. Processes that can run commands as that user or edit the grant directory are trusted. Keep those capabilities separate from an untrusted agent.

Setting `MAGISTER_GRANTS` disables the legacy `MAGISTER_APP` and `MAGISTER_PID` binding and the StudioDemo fixture path. Unset it for the original fixture exercises. Only use `MAGISTER_FIXTURE` with your own isolated test data.

### Add window capture or publish UI data

To add local OCR and detection, create a fresh grant with a decimal CGWindowID, HWND or X11 client XID belonging to the approved process. For example, replace both numbers and the rectangle below with the approved window and local physical pixel coordinates.

```sh
"$MAGISTER_BIN" grant --app Editor --pid 12345 --window 56789 --mask 20,40,160,32
"$MAGISTER_BIN" snapshot --app Editor --outline
"$MAGISTER_BIN" revoke --app Editor
```

Each optional `--mask x,y,width,height` blacks out pixels before recognition and suppresses overlapping or unlocated native labels, keys and values. Masks stay at fixed positions. Recheck them when content moves. Capture requires a single visible native window with verifiable ownership, scale and matching geometry. Sensitive controls, incomplete native evidence and ambiguous windows can prevent capture. Linux requires local X11, XRes 1.2, python-xlib and Composite. General Wayland window grants are refused because the portal source cannot yet be tied to the requested window. The separate StudioDemo portal test remains available.

A cooperating app can instead expose a single surface with the [integration SDK](sdk/README.md). Use `grant --app Editor --pid 12345 --sdk /absolute/private/endpoint` for that surface alone. The SDK supports Python and a [C ABI with C++, Swift, C# and Node.js bindings](sdk/native/README.md). A publisher can send keyed edits and hide sensitive subtrees. This mode needs no screen capture. See [measured SDK latency](docs/Benchmarks.md#live-application-and-sdk-inspection).

### Automatic inspection and the parallel watchdog

A pinned snapshot and cached lookups reuse the session document after an access check. A refresh checks the authorised source again. SDK grants use the publisher alone. Native grants use the platform accessibility tree. A window grant lets the inspector escalate within that window automatically.

1. Verify the window, native controls and geometry. Keep native evidence when the controls are already labelled. Masks still require a validated capture and redaction.
2. For generic list rows such as “Row 1” or unlabelled wide buttons, recognise text in the unresolved rectangles. Magister captures the approved window and crops locally. It reuses OCR results only for matching masked pixels at the same coordinates.
3. Run full-window recognition if there are no usable native labels or candidate regions, if regional recognition finds nothing, if the region budget is exceeded, or if a requested name still cannot be found. The budget is 12 regions and 40% of the window area. Missing permissions and sensitive fields stop inspection. They never authorise broader access.

This is a heuristic. Small icons and custom canvases can still be incomplete. An agent can request a specific name with `magister_find` or inspect an explicitly authorised screenshot if local recognition leaves ambiguity. No pixels are sent to an external model. Use `magister_status.inspection` for the most recent method and cumulative inspection counts. Explicit screenshots, watchdog captures and video frames are separate.

Persistent input sessions automatically monitor window stacking in a separate process. Set `MAGISTER_WATCHDOG=visual` before starting Magister to also sample the granted window about every five seconds and on new overlaps, with a one-second minimum interval. The watchdog checks for common English warning words in masked screenshots. It reports rectangles relative to the target in desktop coordinate units, without exporting other windows' titles, pixels or text. Window bounds can include transparent or harmless floating controls. On X11 the window manager must publish its stacking order.

Read `magister_status.watchdog` for state, sample age, current overlaps, warning flag, alerts and failure counts. The monitor is advisory. A covered corner need not block an unrelated click. Per-event input checks still apply independently. A missing or unavailable monitor cannot confirm a clear desktop. Set `MAGISTER_WATCHDOG=off` to disable monitoring.

### Inspect a custom canvas

With both models installed, run `python scripts/exercise.py complex` to check a live chart, its labels and an edit. Use `large` on a desktop with room for a 1200 × 720 client. The larger test checks 24 labels, then 25 after the edit. Each forced refresh captures new pixels. The worker can reuse model results when the full raster, dimensions, mode and scale match its previous read.

For headless Linux tests, run `bash scripts/x11-session.sh python3 scripts/bench.py --load 3 large` or `bash scripts/x11-session.sh python scripts/browser.py` with the vision environment configured. The wrapper needs Xvfb, xauth and dbus-run-session. It creates a private runtime directory before starting the bus so concurrent AT-SPI launchers cannot share a socket.

On Linux X11, `python3 scripts/verify_live.py canvas_cli` checks a cold StudioDemo snapshot before and after an edit. Each must contain both a native AT-SPI window and visual labels. The disposable canvas worker uses libatspi directly when available. Persistent and Wayland sessions still require PyGObject.

For a Linux native application using the legacy environment binding, an early worker disconnect or an unavailable AT-SPI target can trigger one fresh worker during open. Magister checks the PID and process start time around the retry. The original 15-second deadline still applies. MCP reports the reason in `startupRecovery` on a recovered session. Denied access, malformed responses, timeouts, open sessions, image imports and StudioDemo portal requests do not enter this retry path.

An application can register its PID before the first accessible window exists. On an unavailable first read, the native providers allow a short wait for recently launched targets. The opening traversal reports `windowRetries` when it waited. Opening a window does not imply that the renderer has finished publishing its controls. Request a snapshot with `refresh=true` for a new traversal. Linux applications reporting the Chromium AT-SPI toolkit report `polling` and use synchronous reads. On Windows, Chromium windows can use UI Automation notifications again.

Run `python scripts/browser.py --launch` to open an isolated Chrome profile at process launch (on Mac, at application registration). Add `--navigate` to replace the initial document after open. Use `--early` instead of `--launch` to wait for the first renderer. On headless Linux, prefix the command with `bash scripts/x11-session.sh`.

For a [Chromium stability check](docs/Benchmarks.md#repeated-chromium-edits), use `python scripts/browser.py --launch --navigate --runs 3 --edits 8`. Each run creates a fresh profile. The page renames a button on each edit and moves it after the first edit. The test checks 66 control identities, updated bounds, subtree reads and change replay, and reports how many edits required a full resync.

Add `--renderer-loss` to [test a single recovery](docs/Benchmarks.md#chromium-renderer-loss-and-recovery), or run `python scripts/browser.py --launch --navigate --renderer-loss 15 --edits 8` to [repeat it within one session](docs/Benchmarks.md#repeated-renderer-loss-in-one-session). The harness deliberately crashes the disposable page's renderer and explicitly reloads it through a private browser pipe. Each cycle checks that all retired IDs stay absent, verifies fresh control IDs and performs the requested edits. Once the starting revision expires, the harness also verifies recovery from a full resync.

To check a physical Linux GPU, run `python3 scripts/browser.py --gpu` from an active graphical session with Chromium installed. Set `MAGISTER_BROWSER` for a different Chromium executable. This test uses a temporary browser profile, WebGL2 framebuffer readback and an AT-SPI edit. It requires a matching bound Intel, AMD or NVIDIA PCI display driver. Software rendering, virtual renderers and systems without that PCI evidence do not qualify. This checks browser rendering and accessibility. Inference uses the CPU.

On a noninteractive capture path, run `python scripts/bench.py complex large` or add `--load 3` to run three CPU competitors for the duration of the test. Avoid benchmarking on an interactive Wayland desktop. Each mode launches 30 cold sessions and one warm session, which can prompt separately.

On Wayland, use a running [ScreenCast portal](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.ScreenCast.html), PipeWire and GStreamer. Debian packages include xdg-desktop-portal, a desktop-specific backend, pipewire, wireplumber, gir1.2-gstreamer-1.0, gir1.2-gst-plugins-base-1.0, gstreamer1.0-plugins-base and gstreamer1.0-pipewire. Check `magister doctor` for `portalWindow`. Select **only the StudioDemo window** when prompted. Cancel if it is absent. StudioDemo paints two small random colour strips at opposite corners. Magister checks both before sending any crop to the models. This identifies the test surface inside a decorated or padded window stream. It checks the interiors of all 16 colour blocks at quarter-step stream scales. The returned scale maps logical units to captured pixels. It can differ from the desktop setting. General Wayland application capture remains disabled. A desktop with only monitor sharing returns `PORTAL_SOURCE_UNSUPPORTED`. See [qualification limits](PROGRESS.md) for the isolated Sway test.

Run `python scripts/accuracy.py` with the vision environment and models configured to measure detector, localized OCR and labelled-button precision and recall. See [measurements and limitations](docs/Benchmarks.md) for the 512 and 640 pixel results.

For [real application checks](docs/Benchmarks.md#real-application-accuracy), use `python scripts/verify_live.py application extra` and `python scripts/browser.py` in a dedicated English desktop session. On Linux, `python scripts/app_ocr.py` scores test content in Mousepad and Zenity at 1× and 2×. It creates a private Xvfb display and temporary home, uses only the test windows and removes the images afterwards.

On a stock Wayland desktop, run `python3 scripts/verify_live.py portal_stop` to test revocation. Share only StudioDemo, wait for the message confirming capture and stop sharing in the desktop indicator. On Plasma 6.3, right-click the red dot in the system tray and choose **End**. The next portal read should fail with `PORTAL_CLOSED` and retire the session, including its cache. Open a new session to request another grant.

On Linux and macOS, the CLI can use the installed ONNX Runtime C library directly. With the pinned runtime on Linux and at most four CPUs in the affinity mask, the detector uses one thread and limits large live inputs to a 512-pixel long edge. This can change inferred boxes and small-control recall. The detector resize leaves OCR at the original logical resolution. The Python runtime path remains available when the matching shared library is absent.

On Linux, single-use canvas inspection can initialize the Tesseract 5 C API from the installed tesserocr extension while the capture thread imports Pillow. Wheels that hide the C symbols use the regular Python binding. Both paths verify the same English model. OCR can group up to four aligned lines into a single inferred caption while preserving the line text and boxes as children. It rejects joins across visible separators. Ambiguous continuations can remain split.

For Linux cold-start experiments, set `MAGISTER_TESSERACT_LIBRARY` to the absolute path of a trusted [LSTM-only Tesseract 5.5.4 build](docs/Benchmarks.md#building-the-optional-linux-ocr-library). This loads native code into the worker. Only the operator should set this variable. Check `models.snapshotOcr` in `magister doctor`. Invalid overrides fail the canvas read with `OCR_LIBRARY_UNAVAILABLE`. Unset the variable to restore automatic selection. MCP and imported images continue to use tesserocr.

On ARM64 Linux CPUs with `asimddp`, an [optional dot-product patch](docs/Benchmarks.md#optional-arm64-dot-products) reduced median recognition CPU time by 20.7% in the measured workload. On the four-vCPU test guest, the [opt-in foreground launcher](docs/Benchmarks.md#linux-foreground-launcher) combined this build with Linux scheduling and glibc allocation settings. All 90 cold launches finished below 500 ms with four CPU competitors. The ordinary launch passed 80/90 with the same OCR build. The foreground configuration needs permission to run at nice −10 and gives snapshots a larger CPU share under contention.

## Run an automation scenario

Use a disposable project and a single visible foreground window. Check the process and window IDs, grant only the capabilities needed, then run the test. The [example tour](examples/spherify-tour.json) starts at the English Spherify Home screen, visits Separation Workflow and returns Home. It requires an unmodified foreground app with the expected labels. It uses no Spherify server, SDK or private project APIs.

```sh
export MAGISTER_GRANTS="$HOME/.magister-grants"
export MAGISTER_FFMPEG="$(command -v ffmpeg)"
# Replace the two example IDs with the verified PID and decimal window ID.
"$MAGISTER_BIN" grant --app SpherifyLab --pid 12345 --window 56789 --ttl 300 \
  --pointer --output "$HOME/MagisterTake" --record
"$MAGISTER_BIN" screenshot --app SpherifyLab --name check.png
"$MAGISTER_BIN" run --app SpherifyLab examples/spherify-tour.json
"$MAGISTER_BIN" revoke --app SpherifyLab
```

Use a new, private output directory for each take. `--output` permits PNG export and `--record` adds silent video. The directory must have an existing parent. Only new basenames are accepted, with an ASCII letter or digit followed by up to 95 letters, digits, underscores or hyphens and a lowercase extension. Images, SDK sessions and old grants cannot dispatch input or save media. Add `--keyboard` only for trusted test data. It cannot be combined with masks. A pointer or keyboard grant can change real application state. Keep the app in front, use no private data and revoke the alias from a separate terminal to stop further authorized operations.

A scenario file contains `steps` and optional `name` and `app`. An app in the file must match the CLI alias. This executable format is separate from the offline design-kit profiles. No shell commands, loops or implicit input retries are supported. Up to 128 steps can run with a ten-minute time budget. A failed step stops the run. The JSON report includes completed steps, observed revisions, timings and a zero-based failure index. Earlier actions and completed files persist. An unfinished recording is discarded.

| Operation | Fields |
| --- | --- |
| `move`, `click`, `drag`, `scroll` | Provide either a unique `target` selector or a window-local physical pixel `point` such as `[230,140]`. Drag needs `to`. Scroll needs a signed nonzero `delta` up to 100 lines. Optional `durationMs` controls movement, up to 10000 for a drag and 3000 for other operations. |
| `type`, `key` | Supply `text` of 1–256 printable characters or a single `key` such as `escape`, `tab`, `enter`, `space`, `backspace`, `delete`, the four arrow names, `home`, `end`, `pageup` or `pagedown`. |
| `wait`, `assert` | Supply `target`, optional `expect` such as `{"enabled":true}` or `{"exists":false}` and optional `timeoutMs`. Wait defaults to 2500 ms and assert checks once by default. |
| `cue` | Optional `label` and `holdMs` up to 60000. A cue pauses the scenario. It does not generate narration. |
| `screenshot`, `recordStart`, `recordStop` | Supply a new `name` for PNG or MP4. Start accepts `fps` from 1 to 60, default 10. Stop takes no arguments. Pair starts and stops in CLI files. |

Targets use exact selector fields such as `{"name":"Export","role":"button"}`. Confirm visible effects with a subsequent wait or assertion. A successful dispatch only confirms that Magister sent an event. For input, macOS uses PID-directed AppKit/Quartz events, Windows uses window messages and Linux uses X11 SendEvent. Some toolkits ignore directed events. Wayland input is unsupported. In the portable silent recorder, the pointer follows Magister’s events independently of the physical mouse.

The portable silent recorder needs FFmpeg with libx264. The encoder holds previous frames when capture is slower than the configured frame rate. Check `samples` for fresh window captures and `frames` for encoded frames. See the [measured Spherify tour](docs/Benchmarks.md#spherify-window-automation). To exercise real events on a Mac test desktop with Accessibility, Screen Recording and event posting allowed, run `python scripts/verify_input_mac.py`. This launches and closes its own test window.

On macOS 15 or later, use an unmasked window grant with `--record` and request `"fps": 60` for native ScreenCaptureKit and H.264 recording. To include 48 kHz stereo AAC, add `--record-app-audio` when issuing the grant. Other windows of the same application can contribute sound. The native path excludes the microphone, child windows and cursor overlays. It runs for application audio at any rate and for unmasked silent captures above 30 fps. Existing silent grants stay silent. Revoking the grant discards the unpublished take.

The Mac writer shares the host clock with audio. It holds the previous picture when the source idles. The stop report distinguishes delivered images (`sourceFrames`), images used (`samples`), reused pictures (`heldFrames`) and total output (`frames`). Distinct input images may still show identical content. Frame rate depends on the source, hardware and capture backend. See [recording measurements](docs/Benchmarks.md#60-fps-recording-and-application-audio).

On Windows build 20348 or newer, the capture DLL built from this checkout supports 30 fps window recording with optional application audio. Set `MAGISTER_WINDOWS_CAPTURE_DLL` to the absolute DLL path and install FFmpeg with libx264 and AAC. Add `--record-app-audio` to a new unmasked `--record` grant and request `"fps": 30` in `recordStart`. WASAPI captures the granted process and its child processes, including sound from other windows in that process tree. Magister never switches to the desktop mix or microphone. If audio capture fails, the take is discarded. Recording stays silent without the extra grant.

### Following a live desktop application

To explicitly suppress visual recognition, set `MAGISTER_NATIVE_CONTROLS=1` before starting a new session with a window grant. Magister keeps checking the window and any masks, but uses only accessibility data for the control tree. Explicit screenshots remain available. On macOS the `checked` property reports the state of supported native toggles, including JUCE buttons reporting On or Off.

### Record a captioned Spherify tutorial

The [tutorial screenplay](scripts/spherify_tutorial.py) compares a mix in five virtual venues. It runs against an installed, unmodified Spherify with its MCP server disabled. Magister opens a disposable copy of your local project, checks live propagation, changes the Stage layout, orbits the camera, then confirms playback has paused and returns Home. Use a licensed Mac installation with the 1440 × 952 workspace, a complete local project bundle, and the build and permissions described below. Close any existing Spherify instance and leave the window in front during the run. Playback is audible.

```sh
export AGENT_BUILD_DIR="/path/to/private/work-directory"
mkdir -p "$AGENT_BUILD_DIR"
unset MAGISTER_FIXTURE
python scripts/spherify_tutorial.py "/path/to/Tea With Uncertainty.spherify"
```

Add `--quick` for a rehearsal. Set `run` to the private directory printed at startup. Load `frames/Tutorial.srt` alongside `frames/Tutorial.mp4` for timed instructions. Check `result.json`, `shutdown.json`, `movie.json` and the cue log. To verify the full take independently, use FFmpeg, FFprobe and NumPy.

```sh
python scripts/verify_recording.py "$run/frames/Tutorial.mp4" --min-seconds 219
# Optional single MP4 with selectable captions and unchanged audio and video
ffmpeg -n -i "$run/frames/Tutorial.mp4" -i "$run/frames/Tutorial.srt" \
  -map 0:v:0 -map 0:a:0 -map 1:s:0 -c copy -c:s mov_text \
  -metadata:s:s:0 language=eng -disposition:s:0 default -movflags +faststart \
  "$run/frames/Tutorial-captioned.mp4"
# Separate background window with a visible counter and optional quiet diagnostic tone
python scripts/verify_cadence_mac.py --seconds 30 --audio
```

### Spherify performance acceptance test

**macOS recording passed on Apple silicon.** In one run with `--record --one-rotation`, the [downloadable preview](https://github.com/bulyaki/Magister/releases/tag/preview-2026-12-28) opened a recent project in Spherify, started playback and rotated the 3D view for 10.15 seconds. The test verified camera motion and playback progress with Spherify’s own MCP server disabled. All 472 video frames and the stereo app audio decoded successfully. Spherify exited normally. [Test details and limits](docs/Benchmarks.md#macos-recording-on-the-published-build)

The [Mac test driver](scripts/spherify_performance.py) launches the installed Spherify in an isolated home, copies a local project into it and seeds that copy as the recent project. It copies the local plug-in registry so that previously quarantined plug-ins stay excluded. The test profile also excludes the system Massive VST3 because its scanner crashed on shutdown with Massive 1.7.0. The original registry is never written.

The driver grants pointer and screenshot access to the new window only. Magister reads the title with OCR, opens the recent item, starts playback, selects Stage and maximises the 3D viewport. The driver checks preset states, camera movement and transport progress until playback stops. It revokes the grant and closes its own process. All interactions use Magister. Spherify’s MCP server stays disabled.

Use the default English layout at 1440 × 952 captured pixels, with live acoustic propagation enabled by the Spherify licence. Close any existing Spherify instance first. Leave the window in the foreground. The fixture is a 252.88-second project named `Tea With Uncertainty.spherify` with copied stems, the default layout and simulation initially off. The audio and project are local and are not distributed here.

```sh
export AGENT_BUILD_DIR="$(mktemp -d)"
python scripts/spherify_performance.py "/path/to/Tea With Uncertainty.spherify"
```

The driver uses one automatic inspection session with visual monitoring. It saves refresh times and watchdog counters in `inspection.json`, along with screenshots and JSON evidence and prints the new run directory under `AGENT_BUILD_DIR`. Its bounded Python loop coordinates short Magister scenarios. It refreshes a stale observation only when the report confirms no step ran. Process launch and grant management stay with the local operator.

On Windows use the [Windows driver](scripts/spherify_windows.py) on a 100% scale interactive desktop. Close any existing Spherify instance, disable its MCP server, and use a local copy of the project with FLAC stems. Configure the capture DLL as above and set `AGENT_BUILD_DIR` to a private writable directory. The driver backs up the user settings there, temporarily seeds the recent list with a disposable project copy, and restores the settings after the run. It enables UI Automation clicks and window-directed camera controls only for the test processes. The driver sets `MAGISTER_WINDOWS_ORBIT=1` together with `MAGISTER_WINDOWS_PARENT_DRAG=1` to send short consecutive drags along the camera path. Use this only for relative camera movement. A recorded short run checks the decoded viewport throughout the rotation and checks for stereo sound when requested.

```bat
python scripts\spherify_windows.py "C:\path\to\Spherify.exe" "D:\projects\Tea With Uncertainty.spherify"
```

Add `--one-rotation` on either platform to finish after a single ten-second Small Room drag. This mode verifies camera motion and playback progress and sets `naturalStop` to false. Omit it for the full song. Add `--record` for experimental window capture. The Windows driver requests 30 fps. Use `--record --record-app-audio --one-rotation` on Windows to include app audio in the short test. The source macOS driver requests 60 fps with app audio when given `--record` on macOS 15 or later. The performance result in `result.json` covers control and playback only. The Windows driver also writes `shutdown.json` and requires a normal close, exit code zero and restored settings. A forced termination fails the run. A successful recording also requires a published `frames/Performance.mp4`. See [current results](PROGRESS.md#current-milestone).

## MCP over stdio

Register Magister in Codex with the same trusted local paths used by your terminal. The Codex host needs access to this installation and the grant directory. Keep the executable and dependencies under operator control.

```sh
codex mcp add magister --env "MAGISTER_PYTHON=$MAGISTER_PYTHON" \
  --env "MAGISTER_MODELS=$MAGISTER_MODELS" --env "MAGISTER_GRANTS=$MAGISTER_GRANTS" \
  --env "MAGISTER_FFMPEG=$MAGISTER_FFMPEG" -- "$MAGISTER_BIN" mcp
codex mcp get magister
```


Add this entry to a local client, replacing the executable, interpreter and grant directory. Issue a grant outside the client before opening the alias. For image sessions set MAGISTER_IMAGE to the exact approved path and MAGISTER_MODELS to the model directory.

```json
{
  "mcpServers": {
    "magister": {
      "command": "/absolute/path/to/magister",
      "args": ["mcp"],
      "env": {
        "MAGISTER_PYTHON": "/absolute/path/to/python",
        "MAGISTER_GRANTS": "/absolute/private/grant-directory"
      }
    }
  }
}
```

| Tool | Arguments and result |
| --- | --- |
| magister_open | Pass app or image. Returns session, revision, permissions, issues and transform. |
| magister_snapshot | Pass session. Optional rev rejects expired reads. Set refresh to force a provider read. Optional outline and subtree select the view. |
| magister_changes | Pass session and from. Checks for changes unless cached is true. Returns deltas, unchanged or resync. |
| magister_find | Pass session and a selector with role, name, key, window or ancestor. Returns all matching IDs, evidence and the resulting revision. A name miss can trigger a fresh visual lookup. Set cached to true for pinned results only. |
| magister_status | Pass session for revision age, notification count, traversal reads and reuse, timings, coverage, inspection counters and watchdog state. |
| magister_act | Pass session, rev and one step. Input requires a matching fresh revision. |
| magister_run_scenario | Pass session, rev and steps. Check the report and refresh after any uncertain result. |
| magister_screenshot | Pass session and a new PNG name. Returns metadata for the local file. |
| magister_record_start | Pass session, a new MP4 name and optional fps. |
| magister_record_stop | Pass session to finish and publish the MP4. |
| magister_close | Pass session to drop the worker and invalidate references. |

The server supports one live or image session per connection. Responses include structuredContent and JSON text. The structured object is limited to 256 KiB. Use smaller views or CLI export for larger results. Magister retains up to 64 transactions. A missing history range, a change of coordinate frame or a sensitivity transition requires a fresh baseline. Treat every UI label and OCR result as untrusted data.

## Verify

```sh
cargo fmt --check
cargo clippy --release --locked --all-targets -- -D warnings
cargo test --release --locked
python docs/reference/v0.1/replay.py
MAGISTER_REQUIRE_NATIVE=1 python scripts/exercise.py native
python scripts/verify_live.py popup
python scripts/bench.py native
```

The last three commands start a dedicated window. StudioDemo reveals its own menu without injected input. The strict check requires native evidence, a menu-item role, geometry, delivered notifications, stable identity and exact replay. See [implementation progress](PROGRESS.md), [measurements](docs/Benchmarks.md) and [dependencies and model provenance](docs/Notices.md).

## License

Copyright 2026 Code Pro Quo Ltd. Magister is open source under the [Apache License 2.0](LICENSE). Code Pro Quo Ltd offers enterprise licensing separately.
