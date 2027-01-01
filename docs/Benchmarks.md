# Inspector measurements

## 60 fps recording and application audio

On 1 January 2027, the ARM64 release build at `cda5878` ran a complete [five-venue tutorial](../README.md#record-a-captioned-spherify-tutorial) on macOS 26.7 with a 144 Hz display. Spherify 1.8.19 ran from the installed application with its own MCP server disabled. Only Magister’s MCP server drove the application. The test used a disposable copy of an existing five-stem project and kept the window in the foreground. Video, audio and screenshots remain local.

| Full tutorial measurement | Result |
| --- | --- |
| Script and shutdown | All 22 cues and 94 steps passed, 26 PNGs saved, exit code 0, Spherify MCP off |
| Timing | 220.001 s screenplay, maximum cue start delay 1 ms, 225.74 s including startup and exit |
| View manipulation | Two opposite camera drags of 7.152 s each, with visible motion and advancing playback |
| ScreenCaptureKit | 30,238 complete window samples, 13,208 selected, zero held output frames, largest source gap 25.43 ms |
| Video | 1440 × 952 H.264, 220.133 s, 13,208 frames, 202,061,308 bytes including audio |
| Decoded presentation | 60 frames in each of 220 complete seconds, zero cadence errors, maximum interval 16.667 ms |
| Audio | 48 kHz stereo AAC, 10,561,920 decoded samples per channel, channel RMS −48.60 and −48.64 dBFS |
| Audio relative to video | First decoded sample at +31.875 ms, last at −61.458 ms from the end, no packet discontinuities |
| Signal | All 182 complete seconds checked between seconds 17 and 199 contained sound. The first and last audible one-second windows began at 15 s and 201 s. |
| Captions | All 22 timed captions matched after muxing a selectable subtitle track and reading it back |
| Independent visual watchdog | 856 checks, 44 captures, 20 alerts, zero sampling failures |

The recorder rate measures the presentation timeline. It does not establish 60 distinct renders per second in the application. Spherify can show a still view or update only a small area. Of 13,207 consecutive thumbnail pairs, 1,866 were identical and 1,134 crossed the verifier’s motion threshold. Both orbit intervals showed movement. The audio measurements compare track boundaries and continuity, not sound arrival at a speaker.

### Moving counter and controls

A separate window draws its display tick as a binary counter. The verifier reads the pixels back from every encoded frame. An initial request to throttle capture to 60 Hz yielded only 54.96 fresh counter values per second. The high-rate Mac path now accepts the compositor’s available samples and selects frames on the writer’s 60 Hz clock.

| Final build with a 1440 × 952 moving counter | Silent grant | App audio grant |
| --- | ---: | ---: |
| Duration | 60.133 s | 30.100 s |
| Complete source samples | 8,640 | 4,328 |
| Decoded frames / different counter values | 3,608 / 3,608 | 1,806 / 1,806 |
| Lowest fresh count in a complete second | 60 | 60 |
| Repeats / cadence errors | 0 / 0 | 0 / 0 |
| Audio | No track | 997 Hz in both channels in all 29 full decoded audio seconds |

An earlier intermediate build recorded five repeated counter values in 1,811 frames even though each encoded frame used a separate source sample. The final measurements describe these specific runs. They do not guarantee a new image for every tick on a slower or busy display.

The earlier Windows x64 window and process-loopback recording was also decoded again. It contained 463 frames at 30 fps over 15.433 s with 424 fresh captures and stereo 48 kHz AAC. That recording predates this Mac run. Live 60 fps capture on Windows and Linux remains unverified.

## Developer preview

### What the local sample sends

Run `python3.13 demo/preview.py` from the extracted archive or add `--bin target/release/magister` in a source build. On Windows use `py -3.13` and the .exe suffix. A measured macOS run produced **1,421 bytes** for the full snapshot and **334 bytes** for the changes response after the button and status changed. These are compact UTF-8 JSON sizes for the structured results. The script prints them on each run. Values vary with IDs and timing. MCP framing, the duplicate text representation and model tokenization are excluded.

### Real application runs

Magister opened a local project in Spherify, switched to the Stage view, changed environments, rotated the camera and checked playback until it stopped. The driver used the desktop interface with Spherify's MCP server disabled. A Python script decided which actions to perform. The timings below exclude model reasoning and network latency.

| Observed in one completed run per host | macOS ARM64 | Windows x64 |
| --- | ---: | ---: |
| Spherify window in pixels | 1440 × 952 | 1456 × 983 |
| Fresh snapshot calls including setup | 58 | 60 |
| Snapshot median / p95 | 68.23 / 154.87 ms | 36.61 / 218.16 ms |
| Venue click plus confirmation median / p95 | 192.70 / 283.97 ms | 84.34 / 109.89 ms |
| Explicit PNG exports | 57 | 59 |
| PNG export median including file write | 230.34 ms | 279.84 ms |
| Median exported PNG size | 458,706 bytes | 457,732 bytes |
| Inspector native reads / captures | 140 / 13 | 176 / 11 |
| Independent watchdog checks / visual samples | 973 / 49 | 1,154 / 47 |
| Watchdog alerts | 24 | 0 |
| Environments / rotations | 14 / 26 | 14 / 27 |
| Playback to natural stop | 252.52 s | 252.34 s |
| Normal exit after quit request | 461 ms | 579 ms |

Snapshot times measure a forced MCP refresh through the local client. Click and confirmation times sum the click and wait steps for 25 matching venue transitions, excluding the deliberate 320 ms cue. The 95th percentile uses nearest rank. Explicit screenshots, inspector captures, watchdog samples and video frames are separate work. Exporting a PNG includes encoding and writing the file. It measures neither a vision model nor end-to-end agent speed.

The Mac used M4A stems and requested 30 fps with application audio. The Windows run used FLAC, silent 4 fps video and a build-only workaround to compile Spherify's gesture diagnostics. The first Windows room screenshot took 6.37 s and shortened that rotation to about 2 s. The Mac watchdog counted changes in overlap, including a small overlay, with no failed checks in the completed run. These observations describe different machines and configurations. They cannot establish general success rates or platform speed rankings.

### macOS recording on the published build

On 28 December 2026, the Apple silicon executable from the [published archive](https://github.com/bulyaki/Magister/releases/tag/preview-2026-12-28) passed one scripted Spherify test with `--record --one-rotation`. The archive matched its published SHA-256 checksum. Spherify’s own MCP server was disabled.

| Check | Result |
| --- | --- |
| Camera and playback | One 10.15 s drag in Small Room. The view changed and playback advanced. |
| Saved MP4 | 16.38 s of 1440 × 952 H.264 video, 472 frames, with stereo AAC app audio. Both streams decoded to the end. |
| Window monitoring | 78 checks, one 66 × 20 pixel overlap, no failed checks or visual warnings |
| Shutdown | Spherify exited with code 0 in 1.52 s. No grant or new crash report remained. |

Recording started before the Stage view opened, so the movie includes setup as well as the rotation. The test deliberately ended after one rotation. Recording remains experimental. This run does not establish repeatability or full-song reliability on the published build.

### Earlier recording results

The full-song measurements above and the [demo video](https://github.com/bulyaki/Magister/releases/download/preview-2026-12-28/Magister-demo.mp4) predate the final Mac capture changes. Two user-interrupted follow-ups ended with stale window geometry. Earlier short runs exposed capture failures after a rotation and during Stage setup. The packaged revision shares bounded retries for incomplete accessibility reads across recording, inspection and screenshots. Focused checks cover transient reads, persistent failure, sensitive data, revocation and resizing.

For the [scripted scenario](../README.md#spherify-performance-acceptance-test), use `--record --one-rotation` to finish after a single ten-second drag. The private project and audio are not distributed. Use the included Dispatch example for a reproducible comparison of a snapshot and incremental update.

## Earlier measurements

25 December 2026. Rust 1.94 release builds. The cold measurements launch a new CLI process for each query against an already-running StudioDemo. The same Export label must be present in all 30 results. Times include worker startup, provider initialization, acquisition, JSON encoding, pipe delivery and shutdown. There is a single settled response. Wall time is an upper bound on time to first useful JSON. Percentiles use nearest rank. These results describe the measured workloads.

## Spherify window automation

On macOS ARM64 the installed Spherify 1.8.14 ran with an empty workspace under a temporary home. The [16-step tour](../examples/spherify-tour.json) ran through the Codex 0.177.3 app server using only Magister's stdio registration. The window grant enabled pointer, screenshots and recording. The test started at Home, used OCR to locate Separation Workflow, verified the native Add Node button and absence of Album Timeline, then selected Home and verified the inverse. No audio project was created or changed.

| Measurement | Observed |
| --- | ---: |
| Scenario elapsed, including cues and assertions | 7,324 ms |
| Two window PNGs | 1440 × 952 each |
| Silent H.264 MP4 | 827,530 bytes, 6.542 s |
| Encoded frames | 157 at 24 fps |
| Fresh window samples | 38, about 5.8 per second |

FFmpeg decoded all 157 frames. Comparing the decoded RGB images with both PNGs at a six-pixel sampling interval placed the workspace transitions at frames 50 and 128, zero-based. The synthetic pointer uses timestamped Magister positions even when the previous desktop sample is held. This short run measured playback and capture separately. It does not qualify real-time 24 fps capture, 4K, audio, Windows or Linux. The session had no access to Spherify's own MCP server.

## Live application and SDK inspection

Run `python sdk/bench.py` with `MAGISTER_BIN` and `MAGISTER_PYTHON` pointing to the release and its interpreter. A Python publisher grants a private 1,000-button surface to a separate MCP process. Each of 50 consecutive updates renames one button. The test requires one delta containing the new label on every read and checks the final revision. Times are in milliseconds, using nearest rank.

| Desktop | One MCP open | Publisher update p50 / p95 / max | MCP changes p50 / p95 / max |
| --- | ---: | ---: | ---: |
| macOS ARM64 | 53.36 | 2.28 / 3.14 / 4.12 | 10.22 / 12.30 / 18.56 |
| Windows x64 | 83.36 | 2.11 / 3.07 / 3.40 | 12.01 / 13.63 / 14.26 |
| Debian 13 ARM64 VM | 38.83 | 2.09 / 3.71 / 4.51 | 12.57 / 22.66 / 46.95 |

Open starts after grant creation and MCP initialization. Update measures the synchronous publisher call. Changes measures the following request through receipt of the response line, including the provider refresh and permission checks. The measurements exclude client JSON decoding, time spent waiting for a poll and any GUI dispatch. No artificial CPU competitors ran. The earlier implementation validated the entire tree again after every edit and copied it again for redaction. Earlier changes p95 values were 31.46, 15.30 and 94.08 ms respectively. Host load varied between runs, so these are separate observations rather than a controlled speedup estimate.

To exercise a real window, run `python scripts/verify_granted.py native capture sdk applications` in a dedicated graphical session with the models and desktop dependencies installed. The first three cases use StudioDemo as a target with no fixture access in the inspector. The last case opens two fresh unmodified programs. Native inspection matched all 17 expected controls on Mac, five on Windows and nine on Linux before and after refresh, with stable IDs. Live OCR and selective masking were tested separately on the dedicated canvas. Linux used Xvfb and AT-SPI. No Wayland or physical Linux GPU results are implied.

## Linux cold inspection under contention

### Four competitors on four virtual CPUs

**The opt-in foreground configuration passed 90/90 below 500 ms.** The same release at ordinary priority still missed ten times. All series used the [ARM64 dot-product OCR build](#optional-arm64-dot-products), ONNX Runtime 1.32.0, full-resolution OCR and the 512-pixel detector. The Debian 13 ARM64 guest on a shared M4 Pro had four vCPUs and 5 GiB of RAM. The X11 canvas measured 1200 × 720. Each batch kept four single-threaded factorial loops running through 30 fresh CLI processes, 100 forced refreshes and ten settled edits. Each cold response was 7,863 bytes with partial visual coverage. The timer included the launcher and shutdown. No resident model or cached frame served a cold request.

| Launch settings | Below 500 ms | Cold p50 / p95 / maximum ms |
| --- | ---: | ---: |
| Ordinary priority | 80/90 | 352.83 / 626.94 / 772.78 |
| Separate systemd user scope, CPUWeight 100 | 83/90 | 350.68 / 530.61 / 881.16 |
| Nice −10 only | 88/90 | 179.96 / 359.66 / 598.00 |
| Nice −10 and glibc allocation settings for snapshots | 90/90 | 168.72 / 233.23 / 289.44 |

| Combined settings, consecutive batches | Cold p50 / p95 / max ms | ≥500 ms | Ordinary refresh p50 / p95 ms | Ordinary edit p50 / p95 ms |
| --- | ---: | ---: | ---: | ---: |
| 1 | 170.52 / 232.87 / 233.23 | 0 | 18.05 / 28.02 | 158.19 / 167.72 |
| 2 | 162.61 / 213.80 / 270.98 | 0 | 18.12 / 29.42 | 167.08 / 193.51 |
| 3 | 169.78 / 240.32 / 289.44 | 0 | 11.50 / 19.86 | 175.56 / 384.12 |

In 30 alternating pairs using the same release, all trees matched. The foreground launcher passed 30/30 at 172.63 / 240.12 / 249.94 ms against 29/30 at 284.25 / 392.24 / 627.15 ms for ordinary launch. Median CLI plus worker CPU time was 237.55 vs 242.85 ms. Most of the elapsed improvement came from scheduling. A foreground inspection gets a larger share of CPU time at the expense of competing tasks. The tests did not change the competitors' priority.

The [host trace](#host-scheduling) recorded median VM execution of 3.76 cores during ordinary passes and 2.78 during misses with demand near four. The combined series received 3.83 cores and 96.6% of execution on performance cores. The slowest priority-only launch received just 1.65 cores. The sequential results cannot separate the effect of allocation settings from host availability. In a separate 30-pair trial at ordinary priority, the allocator settings reduced median minor faults from 20,715 to 19,444 but still missed once. A VM starved of CPU time can exceed the budget even at higher guest priority.

The one-shot loader now reads and verifies the model concurrently with native bridge discovery. The Python fallback accepts the same verified bytes. A replacement after verification did not change the native detections or prevent fallback inference. Short, extended and altered models were rejected. All eight before/after snapshots across four fixtures matched d098b6b. In 30 ordinary-priority pairs, d098b6b missed ten times (405.71 / 781.04 / 1,049.66 ms) and the new loader missed four times (417.20 / 906.64 / 1,016.71 ms). The loader alone did not consistently improve latency. The first baseline batch after boot had nine misses and 273 major faults. The four 90-launch series had no major guest faults.

#### Linux foreground launcher

Use [scripts/linux-foreground.sh](../scripts/linux-foreground.sh) on a glibc Linux system where the operator has already permitted nice −10 for the test account. The measured VM gave only the temporary benchmark shell and its descendants an `RLIMIT_NICE` of 30. Magister ran as the ordinary desktop user. No persistent scheduling settings changed. From the checkout, configure the release binary, interpreter, models and optional OCR library as above and check the effective priority before benchmarking.

```sh
export MAGISTER_RELEASE_BIN="$PWD/target/release/magister"
export MAGISTER_BIN="$PWD/scripts/linux-foreground.sh"
/usr/bin/nice -n -10 python3 -c 'import os,sys; sys.exit(os.getuid() == 0 or os.nice(0) != -10)' &&
  bash scripts/x11-session.sh python3 scripts/bench.py --load 4 large
```

The launcher adjusts only `snapshot`. It allows glibc to reuse larger allocations until process exit with `MALLOC_MMAP_THRESHOLD_=33554432` and `MALLOC_TRIM_THRESHOLD_=134217728`. This can retain more memory. Other commands, including MCP, run unchanged. If the priority check fails, use the ordinary binary and report that configuration separately. GNU nice can warn and still execute at the original priority.

#### Previous measurements at d098b6b

**87/90 cold launches finished under 500 ms.** Pooled p50 was 334.76 ms, p95 496.73 ms and maximum 617.93 ms. The second batch missed at 523.63, 559.43 and 617.93 ms. Two of three batches met the target for every launch. No launch incurred a major guest page fault.

Run `bash scripts/x11-session.sh python3 scripts/bench.py --load 4 large` with the release inspector from 3172b1a, ONNX Runtime 1.32.0 and the [ARM64 dot-product library](#optional-arm64-dot-products). The Debian 13 ARM64 guest had 5 GiB RAM and four virtual CPUs on a shared M4 Pro host. Each batch used four single-threaded factorial loops throughout 30 fresh CLI processes, 100 forced MCP refreshes and ten settled edits. The X11 canvas was 1200 × 720 with full-resolution OCR and a 512-pixel CPU detector. Every cold process loaded its own models.

| Batch | Cold p50 / p95 / max ms | ≥500 ms | Refresh p50 / p95 ms | Edit p50 / p95 ms |
| --- | ---: | ---: | ---: | ---: |
| 1 | 332.03 / 453.58 / 457.19 | 0 | 19.98 / 27.69 | 235.32 / 279.61 |
| 2 | 383.58 / 559.43 / 617.93 | 3 | 19.59 / 30.41 | 182.93 / 372.33 |
| 3 | 298.50 / 432.91 / 496.73 | 0 | 8.93 / 10.47 | 162.22 / 176.19 |

In two earlier batches after boot, unpatched LSTM-only OCR passed 44/60 with p50 / p95 / maximum of 408.83 / 693.75 / 819.72 ms. The first batch incurred 273 major guest faults. Host conditions varied enough that a separate alternating comparison is more informative.

| Library, 30 alternating pairs with identical trees | Median CLI + worker CPU ms | Wall p50 / p95 / max ms | ≥500 ms |
| --- | ---: | ---: | ---: |
| LSTM-only | 295.54 | 341.97 / 483.68 / 571.16 | 1 |
| LSTM-only with dot products | 251.45 | 291.50 / 588.98 / 652.66 | 4 |

The patch reduced median CPU cost and elapsed time. The higher paired p95 leaves the tail improvement unproven. An earlier Armv8.2 prototype passed 28/30 against 21/30 for the baseline but reached 1,850.59 ms. Overlapping input resize with detector startup increased misses from three to four in 30 pairs and was reverted.

#### Host scheduling

On Linux each cold sample now includes `startUnixNs` for trace alignment and `guestCpuPressureMs` from the change in the guest-wide `some total` counter in `/proc/pressure/cpu`. Pressure is null when unavailable. Only the monotonic clock measures elapsed time. On macOS we sampled the guest's Virtualization process every 50 ms with `proc_pid_rusage` V6 and interpolated cumulative counters at both ends of each launch. We converted Mach ticks with the host timebase. Sampling used about 0.61% of one core. We did not change affinity, priority or host policy.

| Median over matched windows | Below 500 ms (87) | At least 500 ms (3) |
| --- | ---: | ---: |
| Runnable CPU seconds per second | 3.993 | 3.983 |
| Executed CPU seconds per second | 3.694 | 3.307 |
| Performance-core seconds per second | 3.414 | 2.755 |
| Performance-core share of execution | 93.8% | 82.8% |
| Guest CPU pressure as a share of elapsed time | 42.55% | 37.94% |

Across all 90 launches, elapsed time correlated inversely with CPU time delivered per second (Pearson r = −0.789) and with performance-core time per second (−0.849). Guest queue pressure alone did not identify the misses. In the earlier baseline, sampling covered 53/60 launches, including 12 misses. The execution correlation was −0.936 and stayed between −0.937 and −0.926 when shifting alignment by ±50 ms. These observations implicate host scheduling, but three misses in the final series are too few to isolate it as the sole cause.

#### Previous measurements at 3172b1a

**The current build missed the 500 ms goal.** With the optional LSTM-only library, 72/90 cold inspections finished below 500 ms. Pooled p50 was 353.10 ms, p95 was 863.58 ms and maximum was 1,460.15 ms. The previous milestone recorded 89/90 below budget. Conditions varied even within a batch. The first 24 inspections of batch one passed and the last six missed. There were no major guest page faults in these three batches. The slowest launch consumed 917.74 ms of user CPU and 423.56 ms of system CPU across the CLI and its worker.

Run `bash scripts/x11-session.sh python3 scripts/bench.py --load 4 large` with the release binary, pinned vision environment and [optional Tesseract build](#building-the-optional-linux-ocr-library). These are three consecutive batches on a shared Debian 13 ARM64 VM with four vCPUs and 5 GiB RAM. Each batch includes 30 new CLI processes, 100 forced refreshes and ten edits under four single-threaded factorial loops. The 1200 × 720 X11 fixture, full-resolution OCR, 512-pixel CPU detector, partial coverage and output checks are unchanged.

| Batch | Cold p50 / p95 / max ms | ≥500 ms | Refresh p50 / p95 ms | Edit p50 / p95 ms |
| --- | ---: | ---: | ---: | ---: |
| 1 | 303.78 / 885.06 / 1,011.07 | 6 | 23.86 / 38.00 | 282.22 / 415.11 |
| 2 | 395.37 / 553.98 / 701.30 | 7 | 19.50 / 34.09 | 166.85 / 191.88 |
| 3 | 310.47 / 1,348.94 / 1,460.15 | 5 | 13.32 / 30.75 | 227.78 / 291.03 |

In 20 instrumented baseline launches, the median detector completion time was 261.93 ms after provider start and recognition finished at 233.27 ms. The Linux one-shot worker now starts detector loading first and overlaps model verification with mapping the runtime outside Python's interpreter lock. The native bridge initializes directly from the verified 13,455,093 bytes. This temporarily holds a model-sized Python buffer but avoids reopening the model. Tests rejected short, extended and altered inputs, retained geometry fallback when absent and returned the same 24 boxes after replacing the file between verification and session creation. All eight live before/after snapshots matched eac3d59.

The first eac3d59 batch after boot passed 20/30, with p50 / p95 / maximum of 440.96 / 585.91 / 636.30 ms. The comparisons below alternated launch order over 30 pairs per row. Each pair required equal trees. The intermediate build used the verified buffer before the runtime loading change.

| Experiment | eac3d59 p50 / p95 / max ms | New p50 / p95 / max ms | Misses old → new |
| --- | ---: | ---: | ---: |
| Intermediate, LSTM-only | 399.19 / 905.06 / 956.56 | 420.40 / 686.10 / 867.36 | 6 → 6 |
| Final, LSTM-only | 412.44 / 1,421.01 / 1,705.75 | 417.25 / 840.04 / 922.05 | 12 → 10 |
| Final, default pinned wheel | 404.46 / 1,156.48 / 1,222.43 | 379.32 / 732.45 / 1,392.16 | 10 → 9 |
| Final, LSTM-only with competitor counters | 387.68 / 863.79 / 957.01 | 410.65 / 1,135.55 / 1,397.08 | 8 → 6 |

In the last diagnostic only, each competing process recorded its completed factorials in its own shared counter. Across both builds, median combined throughput was 3,327 operations/s during the 46 passing inspections and 2,492 during the 14 misses. Wall time and competitor throughput had Pearson correlation −0.82. This is consistent with shared resource pressure. It cannot identify a particular host cause or establish that all delays are external. The paired tests show fewer misses but no consistent tail improvement. No timing failures were filtered or retried.

#### Previous measurements at eac3d59

**89/90 fresh inspections finished below 500 ms with the optional LSTM-only build.** Pooled p50 was 297.55 ms and p95 was 422.27 ms. The one miss took 584.87 ms with 400.56 ms user CPU, 102.37 ms system CPU and 84 involuntary switches across the CLI and worker. No guest major faults occurred in these three batches. Every batch met the p95 goal. The per-launch goal remains open.

Run `bash scripts/x11-session.sh python3 scripts/bench.py --load 4 large` after [configuring the library](#building-the-optional-linux-ocr-library). Debian 13 ARM64, four virtual CPUs and four competing factorial loops, X11, 1200 × 720 StudioDemo, full-resolution OCR and the 512-pixel CPU detector. Each batch measured 30 cold starts, 100 forced MCP refreshes and ten settled edits. CLI and MCP payloads remained 7,863 and 17,267 bytes. The visual tree still has partial coverage.

| Batch | Cold p50 / p95 / max ms | ≥500 ms | Refresh p50 / p95 ms | Edit p50 / p95 ms |
| --- | ---: | ---: | ---: | ---: |
| 1 | 332.56 / 479.99 / 584.87 | 1 | 21.59 / 32.03 | 172.26 / 228.39 |
| 2 | 282.01 / 360.63 / 361.36 | 0 | 15.64 / 26.62 | 191.89 / 459.05 |
| 3 | 300.13 / 422.27 / 443.99 | 0 | 18.31 / 29.58 | 167.27 / 235.47 |

The disposable Linux worker starts both model loads directly and defers the Sway socket import until needed. An explicit library path selects a trusted local Tesseract 5.5.4 build without legacy recognition. All eight before/after snapshots across the four live fixtures matched 5e27f27. The pinned Python binding and the LSTM-only reader agreed on line text, boxes and confidence for ten scenes, a blank image and both large-canvas states. Truncated, extended and modified model files failed verification. Empty, relative, absent and incompatible library paths failed the read. Removing the override restored automatic selection.

Development measurements show substantial variability. The first 5e27f27 batch after boot had six misses in 30 (417.03 / 623.02 / 634.80 ms). With the new library alone, 75/90 passed (368.33 / 811.37 / 1,229.12 ms), including 14 misses in the first batch and a separate 5,501.04 ms settled edit in the third. Twenty diagnostic runs on that intermediate build measured a median 0.01 ms remaining wait for OCR initialization after capture, 146.63 ms for recognition and 135.94 ms for detection. These stages overlap. The host was shared and the benchmark did not reserve cores.

Each alternating comparison used 30 fresh processes per side and required identical output trees for each pair. The first compared 5e27f27 (401.25 / 875.95 / 885.22 ms, five misses) to the library change (380.69 / 759.13 / 856.34 ms, six). The second compared that intermediate build (383.49 / 772.19 / 929.18 ms, five) to the final worker with the same library (373.67 / 592.98 / 635.67 ms, three). These misses are separate from the three batches above.

In a final comparison using the **same binary** and alternating the library setting, both configurations finished 30/30 below 500 ms and returned identical trees. The default pinned wheel measured 318.53 / 371.67 / 376.33 ms p50 / p95 / maximum. The LSTM-only build measured 292.13 / 331.97 / 370.04 ms. Median combined CLI and worker CPU fell from 295.34 to 252.24 ms. This shorter trial ran during a faster interval and does not establish an upper bound.

#### Previous measurements at 5e27f27

**86/90 cold CLI launches finished below 500 ms.** Pooled p50 was 356.77 ms, p95 was 476.04 ms and maximum was 620.18 ms. The four misses took 504.20, 535.32, 554.76 and 620.18 ms. No guest major faults occurred in the three batches. Only the first batch met the target on every launch.

Run `bash scripts/x11-session.sh python3 scripts/bench.py --load 4 large` with the release binary and vision interpreter configured. The four-vCPU Debian 13 ARM64 VM ran four single-threaded factorial loops. Each row covers 30 new CLI processes, 100 forced reads after five warmups and ten settled edits. X11 capture, full-resolution OCR and the 512-pixel CPU detector ran on the same 1200 × 720 canvas as the previous milestone. The pinned tesserocr 2.13.0 wheel, Tesseract 5.5.4, Pillow 11.1.0, ONNX Runtime 1.32.0 and both model digests were unchanged. Coverage remained partial. CLI and MCP snapshots were 7,863 and 17,267 bytes.

| Batch | Cold p50 / p95 / max ms | ≥500 ms | Refresh p50 / p95 ms | Edit p50 / p95 ms |
| --- | ---: | ---: | ---: | ---: |
| 1 | 335.33 / 407.88 / 476.04 | 0 | 19.54 / 27.58 | 217.85 / 256.62 |
| 2 | 367.80 / 554.76 / 620.18 | 2 | 26.84 / 62.40 | 174.44 / 249.92 |
| 3 | 356.02 / 504.20 / 535.32 | 2 | 17.46 / 26.89 | 192.08 / 304.63 |

The one-shot Linux worker starts Tesseract before importing the detector executor. It uses the [Tesseract 5 C API](https://github.com/tesseract-ocr/tesseract/blob/5.5.0/include/tesseract/capi.h) to initialize from the same bounded, SHA-256-verified bytes it read. It rejected shortened, extended and altered models. The native reader and Python binding agreed on text, boxes and reported confidence for ten independent scenes, a blank frame and both large canvas states. All eight before/after snapshots matched the previous build across four fixture types. Splitting images horizontally changed recognition even at clear gaps and was discarded.

In a separate alternating comparison, 30 fresh processes per binary returned identical trees. The previous build measured 347.78 / 527.30 / 639.45 ms p50 / p95 / maximum with three misses. The new build measured 347.50 / 493.06 / 599.95 ms with one miss. Median performance was essentially unchanged. Host scheduling varied, so the difference between the two 90-launch series cannot be attributed solely to code. A baseline batch just after boot had 16 misses and a maximum of 2,109.29 ms. An intermediate build that resolved OCR synchronously had two misses in 30 and three more in an alternating comparison where the previous build missed once.

Twenty additional instrumented cold launches measured median / p95 ms of 90.77 / 129.68 waiting for OCR initialization after capture, 158.27 / 226.99 in recognition and line extraction, 7.94 / 17.32 for native traversal, 30.17 / 43.04 for capture, 145.56 / 194.36 for detection and 0.15 / 0.38 for grouping. Recognition consumed 86.99 / 112.49 ms of thread CPU. Detection overlaps OCR. These phases cannot be added. Provider time was 337.04 / 543.86 ms. The diagnostic interpreter wrapper was excluded from all CLI percentiles.

#### Building the optional Linux OCR library

The pinned English model uses the LSTM recognizer. Tesseract's [initialization code](https://github.com/tesseract-ocr/tesseract/blob/5.5.4/src/ccmain/tessedit.cpp) includes extra work for legacy recognition in a standard build. To reproduce the measured configuration, run the following in a fresh private build directory outside the checkout. Use a C++20 compiler, CMake, Ninja, pkg-config, Leptonica development files, curl, tar and sha256sum. The measurements used GCC 14.2, CMake 3.31.6 and Leptonica 1.84.1. See the [upstream build options](https://github.com/tesseract-ocr/tesseract/blob/5.5.4/CMakeLists.txt).

```sh
set -eu
revision=7e548e6eff172f38f97664afe7f7ce40db36c8d6
curl -fLsS "https://codeload.github.com/tesseract-ocr/tesseract/tar.gz/$revision" -o tess.tgz
echo "445603ab1d0a63df552e193a600d9d5c4021aff36e144f3091af149e5efb381a  tess.tgz" | sha256sum -c -
mkdir source
tar xzf tess.tgz -C source --strip-components=1
cmake -S source -B release -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DBUILD_SHARED_LIBS=ON -DBUILD_TRAINING_TOOLS=OFF -DDISABLED_LEGACY_ENGINE=ON \
  -DGRAPHICS_DISABLED=ON -DDISABLE_CURL=ON -DDISABLE_ARCHIVE=ON \
  -DOPENMP_BUILD=OFF -DENABLE_NATIVE=OFF -DENABLE_UNITY_BUILD=ON
cmake --build release --target libtesseract -j3
export MAGISTER_TESSERACT_LIBRARY="$PWD/release/libtesseract.so"
```

Return to the checkout in the same shell. Check `magister doctor` with the usual model directory and Python environment. A version string confirms the selected C API version only. Trust and build configuration come from the operator's provisioning step. Magister never downloads a library during inspection.

#### Optional ARM64 dot products

On a compatible Linux host, set `export MAGISTER_DOT_PATCH="$PWD/scripts/tesseract-5.5.4-arm64.patch"` from the checkout. Repeat the [library recipe](#building-the-optional-linux-ocr-library) in a fresh directory, inserting these commands immediately after extraction and before CMake configuration.

```sh
test "$(uname -m)" = aarch64
grep -qw asimddp /proc/cpuinfo
patch -d source -p1 --fuzz=0 < "$MAGISTER_DOT_PATCH"
export CXXFLAGS='-march=armv8-a+dotprod'
```

This targets the whole library at CPUs with signed dot-product instructions. There is no runtime dispatch. Do not deploy this build on CPUs without `asimddp`. The default wheel remains unchanged.

The patch accumulates four pairs of output sums and reduces them after the last input group. Bias, scaling and partial outputs still use the upstream code. All 9,600 scalar comparisons passed, including extreme inputs, widths from 8 to 4,096 and one through eight outputs. Over 24 alternating recognitions per library on two large canvas states, median thread CPU fell from 64.95 to 51.52 ms. Text, boxes and confidence matched, including ten additional scenes. All eight snapshots across four live fixtures matched before and after edits. The accuracy report was byte-identical, including 84/84 toolbar captions with zero extras.

#### Previous measurements at 9a627cf

**The 500 ms target remains open.** With the pinned tesserocr 2.13.0 wheel (Tesseract 5.5.4), 70/90 cold starts finished below 500 ms. The pooled p50 was 384.42 ms, p95 was 613.05 ms and maximum was 1,017.62 ms. The slowest launch consumed 773.45 ms user and 287.28 ms system CPU across concurrent work, with 220 involuntary switches. No guest major faults occurred in those 90 starts. Diagnostic traces showed substantial time in OCR initialization and recognition. X11 transport alone cannot account for the variation.

Run `bash scripts/x11-session.sh python3 scripts/bench.py --load 4 large` on Debian 13 ARM64, four vCPUs and 5 GiB RAM. Four separate single-threaded factorial loops stay active through each batch of 30 cold launches, 100 unchanged refreshes after five warmups and ten edits. The live 1200 × 720 Xvfb window uses native AT-SPI, full logical resolution OCR, a 512-pixel detector input and ONNX Runtime 1.32.0 with one inference thread. Coverage is partial. CLI / MCP snapshot sizes were 7,863 / 17,267 bytes with the pin and 7,862 / 17,265 bytes with Debian tesserocr 2.7.0 (Tesseract 5.5.0). Both used Pillow 11.1.0 and the same verified model files.

| Build and OCR package in run order | Cold p50 / p95 / max ms | ≥500 ms | Refresh p50 / p95 ms | Edit p50 / p95 ms |
| --- | ---: | ---: | ---: | ---: |
| `fe5b5a0`, Debian | 427.49 / 572.70 / 687.51 | 7 | 12.44 / 19.35 | 212.75 / 309.29 |
| XCB, Debian | 472.98 / 836.73 / 1,017.23 | 13 | 22.10 / 50.37 | 251.63 / 329.46 |
| XCB, pinned 1 | 348.82 / 535.62 / 554.14 | 2 | 22.48 / 50.11 | 200.80 / 268.37 |
| `fe5b5a0`, pinned | 392.02 / 684.40 / 713.83 | 8 | 21.17 / 47.08 | 230.08 / 408.70 |
| XCB, pinned 2 | 439.08 / 613.05 / 677.37 | 11 | 19.64 / 36.53 | 188.34 / 216.20 |
| XCB, pinned 3 | 384.42 / 927.77 / 1,017.62 | 7 | 13.29 / 44.96 | 285.16 / 568.85 |

The first baseline launch after boot recorded 312 major faults. The host was shared and the batches were sequential. The data do not establish a consistent speedup. No CLI reply was served from a resident model or previous frame. No scheduling priority, timeout or accuracy threshold changed.

For known window IDs, XCB avoids importing the Python X11 stack. It checks the owner before redirect and again after naming the pixmap, before requesting pixels. The Python transport remains available if the bindings cannot load. Wrong-owner, invalid and stale handles were denied. Six captures matched the Python transport byte for byte. Within each OCR configuration the new and previous binaries returned identical trees, issues, spaces, capabilities and coverage for the native, simple, complex and large fixtures before and after an edit.

### Three competitors at fe5b5a0

Run `bash scripts/x11-session.sh python3 scripts/bench.py --load 3 large` with the release CLI and the vision environment configured. Each batch starts 30 fresh CLI processes against an existing 1200 × 720 window, followed by 100 forced refreshes after five warmups and ten settled edits. Three single-threaded CPU competitors run throughout. The four-vCPU Debian 13 ARM64 VM has 5 GiB of RAM. The CLI returned 7,862 bytes and the MCP snapshot 17,265 bytes. Coverage is partial. OCR uses the full logical raster and the native detector uses a 512-pixel long edge.

| Batch | Cold p50 / p95 / max ms | ≥500 ms | Refresh p50 / p95 ms | Edit p50 / p95 ms |
| --- | ---: | ---: | ---: | ---: |
| 1 | 323.76 / 744.26 / 1,233.42 | 4 | 12.47 / 17.87 | 163.82 / 197.64 |
| 2 | 280.55 / 413.51 / 460.76 | 0 | 14.10 / 19.70 | 203.31 / 344.23 |
| 3 | 300.56 / 420.96 / 480.57 | 0 | 13.03 / 17.47 | 171.66 / 266.92 |

**All 90 returned snapshots, 86 below 500 ms.** Pooled cold p50 was 294.60 ms and p95 was 480.57 ms. The four slow launches took 585.33, 690.77, 744.26 and 1,233.42 ms. No launch incurred a guest major fault. The slowest recorded 1,067.39 ms of user CPU, 479.56 ms of system CPU across concurrent work and 233 involuntary switches. The host had about 22 GiB of swap in use. The data cannot distinguish all causes of slow execution inside a shared VM. The last two batches met the per-launch target, the first did not. All final batches are included.

The Linux single-use worker resolves the Tesseract 5 C symbols from the installed tesserocr extension. It releases the interpreter lock while loading the shared object so the other threads can initialize capture and verify the detector. Missing symbols fall back to the Python binding. The new reader matched all raw line text, rectangles and confidence scores on ten independent synthetic scenes and a blank image. Both bindings produced identical ten-scene, mixed-size and multiline reports. These comparisons use the same model digests. No resident model, early partial response, priority change or threshold adjustment was used.

### Development observations

* A fresh baseline of `35317bd` measured 414.21 / 741.97 / 1,918.92 ms cold p50 / p95 / maximum with 11 misses in 30. The host load varied substantially between runs. The first C API build using the standard loader measured 318.48 / 457.33 / 508.64 ms across 90 starts, with one miss. One earlier comparison stopped on a provider error. An instrumented comparison then completed 20 launches per version, with one miss per version.
* After overlapping library loading, two completed batches had 60/60 under 500 ms, maximum 412.34 ms. Two further batches with isolated sockets had 54/60 below target, maximum 608.37 ms. One additional batch in each series aborted during cold startup. Failed batches are excluded from latency percentiles and recorded here as failures.
* A concurrent session reported a fatal AT-SPI bus connection error. Independent D-Bus sessions shared the same runtime socket path. The new X11 runner gives each launcher a separate directory. Another failure reproduced with a private socket. The traceback showed a missing `sys` global inside the import bootstrap while Xlib selected its transport. The worker now initializes `importlib.util` before starting model threads. All 160 traced starts after this change completed. The trace run used a diagnostic interpreter wrapper and is excluded from benchmark timing.

### Earlier Linux measurements at 35317bd

Debian 13 ARM64, four vCPUs, 5 GiB RAM, X11 under Xvfb. Each `python scripts/bench.py --load 3 large` batch kept three independent CPU competitors alive. The 1200 × 720 client, full-resolution OCR, 512-pixel live detector, 7,862-byte CLI result and 17,265-byte MCP response stayed the same. Each row covers 30 new CLI processes, 100 forced unchanged refreshes after five warmups and 10 edits after settling.

| Batch | Cold p50 / p95 / max ms | ≥500 ms | Refresh p50 / p95 ms | Edit p50 / p95 ms |
| --- | ---: | ---: | ---: | ---: |
| 1 | 346.13 / 535.19 / 615.53 | 3 | 17.01 / 26.77 | 221.18 / 386.22 |
| 2 | 370.77 / 536.97 / 560.13 | 3 | 15.00 / 19.86 | 210.63 / 257.59 |
| 3 | 367.57 / 586.64 / 842.80 | 5 | 21.80 / 32.54 | 246.41 / 2,947.89 |
| 4 | 342.02 / 452.06 / 477.34 | 0 | 13.93 / 20.49 | 175.93 / 262.34 |
| 5 | 312.75 / 432.84 / 441.37 | 0 | 11.72 / 13.53 | 143.99 / 178.63 |
| 6 | 295.93 / 372.85 / 452.21 | 0 | 12.08 / 14.92 | 148.16 / 328.82 |

**169/180 cold launches finished below 500 ms.** All 90 in the second series passed with pooled p95 432.84 ms. The same executable missed 11 times in the first series. The longest edit in batch 3 was also a clear outlier. These numbers include every full batch of this executable. The second series added Linux resource accounting outside the timed interval. The adjacent `cold_large_cli.json` contains wall time, aggregate child user and system CPU time, involuntary context switches and major faults per launch. CPU time can exceed elapsed time because work overlaps. Those 90 starts had zero major faults and 75–217 involuntary switches each. The Mac host shared compute and memory with other work. After batch 3 its load average over one minute was 31.51 and swap usage was about 21 GiB. Guest memory pressure was negligible. These observations do not identify the cause of individual stalls.

On `a6a6e54`, two new baseline batches had 7 and 11 misses, p95 565.59 and 764.25 ms, maximum 1,207.79 ms. A separate alternating comparison of 30 starts per version gave old/new p50 365.07/383.65, p95 460.59/471.18 and max 512.63/472.57 ms. One old and zero new launches missed. There is no demonstrated improvement in median latency from this paired check. Shortening the interpreter switch interval and serializing the OCR import did not reliably improve the tail and were discarded.

The Linux single-use canvas worker now defers cyclic garbage collection for its bounded lifetime. X11 overlaps the owner-atom request with geometry or Composite discovery. It still checks the PID before redirecting or acquiring pixels. Wrong-owner scale and capture probes failed closed and the correct owner succeeded immediately afterwards. All eight before/after snapshots matched the preceding binary for native, simple, complex and large scenes, including IDs, issues, spaces, capabilities and coverage. No model service, deadline, priority change or partial result was used.

### Earlier Linux measurements at a6a6e54

Debian 13 ARM64, four virtual CPUs, 5 GiB, X11 under Xvfb. Each of three consecutive `python scripts/bench.py --load 3 large` runs used three competing factorial processes, a 1200 × 720 client, 30 new CLI workers, 100 forced refreshes after five warmups and 10 settled edits. The CLI returned 7,862 bytes and the MCP snapshot 17,265 bytes. The native detector still uses a 512-pixel long edge on this machine. OCR sees the full client. Vision coverage is partial.

| Batch | Cold p50 / p95 / max ms | ≥500 ms | Refresh p50 / p95 ms | Edit p50 / p95 ms |
| --- | ---: | ---: | ---: | ---: |
| 1 | 327.83 / 387.73 / 429.17 | 0 | 13.72 / 16.25 | 221.33 / 274.00 |
| 2 | 370.66 / 490.33 / 624.99 | 1 | 14.34 / 18.79 | 193.38 / 232.93 |
| 3 | 354.81 / 441.49 / 457.35 | 0 | 18.24 / 37.05 | 177.04 / 193.04 |

**All three p95 values were below 500 ms. One of 90 launches exceeded it.** The guest shares its host with other work. An unchanged executable rerun before development measured 361.54 / 472.10 / 569.81 ms. The first development candidate measured 572.28 and 500.64 ms p95. These observations show workload variability and do not isolate a causal speedup. No deadline, priority boost, persistent worker or partial early response was used.

One-shot X11 canvas reads now call libatspi directly, avoiding GI startup and event registration. Normal sessions use the same traversal with GI and events. Compared with the retained original binary, all eight snapshots matched for the root including IDs, spaces, issues, capabilities and coverage, before and after edits to the native, simple, complex and large fixtures. The full large fixture separately passed all 24 original captions and the 25th after the edit, with stable IDs and exact replay.

## Repeated large canvas measurements

The following measurements predate the direct AT-SPI path and caption recovery. They were recorded at `50e9203`.

Run `python scripts/bench.py --load 3 large` twice with the vision environment and live fixture configured. Each row includes 30 cold processes, 100 forced unchanged refreshes after five warmups and 10 edits after the fixture settled. All three additional single-threaded CPU competitors ran throughout. The 1200 × 720 canvas and detector thresholds were unchanged. Cold probes check anchor labels, model use and capture. The separate `python scripts/exercise.py large` check verifies all 24 initial labels, the 25th after editing, stable IDs and replay. Coverage remains partial.

| Platform and batch | Cold p50 / p95 / max ms | ≥500 ms | Refresh p50 / p95 ms | Edit p50 / p95 ms | CLI / MCP bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| Windows x64, 32 CPUs, 1 | 373.60 / 395.73 / 406.26 | 0 | 30.69 / 33.00 | 100.59 / 126.94 | 8846 / 19405 |
| Windows, 2 | 369.06 / 393.78 / 401.51 | 0 | 30.79 / 32.87 | 101.35 / 125.17 | 8846 / 19405 |
| macOS ARM64, 12 CPUs, 1 | 341.33 / 433.79 / 508.24 | 1 | 138.45 / 185.73 | 200.79 / 223.12 | 7713 / 16939 |
| macOS, 2 | 352.80 / 425.43 / 568.79 | 1 | 116.44 / 140.42 | 220.47 / 250.00 | 7713 / 16939 |
| Debian ARM64 X11 VM, 4 vCPUs, 1 | 349.25 / 439.52 / 622.62 | 1 | 13.77 / 17.67 | 197.63 / 244.72 | 7862 / 17265 |
| Debian VM, 2 | 371.13 / 699.59 / 721.31 | 7 | 18.29 / 32.79 | 206.45 / 245.55 | 7862 / 17265 |

The worker now queues OCR initialization first, then detector initialization. It reuses the two loader threads so detection can overlap remaining OCR startup and high-density resizing. OCR timing includes any remaining initialization wait. These phases overlap. Mac one-shot inference threads request user-initiated QoS. No persistent model process served the cold runs.

Both Windows and Mac batches met the p95 target. **Linux missed it on the repeat.** Only Windows stayed below 500 ms for every final sample. In development, detector-first p95 was 683.60 and 555.10 ms on Linux, plus 663.53 ms with both guests running. Windows recorded 372.94, 384.62 and 384.27 ms with one 515.94 ms launch. Before the Mac scheduling change p95 was 632.07 and 596.17 ms. Both VMs were off for the Mac runs. The shared Mac reported 9.8% CPU idle and 254 MB unused during one earlier batch. Host contention varies and these sequential comparisons cannot isolate a scheduling effect. Wayland chooser time is excluded because the Linux measurements used X11.

## Independent detector and OCR checks

Run `python scripts/accuracy.py` in the configured vision environment. On macOS and Linux, add `--bridge /path/to/detector.so` to use the matching release build's CPU bridge. The script prints per-scene and pooled counts. Each input edge is tested on the same 264 controls across ten synthetic scenes. Eight 1280 × 720 scenes cover light and dark regular, small, dense and decoration-only layouts. Two 1920 × 1080 scenes mix four button sizes and repeated captions.

The table gives precision / recall percentages. Each expected control and prediction can match only once. Raw regions require intersection over union of at least 0.5. Localized OCR requires an exact caption with its predicted centre in the expected control. The final button must have the right role, exact caption and at least 0.5 overlap by intersection over union.

| CPU path and font | Edge | Raw regions | Localized OCR | Labelled buttons | Mixed captions / 96 |
| --- | ---: | ---: | ---: | ---: | ---: |
| macOS ARM64, Arial | 512 | 86.23 / 90.15 | 100 / 96.97 | 100 / 84.09 | 92 |
| macOS ARM64, Arial | 640 | 88.89 / 90.91 | 100 / 98.48 | 100 / 89.39 | 96 |
| Debian ARM64, DejaVu Sans | 512 | 85.87 / 89.77 | 96.50 / 93.94 | 96.64 / 87.12 | 88 |
| Debian ARM64, DejaVu Sans | 640 | 89.22 / 90.91 | 96.54 / 95.08 | 96.73 / 89.77 | 91 |
| Windows x64, Arial | 512 | 86.55 / 90.15 | 97.21 / 92.42 | 96.80 / 80.30 | 92 |
| Windows x64, Arial | 640 | 88.89 / 90.91 | 97.25 / 93.94 | 96.98 / 85.23 | 96 |

Compared with `a6a6e54`, extra localized OCR predictions at **each** resolution fell from 99 to 0 on Mac, 105 to 9 on Debian and 106 to 7 on Windows. Correct localized captions and correctly labelled buttons were unchanged in all six comparisons. Neither decoration-only scene produced any text. Short readings are checked for continuous flat border strokes extending beyond both ends of the reported box or the geometry and colours of a segmented ring. This filter can miss textured and antialiased icons. These ten synthetic scenes do not estimate accuracy on arbitrary desktops.

The table uses live-frame processing. A separate static-image check at 640 recovered 96/96 on macOS and Windows with no extras, and 91/96 on Debian with one extra. The fallback tries at most 64 detector regions when at least four regions are present and there are fewer than half as many page text lines as regions. It normalizes light and dark flat interiors and reads each likely caption as a single line. A weak merged page line can be replaced when at least two separate readings corroborate the split. Textured, multi-line and icon-only controls remain outside this check.

All runs used ONNX Runtime 1.32.0. Debian used the native bridge and Tesseract 5.5.0. Windows used the Python binding and Tesseract 5.5.4. Mac used Tesseract 5.5.4 and produced identical live scene counts through both bindings.

### Crowded toolbar captions

**All six tested configurations now read 84/84 captions with zero extras.** The four unlabelled toolbar scenes also produced zero readings. The runs covered Arial on Windows x64 and both detector paths on macOS ARM64, plus DejaVu Sans on Debian ARM64 with the pinned wheel, optional LSTM-only library and distribution Tesseract 5.5.0. All other accuracy report sections were unchanged for the matching configurations.

The missing caption was “Open file” on the dark 1× toolbar. The pinned reader assigned the page line a score of 0.461 after reading parts of the border as text. It now remains available as a hint for a separate high-confidence crop. The live threshold stays at 0.5 and a weak hint cannot label a control on its own. Debian's package also read a trailing underscore at the lower border. Removing that artifact requires a weak page reading, a closing border, a strong crop and a visibly blank margin. Checks preserved a genuine underline and an internal underscore, and suppressed a contradictory low-confidence reading. The accuracy script now requires zero missed captions and zero extras on each toolbar scene.

#### Previous toolbar measurements at eac3d59

The new scenes in `scripts/accuracy.py` draw 21 actions on three shaded toolbars. They include repeated labels, short gaps, mixed type sizes, light and dark themes, and 1× and 2× rendering. Four matching blank images expose spurious detections. Scoring requires exact text with a predicted centre inside the correct control. A repeated word on another button earns no credit. These are synthetic controls with a 640-pixel detector input.

If a sparse page read includes a border and spans multiple detected controls, Magister tries up to twelve single-line crops. It checks that the readings agree with the original text before replacing a row and restores sparse page mode afterwards. On Debian, one merged line began each caption with a standalone exclamation mark and ended with a vertical bar. The recovery checks that entire repeated pattern against the separate readings so punctuation inside a caption is retained.

| Environment | Exact localized captions / 84 | Extra readings | Extras on four blanks |
| --- | ---: | ---: | ---: |
| macOS Arial before recovery | 58 | 36 | 0 on two 1× blanks only |
| macOS Arial, Python and native detector | 84 | 0 | 0 |
| Windows Arial | 84 | 0 | 0 |
| Debian DejaVu Sans, pinned wheel and optional library | 83 | 0 | 0 |
| Debian DejaVu Sans, distribution Tesseract 5.5.0 | 83 | 1 | 0 |

The first version scored 79/84 with two extras on the distribution package and failed the light 2× scene. The repeated-border correction passed the existing threshold without lowering it. The previous mixed, multiline and detector results held for matching dependencies. All environments retained 16/16 two-column captions and 16/16 separate actions.

## Real application accuracy

### Multiline captions across columns

**16/16 exact captions and 16/16 independent actions on each platform.** Both Linux OCR packages, both Mac detector bindings and the Windows Python detector passed with zero false joins. The ten original scene reports, static mixed and earlier wrapped-caption scores matched the previous build with the corresponding dependencies. Linux again matched 34/34 seeded labels in the eight real application windows.

The grouping pass distinguishes a detector box that hugs individual words from a separate control with its own border or background. It can re-read up to four ambiguous short lines. Recovering a colon requires visible trailing ink and a new recognition agreeing on the preceding text. Case corrections must preserve the letters and improve confidence. The checks also verify that retries restore sparse page mode. These scores cover the fixed two-column layouts, fonts, themes and scales below.

#### Previous measurements at 9a627cf

The expanded `python scripts/app_ocr.py` check matched **34/34** seeded labels with each Linux OCR package in eight disposable Mousepad and Zenity windows. The previous binary matched 33/34 on Debian. Its 1× three-line prompt remained split. Both scales now produce a single parent with three ordered OCR lines and their original boxes. Unscored window chrome remains outside the denominator.

`python scripts/accuracy.py` also checks two columns of interleaved text, three-line captions, punctuation, a dividing rule and adjacent actions on light and dark backgrounds at 1× and 2×. A group must preserve each child's location, reading order and text. The exact score additionally requires every character to match the reference.

| Platform | Correctly grouped | Exact captions | Exact three-line captions | Independent actions kept separate |
| --- | ---: | ---: | ---: | ---: |
| Linux, both Tesseract versions | 12/16 | 10/16 | 8/8 | 16/16 |
| macOS, native and Python detector | 14/16 | 14/16 | 6/8 | 16/16 |
| Windows, Python detector | 14/16 | 14/16 | 6/8 | 16/16 |

No independent action was joined in these scenes. Linux lost a colon that signals a title-case continuation and misread capitalization in two grouped captions. The previous Mac grouping scored 0/16 exact captions on the new scenes. With each host's previous OCR package, the ten original scene scores, static mixed captions and earlier multiline scores were unchanged. Switching Debian to the pinned wheel changed exact static mixed captions from 91 to 95 of 96 and localized OCR at 512 pixels from 248 to 249 of 264, with 10 false positives instead of 9.

### Previous application coverage at fe5b5a0

Run `python scripts/verify_live.py application extra` and `python scripts/browser.py` in an English test session with the native providers configured. The checks declare the denominator before inspection and require unique, non-sensitive names with the expected role, provider and stable ID across both reads. All the scored controls also returned bounds. This measures selected controls only. It does not establish full-tree precision or pixel accuracy of their rectangles.

| Provider | Desktop applications | Multi-process browser |
| --- | --- | --- |
| macOS AX | Calculator 15/15, Grapher 2/2 | 66/66 |
| Windows UIA | Character Map 3/3, IExpress 2/2 | 66/66 |
| Linux AT-SPI | Mousepad 6/6, Zenity 3/3 | 66/66 |

The controlled browser page contains 64 channel buttons, a persistent selection and a renamed button. The hidden control stayed absent. The two hardware-rendered `--gpu` checks on Mac and Windows also matched 66/66. Coverage issues elsewhere included missing bounds and excluded foreign subtrees. Mousepad exposes top-level submenu owners as menus, which corrected an initial role mismatch in the test.

On Linux, `python scripts/app_ocr.py` starts its own Xvfb and private session bus. It needs Mousepad, Zenity, D-Bus, Xvfb, xauth and the X11 vision environment. It captures only a named XComposite pixmap for each disposable child after checking the window PID. It passes private temporary images to `inspect-image` and removes them on exit. Production live pixel grants are unchanged.

**28/28 exact caption matches, zero duplicate expected labels.** Mousepad matched 8/8 document lines and both Zenity layouts matched 3/3 labels at each scale. At `35317bd`, the two narrow headings were split into separate “Check” and “preview” nodes, giving 26/28 exact matches. The new grouping emits “Check preview” with both line nodes and their original boxes beneath it. These results exclude other window chrome. A prior diagnostic observed a dialog icon read as “@” and a split title. Whole-window precision remains unknown.

The additional `scripts/accuracy.py` scene tests two short wrapped labels and two independent lines separated by a horizontal rule. Mac, Windows and Linux each matched 2/2 grouped labels and kept 2/2 independent labels separate at both 1× and 2×. Neither the previous ten-scene scores nor static mixed-label counts changed. The heuristic uses a lowercase continuation, similar glyph heights, a short gap, alignment, detector ownership and a clear horizontal band. It limits grouping to four lines and 160 characters. Title-case continuations can remain split, and closely spaced independent lowercase lines can be misgrouped.

### Repeated renderer loss in one session

**All 95 renderer losses recovered across eight sessions.** All 190 loss and restoration transitions replayed exactly. The 510 subsequent edits retained all 66 current control identities and replayed without resync. Each test kept the same browser process, DevTools target, Magister session and revision history. Only the harness requested a crash and reload. Automatic reload by the application remains untested.

| Desktop | Sessions | Recoveries | Loss observed ms | Reload to recovery ms | Edits | Notifications during edits |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Debian ARM64 X11, AT-SPI polling | 2 | 25/25 | 46–304 | 77–387 | 150/150 | 0 |
| macOS ARM64 AX | 3 | 35/35 | 250–656 | 72–164 | 180/180 | 180 |
| Windows x64 UIA | 3 | 35/35 | 109–120 | 103–125 | 180/180 | 720 |

Run these in separate disposable profiles. On headless Linux prefix each command with `bash scripts/x11-session.sh`. The extra GPU run was performed on Mac Metal and Windows D3D11 only. Both verified hardware WebGL after each reload.

```sh
python scripts/browser.py --launch --navigate --renderer-loss 10 --edits 3
python scripts/browser.py --launch --navigate --renderer-loss 15 --edits 8
python scripts/browser.py --gpu --renderer-loss 10 --edits 3
```

Each loss must remove every retired control ID and return `UNKNOWN_NODE` for a stale subtree. Each reload must recover all labels with fresh IDs. The 15-cycle sessions retired 990 IDs each. After 120 edits the original revision 2 was outside the 64-delta history. A request from that revision correctly required resync to revision 161 on Linux and 167 on Mac and Windows. The resulting snapshot matched the last edited tree on each desktop.

One additional Mac launch returned `NATIVE_UNAVAILABLE` before a session opened. Registration took 5,830 ms, beyond the five-second age check for the initial AX window retry. The ordinary launch and subsequent repeated-loss sessions passed. This startup failure is separate from recovery once a session is open.

### Chromium renderer loss and recovery

Run `python scripts/browser.py --renderer-loss --launch --navigate --edits 8 --runs 5` in a graphical session. On headless Linux prefix it with `bash scripts/x11-session.sh`. Each desktop also ran one two-edit pilot. Mac and Windows each added one `--renderer-loss --gpu --edits 4` run with Metal or D3D11 respectively. A separate ordinary launch without renderer loss replayed two edits on each desktop.

| Platform | Recovered sessions | Loss observed ms | Reload to recovery ms | Exact transitions / total | Subsequent edits replayed |
| --- | ---: | ---: | ---: | ---: | ---: |
| Debian ARM64, X11 AT-SPI polling | 6/6 | 44–52 | 69–159 | 12/12 | 42/42 |
| macOS ARM64, AX | 7/7 | 406–761 | 76–253 | 14/14 | 46/46 |
| Windows x64, UIA | 7/7 | 114–126 | 105–121 | 12/14 | 46/46 |

Only the harness uses a private DevTools pipe. It attaches to the exact fixture URL in its disposable browser, requests `Page.crash` and waits for confirmation. Magister receives the browser PID and inspects native accessibility. The loss interval includes forced reads until all 66 controls and their old IDs disappear, change verification and a stale subtree request that must return `UNKNOWN_NODE`. The harness then explicitly reloads the page and waits for confirmation. Recovery includes checking that all controls returned with new IDs in the same browser and inspection session.

Windows required one full resync on removal and one on restoration. The other 38 transitions replayed exactly. All 134 subsequent edits retained control identities. Windows reported 184 notifications and macOS 46. This checks one loss per session with an explicit reload. Automatic application recovery, repeated losses in one session and physical Linux GPU rendering remain unverified.

### Repeated Chromium edits

The test renames one button at a time and moves it on subsequent edits. Each transition checks the 66 button identities, changed bounds, hidden control exclusion, the updated subtree and replay against the resulting snapshot. Windows also requires a UIA notification for every edit. These are controlled local pages in isolated browser profiles. The test uses no synthetic keyboard or pointer input.

| Platform | Fresh profiles | Replayed edits | Provider notifications | Full resyncs |
| --- | ---: | ---: | ---: | ---: |
| Windows x64 UIA | 15 | 165/165 | 669 | 0 |
| macOS ARM64 AX | 5 | 136/136 | 136 | 0 |
| Debian ARM64 AT-SPI | 4 | 124/124 | 0 (polling) | 0 |

All 24 sessions reached 66 controls without worker startup recovery. On each desktop, `python scripts/browser.py --launch --navigate --edits 100` exercised document replacement and 100 consecutive edits. The Mac and Linux runs also used `--launch --navigate --edits 8 --runs 3`. Windows used `--launch --navigate --edits 4 --runs 10`. The Mac Metal and Windows D3D11 runs used `--gpu --edits 12`. Linux ran under Xvfb with `bash scripts/x11-session.sh`.

The unchanged native providers were exercised across two builds. The three shorter Mac and Linux navigation cycles and the first 12 Windows sessions used eac3d59 with the new test script. The rebuilt binaries completed the Mac and Linux 100-edit sessions, Mac GPU session and three additional Windows sessions (one GPU edit, four launch edits and eight launch-with-navigation edits). This verifies repeated changes and profile replacement over minutes. It does not establish durability over hours or recovery after a deliberate renderer crash.

### Linux Chromium startup recovery

#### Windows Chromium notification ownership

With comtypes 1.5.1 on Windows x64, the isolated UIA property-change callback reproduced the heap failure (`0xc0000374`) with and without sender access or retained element proxies. Retaining proxies without subscribing and subscribing to structure events alone both passed. The failing bounding-rectangle event carried a double array. In a controlled callback test, comtypes attempted to clear both a borrowed string and a borrowed array when it destroyed the local copy of the input VARIANT. Clearing only the copied type tag left the caller's header and data intact. Both destructor calls then saw an empty value.

The provider now subscribes to Chromium events again. A separate transient `E_FAIL` from `ElementFromHandleBuildCache` occurred during document replacement in one of eight development probes. During the existing launch interval only, the provider waits 40 ms, rechecks the original target and retries that read once. Eight subsequent immediate launches passed, six with navigation. All reached 66 controls with edit notifications. Normal GPU, startup and navigation checks also preserved all 66 identities through the edit. The GPU check used ANGLE D3D11 on an RTX 5090. Branch invalidation read one branch and reused two. Four popup transitions passed. The original historical exit without a diagnostic code remains unattributed.

#### First-window readiness on three platforms

Run `python scripts/browser.py --launch` and `python scripts/browser.py --launch --navigate` on an interactive desktop, or prefix both with `bash scripts/x11-session.sh` on headless Linux. Opening starts at process creation on Linux and Windows and at NSRunningApplication registration on Mac. The test records how many expected controls were visible at open before refreshing. It requires a separate renderer, all 66 controls, stable identities across the subsequent edit and successful replay or explicit resync.

* On Debian, two of three initial launches returned `NATIVE_UNAVAILABLE`. The third needed a replacement worker. The provider now checks for AT-SPI membership and the first child during the first 2.5 seconds of process life. It checks the start tick while waiting and the Rust host verifies process identity before accepting the opening snapshot. Six immediate launches, including three document replacements, passed without a replacement worker. Opens took 190–879 ms. Two first-renderer checks and an ordinary launch also passed.
* On macOS, Chrome could already be registered while AX returned `kAXErrorCannotComplete` and no window. Only the first read of a recently launched process can wait for a window. It rechecks permission and target lifetime during a two-second retry budget. Immediate registration, immediate registration with navigation and first-renderer checks passed. A further navigation took ten window retries and two refreshes to reach 66 controls. Metal rendering passed. Opening before registration can still return `TARGET_GONE`.
* On Windows, opening at launch initially returned `TARGET_GONE` after 197 ms. The provider now holds a process handle while waiting for a unique visible window during the first 2.5 seconds of process life. This exposed a second failure. Three traced runs reached 66 controls and then lost the worker with native exception `0xc0000374`. Chromium widget windows now use synchronous UIA reads without event subscriptions or retained element proxies. Five immediate launches including two replacements and a D3D11 check passed. The five opens took 257–309 ms and initially had zero expected controls. Other windows retained event-driven branch reuse and passed popup checks. The precise source of heap corruption remains unconfirmed.

The readiness budgets limit retries. An individual OS call can run past them. These observations reproduce specific startup races and do not establish the cause of the historical uninstrumented provider exit.

#### Previous document replacement investigation

Chromium 156 on Debian reproduced a failure **after** open. One of five early launches opened with zero test controls, refreshed to 66 and lost the worker on a later change query. A controlled navigation from an empty test page reproduced a segmentation fault while releasing previous AT-SPI identities. Keeping only scalar identities still produced a fault during GLib event dispatch. These traces do not explain the earlier uninstrumented exit during open.

The Linux provider polls applications that report the Chromium toolkit and tracks AT-SPI bus names and object paths across reads. Other toolkits retain event-based invalidation. Run `bash scripts/x11-session.sh python scripts/browser.py --navigate` for the controlled document replacement, or `--early` for first-renderer startup. Five replacements, five early launches and one ordinary launch returned all 66 controls, stable IDs across the subsequent edit and a replayable change without a worker retry. All five replacements began at zero and reached 66 within two forced reads. One test runner failed during portal mount cleanup after the browser check passed. Cleanup now rechecks the private mount and the remaining four checks completed. GTK branch reuse and popup checks passed.

Chrome navigation and hardware-rendered edits also passed on macOS and Windows with the usual 1.5-second settling delay. An exploratory immediate Mac open returned `NATIVE_UNAVAILABLE`. Immediate AX readiness remains unverified.

#### Earlier recovery checks

Five ordinary launches and two controlled startup faults each used a fresh profile in a private X11 session. For one fault the first worker read the open request and exited without a reply. For the other it returned `NATIVE_UNAVAILABLE`. Each replacement worker opened the original browser and reported the corresponding recovery reason. All seven runs scored 66/66 on both reads with stable identities and a successful renderer edit. macOS Metal and Windows D3D11 also passed the same control and edit checks. This validates recovery from the observed failure class. The earlier intermittent exit has no confirmed underlying cause.

Run `cargo test --release --locked --test contract native_startup_recovery_is_bounded` on Linux to exercise both recoverable cases, persistent exit, denial, truncated data and exclusion of StudioDemo. A separate 20-second sleeping provider returned `PROVIDER_TIMEOUT` after 15.014 seconds on Mac. No retry is made on an expired deadline. The Linux retry waits 100 ms, verifies process identity and shares the original deadline. Healthy sessions are never reopened by this mechanism.

## Previous large canvas under three CPU competitors at b02d703

Run `python scripts/bench.py --load 3 large` on a noninteractive capture path. Each row measures 30 cold CLI processes, then 100 forced unchanged MCP reads after five warmups, then ten alternating edits. The three additional processes each run a single-threaded factorial loop throughout the measurement. CPU counts differ across machines, so this represents different levels of saturation. The fixture draws 24 labels and reveals a 25th on edit. Timed CLI checks require live capture, the detector and several anchors. Separate live tests require the exact label set, stable IDs and successful delta replay.

| Platform | Cold p50 / p95 / max ms | Refresh p50 / p95 ms | Edit p50 / p95 ms | CLI / MCP snapshot bytes |
| --- | ---: | ---: | ---: | ---: |
| Windows x64, 32 logical CPUs | 359.79 / 386.97 / 407.20 | 30.80 / 32.76 | 99.47 / 118.01 | 8846 / 19405 |
| Debian ARM64 VM, four vCPUs, first integrated run | 465.17 / 1047.52 / 1093.19 | 12.96 / 18.24 | 183.11 / 196.43 | 7862 / 17265 |
| Same guest, repeat | 301.80 / 480.09 / 1142.29 | 14.05 / 22.79 | 171.54 / 190.00 | 7862 / 17265 |
| macOS ARM64, 12 logical CPUs, VM stopped | 356.89 / 411.75 / 435.19 | 118.79 / 142.59 | 220.66 / 258.33 | 7713 / 16939 |

The 500 ms goal is a cold p95 target. The Linux repeat had one launch above a second. The first integrated VM run missed by a wide margin. Near the end of the first Mac measurement the shared host reported 4.94% CPU idle and 335 MB of unused memory. There was no control over unrelated host activity. These results cannot establish a reliable upper bound. MCP timing ends at the last response byte. Fixture settling is excluded from edits, whose p95 equals the maximum at this sample count.

Linux and macOS now use the pinned runtime's C interface when available. The model and OCR checksums are unchanged. In 12 alternating pairs before resizing, the original and direct runtime paths produced identical large-canvas roots. Their median launch times were 573 and 449 ms. The small Linux configuration then reduced the detector long edge to 512 pixels on large live inputs. It uses one detector thread alongside OCR. The detector can group regions differently, as the payload change shows. The label comparison does not establish general detection accuracy. The inspector still captures the full frame, reads accessibility and runs both models on cold starts. No persistent service participates in the cold measurement.

Development p95 values on the VM, in ms, were 907b25f, current baseline 758.56, Native bridge trial 775.84, Native bridge with grant guard 625.88, Overlapped imports 572.80, Single detector thread 524.33, Direct X11 protocol 501.61, One-shot cache omitted 643.69, 512-pixel trial 421.28. The 512-pixel trial recorded 331.36 / 421.28 / 436.42 ms cold p50 / p95 / max. The load varied between runs. Individual changes cannot be assigned the full differences. On Windows an earlier trial recorded 400.14 ms p95. Earlier Mac runs with and without the running VM recorded 604.23 and 503.08 ms respectively before removing duplicate system queries and an RGBX copy. The final Mac capture phase alone took 131.30 ms p95 on unchanged frames.

## Earlier large canvas and CPU contention at 907b25f

The large 1200 × 720 canvas has a chart, a progress track and 24 initial OCR labels. The edit reveals a 25th. [Live checks](../PROGRESS.md) verified the whole label set, stable IDs and exact replay. The timed CLI checks require capture, model use and several anchor labels. Vision coverage is partial. Each MCP refresh captures live pixels, even when the image is unchanged. The worker retains one private copy of model results per session and reuses it only when a SHA-256 digest of the whole raster, pixel mode, dimensions and scale match. A changed frame runs the models again.

| Release path | Cold p50 / p95 / max ms | Unchanged refresh p50 / p95 ms | Edit p50 / p95 ms | CLI / MCP snapshot bytes |
| --- | ---: | ---: | ---: | ---: |
| M4 Pro macOS 26.7 ARM64, 1× ScreenCaptureKit | 356.71 / 512.53 / 514.79 | 123.23 / 141.09 | 196.06 / 207.18 | 7713 / 16939 |
| Ryzen 9 9950X Windows x64, PrintWindow | 354.17 / 383.49 / 515.73 | 30.90 / 32.16 | 92.59 / 109.98 | 8846 / 19405 |
| Debian 13 ARM64 VM, X11, no added load | 220.70 / 251.27 / 262.45 | 14.56 / 16.44 | 104.23 / 113.73 | 7632 / 16765 |
| Same VM, three CPU competitors | 408.18 / 723.27 / 1006.92 | 13.71 / 17.71 | 179.53 / 220.01 | 7632 / 16765 |
| Same loaded VM, smaller 540 × 290 complex canvas | 313.52 / 436.00 / 528.39 | 6.34 / 11.37 | 141.73 / 221.78 | 1908 / 4261 |

Each row uses 30 new processes, then 100 timed forced reads after five warmups in one MCP session. Ten alternating insertions and removals exercise changed pixels. Edit time covers the changes request through its last response byte, excluding fixture settling. The client checks revision, label presence and nonzero detector time on each edit. With ten samples, edit p95 is the maximum. Reported sizes are the last CLI and forced MCP snapshot sizes. Picker time is excluded. No interactive Wayland throughput is inferred.

On the large canvas, p95 capture / frame comparison and result copy took 134.22 / 1.34 ms on Mac, 23.16 / 1.92 ms on Windows and 7.21 / 2.25 ms on loaded Linux. ScreenCaptureKit dominates the Mac refresh. The Mac and loaded Linux large cold p95 exceeded 500 ms. Even Windows recorded a launch over budget.

### Loaded baseline

The four-vCPU VM ran three additional single-threaded factorial loops for the measurement. With the same fixtures and the c692d3c worker, forced unchanged p95 was 196.29 ms for complex and 463.53 ms for large. Reusing inference reduced these to 11.37 and 17.71 ms. The baseline large edit required a resync and included a false chart label, so its payload and edit cost are not directly comparable.

Cold p95 was 535.68 / 457.45 ms for complex / large at baseline, versus 436.00 / 723.27 ms in the final run. Two detector threads gave 781.45 / 758.25 ms, so the worker retains four. A separate two-thread run overlapping desktop setup reached 958.96 / 910.72 ms. Scheduling and host activity varied between runs. These results do not establish a consistent cold improvement.

Run `python scripts/bench.py large` and `python scripts/bench.py --load 3 complex large` on a noninteractive capture path. The competitors stop at the end of the run or after five minutes. A premature exit fails the run. Concurrent client throughput remains unmeasured.

## Earlier complex canvas, Linux scale and popups

StudioDemo draws Export, Validate, a coloured bar chart and a progress track. It exposes the same canvas metadata as the flat test. The inspector must read the live pixels. The benchmark rejects offscreen rendering, missing labels, flat segmentation and OCR-only fallback. A separate live check compares the complete OCR label list before and after Project JSON appears and verifies exact replay. The estimates describe partial visual coverage.

| Release desktop | Pixels | Cold p50 / p95 / p99 ms | Fresh MCP p50 / p95 ms | CLI / MCP bytes | Flat cold p95 ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| M4 Pro, macOS 26.7 ARM64, ScreenCaptureKit | 1080 × 580 | 340.71 / 420.36 / 440.54 | 167.12 / 197.81 | 1775 / 3967 | 308.83 |
| Ryzen 9 9950X, Windows x64, PrintWindow | 540 × 290 | 345.91 / 378.13 / 388.49 | 62.44 / 66.19 | 1542 / 3461 | 283.72 |
| Debian 13 ARM64 VM, Xvfb and XComposite | 540 × 290 | 199.43 / 360.47 / 371.13 | 69.41 / 92.13 | 1908 / 4261 | 179.21 |
| Same VM, private Sway portal and PipeWire | 540 × 290 | 237.94 / 274.85 / 301.49 | 87.00 / 107.09 | 1911 / 4267 | 271.40 |

All 120 complex CLI launches in these isolated runs completed under 500 ms. With 30 trials, p99 is the maximum. A development run of the Wayland workload alongside other work on the host recorded 811.56 ms p95 and 965.76 ms maximum. The VM had four virtual CPUs. The [Wayland setup](../PROGRESS.md#wayland-capture) used a local shared-memory build of xdg-desktop-portal-wlr and a single test output. Session negotiation is included. Interactive picker time, first installation and general desktop workloads are unmeasured.

### Forced complex refreshes

100 timed snapshots per path after five warmups. Times cover client send through receipt of the last response byte. The provider phase p95 values below overlap. Each refresh reads live pixels. Each series ends with an edit and a delta check.

| Desktop | Native ms | Capture ms | Detection ms | OCR ms |
| --- | ---: | ---: | ---: | ---: |
| Mac | 7.86 | 141.80 | 33.07 | 49.40 |
| Windows | 6.60 | 18.07 | 31.32 | 44.32 |
| Linux X11 | 10.60 | 4.80 | 67.70 | 78.00 |
| Linux Sway | 5.03 | 32.88 | 65.95 | 70.00 |

The previous Mac worker at 73990e5 measured 508.53 / 637.60 ms cold p50 / p95 on the new fixture. The new worker loads both verified models alongside the first native read, skips ONNX graph rewrites, bounds thread counts and overlaps detection with OCR on colour-rich frames. Tesseract receives grayscale bytes at logical resolution on high-density screens. Output boxes stay in surface pixels. A 50/100 live OCR threshold suppressed spurious chart labels on Mac and Windows. Faint text may be lost. Nested detections now retain identity on unchanged frames.

Run `python scripts/exercise.py complex canvas` then `python scripts/bench.py complex canvas` with both models installed and a permitted capture path. On a compatible private Sway test host, prefix the commands with `bash scripts/portal-wayland.sh`. The [progress document](../PROGRESS.md) describes the test backend and scope checks.

## Earlier flat canvas and subtree milestone at 73990e5

| Desktop | Canvas pixels | Cold p50 / p95 / p99 ms | Fresh MCP p50 / p95 ms | Native cold p95 ms |
| --- | ---: | ---: | ---: | ---: |
| Apple M4 Pro, macOS 26.7 ARM64, ScreenCaptureKit | 1080 × 580 | 287.89 / 307.42 / 308.46 | 139.32 / 154.87 | 186.16 |
| Ryzen 9 9950X, Windows x64, PrintWindow | 540 × 290 | 219.62 / 252.25 / 261.15 | 30.96 / 32.56 | 189.49 |
| Debian 13 ARM64 VM, Xvfb and XComposite | 540 × 290 | 144.64 / 250.91 / 407.15 | 13.31 / 27.79 | 78.48 |

All 90 cold canvas launches in the final run returned live capture, OCR evidence and Export in under 500 ms. Each launch created a new process and worker. The desktop, app and OS caches were already running. A development run on the Mac recorded 350.98 ms p95 with a 953.88 ms maximum. The target is a percentile for this workload. First launch after installation and arbitrary desktops can take longer.

The worker now starts verified English OCR while the native query runs. On flat surfaces it checks that the background and inferred panels explain all RGB pixels outside OCR glyph bounds within four levels per channel. These nodes carry inferred fields and capped confidence. Remaining unexplained pixels trigger detector inference when weights are installed. An independent image test adds an unlabeled shape to verify that routing decision. The measured canvas used the flat path. The Linux guest had the English model only. The Mac and Windows hosts also exercised ONNX on imported images. The benchmark rejects offscreen fixture renders.

macOS 26 uses window-scoped SDR screenshots and overlaps window discovery with AX. The macOS 14–15 capture path was retained and has no new timing here. Windows uses a direct GDI bitmap. Neither path captures a display crop. [Progress](../PROGRESS.md) records the separate subtree and display checks.

Reproduce with `python scripts/bench.py canvas native`. Fresh timings cover 100 forced MCP snapshots after five warmups. The release checks also exercised 100 forced native reads per host. Their p95 values were 6.49 ms on Mac, 12.12 ms on Windows and 6.67 ms on Linux X11.

## Earlier native milestone at 2d857ae

The following tables retain the previous baseline. Canvas resolution, capture API and inference path changed between milestones.

### Cold launch

| Provider and host | Prior p50 / p95 ms | Current p50 / p95 ms | Current p99 ms | Bytes |
| --- | ---: | ---: | ---: | ---: |
| AX, Apple M4 Pro, macOS 26.7 ARM64 | 286.83 / 373.50 | 138.13 / 206.39 | 241.26 | 928 |
| UIA, Ryzen 9 9950X, Windows x64 | 451.84 / 484.41 | 152.85 / 184.24 | 216.10 | 930 |
| AT-SPI2, Debian 13 ARM64, Xvfb | unavailable | 48.91 / 69.56 | 204.61 | 1115 |
| AT-SPI2, Debian 13 ARM64, Weston | unavailable | 52.91 / 86.29 | 92.73 | 1115 |
| Mac canvas, 540 × 290, ScreenCaptureKit, detector and OCR | 1030.04 / 1649.91 | 575.67 / 769.45 | 937.43 | 1053 |

The native p95 fell by 45% on Mac and 62% on Windows. Both before and after runs used accessibility-approved desktop sessions. The Mac baseline was polling. The final run also subscribed to events. Linux used a four-vCPU ARM64 virtual machine with 5 GiB RAM. No earlier Linux baseline exists. All four native paths were faster than the 500 ms p95 budget even including startup.

Canvas latency exceeded 500 ms in this earlier run. The native budget assumes a ready worker and excludes pixel interpretation. The Mac bridge and overlapping model load improved cold canvas p95 by 53% in this comparison. Startup varies with machine load and first-time library validation. A second optimized run measured 1,217 ms p95 for the canvas. Development builds could reuse the compiled macOS bridge on the same filesystem. Standalone extraction and first installation may be slower.

### Forced fresh reads

100 timed requests after five warmups, from MCP client send through the final response byte. The inspector refreshes the provider each time. Earlier measurements that coalesced reads during the polling interval are excluded.

| Path | p50 / p95 ms | Provider traversal p50 / p95 ms | MCP bytes |
| --- | ---: | ---: | ---: |
| Mac AX | 0.67 / 6.71 | 0.44 / 6.36 | 2125 |
| Windows UIA | 6.78 / 12.06 | 6.28 / 11.46 | 2129 |
| Linux AT-SPI2, X11 | 3.60 / 4.16 | 3.10 / 3.61 | 2533 |
| Linux AT-SPI2, Wayland | 3.13 / 3.75 | 2.68 / 3.44 | 2533 |
| Mac canvas | 138.23 / 151.21 | capture 98.20 / 109.73 | 2395 |

The Mac canvas also spent 28.45 / 35.98 ms in detection and 6.30 / 7.54 ms in OCR. Aether v6 Nano ran on the CPU with four ONNX Runtime threads. No cloud service was involved. Native coverage was complete for the scoped provider traversal on these fixtures. Vision coverage is partial. The fixture is too small to infer accuracy for arbitrary desktop applications.

## Earlier cache and serialization baseline

The original release configuration measured 1,000 warmed MCP requests per operation, including text and structured responses. The 1,000-control tree was generated by a synthetic publisher and contained about 203 KB of structured JSON. The cached change had one field. These checks measure cached IPC separately from freshness.

| Operation | Mac p50 / p95 ms | Windows p50 / p95 ms |
| --- | ---: | ---: |
| Cached one-field change | 0.035 / 0.055 | 0.033 / 0.065 |
| Cached tree | 2.607 / 3.258 | 2.847 / 3.177 |
| Rust serialization, 236,041 bytes | 0.176 / 0.198 | 0.171 / 0.260 |
| Reconcile, validate and encode one edit | 2.487 / 3.682 | 2.487 / 3.264 |
| Buffered atomic file replacement, no fsync | 0.134 / 0.262 | 0.376 / 0.479 |

Run `python scripts/bench.py native` on a configured desktop, or add `canvas` for a supported pixel path. After generating image samples, use `python scripts/bench.py cache images` to measure the publisher cache and 1080p PNG. Run `cargo run --release --locked --example phases` to isolate Rust work and disk I/O. Raw results are local and the benchmark script replaces its report each invocation.
