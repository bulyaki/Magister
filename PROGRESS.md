# Magister implementation progress

1 January 2027 • Code Pro Quo Ltd

## Current milestone

**60 fps recording and a captioned Spherify lesson.** The macOS 15+ recorder uses a single-window ScreenCaptureKit stream with a constant-rate H.264 timeline and separately granted 48 kHz stereo AAC. It reports held frames and capture counts. The Windows implementation adds a process-tree loopback option to window capture. Linux recording remains silent.

The [full tutorial](README.md#record-a-captioned-spherify-tutorial) passed all 22 cues and 94 steps on Spherify 1.8.19 after a shorter rehearsal. Magister drove the unmodified desktop application using an isolated copy of a five-stem project. The 220.133 s movie had 13,208 decoded frames at 1440 × 952, 60 in every complete second, no held output frames and no audio packet gaps. Both seven-second orbits showed motion and all 22 captions survived a subtitle round trip. See the [measurements and limits](docs/Benchmarks.md#60-fps-recording-and-application-audio).

Spherify exited normally with its MCP server disabled. At the host’s 192 kHz rate, Symphony Concert Hall reported offline rendering only. The revised lesson checks live propagation in five supported environments. During a pause, a busy accessibility server could interrupt capture. Magister now retries a timed-out window-list query within the existing three-attempt limit and requires a complete, trusted result. Denials still discard the take.

A separate moving counter verified 60 fresh images in every complete second of a 60.13 s silent take and a 30.10 s application-audio take. The silent MP4 contained no audio stream. The other contained the 997 Hz test signal in both channels. All 16 local grant and capture checks passed, as did formatting, Clippy and Clang static analysis of the Mac bridge and counter fixture.

**Remaining work.** Qualify 60 fps with real Windows and Linux workloads, add application audio on Linux, and measure high-rate masked capture separately. The downloadable December preview predates these changes.

## December developer preview

The [developer preview](docs/Preview.md) packages the CLI, MCP server and a local, read-only example. All four archives passed the example, including Linux x64 under emulation. See the [latest timings and recording limitations](docs/Benchmarks.md#developer-preview). A successful recording on one build is evidence for that run only.

## Earlier acceptance runs

**The [automatic inspection and watchdog](README.md#automatic-inspection-and-the-parallel-watchdog) completed the [Spherify performance test](README.md#spherify-performance-acceptance-test) with a full recording.** On macOS ARM64, Spherify 1.8.14 opened an isolated copy of a five-stem recent project with its MCP server disabled. Magister used one inspection session from startup to natural stop, with a separate recorder. All 176 steps passed across 26 intervals and 14 venues. Changes averaged 9.54 seconds apart. Playback stopped after 252.43 seconds from the first playing observation. The 254.03-second MP4 decoded in full with 7,300 H.264 frames at 1440 × 952 and non-silent stereo AAC at 48 kHz.

| Measurement on this Mac | Previous manual strategy | Automatic inspection |
| --- | ---: | ---: |
| Median Stage refresh, 20 alternating reads per executable on the same paused window | 137.83 ms | 48.41 ms |
| Main inspector screenshots in those 20 reads | 20 | 0 |
| Median click plus confirmation across the first 24 matching preset changes, excluding deliberate delays | 409.80 ms | 200.03 ms |
| 95th percentile for those changes | 426.84 ms | 241.64 ms |

The performance used 140 native inspections, 12 regional reads with 10 OCR cache hits, and two full visual reads. This excludes explicit evidence screenshots and the independent watchdog. It made 988 stacking checks and 46 visual samples, flagged one Spherify-owned 66 × 20 overlap and reported no sampling failures. A separate foreground test verified warning recognition, panel detection and recovery.

The comparison uses the earlier 169-step control pass, whose recording failed. Early development runs exposed stale frames and a duplicate window title. A bounded reread handles stale observations without repeating actions, and the driver selects the title by window role. One recorded pass does not establish a long-term failure rate.

The [Windows driver](scripts/spherify_windows.py) completed the same scenario on Windows x64 with a patched Spherify 1.8.14 build and its MCP server disabled. It used losslessly converted FLAC stems, UI Automation clicks, parent-window drags and Windows Graphics Capture. All 183 steps passed across 27 intervals and 14 environments. Playback stopped naturally after 252.74 seconds. The visual watchdog reported no failures. The silent 4 fps recording decoded in full. After the close request Spherify exited normally in 568 ms and the driver restored the original settings. Linux remains unverified for this scenario.

### Previous milestone at 6c1bec8

**Codex completed all 16 steps of a [Spherify tour](examples/spherify-tour.json) on macOS ARM64.** The installed Spherify 1.8.14 ran with temporary home and preferences directories. Its source and bundle were unchanged. A Codex app-server thread loaded only Magister from a copy of the registered configuration, discovered 11 tools and called open, run_scenario and close. No Spherify MCP, app SDK or private project APIs participated. Magister found the custom workspace tabs visually and verified native buttons appearing and disappearing. The [run](docs/Benchmarks.md#spherify-window-automation) took 7.32 seconds, saved two PNGs and produced a 6.54-second silent H.264 video. A separate decode confirmed Home → Separation Workflow → Home. Capture supplied 38 fresh images for 157 output frames. The temporary grant was revoked and the test app exited normally.

**Input and media require separate operator approval.** Use [window grants and scenarios](README.md#run-an-automation-scenario). The old grant format remains read-only. The executable scenario format validates steps before dispatch, resolves selectors on refreshed observations, checks revisions and records outcomes. A denied keyboard action, a stale revision and a disabled target all stopped execution. The first Mac click reached the process without routing to its window. Preserving the AppKit window number and window-local coordinates fixed the error. The Cocoa fixture subsequently verified click, drag, typing, Escape and scrolling through visible state changes.

Mac grant tests passed 10/10. Native, masked capture, SDK and image regressions passed. Focused checks verified recording discard on revocation, assertion failure and parent death, file collision rejection and mask preservation. Windows and X11 input backends have simulated dispatch checks only. Live interaction and recording there remain unverified. No Wayland input. Recording excludes audio and holds frames when capture falls behind. Magister remains registered in local Codex, with no Spherify grant left open.

### Previous milestone at 70fd930

**Read-only inspection now works with operator-managed grants.** Use [grant, grants and revoke](README.md#manage-permissions) to authorize a running process, add one verified window with optional pre-OCR masks, or select a cooperating publisher. MCP exposes no grant management. Expiration, process exit and replacement of an alias invalidate subsequent reads, including cached results. Trust the local account and keep the registry private. A grant cannot retract data already delivered.

**31/31 expected controls retained identity across refresh in six unmodified applications.** macOS ARM64 inspected Calculator and Grapher, Windows x64 inspected Character Map and IExpress, and Debian ARM64 X11 inspected Mousepad and Zenity. These were native-only reads. Separately, the isolated test app passed native, scoped capture and SDK checks on all three platforms with the legacy fixture binding removed. Masking hid Export while Project JSON remained readable. Tests checked edit replay, incorrect publisher PID, revoked cached access and grant replacement. Grant lifecycle tests passed 6/6 on Mac and Linux, 5/5 applicable on Windows under an ordinary desktop account. The Unix mode test was skipped on Windows.

**The [integration SDK](sdk/README.md) publishes one application-defined surface.** Python and the C++ example using the C ABI passed on all three systems, including matching change replay, redaction, revocation and publisher exit. Swift, C# and Node.js bindings passed on macOS ARM64. Node uses experimental FFI. The native bridge embeds the publisher source and requires a matching installed CPython runtime. It cannot share a host's existing interpreter. Use the Python module there.

Across [50 SDK edits to 1,000 controls](docs/Benchmarks.md#live-application-and-sdk-inspection) per host, median MCP changes latency was 10.22 ms on Mac, 12.01 ms on Windows and 12.57 ms on Linux. Publication took another 2.09–2.28 ms at the median. The publisher now validates individual edits before applying the batch and avoids two redundant full-tree copies on public surfaces. These figures exclude UI scheduling and cold OCR.

### Previous milestone at 3a7df13

**The optional Linux foreground configuration finished 90/90 cold inspections below 500 ms.** On the four-vCPU ARM64 guest under four CPU competitors, p50 was 168.72 ms, p95 233.23 ms and the maximum 289.44 ms. The [foreground launcher](docs/Benchmarks.md#linux-foreground-launcher) ran an additional 30/30 below budget in alternating trials and matched every ordinary result tree. It uses a higher scheduling priority and retains large allocations in the disposable process. It requires permission for nice −10. Ordinary launches with the same optional OCR library passed 80/90. The shared host delivered more CPU during the foreground series. The ordinary launch target and a guarantee under host starvation remain open.

The one-shot detector starts reading the model before importing its native bridge. Both the native and Python fallback paths consumed the original verified bytes even when the file was replaced. Three malformed models were rejected and all eight live fixture snapshots matched d098b6b.

**All 95 repeated Chromium losses recovered within eight long-lived sessions.** All 190 transitions and 510 edits replayed exactly. Each desktop also recovered from an expired revision after 15 crashes and 120 edits in a single session. The [session results](docs/Benchmarks.md#repeated-renderer-loss-in-one-session) include a separate Mac launch failure before inspection started. Reloads were explicit. Linux used X11 and AT-SPI polling.

### Previous milestone at d098b6b

**87 of 90 cold Linux inspections finished below 500 ms.** With four competitors on four virtual CPUs, pooled p50 was 334.76 ms, p95 496.73 ms and maximum 617.93 ms. All three misses occurred in the middle batch. The [optional ARM64 dot-product build](docs/Benchmarks.md#optional-arm64-dot-products) cut median recognition CPU time by 20.7% and retained the same accuracy scores. In a separate alternating comparison it missed four times against one for the unpatched library. Keep the default unchanged. Consistent sub-500 ms inspection remains open.

**The host scheduled less CPU time for the guest during misses.** Across [90 matched intervals](docs/Benchmarks.md#host-scheduling), median VM execution fell from 3.69 to 3.31 cores while demand stayed near four. The performance-core share fell from 93.8% to 82.8%. The benchmark now logs guest CPU pressure and UTC start times alongside monotonic durations. No host scheduling settings changed.

**Chromium recovered in 20/20 sessions across three desktops.** After [renderer loss and explicit reload](docs/Benchmarks.md#chromium-renderer-loss-and-recovery), each session retired all 66 old control IDs, rejected a stale subtree read and recovered all controls with fresh IDs. Two Windows transitions required resync. The other 38 replayed exactly, as did 134/134 subsequent edits. Linux used X11 and AT-SPI polling. Physical Linux GPU and fresh Wayland checks remain outstanding.

### Previous milestone at 3172b1a

**Linux cold inspection still exceeds 500 ms under severe contention.** The three consecutive batches on four virtual CPUs with four competitors and LSTM-only OCR passed 72/90, down from 89/90 in the previous session. Pooled p50 was 353.10 ms, p95 863.58 ms and maximum 1,460.15 ms. Matched trials against eac3d59 had fewer misses with both OCR packages but inconsistent worst-case latency. The [full comparison](docs/Benchmarks.md#four-competitors-on-four-virtual-cpus) includes the drop in competing workload throughput during misses. The native detector now consumes the exact verified bytes. Linux overlaps verification with runtime loading and starts the detector earlier. No cached service, lower resolution or relaxed output check was used.

**Toolbar OCR now matches 84/84 with zero extras** in all six tested configurations, including the Debian package. The [dark toolbar fix](docs/Benchmarks.md#crowded-toolbar-captions) keeps low-confidence border readings only as hints for a second, corroborated crop. Four blank scenes stayed empty. Other measured accuracy scores held, including 16/16 two-column captions. Mousepad and Zenity matched all 34 seeded labels on Linux.

**Chromium replayed 425/425 edits across 24 sessions** with all 66 control identities stable, no full resyncs and no worker startup recovery. The [stability checks](docs/Benchmarks.md#repeated-chromium-edits) cover 100 consecutive edits on each desktop, launch-time navigation and repeated Metal and D3D11 rendering. Linux Chromium still polls.

Rust 1.94 release builds passed 6/6 contracts on Debian ARM64, 6/6 on macOS ARM64 and 5/5 on Windows x64. Large and complex canvas checks, PNG/JPEG import and MCP smoke tests passed on each. No physical Linux GPU or fresh interactive Wayland grant was available.

### Previous milestone at eac3d59

**Linux cold inspection reached 89/90 below 500 ms with the optional OCR library.** On the four-vCPU Debian ARM64 guest with four competing processes, the final three batches had p50 297.55 ms, p95 422.27 ms and maximum 584.87 ms. All three met the p95 target. One individual miss and slower alternating trials leave the strict target open. The disposable worker starts both models directly. The operator can [select an LSTM-only Tesseract 5.5.4 build](docs/Benchmarks.md#building-the-optional-linux-ocr-library) with `MAGISTER_TESSERACT_LIBRARY`. The installed wheel remains the default. The [full results](docs/Benchmarks.md#four-competitors-on-four-virtual-cpus) include the intermediate regressions and separate paired trials.

**Windows Chromium now uses UIA notifications again.** The provider was freeing data that belonged to the property-change event sender. A controlled callback test demonstrated the ownership error for both strings and arrays. Eight immediate launches, six with document replacement, passed with notifications after the fix and a single bounded retry for a separate transient UIA read error. See [isolation and verification](docs/Benchmarks.md#windows-chromium-notification-ownership). Linux Chromium retains its AT-SPI polling workaround.

**New toolbar tests cover 84 captions and four images of unlabelled controls.** Localized exact matches rose from 58 to 84 on macOS and extras fell from 36 to zero. Windows scored 84 with no extras. Linux scored 83 with no extras using the pinned wheel or optional library, and 83 with one extra on Debian's package. All configurations retained 16/16 two-column captions. The [toolbar report](docs/Benchmarks.md#crowded-toolbar-captions) explains the recovery limits. Mousepad and Zenity matched 34/34 seeded labels on Linux.

Rust 1.94 incremental release builds passed all local contracts (6 macOS ARM64, 6 Debian ARM64, 5 Windows x64), image and live canvas checks, MCP smoke tests and 66-control Chromium edits. Mac Metal and Windows D3D11 passed. Physical Linux GPU and fresh interactive portal checks remain unverified in this milestone.

### Previous milestone at 5e27f27

**Linux reached the pooled 500 ms p95 goal, with four individual misses.** Under four CPU competitors on the four-vCPU Debian ARM64 guest, 86/90 fresh inspections finished below 500 ms. Pooled p50 was 356.77 ms, p95 was 476.04 ms and maximum was 620.18 ms. Two of three batches exceeded 500 ms at p95. [All batches and paired comparisons](docs/Benchmarks.md#four-competitors-on-four-virtual-cpus) include the 30/30 first batch and the slower repeats. The one-shot worker now starts OCR before importing the detector executor and passes verified English model bytes directly to Tesseract. No model service or cached reply was used.

**Immediate browser startup now works on the three tested desktops.** An approved process can exist before its accessible window. The first read now waits briefly for the original target and reports window retries. Six Linux and five Windows launch-time probes passed with all 66 controls after refresh. Mac registration, first-renderer and document replacement checks passed. Windows also reproduced a native heap failure after open. Chromium widget windows now poll UIA without retaining element proxies. The [startup investigation](docs/Benchmarks.md#first-window-readiness-on-three-platforms) records the mitigation, the uncertain origin of the heap fault and the separate historical exit.

**Two-column OCR reached 16/16 exact captions on all three platforms**, up from 10 on Linux and 14 each on Mac and Windows. All 16 independent actions stayed separate. Up to four short ambiguous lines can be re-read to recover missing punctuation or improve case. Existing detector, mixed OCR and wrapped caption scores stayed unchanged with matching dependencies. The Linux real-window check matched 34/34 seeded labels. [Scope and limitations](docs/Benchmarks.md#multiline-captions-across-columns) describe the test set.

Rust 1.94 release builds passed 6/6 contracts each on Debian ARM64 and macOS ARM64 and 5/5 on Windows x64. All passed large and complex live canvases, PNG/JPEG imports, MCP image checks and Chromium edits. GTK, AX and non-Chromium UIA branch reuse passed. Mac Metal and Windows D3D11 browser checks passed. No physical Linux GPU or new interactive Wayland grant was tested.

### Previous milestone at 9a627cf

**Severe Linux contention remains above budget.** On a four-vCPU Debian ARM64 guest with four CPU competitors, 70/90 fresh 1200 × 720 inspections using the pinned OCR wheel finished below 500 ms. Pooled p50 was 384.42 ms, p95 was 613.05 ms and maximum was 1,017.62 ms. The Debian system OCR package passed 17/30. The [full measurements](docs/Benchmarks.md#four-competitors-on-four-virtual-cpus) include the previous build with both packages. Known X11 windows can now use XCB directly. The new path verified ownership before reading pixels, matched all six reference captures and preserved the eight before/after snapshots per OCR package. The data do not show consistent end-to-end latency gains.

**Fixed a reproducible Linux Chromium crash after open.** Replacing the document exposed native crashes during identity reconciliation and event processing. Chromium now reports polling and uses bus names and object paths for identity. All five controlled navigations, five early opens and one ordinary start passed with 66 controls, a replayable edit and no worker retry. GTK still used notifications and reused unchanged branches. The [startup investigation](docs/Benchmarks.md#linux-chromium-startup-recovery) distinguishes this crash from an earlier unexplained exit during open.

**Multiline OCR matched 34/34 seeded labels** across eight disposable Linux windows, up from 33/34 on the expanded set. The [two-column checks](docs/Benchmarks.md#multiline-captions-across-columns) scored 10/16 exact captions on Linux and 14/16 on Mac and Windows. All platforms kept 16/16 independent actions separate. The earlier OCR scores were unchanged with the same dependencies.

Rust 1.94 release builds passed 6/6 contracts on Debian ARM64, 6/6 on macOS ARM64 and 5/5 on Windows x64. All three passed large and complex live canvases, PNG/JPEG imports, MCP image grants and browser edits. Mac and Windows also passed GPU-rendered Chrome and controlled navigation with the normal startup delay. Immediate AX open failed once. The Windows test runner now tolerates transient file replacement during its existing polling window. Linux test cleanup rechecks a late private portal mount. No fresh interactive Wayland grant or physical Linux GPU was available in this run.

### Previous milestone at fe5b5a0

**Linux cold outliers remain open.** All 90 fresh inspections completed, 86 below 500 ms with three competing processes on four vCPUs. Pooled p50 was 294.60 ms and p95 was 480.57 ms. Four misses occurred in the first batch, maximum 1,233.42 ms. The next two batches had no misses. The [benchmark report](docs/Benchmarks.md#linux-cold-inspection-under-contention) includes previous attempts and failures. The Linux one-shot canvas worker now loads the verified English model through the installed Tesseract 5 C API when available, overlapping shared-library loading with Python startup work. No persistent model worker or early reply was introduced.

A startup trace identified a Python import race in Xlib transport discovery. The worker now initializes the import system before model threads start. All 160 instrumented large snapshots with three CPU competitors completed after the fix. A separate run captured a fatal AT-SPI bus connection error while two sessions shared a runtime socket path. The new `scripts/x11-session.sh` isolates each test session before activating D-Bus. Neither trace proves the cause of the earlier Chromium failure.

**Chromium startup recovery passed on Linux.** The host distinguishes a cleanly disconnected provider from a timeout or damaged response. It permits one fresh worker on initial disconnect or unavailable AT-SPI data for an explicitly granted native app, verifies process identity around the retry and keeps the original deadline. It never repeats portal selection. Five ordinary Chromium launches and two deliberate first-worker failures each returned all 66 controls and a replayable edit with stable IDs. The [startup checks](docs/Benchmarks.md#linux-chromium-startup-recovery) validate recovery. The cause of the earlier uninstrumented provider exit remains unknown.

**Multiline OCR improved from 26/28 to 28/28** on the [real application subset](docs/Benchmarks.md#real-application-accuracy). Both narrow Zenity headings now have a single inferred label with the original two line boxes as children. At both scales, all three platforms recovered both synthetic wrapped labels and kept both labels on opposite sides of a rule separate. Scores on the previous ten scenes and static mixed captions were unchanged.

Local release verification used Rust 1.94 on macOS ARM64, Debian ARM64 and Windows x64. Contracts passed 6/6, 6/6 and 5/5 respectively. The additional provider process test uses a Unix shell fixture. The three hosts passed complex and large canvas checks, PNG/JPEG imports, MCP image grants and browser edits. Linux also passed native, branch, popup, portal geometry and real GTK window tests. No new physical Linux GPU, live Wayland consent or distribution validation was performed.

### Previous milestone at 35317bd

**Linux cold inspection still has outliers under contention.** The last three batches completed 90/90 launches below 500 ms, with pooled p95 432.84 ms and maximum 477.34 ms. The preceding three batches on the same executable missed 11 times. Across all six, 169/180 passed and the maximum was 842.80 ms. A separate alternating comparison had one miss on the previous build and none on this build, with a slower median on this build. The [full measurements](docs/Benchmarks.md#linux-cold-inspection-under-contention) include both series and the long edit. Linux now overlaps independent X11 metadata requests and skips cyclic scans in disposable canvas workers. `scripts/bench.py` saves individual Linux wall, CPU, context-switch and page-fault measurements outside the timed operation.

**OCR false positives fell without losing correct matches** on the ten measured scenes. At both detector sizes, extra localized readings fell from 99 to 0 on macOS, 105 to 9 on Linux and 106 to 7 on Windows. The filter checks the pixels around short readings for uninterrupted borders and two-colour rings. See [accuracy results](docs/Benchmarks.md#independent-detector-and-ocr-checks) for recall and labelled-button results.

**Real application checks** matched 31/31 declared controls across six desktop applications and 66/66 buttons per browser platform, including a rename and stable IDs. One Linux Chromium launch failed during provider open with `PROVIDER_STOPPED_OR_TIMEOUT`. Three reruns passed, two with fault tracing. No cause was established. Linux OCR matched 26/28 seeded labels in [isolated Mousepad and Zenity windows](docs/Benchmarks.md#real-application-accuracy) at 1× and 2×. The same wrapped heading was emitted as two separate lines at both scales. Other window chrome remains unscored.

Incremental Rust 1.94 release builds and all five contract tests per host passed on Debian ARM64, macOS ARM64 and Windows x64. Large and complex live fixtures, offline images and MCP grant/close checks passed on all three. X11 denied scale and capture for the wrong owner and succeeded for the right one. The three-platform browser tests used ordinary Chromium plus Metal and D3D11 where available. This milestone did not repeat human Wayland grants or add a physical Linux GPU.

### Previous milestone at a6a6e54

**Linux X11 met the cold p95 goal in three consecutive runs.** With three CPU competitors on four vCPUs, 89/90 cold starts completed below 500 ms. Batch p95 was 387.73, 490.33 and 441.49 ms. The slowest start took 624.99 ms. [Measurements and method](docs/Benchmarks.md#linux-cold-inspection-under-contention) include the missed development runs. The new one-shot canvas path avoids GI and event setup by calling libatspi directly. It keeps the same native traversal and checks for sensitive content. MCP and Wayland retain GI.

Mixed 1080p captions improved from 0/96 to 91/96 on Linux and 96/96 on Mac and Windows at 640 pixels. The four-vCPU Linux live configuration uses 512 pixels and recovered 88/96. [Accuracy results](docs/Benchmarks.md#independent-detector-and-ocr-checks) separate localized OCR from labelled buttons and static images. All eight other scene scores were unchanged. Overall OCR still produces false positives.

**Linux physical GPU verification is blocked by the available hardware.** The Debian VM exposed no PCI display adapter or DRM device. The ordinary Chromium test passed with 79 AT-SPI nodes, stable IDs and an edit. The hardware probe reported WebGL unavailable and rejected the run. The Windows RTX 5090 host had its hypervisor disabled, so Ubuntu WSL2 could not start. No boot settings were changed. The Metal and D3D11 hardware probes passed again on their respective hosts. The new Linux check requires a live WebGL renderer and a corresponding bound PCI graphics driver. It tests accessibility of a GPU-rendered application. Inference remains on CPU.

### Previous milestone at 9556b6d

The [large canvas benchmark](docs/Benchmarks.md#repeated-large-canvas-measurements) now counts individual 500 ms misses. With three competing CPU processes and two batches of 30 cold launches, Windows had 60/60 below target, Mac 58/60 and Linux 52/60. Windows and Mac passed p95 twice. The four-vCPU Linux VM recorded 439.52 and 699.59 ms p95. Consistency remains open. Model startup and detection overlap, and one-shot Mac inference threads use user-initiated QoS.

A 540 × 290 StudioDemo window passed stock Wayland capture, an identical refresh, an edit, stable Export and Validate IDs, and exact delta replay on both nested desktops. The user selected the window in each picker. Mutter reported a 125% output and supplied a 1080 × 580 client at 2×. KScreen reported 150% and KWin supplied 810 × 435 at 1.5×. These were virtual displays with software rendering. The tests read compositor settings independently of the stream.

The portal transform reports pixels per logical unit in the verified client crop. The fixture paints 16 random four-unit colour blocks. The worker checks both opposite corners at a common quarter-step scale and tolerates filtering on the outermost pixel of each block. Synthetic checks include padding, edge loss, mismatched tokens and a damaged opposite corner. No permission has been added for general application pixels.

**KDE user revocation passed on the 150% desktop at `50e9203`.** After a fresh user grant, capture and replay, the user ended sharing through the red tray indicator while StudioDemo remained open. The next cached snapshot returned `PORTAL_CLOSED`. Cached changes, find, status and a forced fresh snapshot then returned `SESSION_CLOSED`. The retry used an extended wait for the human step. The earlier GNOME stop test is recorded below.

Two earlier attempts exposed separate issues. The first KDE tray lacked a working status notifier watcher. Stopping just the backend left the public portal alive and cached reads continued. The worker now monitors the desktop backend owner too. The second attempt timed out before a user stop. Isolated Sway tests stopped the backend and public portal separately and passed the same cached and fresh rejection checks. Repeating backend loss specifically on KDE remains open.

The new [accuracy measurements](docs/Benchmarks.md#independent-detector-and-ocr-checks) cover ten synthetic scenes and 264 controls at each of two detector resolutions on each OS. At 640 pixels the detector matched 240/264 controls on each platform, but correctly labelled button recall was only 49–55%. Mixed-size text at 1080p remains a major gap.

### Previous milestone at b02d703

GNOME revocation, fractional Sway coordinates and capture, physical mixed-density Mac displays and hardware-backed browser tests passed. See [Benchmarks](docs/Benchmarks.md) for large-canvas latency under three CPU competitors.

The 1200 × 720 cold p95 was 386.97 ms on Windows and 411.75 ms on the Mac. In the four-vCPU Linux guest it ranged from 480.09 to 1047.52 ms across two integrated runs. The Linux repeat met 500 ms with one 1142 ms outlier. The target remains sensitive to host contention.

The CLI omits frame hashes and visual history on single snapshots. Linux validates a supplied XID's PID and requests only the X11 extensions needed for capture. The pinned Linux and macOS ONNX Runtime wheels provide the C library used by the new detector bridge. On Linux with four or fewer CPUs, large live inputs use a 512-pixel detector long edge and a single detector thread. OCR remains independent of that resize. All three systems passed the 24/25-label check. Smaller controls outside this fixture need further evaluation.

### Grant lifetime

A new GNOME Shell 48.7 test used a real user grant in the nested Debian desktop. The user stopped sharing from the GNOME indicator while StudioDemo remained open. The next cached snapshot returned `PORTAL_CLOSED`. The server discarded the worker and revision store. Cached changes, find, status and a forced read all returned `SESSION_CLOSED`. No second picker appeared. The isolated Sway test also passed when its parent script stopped the private XDG portal service. These are separate failure paths. KDE user revocation and revocation during an in-flight frame remain unverified.

The worker watches Session.Closed, portal owner changes and bus disconnection. MCP requests that can expose cached portal content check that worker before returning a result. Capture checks the grant after waiting for a frame and again after inference. This cannot recall previously delivered data.

### Graphics hardware

Chrome WebGL2 reported ANGLE Metal on an Apple M4 Pro and ANGLE D3D11 on a GeForce RTX 5090 in the Windows remote session. The local page cleared its framebuffer red and then green. Its DOM edit required successful readback of both colours. AX and UIA each found the edit, kept both IDs stable and returned replayable changes. AX reported some missing bounds. UIA excluded a foreign subtree. These tests exercise GPU-rendered applications through accessibility. Magister inference stays on CPU. The Linux guests lack a physical GPU, and WSL2 on the Windows host reported that its hypervisor was unavailable. No host settings were changed.

### Previous portal and large interface milestone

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

* The same GTK window moved across four headless Sway outputs from 1× to 2×, 1.25×, 1.5× and back to 1×. Export kept its ID through all four resyncs. At 125% its rectangle was [62, 50, 263, 70] after rounding the shared edges. At 150% it was [75, 60, 315, 84]. Only the PID was granted. The inspector matched Sway geometry to AT-SPI client sizes. The popup check kept the main surface at 540 pixels wide on 1× and verified the 300-unit dialog as 600 pixels wide on 2×.
* X11 compares the PID-owned client pixel dimensions against both AT-SPI axes. Weston uses GDK when all monitor scales agree. Both independently detected 2×. Ambiguous mappings, including indistinguishable same-sized windows on different Sway scales, report `unverified_scale` and assume 1×. The private Sway portal also captured the large canvas at 1500 × 900 (125%) and complex canvas at 810 × 435 (150%). Both passed label, forced refresh, edit and replay checks. Fractional window streams in GNOME and KDE remain unverified. The current corner check requires an integer pixel scale.
* On macOS a physical 1× to 2× to 1× round trip passed for native AX and the complex ScreenCaptureKit canvas. Both resynced twice. The native ID survived and the canvas changed from 540 × 290 to 1080 × 580 and back with the expected OCR labels. On Windows the interactive session exposed a single 1× output.
* Synthetic checks exercised the production AX and UIA transforms with straddling windows, negative origins, 1× and 2× displays, 120 and 144 DPI and fractional clipping. A live mixed-scale pair remains unverified on Windows. No display settings were changed.

### Wayland capture

The worker requests a single window through the [XDG ScreenCast portal](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.ScreenCast.html). It reuses the session grant and acquires one fresh RGB frame per query over the restricted PipeWire connection. This avoids keeping pre-edit buffers in an idle queue. The desktop path rejected monitor-only sharing. Separate checks rejected incorrect geometry and use after close. Portal callbacks now run on a private GLib context after a worker crashed while dispatching the shared context during GNOME consent. The canvas polls for paint changes and checks for session closure. The picker waits up to 150 seconds. The initial Wayland StudioDemo worker deadline is 170 seconds, with a 15-second ceiling for normal reads.

The following tests used unmodified distro portal backends and compositors nested on private virtual displays. They exercised the complex canvas at 1×. Each grant covered the initial frame, a forced identical read and a changed frame. Both returned the expected OCR labels, reused inference on the identical frame, preserved IDs and replayed the edit exactly. The client then closed the session.

* GNOME Shell 48.7 with xdg-desktop-portal-gnome 48.0 supplied an 800 × 600 backing buffer for a 540 × 290 client during diagnosis. Strict buffer equality initially rejected it.
* KWin 6.3.6 with xdg-desktop-portal-kde 6.3.5 needed OpenGL compositing for streaming. A cloned VM used Debian's generic ARM64 kernel, vgem, Mesa llvmpipe and an X11 parent with DRI3 on the primary virtual DRM device. The cloud kernel lacked a render device.

Both tests required the current StudioDemo corner colours at the expected client dimensions. A missing or mismatched mark blocks analysis. A separate test checks offsets, padded stride, quarter steps from 1× to 2×, an incorrect token and damage at the far corner. These marks are specific to this fixture and provide no OS authentication. The two stock runs preceded the final checks for absent or malformed marks and the restoration of four detector threads. They did not exercise physical GPUs, fractional scale, interactive cancellation, revocation or a live wrong-window selection.

The integration script starts a private session bus, PipeWire, WirePlumber, portal and single headless Sway output. Only this test mode requests that output. The worker requires exactly one visible PID-owned fixture window filling it and checks scope before and after acquisition. The GPU-less VM's stock xdg-desktop-portal-wlr could not negotiate DMA-BUF. A test-local 0.7.1 build used screencopy v2, shared memory and unconditional frame copies for static scenes. This backend is neither installed globally nor shipped. Both live canvas modes passed capture, OCR, the edit and exact replay. No interactive chooser delay is included.

### Reproduce

After [platform setup](README.md), use disposable desktops for the application checks. Linux requires Mousepad and Zenity for the real applications. The display check requires two Mac screens. The mixed and private portal scripts require Sway. The portal script expects Debian service paths and a compatible wlr backend. Set `MAGISTER_WLR_PORTAL` to its binary if needed.

```sh
python scripts/verify_live.py geometry branch application extra popup
python scripts/browser.py  # Chrome or Chromium, override with MAGISTER_BROWSER
python scripts/browser.py --launch  # open before waiting for the first renderer
python scripts/browser.py --launch --navigate  # open early and replace the document
python scripts/browser.py --navigate  # replace the document after opening a session
bash scripts/x11-session.sh python scripts/browser.py --early  # Linux first renderer
bash scripts/x11-session.sh python3 scripts/bench.py --load 4 large  # four CPU competitors
python scripts/app_ocr.py  # isolated Mousepad and Zenity windows at both scales
python scripts/exercise.py large  # allow room for the client and window frame
python3 scripts/verify_live.py canvas_cli  # Linux X11, GTK launcher and vision worker
python3 scripts/verify_live.py portal_bounds  # Linux with PyGObject
python3 scripts/exercise.py complex  # in each stock Wayland session, share only StudioDemo
python scripts/verify_live.py displays display_canvas  # macOS, two displays
python scripts/browser.py --gpu  # requires WebGL2 and a supported hardware renderer
python3 scripts/verify_live.py portal_stop  # share StudioDemo and stop when prompted
python3 scripts/verify_live.py portal_fractional  # uniform fractional GNOME or KDE, stop on KDE
python scripts/accuracy.py  # configured vision environment
dbus-run-session -- bash scripts/mixed-wayland.sh branch application extra popup
bash scripts/portal-wayland.sh python3 scripts/exercise.py canvas complex
MAGISTER_TEST_SCALE=1.25 bash scripts/portal-wayland.sh python3 scripts/exercise.py large
MAGISTER_TEST_SCALE=1.5 bash scripts/portal-wayland.sh python3 scripts/exercise.py complex
bash scripts/portal-wayland.sh --stop-portal
bash scripts/portal-wayland.sh --stop-backend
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

1. Verify KDE backend loss on a fresh grant, in-flight grant loss, interactive denial, wrong-window selection and physical GPU paths on stock GNOME and KDE. Test physical mixed-DPI moves on Windows, resizes, system menus and renderer replacement.
2. Reduce cold CPU demand at ordinary priority and repeat the paired measurements on dedicated Linux hardware when available. Keep full-frame recognition and all misses in the results. Measure first installation and concurrent clients. Check the Mac first-window retry after slow registration and renderer recovery initiated by the application. Test additional fonts, textured controls and writing systems. Improve stale-frame detection during geometry changes and avoid encoding unchanged branches over the private pipe. Add cancellation during blocked provider calls.
3. Extend single-window capture to verifiable Wayland sources and multiple windows. Qualify dynamic masks and live pixels on more unmodified applications. Add a trusted local permission UI, session-specific publisher authorization, native and SDK reconciliation, protected large-result handles and multi-client isolation. The current CLI grants are reusable until revoked or expired. Qualify the language bindings beyond macOS and package the runtime.
4. Qualify directed input and recording on Windows and X11 desktops. Increase fresh capture throughput, test longer scenarios, mixed-DPI gestures and foreground loss, and extend the current per-gesture lease to a seat-wide controller with a visible stop control. Design-kit action examples and profiles remain offline contracts. The live runner accepts the documented step format.

Additional interactive desktop architectures, wider application coverage, packaging, code signing and distribution remain separate qualification work. The CI matrix runs build and contract checks on x64 and ARM64 across three OS families. A compiler pass does not qualify an interactive desktop.
