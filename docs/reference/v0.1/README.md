# Magister design kit

**Architecture proposal 0.1 · Code Pro Quo Ltd · 24 December 2026**

Start with [Magister-Architecture.md](Magister-Architecture.md) for the editable design, diagrams and source links. This kit exercises a proposed wire format entirely offline. The proposed Magister service, CLI and MCP commands in the design are future implementation work. No operating system handles, application binaries, model weights or user data are included.

## Try the contract locally

From this directory, use Python 3.10 or later. The replay uses only the standard library and opens no desktop or network connection. Use `python3` if that is how Python is installed.

```sh
python replay.py
python replay.py --bench
```

The first command reconstructs the exact post-action tree, resolves the same scenario twice against synthetic states and checks 16 rejection cases. It performs no clicks and renders no video. The second command measures compact UTF-8 serialisation in memory. The baseline in [serialization-sample.json](serialization-sample.json) was produced on a Windows Ryzen 9 9950X using Python 3.12.14. Compare payload sizes before comparing CPU timings.

For structural validation, run the following in PowerShell 7.5 or newer, or use a JSON Schema Draft 2020-12 validator on each file in `examples` against [magister.schema.json](magister.schema.json).

```powershell
./validate.ps1
```

Expected result on the tested PowerShell 7.7 runtime is nine admitted examples and six rejected mutations. A schema validates one document at a time. The replay checks additional relationships across nodes, snapshots and actions. Neither check establishes real desktop permissions or proves the safety of actual input.

## Follow the Export menu

| Example | What to look for |
| --- | --- |
| [01-live.json](examples/01-live.json) | Revision 41. A desktop contains an app, a window, a toolbar, two controls and a custom panel. One control has native and SDK data. A region inside the canvas is unresolved. |
| [02-click.json](examples/02-click.json) | Physical click requested against revision 41 and the session-only reference `export1`. |
| [03-change.json](examples/03-change.json) | Atomic change to revision 42. Set the expanded state, then insert a menu subtree with both available options. |
| [04-after.json](examples/04-after.json) | Ground truth after the change. Compare parsed JSON values, irrespective of object key order. |
| [05-result.json](examples/05-result.json) | Action result associated with the original request. The menu was observed. |
| [06-screenshot.json](examples/06-screenshot.json) | Imported still image. The button's label and parentage are estimates. Input is disabled. |
| [07-scenario.json](examples/07-scenario.json) | A portable test and demo take. The fictional app alias must be bound to a locally approved target. |
| [08-stale.json](examples/08-stale.json) | A new request against the old revision is rejected before delivery. |
| [09-live-pixels.json](examples/09-live-pixels.json) | Simulated live surface with a checked transform and an approved visual target. The only offered action is physical. |

## Implementation notes

- The schema covers the payloads demonstrated above. MCP discovery, permission grants, envelopes for large-file handles, SDK registration, cancellations, stream resets and recording telemetry remain separate interfaces. Define their schemas before freezing version 1.0.
- Every `session` value in these examples is a public correlation ID. Authentication and grants travel over the verified connection. A JSON file never conveys permission to act.
- Use signed 64-bit counters internally and keep JSON integers within the exact interoperable range. `observedMs` is elapsed time since session start. A per-provider monotonic timestamp and an observation sequence must be checked internally before committing delayed results.
- Each node ID lasts for one session at most. `key` is an optional application contract. Role, name and ancestor selectors can be re-resolved. Never persist raw native handles or snapshot references as durable identity.
- Apply a delta only to its exact base. Indices count children from zero, after detaching a moved node. Reject a transaction as a unit on any invariant failure. The reference code copies for clarity. The service should share unchanged branches, maintain an ID map and produce a pre-serialised result per immutable revision and view.
- A change to scope, grants, top-level metadata, root, coordinate frames, sensitivity or unpatchable evidence requires a clean baseline. Purge invalid views and queued crops. Keep input disabled until the current state is checked. Return a separate resync response, never an empty delta for lost history.
- Start with 64 levels, 50,000 nodes per response, 10,000 direct children per node and a 256 KiB default inline budget. When a limit is hit, mark incomplete branches, retain a pinned revision, page deterministically or export a private file. Return a clear error if the requested lossless representation is impossible within resource limits.
- `actions` lists currently available operations. It cannot override application scope, impact checks, current visibility, a missing coordinate mapping or a disabled capability. The supplied preflight is intentionally partial. Enforce all policy, bounds, focus, live target and delivery checks in the service.
- Screenshots cannot reveal unseen states, working event handlers or true application hierarchy. In a live visual-only session, verify the window and region again before contact. Require a stable unique match and an expected visible postcondition. Retain the option to abstain. For repeated workflows allow the user to confirm a labelled control region and invalidate that mapping on change.
- Never send arbitrary strings from a UI to an evaluator as instructions. Treat scenario text as data and run bounded, typed operations only. Refuse arbitrary shell commands, unscoped files and unapproved external effects.

## Suggested first experiment

Run the same Export task on a native fixture, an opaque canvas and that canvas with an opt-in SDK. Use a 1080p reference setup on each platform first. Compare full screenshots per action, a native-only read, the hybrid service and the cooperative publisher. Use the same scenario and application state for every run. Record time to first useful tree, time to settled tree, age at action, correct-target rate, refusals, bytes returned and dropped frames during capture.

The decisive test is whether the real menu appears, the output matches the visible state, and the agent can replay the interaction after both a resize and a change in display scaling.

