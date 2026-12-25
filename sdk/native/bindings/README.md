# Swift, C# and JavaScript publishers

Build the [native SDK](../README.md) first. These source bindings use its C ABI and the same [surface format and permission flow](../../README.md) as the Python publisher. Use a private absolute endpoint directory for each visible surface. An operator still has to approve the publisher PID and directory.

Run the synchronous calls on a background queue, in order. Keep the library loaded for the process lifetime and close the publisher when the surface disappears. Call the heartbeat periodically while the current seed is valid. Without a new publication or heartbeat, the default lifetime is 30 seconds. A failed edit throws. Send a fresh seed to recover from a sequence mismatch.

## Swift

Include [MagisterPublisher.swift](swift/MagisterPublisher.swift) in your target. Add the `swift` directory here to the Swift import search path (`-I`) for `CMagister`. Keep the module map alongside the SDK tree or update its header path. Link `magister_sdk` from the native build directory (`-L`) and make the library available at runtime.

```swift
let publisher = try MagisterPublisher(directory: endpoint)
defer { publisher.close() }
let first = try publisher.seed(width: 800, height: 600, children: [
    ["key": "file.save", "role": "button", "name": "Save", "box": [10, 10, 85, 28]]
])
let next = try publisher.patch(base: first, edits: [["key": "file.save", "name": "Save as"]])
try publisher.heartbeat()
```

## C#

Include [MagisterPublisher.cs](csharp/MagisterPublisher.cs) in your .NET project. Deploy the shared library beside the application or configure a trusted native library resolver. The binding uses `System.Text.Json` and UTF-8 P/Invoke.

```csharp
using var publisher = new Magister.MagisterPublisher(endpoint);
long first = publisher.Seed(800, 600, new[] {
    new { key = "file.save", role = "button", name = "Save", box = new[] { 10, 10, 85, 28 } }
});
long next = publisher.Patch(first, new[] { new { key = "file.save", name = "Save as" } });
publisher.Heartbeat();
```

## Node.js

Run Node with `--experimental-ffi`. This binding uses the experimental `node:ffi` module, tested on Node 26.8.1. Pass an absolute path to a trusted SDK library. Keep sequence numbers as `bigint`.

```js
import { MagisterPublisher } from './node/magister.mjs';

using publisher = new MagisterPublisher(libraryPath, endpoint);
const first = publisher.seed(800, 600, [
    { key: 'file.save', role: 'button', name: 'Save', box: [10, 10, 85, 28] }
]);
const next = publisher.patch(first, [{ key: 'file.save', name: 'Save as' }]);
publisher.heartbeat();
```

These examples assume the surrounding scope lasts as long as the visible surface. Interactive macOS ARM64 smoke checks used Swift 6.4, .NET SDK 9.0.305 and Node 26.8.1. Each test verified a changed label and its bounds through a separately granted Magister CLI process.
