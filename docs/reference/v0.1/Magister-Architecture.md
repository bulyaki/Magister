# Magister

**Desktop automation for AI agents**

Code Pro Quo Ltd  /  Architecture proposal 0.1  /  24 December 2026

Give an agent a nested JSON description of a live application or a screenshot. Let it rehearse a workflow once, then run the same steps locally as a regression test or a recorded product demonstration.

```mermaid
flowchart TD
  A["Desktop APIs"] --> M["Session service"]
  B["Authorised DOM"] --> M
  C["Optional app SDK"] --> M
  D["Local vision and OCR"] --> M
  M --> E["Nested JSON and changes"]
  E --> F["Agent"]
  F --> G["Validate scoped actions"]
  G --> H["Live application"]
  H --> A
  H --> D
  M --> J["Test evidence"]
  H --> K["Local recording"]
```

**Design decision**

Keep a live UI tree on the user's machine. Publish the first useful result immediately, enrich uncertain regions locally and let the agent request changes. The agent needs no continuous video feed. Analysis and recording stay local.

### Reading guide

- 02 - 05  Runtime, component choices and platform coverage
- 06 - 08  Optional SDK, screenshot parsing and element identity
- 09 - 12  JSON files, change tracking, MCP and action safety
- 13 - 16  Automated tests, demo recording, latency and verification
- 17 - 20  Public builds, release gates and engineering sources

## 02  One local service per user session

The agent proposes a goal or a batch of actions. A persistent local service manages UI updates, timing, permissions and verification.

### Process boundaries

| Component | Responsibility and boundary |
| --- | --- |
| magister mcp | Small Rust adapter using rmcp for Model Context Protocol (MCP) over stdio. Validates each request. The CLI and language bindings share the same local protocol. [7](#ref7) [8](#ref8) |
| magisterd | Runs in the signed-in desktop session. Owns grants, session scope, immutable tree versions, the action queue and an expiry timer. Keep one input lease per interactive seat. |
| Platform worker | Enumerates accessible surfaces, subscribes to events and performs allowed input. Isolate slow apps behind deadlines. A worker restart invalidates its handles. |
| Vision worker | Loads approved local models once. Receives only allowed image regions through bounded shared buffers. Has no input or network authority. |
| Recorder | Consumes approved frames and a monotonic event log. Applies privacy masks before encoding. An encoder stall cannot block input or the UI tree. |
| Local control panel | Shows the selected windows, active capabilities and recording indicator. Offers pause, stop, grant revocation and immediate deletion of the session. |

### Request and event flow

**1   Attach**  The user chooses an application, its owned dialogs or a display. The broker checks each capability and returns an opaque, expiring session token.

**2   Observe**  Read a bounded native subtree. Merge any live SDK information. Publish a revision, then schedule local vision for gaps if capture was approved.

**3   Act**  Validate the latest target, send one scoped action, wait for the expected state and return only the changed nodes. A batch repeats this loop locally.

**Why the process stays warm**

An agent reconnect must not reload model weights or rebuild every window. Stop workers after inactivity. Never start an autonomous task merely because the broker is running.

## 03  What to reuse and what to build

Start with existing desktop automation libraries. Magister owns the portable JSON contract, the evidence behind each node and the test and recording experience.

| Candidate | Recommended use | Boundary to preserve |
| --- | --- | --- |
| Vercel Labs agent-desktop | Use its CLI to establish coverage. Evaluate its C library inside a persistent worker. Apache-2.0. [1](#ref1) [2](#ref2) | Snapshot references are temporary. Translate them into session IDs. Use native event APIs where observed performance requires them. |
| Microsoft Hybrid Computer Use | Use its action batches, waits, stale-target checks and diffs as a reference and comparison harness. [3](#ref3) | Do not run two competing input engines. Its main project is MIT, with separately attributed material. |
| AccessKit | Offer an accessibility integration route for custom toolkits. A provider can push a tree and updates. [4](#ref4) | It helps an application expose semantics. An external reader cannot recover missing controls through AccessKit alone. |
| Playwright | Use role and test ID locators in an explicitly attached browser context. [5](#ref5) [6](#ref6) | Treat Electron control as experimental. OS file pickers and modal windows stay with the native worker. |
| ONNX Runtime and Tesseract | Keep a CPU inference baseline and a small OCR language pack. Compare accelerators on each target. [21](#ref21) [22](#ref22) | Load only the selected detector. Keep OCR, detection and layout inference independently replaceable. |
| OBS and ScreenPilot | Offer an OBS connector and optional export of compatible demo steps. Study ScreenPilot's rehearsal workflow. [26](#ref26) [27](#ref27) | Own input timing in one place. Export a separate take for another runner, with an explicit unsupported-step report. |

### Implementation stack

Use Rust with Tokio for scheduling, serde and serde_json for versioned messages and rmcp for MCP. Keep platform bindings behind a narrow C ABI where necessary. Generate client types from the JSON Schema. Ship signed binaries so users need no development toolchain.

**Replacement rule**

Implement a direct provider when a library lacks a required signal or exceeds the p95 latency budget. Keep the fixtures and on-wire contract unchanged.

## 04  Desktop providers and permission limits

Probe inspection, live screen capture, semantic actions, pointer input, keyboard input and recording independently. A successful probe for one never implies the others.

| Host | Discover and observe | Capture and act |
| --- | --- | --- |
| Windows | UI Automation via COM. Cache a batch of properties and control patterns per subtree. Track changes, focus, menus and owned windows. [10](#ref10) | Windows.Graphics.Capture for approved windows or displays. Use UIA patterns for semantics, SendInput for real pointer and key paths. Respect integrity levels and protected desktops. [11](#ref11) [12](#ref12) |
| macOS | AXUIElement with multi-attribute reads, AXObserver and a bounded run loop. Record per-process timeouts. Request Accessibility access only when needed. [13](#ref13) [14](#ref14) | ScreenCaptureKit for selected content. Check screen recording separately. Use AX actions or posted CGEvents where permitted. Pause during secure input and when permission is lost. [15](#ref15) |
| Linux on X11 | Read AT-SPI2 on the user bus. Watch object and focus events. Use X11 window metadata for geometry. [16](#ref16) | Use an approved X11 capture route with shared memory where available. Use AT-SPI actions or XTEST when available. Test mixed XWayland surfaces separately. [17](#ref17) |
| Linux on Wayland | Use AT-SPI2 for exposed semantics. Ask the desktop portal for the required streams. Expect variation by compositor and portal backend. [16](#ref16) [18](#ref18) | Use ScreenCast with PipeWire. Request RemoteDesktop input separately, preferring ConnectToEIS and libei when offered. Verify stream coordinates. Allow read-only operation on refusal. [19](#ref19) |

### A live window with only pixels

With approval, refresh the target crop and verify a unique visual match, current window ownership and a safe pointer location. Use a scoped physical gesture and verify the expected visual result. A missing transform or ambiguous match blocks the gesture. The kit pairs 06-screenshot.json with 09-live-pixels.json.

### Coordinate frames

Store rectangles relative to one authorised surface, with the origin at its upper left. Convert macOS points, Windows logical units and compositor coordinates via a versioned transform. Handle scaling, rotation, cropping, negative monitor origins and mixed pixel densities.

**A position can be unknown**

A Wayland stream may lack desktop geometry. Keep its local rectangles useful for inspection. Enable input only when the stream-to-input mapping is verified. A layout change forces a new snapshot. [18](#ref18)

## 05  Application and build coverage

The same external observer applies to an installed binary, a local build or a screenshot. Each target gets an explicit capability report, including missing permissions and inferred regions.

| Target class | Preferred evidence | Fallback and expectation |
| --- | --- | --- |
| Native controls | Win32, WPF, WinUI, AppKit, SwiftUI, GTK and Qt through OS accessibility. | Use control patterns or real input. Custom templates, virtual lists and detached menus can expose partial trees. |
| Browser and hybrid | Browser accessibility first. Optional authorised DOM adapter for web apps, Electron, Chromium and supported webviews. | No debugging port required for ordinary use. Unauthorised or unavailable DOM access leaves OS inspection and permitted visual analysis. |
| Cross-platform toolkits | Java, Flutter, Avalonia, JUCE, wxWidgets, MAUI and similar frameworks through their platform bridges. | Probe the running build. Add a toolkit adapter only where measurable gaps justify it. Keep vision available for painted controls. |
| GPU and remote | Canvas, DirectX, Metal, Vulkan, OpenGL, game engines, remote desktops and plug-in editors. | Analyse visible pixels. Attach inferred regions to the host surface. An ambiguous target stays read-only. Use an SDK for reliable object identity. |
| Packaged builds | Debug, release, stripped, signed, store, sandboxed, portable and legacy 32-bit target apps. | Use out-of-process APIs. No injection, symbols or rebuild required for the base path. Sandbox, architecture bridges and OS policy still constrain access. |
| Images and CI | PNG or JPEG on any supported host. Isolated GUI session for live automation in CI. | An image has no input capabilities. A locked or headless machine can replay fixtures offline. Live tests need an interactive environment. |

### Describe the limits in every result

Use **provider** when the requested provider traversal finishes, **partial** for known omissions and **unknown** when completeness cannot be assessed. None guarantees that every visible object has been recognised. MacPaw found full metadata for just 29.4% of a random sample of 452 macOS applications. [25](#ref25)

**Publish a matrix per operation**

Track inspect, click, drag, type, record and replay by app version, OS build, toolkit, packaging and hardware. Mark unsupported combinations explicitly. A missing target is never a successful test.

## 06  An optional SDK for any language

The fastest route for a cooperating application is to publish the visible UI once and then report changes. The agent sees the same JSON as it sees for an unmodified binary.

### Two integration levels

First, give standard widgets meaningful roles, names, actions and accessible values. A toolkit with custom rendering can use AccessKit or its own accessibility API. This also improves access for assistive software. [4](#ref4)

For precision controls, provide a small optional publisher. Ship a C ABI with C++, C#, Python, Swift and JavaScript bindings. A documented, versioned local message protocol lets other languages participate without linking a Magister runtime.

### Publisher handshake

| Message | Behaviour |
| --- | --- |
| hello | Broker issues a one-use grant bound to the verified process, surface and session. Exchange protocol version, capabilities, locale and coordinate space. Reject unauthorised peers. |
| seed | Send a complete, bounded hierarchy for the registered surface. Include stable application keys, visible labels, state, local bounds, supported interactions and sensitivity flags. |
| patch | Supply a provider sequence, base sequence and ordered edits. Detect gaps, duplicates and key reuse. Request a fresh seed on mismatch. Only the broker assigns public revisions. |
| heartbeat / close | Expire stale publisher data after an agreed timeout. Reconcile with native evidence and invalidate affected handles. Revoke on process exit, scope change or user withdrawal. |

### Example integration

A 3D editor draws fifty draggable sources on one GPU canvas. The publisher exports handles with stable object keys, projected hit regions and occlusion state. The recorder can now show the pointer dragging a source along a real path while the test checks the final position.

**Keep the application responsive**

Collect changes on the appropriate UI thread. Copy into a bounded queue and serialise off-thread. Never block a real-time audio callback, renderer or event loop. If the queue fills, schedule a fresh seed. Disable the publisher by default in public builds.

## 07  Local screenshot interpretation

Support a standalone image file, a live application with no usable accessibility data and individual gaps inside an otherwise well-described window.

### Run the cheapest useful pass first

**1   Prepare**  For a file, bound decoded pixels, apply orientation and discard metadata. For a live surface, crop to the authorised region. Preserve the transform back to the original pixels.

**2   Locate**  Run a small local detector on changed or unresolved tiles. Add padding for icons at tile boundaries. Use overlapping high-resolution crops for dense toolbars and merge duplicates.

**3   Read**  Use Tesseract with selected fast language data on likely text regions. Associate text with adjacent controls. Compare OS-native OCR where available. Cache results by crop, scale and locale. [22](#ref22)

**4   Organise**  Group by enclosure, edges, alignment and spacing. Prefer an existing panel as the parent. Keep uncertain icons as unknown regions. Publish useful results while slow passes continue.

### Model shortlist

| Candidate | Role and decision |
| --- | --- |
| Aether v6 Nano | First CPU experiment. The author reports 12.8 MiB and about 39 ms for inference on a four-thread CPU configuration. It proposes boxes in one class. It cannot supply the hierarchy or OCR alone. [20](#ref20) |
| Aether v6 Omega-S | Evaluate its ten-role model on ambiguous crops. Compare added role accuracy, latency and false controls against geometry plus OCR. [20](#ref20) |
| OmniParser | Check the MIT-labelled icon_detect_v3 separately from the older AGPL detector and the captioner. Check the TorchScript runtime and any ONNX conversion for parity. [23](#ref23) |
| Screen2AX | Reference for group prediction and hierarchy evaluation. Benchmark the macOS approach. Exclude its AGPL YOLO weights from the baseline bundle. [24](#ref24) [25](#ref25) |

**Inference budget**

Use ONNX Runtime on CPU first. Benchmark Core ML, DirectML and CUDA on eligible builds. Fall back to CPU if graph partitioning, warm-up or copies cost more than they save. [21](#ref21)

## 08  Merge evidence without guessing identity

The tree represents what Magister can substantiate about the interface. A label found by OCR and an action exposed by a native API have different evidential value.

### Rules for one committed revision

| Problem | Resolution |
| --- | --- |
| Asynchronous input | Stamp observations with session, owning surface, provider generation, geometry version and monotonic capture time. Reject work from an old layout. A late frame cannot overwrite newer state. |
| Duplicate controls | Match first by trusted application key or live provider identity inside the same window. Otherwise use a spatial index, role compatibility, label and parent. Require a unique match with a clear margin. |
| Conflicting evidence | Prefer verified host geometry for input, SDK keys for identity, native capabilities for semantic actions and actual pixels for visibility. A conflict removes the risky action until resolved. |
| Visual-only objects | Infer groups from bounding regions and layout. Mark the inferred fields, confidence and sources. Never infer a working action solely from the appearance of a button. |
| Popups and overlays | Track owned windows and z-order separately. Attach a menu to the owning window, block covered controls, and account for system dialogs outside the approved scope. |
| Reused UI rows | Keep the session ID only while identity is unique. Retire it when a row is recycled for a different record. Re-query selectors across runs. Never persist a coordinate as identity. |

### Control the update rate

Coalesce notifications over a starting window of 8 ms, except focus, modal and permission changes. Re-read the affected branch, reconcile periodically and refresh before input. Track fast-changing meters separately so a meter cannot invalidate every unrelated button.

Keep at most one pending vision job per surface and replace it with the newest frame under load. Force a rescan after a resize, theme change, long occlusion or failed assertion. Preserve every accepted action and its outcome in order.

**Irreducible ambiguity**

The same pixels could depict a working button or a picture of one. With uncertain evidence, return an inspectable region, seek a live hit test or ask for a target annotation. An uploaded screenshot is always read-only.

## 09  Nested JSON is the public contract

Each snapshot is a UTF-8 document. Children are embedded in their parent. The default scope is the selected application and its approved windows. An explicit desktop grant can include several applications.

### Example hierarchy

This projection shows the core of the live example. The full file in the design kit includes permissions, coordinate spaces, visibility, sensitivity and source metadata. The sample app and timings are illustrative.

```json
{
  "schema": "magister/0.1", "kind": "snapshot",
  "session": "s7", "scope": "editor01", "rev": 41,
  "origin": "live", "coverage": "partial",
  "root": {
    "id": "desktop", "role": "desktop", "children": [{
      "id": "app1", "role": "application", "name": "Studio Demo",
      "children": [{
        "id": "win1", "role": "window", "name": "Project",
        "children": [{
          "id": "bar1", "role": "toolbar", "children": [{
            "id": "export1", "role": "button", "name": "Export",
            "space": "p1", "box": [1280, 54, 120, 36],
            "sources": ["uia", "sdk"], "actions": ["click"],
            "expanded": false, "children": []
          }]
        }]
      }]
    }]
  }
}
```

### Reading a node

| Fields | Meaning |
| --- | --- |
| id, key, children | An ID is unique in a session. An optional app key can survive restarts. Child order is stable logical order within a revision. It need not equal paint order. |
| space, box | An authorised surface ID and a clipped [x, y, width, height] in source pixels. Missing bounds mean no known hit rectangle. Never substitute the origin. |
| visible, enabled, occluded | Each is true, false or null. Null means unknown. Inspect actions separately. Secret fields omit names, values and reusable keys in the public tree. |
| sources, inferred, confidence | List contributing providers, identify inferred fields and retain a score from 0 to 1. Treat an uncalibrated score as a ranking hint. See the schema. [34](#ref34) |

## 10  Incremental updates and JSON files

Store the current tree locally and key each transaction by session, scope and revision. An agent can request a new full file at any point or resume from its last confirmed revision.

### One interaction, one observable outcome

At revision 41 the agent selects Export. Magister observes the expanded button and the new menu. The complete delta in 03-change.json updates the flag and inserts the menu with both items. The resulting tree must match 04-after.json exactly.

```json
{
  "schema": "magister/0.1", "kind": "action",
  "session": "s7", "scope": "editor01", "requestId": "req8",
  "expectedRev": 41, "target": "export1",
  "verb": "click", "via": "physical"
}
```

### Apply a change atomically

| Operation | Contract |
| --- | --- |
| set | Change permitted fields on an existing ID. Identity and source changes require reconciliation. A sensitivity transition forces a clean baseline and cache purge. |
| insert | Add a fully specified subtree at a zero-based index. Every inserted ID must be new to the session. Validate bounds, depth and the parent before committing. |
| remove | Remove the subtree and retire every descendant ID. References held by the agent become stale immediately. |
| move | Detach a subtree and insert it at the index in the resulting destination list. Reject cycles, missing parents, invalid indices and root moves. |

Apply edits in order to an isolated version. Commit only if the base revision matches, the new revision increases and all invariants hold. A gap, expired history or a change in scope, coverage, capabilities, issues or transforms requires a replacement snapshot. Allow a bounded long poll with an explicit no-change response.

**File delivery**

Return inline JSON by default. On request, write tree.json via a temporary file and atomic replace, then append ordered changes to changes.jsonl. Scope output handles to a private session directory. Never truncate silently. Give a complete file handle plus a compact summary for oversized results.

## 11  An interface for any agent

Expose Model Context Protocol over stdio, a scriptable CLI and a versioned local IPC API. No specific foundation model or cloud account is required to inspect, replay or record.

| Proposed MCP tool | Input and result |
| --- | --- |
| magister_open | Choose live or image mode and an approved target handle. Return a session, effective capabilities, coordinate frames and any permission gaps. |
| magister_snapshot | Select scope, view, depth, time budget and inline or file output. Default to a nested visible tree. Also allow interactive, outline and subtree views. |
| magister_changes | Supply the session and last revision. Return an ordered delta, no change or a resynchronisation request. Never paginate across different revisions. |
| magister_find | Return matching IDs by role, label, ancestor, app key or region. Include ambiguity and evidence. Do not select the first match by default. |
| magister_act | Submit one typed action and a request ID. Verify scope and revision. Report verified, rejected or unknown. Include a resulting revision or reason. |
| magister_run | Submit a bounded scenario with waits and assertions. Select test or demo. Resolve each selector just in time. Return a run handle and per-step evidence. |
| magister_record | Start, pause, stop or finalise an approved capture. Return recording status and an artefact handle. Session policy controls the permissible sources. |
| magister_status | Poll by run ID. Obtain completion, failure or cancellation state, timing and available evidence handles. |
| magister_close | Cancel the run or close a session. Release held input, stop capture, clear transient buffers and revoke closed handles. |

### Proposed CLI equivalents

```sh
magister doctor
magister snapshot --app StudioDemo --out tree.json
magister inspect-image screen.png --out image-tree.json
magister run tour.json --profile demo --record
magister mcp
```

Use structuredContent with an outputSchema and compatible JSON text for clients that expect it. Advertise a wrapper schema for large file results. Negotiate MCP versions separately from the Magister schema. Reserve stdout for protocol messages. [7](#ref7) [8](#ref8)

## 12  Safe, verifiable action execution

A request names a target and an expected revision. The broker decides whether the operation is still valid. An observation, model confidence or script cannot expand the user's grant.

### Immediately before delivery

**1   Authorise**  Check the session token, selected application and owned surfaces, permitted operation, request ID and expiry. Serialise physical input across clients. Reject stale revisions before touching the desktop.

**2   Resolve**  Require one live match. Recheck identity, transform, enabled state, focus, foreground ownership and modal overlays. For physical input, verify a point inside the visible hit region. Re-resolve both endpoints for a drag.

**3   Deliver**  Use a semantic invocation when explicitly selected. For an end-to-end test or demo, move the real pointer or send actual key events. Never silently switch a failed input path to a different one.

**4   Verify**  Observe the requested postcondition or an attributable semantic change. Confirm actual UI state where possible. A successful API call alone cannot establish that the application did the right thing.

### Result semantics

| Status | Evidence | Recovery |
| --- | --- | --- |
| verified | The specified outcome was observed. Return its revision and evidence. | Continue the plan. Re-resolve the next selector on the new revision. |
| rejected | No input sent. Examples include STALE_REVISION, AMBIGUOUS and PERMISSION_DENIED. | Refresh, disambiguate or ask the user to grant access. Do not retry a denied operation automatically. |
| unknown | Input may have been delivered, or the requested outcome timed out. | Stop and reconcile. Replaying a submit, purchase or deletion could duplicate its effects. |

**Failure and cancellation**

Deduplicate request IDs within the session and reject reuse with a different payload. Journal delivery intent before non-repeatable actions. On interruption, release held buttons and keys, stop the run and mark uncertain actions unknown. Never resume a run after a crash without review.

## 13  From exploration to regression tests

A model explores an unfamiliar application and proposes a scenario. A local runner validates the scenario, refreshes selectors and executes it without a network round trip for every step.

### A portable test and demonstration

The kit's 07-scenario.json exercises a fictional editor. It targets visible role and name within the Project window. The same steps are resolved against the current tree every time. No session ID, pointer position or ephemeral handle is stored in the script.

| Step | Test profile | Demo profile |
| --- | --- | --- |
| 1   Prepare | Restore a known project. Wait for an enabled, collapsed Export button. | Restore the same fixture, set the window size, hide unrelated surfaces and start the approved capture. |
| 2   Interact | Click through the physical path to exercise focus and hit testing. | Move the pointer over 440 ms, then click the resolved Export button. |
| 3   Verify | Wait up to 1.8 seconds for the Project JSON option. Assert the button expanded. | Use the same checks. Abort the take if the expected option is absent or obscured. |
| 4   Finish | Report the selector, event timings and result. Retain a failure crop only if allowed. | Hold the open menu for 1.2 seconds and emit a caption cue. Close the recording cleanly. |

### What a test can prove

Separate functional checks from visual assertions. Directly setting a value can test application state while bypassing focus, typing, hover and drag behaviour. Record the input path used. For visual regressions compare masked crops at fixed scale after the relevant region settles.

Export a JSON trace and JUnit XML with pass, failure, blocked and inconclusive outcomes. Retain the build ID, OS, locale, scale, seed state, provider versions, step durations and consented evidence. Report action count, unexpected dialogs and required recovery steps separately.

**Usability boundary**

A scripted agent can identify inaccessible controls, broken workflows and avoidable steps. Human studies are still needed to establish whether a feature is understandable, comfortable or easy to discover.

## 14  Record the live application

Inspect and rehearse before the take. During capture, the runner executes locally against real UI state and records an actual window or approved display. Recording is independent of model inference.

### Capture and encode

| Host | Preferred local path | Fallback to evaluate |
| --- | --- | --- |
| Windows | Windows.Graphics.Capture frames into a Media Foundation Sink Writer. Probe H.264 and MP4 before the take. [11](#ref11) [28](#ref28) | Offer an explicitly configured OBS scene if the selected encoder or the required window capture is unavailable. |
| macOS | ScreenCaptureKit frames to AVAssetWriter. Request the selected window or app and test owned panels. [15](#ref15) [29](#ref29) | Probe hardware and software encode support. Offer an approved display crop when panel capture is incomplete. |
| Linux | PipeWire portal stream or approved X11 frames into GStreamer. Use VP8 with WebM as the portable baseline. [18](#ref18) [30](#ref30) | Offer available MP4 encoders after capability and distribution checks. Report missing plugins before starting. |

### Timing and evidence

**Before**  Choose the app, validate masks, frame the window, set the scale and run a rehearsal against resettable data. A rehearsal still sends real input. Verify that menus and dialogs appear in the chosen capture.

**During**  Target 1080p at 30 fps with opt-in 60 fps. Timestamp frames, cursor paths, captions and assertions against the same monotonic clock. Include one cursor. Wait on relevant UI state and keep the encoder queue bounded.

**After**  Flush and verify playable output. Write events.jsonl, a cue sheet, dropped-frame counts and the scenario version. Preserve the source take and generate derived crops, zooms and cuts separately.

**Privacy before encoding**

Use an app allowlist and an explicit recording indicator. Audio is off by default. Mask sensitive pixels before writing them. If a new dialog, missing mask or capture exclusion makes the approved scope uncertain, pause and discard affected frames. OBS must enforce equivalent protections or remain disabled. [26](#ref26)

## 15  Measure time to useful JSON

A warm cache, a fresh observation and a fully interpreted screenshot answer different questions. Report each separately, including how old the represented state was when the response arrived.

### Provisional engineering targets

| Operation | p50 | p95 | Measurement boundary |
| --- | --- | --- | --- |
| Cached changes | 2 ms | 8 ms | Request to last byte, up to 10 edits. |
| Cached tree | 5 ms | 15 ms | Up to 1,000 controls, 256 KiB inline. |
| Native or SDK edit | 15 ms | 50 ms | Event receipt to updated queryable tree. |
| Cold native view | 150 ms | 500 ms | First window query to useful JSON, worker ready. Return partial status on timeout. |
| Visual update | 100 ms | 250 ms | One 640 × 640 crop through detection, OCR, grouping and JSON on reference CPU. |
| Screenshot tree | 350 ms | 1,000 ms | Single 1080p image to base visual JSON, models loaded. Time refinement separately. |

Treat these as design targets. Measure application readiness, agent planning, cold launch, prompts, model loading and disk writes separately. Time the complete user workflow too.

### Measured cost of JSON serialisation

A synthetic Python 3.12.14 run on Windows with a Ryzen 9 9950X encoded compact JSON into UTF-8. Each case used 12 warm-ups and 200 timed samples. The 1,000-control tree includes three extra container nodes. The two deltas are separate menu fixtures.

| Payload | UTF-8 bytes | p50 | p95 |
| --- | --- | --- | --- |
| 100 control snapshot | 23,970 | 0.0958 ms | 0.0968 ms |
| 1000 control snapshot | 236,041 | 0.9999 ms | 1.0376 ms |
| 5000 control snapshot | 1,192,801 | 5.0896 ms | 5.1781 ms |
| Menu delta | 875 | 0.0050 ms | 0.0054 ms |
| Single field delta | 174 | 0.0019 ms | 0.0019 ms |

**Interpretation**

Encoding a large tree is feasible. Sending that entire payload to a model repeatedly is wasteful. This run excluded desktop inspection, IPC, capture, model inference and file I/O. It gives no end-to-end timing for Magister.

## 16  How to qualify a build

Support claims belong to measured combinations of host, desktop session, application build and operation. A green build job alone cannot establish usable input or capture.

### Qualification matrix

| Suite | Required cases and evidence |
| --- | --- |
| Contract | Run positive and negative schemas, transaction replay, selector ambiguity, lost revisions, ID retirement and stale requests. Fuzz depth, size, invalid UTF-8 and cyclic references. |
| Native fixtures | Test menus, virtual lists, multiple documents, modal sheets, popups, disabled and password fields, text composition, keyboard layout changes, drag handles and controls reused after scrolling. |
| Real applications | Exercise an OS editor, a browser, an Electron app, a Qt app, a GPU editor and an audio workstation on each applicable host. Include custom views, unmodified builds and an SDK-enabled test app. |
| Image only | Keep a rights-cleared, held-out corpus with manually labelled boxes, parent relationships, names and actionable targets. Split by app and version. Measure tiny controls separately from large targets. |
| Desktop variations | Run Windows x64 and Arm64, both Mac architectures, and Linux on X11, GNOME Wayland and KDE Wayland. Include 100-200% scaling, two screens, negative origins and permission withdrawal. |
| Recorded take | Run a five-minute take at the advertised resolution. Decode it, compare cue times and frame counts, inspect menu inclusion, check for duplicated cursors and scan for unmasked protected regions. |

### Proposed acceptance criteria

Require exact fixture replay, zero incorrect-target actions in the release suite and zero sensitive-field leaks in designated privacy cases. Block a build for an unsafe delivery. Count abstentions so a tool cannot improve its success rate by refusing difficult targets.

For each promoted profile, require at least 99 successful runs out of 100 supported scripted trials. For visual-only targeting aim for at least 99% precision at 85% actionable recall on held-out apps. Track parent-edge F1, OCR errors and false positives. Underperforming profiles remain inspection-only.

**Latency methodology**

Use at least 1,000 warm and 30 cold trials per reference configuration. Report p50, p95, p99, timeout rate, payload bytes and stale-state age. Repeat while recording. Publish hardware, OS, app, model and provider versions with results.

## 17  Public builds and trust boundaries

Ship a signed desktop companion, a command-line executable and an MCP entry point. Keep the optional vision models and recording integrations independently installable and versioned.

| Proposed host baseline | Native artefacts | Verification before listing support |
| --- | --- | --- |
| Windows 11 x64 and Arm64 | Signed per-architecture MSI plus portable archive. Authenticode-sign executables and installer. [36](#ref36) | Test x86 target apps through the x64 host. Check medium-integrity input, missing media features and clean removal. Evaluate Windows 10 separately. |
| macOS 13+ Intel and Apple silicon | Developer ID signed and notarised universal package, or split signed packages when dependencies differ. [35](#ref35) | Check native architecture, TCC permissions, helper identity after update and permission revocation. Validate the minimum version on real hardware. |
| Linux x86-64 and AArch64 | First qualify Ubuntu 24.04 LTS with DEB and tar archives. Add RPM and other distributions when tested. | Publish glibc and dependency floors. Qualify X11 and individual Wayland backends separately. A missing accelerator must leave CPU inspection usable. |

### Build profiles

Build debug and optimised release variants from the same locked inputs. Keep the CLI, MCP server and CPU-only inspector common. Package local vision weights, optional acceleration and the recorder as separate components. Test offline installation with a pre-fetched model pack.

### Local authority and data protection

Default to read-only, user-selected windows. Use a per-user named pipe with an explicit access list on Windows and a private Unix socket on macOS and Linux. Verify peer identity, bind grants to session and scope, expire idle connections and expose no TCP listener by default.

Treat all UI text, OCR and SDK data as untrusted. Restrict each session to approved actions. Confirm consequential external actions through trusted local UI. Provide a visible stop control independent of the agent. Keep credentials and clipboard data out of scripts and logs. [32](#ref32) [33](#ref33)

Redact sensitive fields before serialising or writing files. Return only scoped data to the calling agent. A remote model may receive that JSON through its host, so show the user what leaves Magister and offer a fully offline replay path.

**Separation of permissions**

Capturing, inspecting, controlling, recording and exporting are separate grants. A blocked capture is never a reason to escalate privileges or select a broader surface. Refuse unsupported protected sessions and show the available alternatives.

## 18  Route to a public release

Deliver a useful three-platform inspection tool first. Promote a feature only after its supported host and application combinations pass the published checks.

| Release gate | Scope | Evidence required to advance |
| --- | --- | --- |
| 0   Contract | Freeze the draft envelope for one narrow workflow. Test synthetic live and screenshot fixtures offline. | Schema and transaction tests pass. Document open questions about provider coverage and type mappings. |
| 1   Inspector | Run the same CLI and read-only MCP operation on the three operating systems. Export nested JSON for an application and a static image. | Compare a native tool, a hybrid app and a custom canvas per OS. Publish cold and warm numbers. Show incomplete regions explicitly. |
| 2   Test beta | Add local waits, physical and semantic inputs, safe cancellation, consented evidence and JUnit output. | Repeat the same workflow across builds. Demonstrate recovery from stale targets and rejection of unapproved dialogs. |
| 3   Recording beta | Add rehearsal, pacing, capture, cursor, cue export and verification. Try OBS as an optional backend. | Publish a real cross-platform take with timing and privacy checks. No live model call is needed for a rehearsed sequence. |
| 4   Public 1.0 | Release qualified binaries, model packs, schema, SDK samples, compatibility matrix and troubleshooting guide. | Signed updates, manifests, rollback, crash recovery, documented limitations and public issue templates all tested. |

### Distribution channels

Host versioned downloads and release notes under Code Pro Quo. Publish an MCP registry entry using a verified namespace and supported package format. Provide direct CLI setup even if registry discovery is unavailable. Add package-manager channels after clean-install testing. [9](#ref9)

### Dependency and model review

Pin every binary, weight file and language pack by version and digest. Produce an SBOM, notices and a tested rollback manifest. Review each artefact's licence separately, including any FFmpeg configuration. Keep unapproved plugins and weights out of the public package. [20](#ref20) [23](#ref23) [24](#ref24) [31](#ref31)

**First implementation decision**

Build one end-to-end prototype for the Export menu on Windows, macOS and Linux. Run it against native controls, a custom canvas and the same canvas with the SDK. Measure what each route adds before training a model or replacing upstream libraries.

## 19  Desktop and protocol sources

Select any teal entry to open the source. Numbered references in the design link to these entries. Platform claims describe upstream capabilities as reviewed on 24 December 2026.

<a id="ref1"></a> **[1] Vercel Labs**  [agent-desktop CLI, C API and system requirements](https://github.com/vercel-labs/agent-desktop)

<a id="ref2"></a> **[2] Vercel Labs**  [When to use accessibility and when to use pixels](https://agent-browser.dev/desktop/guides/choosing-an-approach)

<a id="ref3"></a> **[3] Microsoft Research**  [Hybrid Computer Use, batches and state checks](https://github.com/microsoft/Hybrid-Computer-Use)

<a id="ref4"></a> **[4] AccessKit**  [Toolkit providers, platform adapters and updates](https://github.com/AccessKit/accesskit)

<a id="ref5"></a> **[5] Microsoft Playwright**  [Locator behaviour and role selection](https://playwright.dev/docs/locators)

<a id="ref6"></a> **[6] Microsoft Playwright**  [Experimental Electron automation](https://playwright.dev/docs/api/class-electron)

<a id="ref7"></a> **[7] Model Context Protocol**  [Tool results and structured content](https://modelcontextprotocol.io/specification/2026-07-28/server/tools)

<a id="ref8"></a> **[8] Model Context Protocol**  [Official Rust SDK](https://github.com/modelcontextprotocol/rust-sdk) / [stdio transports](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports)

<a id="ref9"></a> **[9] Model Context Protocol**  [Registry publication and namespace verification](https://modelcontextprotocol.io/registry/quickstart)

<a id="ref10"></a> **[10] Microsoft Learn**  [Caching properties in Windows UI Automation](https://learn.microsoft.com/en-us/windows/win32/winauto/uiauto-cachingforclients)

<a id="ref11"></a> **[11] Microsoft Learn**  [Windows.Graphics.Capture](https://learn.microsoft.com/en-us/windows/apps/develop/media-authoring-processing/screen-capture) / [desktop changes](https://learn.microsoft.com/en-us/windows/win32/direct3ddxgi/desktop-dup-api)

<a id="ref12"></a> **[12] Microsoft Learn**  [SendInput and integrity-level restrictions](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-sendinput)

<a id="ref13"></a> **[13] Apple Developer**  [AXUIElement batch attributes](https://developer.apple.com/documentation/applicationservices/1462051-axuielementcopymultipleattribute) / [access permission](https://support.apple.com/en-gb/guide/mac-help/mh43185/mac)

<a id="ref14"></a> **[14] Apple Developer**  [AXObserver notifications](https://developer.apple.com/documentation/applicationservices/1462089-axobserveraddnotification) / [CGEvent](https://developer.apple.com/documentation/coregraphics/cgevent)

<a id="ref15"></a> **[15] Apple Developer**  [ScreenCaptureKit](https://developer.apple.com/documentation/screencapturekit/capturing-screen-content-in-macos) / [recording permission](https://support.apple.com/en-gb/guide/mac-help/mchld6aa7d23/mac)

<a id="ref16"></a> **[16] GNOME**  [AT-SPI2 desktop accessibility interfaces](https://gnome.pages.gitlab.gnome.org/at-spi2-core/libatspi/)

<a id="ref17"></a> **[17] X.Org**  [XTEST input extension library](https://www.x.org/releases/current/doc/libXtst/xtestlib.html)

<a id="ref18"></a> **[18] XDG Desktop Portal**  [ScreenCast, PipeWire and stream coordinates](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.ScreenCast.html)

The proposed Magister interface, command names and release process are original design choices. Existing tools are candidates for evaluation. No integration or endorsement is implied.

## 20  Vision, recording and release sources

Upstream model timings apply only to the cited implementation and workload. The public release must pin exact versions and approve the licences of each shipped component.

<a id="ref19"></a> **[19] XDG Desktop Portal**  [RemoteDesktop, device grants and ConnectToEIS](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.RemoteDesktop.html)

<a id="ref20"></a> **[20] Aether / minpeter**  [Model card, roles and CPU benchmark methodology](https://huggingface.co/minpeter/aether)

<a id="ref21"></a> **[21] ONNX Runtime**  [Execution providers](https://onnxruntime.ai/docs/execution-providers/) / [thread management](https://onnxruntime.ai/docs/performance/tune-performance/threading.html)

<a id="ref22"></a> **[22] Tesseract OCR**  [Recognition engine](https://github.com/tesseract-ocr/tesseract) / [fast language data](https://github.com/tesseract-ocr/tessdata_fast)

<a id="ref23"></a> **[23] Microsoft**  [OmniParser V2 and the distinct v3 detector weights](https://huggingface.co/microsoft/OmniParser-v2.0)

<a id="ref24"></a> **[24] MacPaw**  [Screen2AX implementation and component licences](https://github.com/MacPaw/Screen2AX)

<a id="ref25"></a> **[25] Screen2AX authors**  [macOS coverage survey, hierarchy tests and limitations](https://arxiv.org/html/2507.16704v1)

<a id="ref26"></a> **[26] OBS Project**  [OBS Studio WebSocket control and authentication](https://obsproject.com/kb/remote-control-guide)

<a id="ref27"></a> **[27] ScreenPilot**  [Scripted takes and rehearsal](https://mohamedeslam04.github.io/screenpilot/guide/agent-drive.html) / [platforms](https://mohamedeslam04.github.io/screenpilot/guide/platforms.html)

<a id="ref28"></a> **[28] Microsoft Learn**  [Media Foundation Sink Writer](https://learn.microsoft.com/en-us/windows/win32/medfound/sink-writer)

<a id="ref29"></a> **[29] Apple Developer**  [AVAssetWriter file output](https://developer.apple.com/documentation/AVFoundation/AVAssetWriter)

<a id="ref30"></a> **[30] GStreamer**  [appsrc](https://gstreamer.freedesktop.org/documentation/app/appsrc.html) / [VP8 encoder](https://gstreamer.freedesktop.org/documentation/vpx/vp8enc.html) / [WebM muxer](https://gstreamer.freedesktop.org/documentation/matroska/webmmux.html)

<a id="ref31"></a> **[31] FFmpeg**  [Licence and build configuration considerations](https://ffmpeg.org/legal.html)

<a id="ref32"></a> **[32] OWASP GenAI**  [Prompt injection and limiting agent privileges](https://genai.owasp.org/llmrisk/llm01-prompt-injection/)

<a id="ref33"></a> **[33] Model Context Protocol**  [Security best practices for MCP deployments](https://modelcontextprotocol.io/specification/latest/basic/security_best_practices)

<a id="ref34"></a> **[34] JSON Schema**  [Draft 2020-12 validation and core vocabulary](https://json-schema.org/draft/2020-12)

<a id="ref35"></a> **[35] Apple Developer**  [Notarising software for direct macOS distribution](https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution)

<a id="ref36"></a> **[36] Microsoft Learn**  [SignTool signing and verification](https://learn.microsoft.com/en-us/windows/win32/seccrypto/signtool)

The companion kit contains the editable design, a JSON Schema, nine messages, replay checks and a reproducible serialisation sample. No pretrained weights or desktop-control binaries are included.
