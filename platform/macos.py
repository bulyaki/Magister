import ctypes as ct
import json
from pathlib import Path

# The Rust executable unpacks the target-specific bridge beside this worker.
# Keep PyObjC and image codecs off the native-only path.
ax = ct.CDLL(str(Path(__file__).with_name('libmagister_ax.dylib')))
ax.magister_open.argtypes = [ct.c_int]
ax.magister_open.restype = ct.c_bool
ax.magister_trusted.restype = ct.c_bool
ax.magister_alive.restype = ct.c_bool
ax.magister_events.restype = ct.c_uint64
ax.magister_read.argtypes = [ct.POINTER(ct.c_size_t)]
ax.magister_read.restype = ct.c_void_p


def probe():
    cg = ct.CDLL('/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics')
    cg.CGPreflightScreenCaptureAccess.restype = ct.c_bool
    return dict(ax=ax.magister_trusted(), capture=cg.CGPreflightScreenCaptureAccess())


class Surface(ct.Structure):
    _fields_ = [('width', ct.c_uint32), ('height', ct.c_uint32),
                ('scale', ct.c_double), ('x', ct.c_double), ('y', ct.c_double)]


ax.magister_capture.argtypes = [ct.c_uint32, ct.POINTER(Surface)]
ax.magister_capture.restype = ct.c_void_p


class Target:
    def __init__(self, info):
        self.pid = info['pid']
        self.handle = info.get('handle')
        if not ax.magister_open(self.pid):
            raise RuntimeError('TARGET_GONE')
        self.notifications = 0
        self.transform = {}

    def pump(self):
        if not ax.magister_alive():
            raise RuntimeError('TARGET_GONE')
        previous = self.notifications
        self.notifications = ax.magister_events()
        return previous != self.notifications or not ax.magister_trusted()

    def native(self):
        size = ct.c_size_t()
        data = ax.magister_read(ct.byref(size))
        if not data or size.value > 64*1024*1024:
            raise RuntimeError('AX_READ_FAILED')
        result = json.loads(ct.string_at(data, size.value))
        if 'error' in result:
            raise RuntimeError(result['error'])
        self.transform = dict(windows=result.get('windows', []))
        return result['roots'], result['issues']

    def capture(self):
        if not self.handle or not probe()['capture'] or not ax.magister_alive():
            raise RuntimeError('CAPTURE_DENIED')
        surface = Surface()
        data = ax.magister_capture(self.handle, ct.byref(surface))
        if not data:
            raise RuntimeError('CAPTURE_FAILED')
        from PIL import Image
        size = (surface.width, surface.height)
        pixels = ct.string_at(data, 4*surface.width*surface.height)
        image = Image.frombytes('RGB', size, pixels, 'raw', 'RGBX')
        return image, dict(scale=surface.scale, origin=[surface.x, surface.y])
