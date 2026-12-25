# Publish a read-only application surface

A cooperative application can describe controls that its accessibility API cannot expose. The inspector reads only the published surface under an SDK grant. The grant provides no screen capture, input or recording capability. The application chooses whether to publish, and a local operator chooses whether Magister may inspect it.

The [Python module](python/magister_sdk.py) uses the CPython 3.13 standard library. Copy that file into the application or put `sdk/python` on its module search path. For C and C++ callers see the [native bridge](native/README.md).

## Try a local publisher

From the checkout, run the following as a Python script with `sdk/python` on the import path. It publishes sample data in the current process and prints its PID and endpoint. Advance the example within two minutes at each prompt.

```python
from pathlib import Path
import os
from tempfile import TemporaryDirectory
from magister_sdk import Publisher

with TemporaryDirectory() as private:
    endpoint = Path(private).resolve() / "mixer"
    with Publisher(endpoint, ttl=120) as surface:
        sequence = surface.seed([800, 480], [{
            "key": "mix", "role": "group", "box": [0, 0, 800, 480],
            "children": [{
                "key": "mix.render", "role": "button", "name": "Render",
                "visible": True, "enabled": True, "box": [16, 20, 120, 36]
            }]
        }])
        print(os.getpid(), endpoint, flush=True)
        input("Grant access and inspect, then press Enter to update. ")
        surface.patch(sequence, [{"key": "mix.render", "name": "Rendering", "enabled": False}])
        input("Refresh the snapshot, then press Enter to close. ")
```

In another terminal set `MAGISTER_GRANTS` to an absolute, private directory shared by the operator and the local Magister process. The parent directory must exist. Replace the example PID and endpoint with the values printed above. Use a separately installed Magister binary or add the release directory to `PATH`.

```sh
export MAGISTER_GRANTS="$HOME/.magister-grants"
magister grant --app Mixer --pid 12345 --sdk /absolute/path/to/mixer --ttl 300
magister snapshot --app Mixer
magister watch --app Mixer --count 2
magister revoke --app Mixer
```

Advance the first prompt after the watch baseline. A successful update changes the name and enabled state while preserving the control's Magister ID within the watch. For MCP use the same grants directory and open the alias `Mixer`. Select the control by `{"key":"mix.render"}`. Grant management stays outside MCP.

## Publishing rules

- Use one publisher per surface and create it inside the process that owns the controls. Supply an absolute directory in trusted private storage. The SDK creates its own `access` subdirectory. On POSIX the endpoint must be owned by the current user with no group or other access. On Windows use a private local profile directory. A new publication generates a new credential. Revoke and regrant after a restart. Use a fresh directory if an abnormal exit left an old credential behind.
- Call `seed([width, height], children)` with a complete hierarchy, then call `update(key, **fields)` for a single edit or `patch(base, edits)` for an ordered batch. Each successful call returns an increasing sequence number. A patch with a stale base raises `ValueError("PUBLISHER_BASE_MISMATCH")`. Invalid edits leave the prior tree intact. Use a fresh seed for structural changes, resized surfaces or sensitive branches. A removed key cannot be reused in that publisher instance.
- Each node requires a unique stable `key` and a `role`, each 1–96 ASCII letters, digits, underscores, periods or hyphens. Optional fields include `children`, `name`, `value`, `visible`, `enabled`, `expanded`, `sensitive` and `box`. Patch only name, value, state or box fields. State can be true, false or null. Values may be strings, finite numbers or booleans. Keep names and string values under 4,097 characters.
- Rectangles are integer `[x, y, width, height]` in physical pixels relative to the entire published surface. Omit unknown boxes. Each extent must be positive and inside the declared dimensions. The limits are 131,072 pixels per axis, 10,000 nodes, 48 levels, 50,000 retired keys and 1 MiB per encoded frame.
- Omit confidential data at the source. Mark a private branch with `sensitive=True` to suppress names and values throughout the subtree. Private keys are replaced with opaque instance-local identifiers before transmission and omitted from the public snapshot. Roles, state, geometry and structure remain visible.
- While the surface is current and unchanged, call `heartbeat()` before the TTL expires. The default TTL is 30 seconds, configurable up to 300. After expiry, send a new seed. Call `close()` on withdrawal or use a context manager. A grant's independent expiration cannot be extended by publishing.
- Publication validates, copies and serializes synchronously. Capture the minimum state on the UI thread and send it from an application worker. Never publish directly on an audio callback or other real-time thread. The SDK serves immutable messages from a background thread. It exposes no TCP listener.

## Local wire protocol version 1

The directory contains a 32-byte random key at `access/publisher.key` readable by the local account. Never put it in application logs, grants or MCP messages. Same-account processes with access to this directory are within the trust boundary. The inspector checks the server PID through the operating system on every connection and pins both the application process lifetime and publisher instance in its grant. A reader possessing the key can communicate with the publisher independently of Magister. Revoking the Magister grant cannot erase copies already returned to a client.

Let `M(data)` be HMAC-SHA-256 keyed by those bytes over the ASCII string `magister-publisher/1`, a zero byte, then `data`. The endpoint name is `magister-` followed by the first 40 lowercase hex digits of `M("address")`. Use a Unix stream socket at `/tmp/<name>.sock` or a local Windows duplex byte-mode named pipe at `\\.\pipe\<name>`. All integers use unsigned network byte order. Each connection handles one exchange.

1. The publisher sends a fresh 32-byte challenge.
2. The reader sends a 41-byte header consisting of a one-byte ASCII operation, an eight-byte sequence and a fresh 32-byte nonce. Append the 32-byte proof `M("Q" + challenge + header)`. The operations are `P` for registration, `C` for liveness and `R` for a read. The initial sequence is zero.
3. The publisher authenticates the proof before disclosing any content. It sends a four-byte body length, the 32-byte tag `M("A" + proof + body)` and the UTF-8 JSON body. The reader checks the length and tag and acknowledges with one period byte.
4. The response object has a `kind` of `hello`, `alive`, `stale`, `unchanged`, `seed` or `patch`. A seed includes `sequence`, `size` and `children`. An unchanged response carries the current sequence. A patch carries `sequence`, `base` and ordered `edits`. Readers that missed an edit receive a full seed on the next read. Magister assigns its own public IDs and revisions independently.

Run `python sdk/check.py` for the local lifecycle checks. For a real UI and grant/revocation run, configure the release and vision environment from the [project README](../README.md) and run `python scripts/verify_granted.py sdk` in an interactive session.
