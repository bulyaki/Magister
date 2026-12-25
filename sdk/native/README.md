# Native publisher SDK

The optional shared library exposes the [publisher protocol](../README.md) through a [C ABI](magister_sdk.h), a move-only [C++17 wrapper](magister_sdk.hpp) and [Swift, C# and JavaScript bindings](bindings/README.md). The listener runs in the publishing application's process so the inspector can verify the peer PID. Inspection needs a separate operator grant.

## Build and check

Build from the repository root with CMake 3.18+, a C++17 compiler and a trusted CPython 3.13+ installation with embedding headers and libraries. Select the base interpreter for the same architecture as the publishing process.

```sh
B="$HOME/build/magister-publisher"
cmake -S sdk/native -B "$B" -DCMAKE_BUILD_TYPE=Release \
  -DPython3_EXECUTABLE="$(command -v python3.13)"
cmake --build "$B" --config Release
export MAGISTER_BIN="$PWD/target/release/magister"
export MAGISTER_PYTHON="$(command -v python3.13)"
python3.13 -B sdk/native/check.py "$B/magister_sdk_example"
```

With a multi-configuration generator use the executable under the configuration directory, for example `Release\magister_sdk_example.exe` on Windows. Ensure the matching Python DLL is available when loading the SDK. Run from a normal desktop user account. The check opens a disposable C++ publisher and verifies the live inspector's IDs, redaction, delta replay, revocation and retirement after process exit. It requires no desktop capture or screen permissions.

## Publish

Pass a private absolute directory and window-local physical pixel coordinates. Each seed replaces the full tree. A patch takes the last committed sequence and an array of keyed edits. A zero return signals failure. Publish a fresh seed after an expired heartbeat or a sequence mismatch. The publisher rejects recycled keys.

```cpp
#include "magister_sdk.hpp"

bool expose(magister::Publisher& surface) {
    auto base = surface.seed(R"({"size":[400,240],"children":[
        {"key":"export","role":"button","name":"Export","box":[8,8,100,30]}]})");
    if (!base) return false;
    return surface.patch(base, R"([{"key":"export","enabled":true}])") > 0;
}
```

Construct `magister::Publisher surface(directory_utf8)` once for the lifetime of the visible surface and check `if (!surface)` for open failure. Call `surface.heartbeat()` during idle periods, for example every 10 seconds. The default validity period is 30 seconds. Destroy or close the publisher when the surface disappears. See the [complete example](example.cpp).

The C API takes borrowed, NUL-terminated UTF-8 strings. A JSON argument is limited to 1 MiB. Finish all operations on a handle before calling `magister_close` once. Copy UI state into a bounded application queue and publish on a worker thread. The API is synchronous and may allocate or wait for the listener at shutdown. Keep it off real-time and rendering threads.

## Runtime requirements

CMake embeds the Python SDK source and configures the interpreter path. The SDK still needs the matching CPython shared library and standard library on the deployment machine. Rebuild for a different runtime installation. Python initialization uses isolated mode with user sites, environment configuration, site startup, bytecode writes and Python signal handling disabled. The SDK keeps this runtime loaded for the process lifetime. Keep the shared library loaded until process exit. Do not initialize or finalize a second interpreter alongside it. If the application has already initialized CPython, native open fails. Use the [Python publisher](../python/magister_sdk.py) directly in that case.
