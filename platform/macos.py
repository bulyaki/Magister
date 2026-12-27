import ctypes as ct
import json
from pathlib import Path
from geometry import ax_transform, local_box

# The Rust executable unpacks the target-specific bridge beside this worker.
# Keep PyObjC and image codecs off the native-only path.
ax = ct.CDLL(str(Path(__file__).with_name('libmagister_ax.dylib')))
ax.magister_open.argtypes = [ct.c_int]
ax.magister_open.restype = ct.c_bool
ax.magister_trusted.restype = ct.c_bool
ax.magister_alive.restype = ct.c_bool
ax.magister_events.restype = ct.c_uint64
ax.magister_read.argtypes = [ct.POINTER(ct.c_size_t), ct.c_bool]
ax.magister_read.restype = ct.c_void_p


def probe():
    cg = ct.CDLL('/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics')
    cg.CGPreflightScreenCaptureAccess.restype = ct.c_bool
    return dict(ax=ax.magister_trusted(), capture=cg.CGPreflightScreenCaptureAccess())


class Surface(ct.Structure):
    _fields_ = [('width', ct.c_uint32), ('height', ct.c_uint32),
                ('scale', ct.c_double), ('x', ct.c_double), ('y', ct.c_double)]


ax.magister_prepare.argtypes = [ct.c_uint32]
ax.magister_prepare.restype = None
ax.magister_capture.argtypes = [ct.c_uint32, ct.POINTER(Surface)]
ax.magister_capture.restype = ct.c_void_p


class Target:
    def __init__(self, info):
        self.pid = info['pid']
        self.handle = info.get('handle')
        if not ax.magister_open(self.pid):
            raise RuntimeError('TARGET_GONE')
        if info.get('mode') == 'canvas' and self.handle:
            ax.magister_prepare(self.handle)
        self.notifications = 0
        self.transform = {}

    def pump(self):
        if not ax.magister_alive():
            raise RuntimeError('TARGET_GONE')
        previous = self.notifications
        self.notifications = ax.magister_events()
        return previous != self.notifications or not ax.magister_trusted()

    def native(self, partial):
        size = ct.c_size_t()
        data = ax.magister_read(ct.byref(size), partial)
        if not data or size.value > 64*1024*1024:
            raise RuntimeError('AX_READ_FAILED')
        result = json.loads(ct.string_at(data, size.value))
        if 'error' in result:
            raise RuntimeError(result['error'])
        self.traversal = result.get('traversal', {})
        if self.handle and len(result['roots']) > 1:
            # A tooltip or recording indicator can add AX windows at any
            # time. Keep only a unique exact match for the granted Quartz
            # window. Capture still checks its PID, ID and geometry twice.
            import live
            from worker import walk
            roots = result['roots']
            if any(n.get('sensitive') for n in walk(roots)):
                raise RuntimeError('CAPTURE_REDACTED')
            frame = live._mac(self)
            matched = [r for r in roots if tuple(r.get('box', ())) == frame]
            if len(matched) != 1:
                raise RuntimeError('AMBIGUOUS_WINDOW')
            result['roots'] = matched
        windows = []
        for root in result['roots']:
            if 'box' not in root:
                windows.append(None)
                result['issues'].append('bounds_unavailable')
                continue
            transform = ax_transform(root['box'], result['displays'])
            windows.append(transform)
            if not transform['scale']:
                result['issues'].append('unverified_scale')
            stack = [root]
            while stack:
                node = stack.pop()
                stack.extend(node['children'])
                if 'box' in node:
                    node['box'] = local_box(node['box'], transform['origin'], transform['scale'] or 1)
        self.transform = dict(windows=windows)
        return result['roots'], result['issues']

    def capture(self):
        if not self.handle:
            raise RuntimeError('CAPTURE_DENIED')
        surface = Surface()
        # The bridge checks live ownership and screen access before capture.
        # Only repeat those system queries to classify a failed request.
        data = ax.magister_capture(self.handle, ct.byref(surface))
        if not data:
            if not ax.magister_alive() or not probe()['capture']:
                raise RuntimeError('CAPTURE_DENIED')
            raise RuntimeError('CAPTURE_FAILED')
        from PIL import Image
        size = (surface.width, surface.height)
        # The bridge retains this buffer until the next read. The RGBX
        # decoder copies into an owned RGB image before that can happen.
        pixels = (ct.c_ubyte * (4*surface.width*surface.height)).from_address(data)
        image = Image.frombytes('RGB', size, pixels, 'raw', 'RGBX')
        return image, dict(scale=surface.scale, origin=[surface.x, surface.y])
