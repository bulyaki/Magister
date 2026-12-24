# Dependencies and model provenance

Magister is distributed under the [Apache License 2.0](../LICENSE). Third-party components retain their own terms. Cargo.lock fixes the Rust graph and registry checksums. requirements.txt pins direct Python packages for the tested CPython 3.13 installations. A distributable package will need its own full transitive notices, wheel hashes, platform licence review and signed manifest.

| Used dependency | Purpose and upstream terms |
| --- | --- |
| [rmcp 3.17](https://github.com/modelcontextprotocol/rust-sdk) | Official Rust MCP server, macros, stdio, Apache-2.0. |
| [Tokio](https://github.com/tokio-rs/tokio), [serde](https://serde.rs/), [serde_json](https://github.com/serde-rs/json), [jsonschema](https://github.com/Stranger6667/jsonschema), clap, uuid, anyhow, tempfile | Runtime, JSON, schema, command parsing and local storage. Tokio and jsonschema use MIT. For exact per-crate terms see the locked registry manifests. |
| [PyObjC](https://github.com/ronaldoussoren/pyobjc), [pythonnet](https://github.com/pythonnet/pythonnet), [comtypes](https://github.com/enthought/comtypes) | AppKit and WinForms fixture bindings, native UI Automation and MSAA. Windows capture uses the system GDI API. The macOS provider links to AppKit, ApplicationServices and ScreenCaptureKit. MIT for PyObjC and pythonnet. comtypes uses MIT-style terms. OS frameworks remain system supplied. |
| [PyGObject](https://pygobject.gnome.org/), GTK, AT-SPI2, python-xlib | Optional Linux runtime. Review LGPL obligations and distro versions before packaging. |
| [Pillow](https://python-pillow.org/), [NumPy](https://numpy.org/), [tesserocr](https://github.com/sirfz/tesserocr), [Tesseract](https://github.com/tesseract-ocr/tesseract), [ONNX Runtime](https://github.com/microsoft/onnxruntime) | HPND-style, BSD, MIT, Apache-2.0 and MIT respectively. The tested tesserocr wheel reports Tesseract 5.5.4 and Leptonica 1.87.0. Test ORT version 1.32.0, CPUExecutionProvider only. |

## Local data

Only [scripts/models.py](../scripts/models.py) downloads data, on explicit invocation. Both the installer and worker check SHA-256. The originals are stored outside this source tree.

* [Aether v6 Nano model card](https://huggingface.co/minpeter/aether/tree/6d785bd75c00d24bce3f78d5762a50cfc4402b57) and [author manifest](https://huggingface.co/minpeter/aether/blob/6d785bd75c00d24bce3f78d5762a50cfc4402b57/MANIFEST.json). Apache-2.0 labelled. aether-v6-nano.onnx, 13,455,093 bytes, SHA-256 `572a31466a8cb8ea4199c6bebc9a03c2b1af6939af9621a60be4ff71ccfb264e`. The local file is nano.onnx. FP32 RGB NCHW, scale longest side to 640, round the canvas up to stride 32 with a 160 minimum, centre-pad 114/255 and apply the luminance gamma ramp to image pixels. Decode sigmoid logits with threshold 0.45 and invert normalized centre-width-height boxes. The inspected graph has 180 single-class queries. Role and parent are heuristic. No calibrated semantic accuracy or upstream parity claim.
* [English fast language data 4.1.0](https://github.com/tesseract-ocr/tessdata_fast/tree/4.1.0), Apache-2.0. eng.traineddata SHA-256 `7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2` measured from the pinned download. Sparse line OCR with light-background contrast retry. To omit the detector provision --ocr-only in an empty model directory. The fallback uses text boxes, flat-panel edges, alignment and containment. A mismatched file fails closed.

## Alternatives evaluated

[Vercel Labs agent-desktop](https://github.com/vercel-labs/agent-desktop) documents a Rust adapter layer, C library, snapshot-local references, macOS Intel/Apple silicon, Windows x64/ARM64 and Linux x86-64/AArch64. Apache-2.0. Direct provider bindings preserve Magister's evidence and notification handling without shipping a second command or input runtime. [Microsoft Hybrid Computer Use](https://github.com/microsoft/Hybrid-Computer-Use) documents state rechecks, waits, differential reads and bounded batches. MIT project with separate component credits. Magister uses exact revision checks and ordered atomic edits. Action batches remain outside 0.1. Neither project was linked, bundled or performance-tested. These are upstream support descriptions, not Magister support claims.
