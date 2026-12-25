"""Aether CPU fast path using the runtime shipped in the Python wheel."""
import ctypes as ct
from importlib.util import find_spec
import math
import os
from pathlib import Path
import sys
from weakref import finalize


def available():
    spec = find_spec('onnxruntime')
    bridge = Path(__file__).with_name('detector.so')
    if not spec or not spec.origin or not bridge.is_file():
        return None
    filename = 'libonnxruntime.1.32.0.dylib' if sys.platform == 'darwin' else 'libonnxruntime.so.1.32.0'
    runtime = Path(spec.origin).parent/'capi'/filename
    if runtime.is_file():
        return bridge, runtime


class Detector:
    def __init__(self, paths, load_model):
        bridge, runtime = paths
        if sys.platform == 'linux':
            from model_loader import linux_library
            self.runtime = linux_library(str(runtime))
        else:
            self.runtime = ct.CDLL(str(runtime))
        api = self.runtime.OrtGetApiBase
        api.restype = ct.c_void_p
        api.argtypes = []
        lib = ct.CDLL(str(bridge))
        lib.detector_from_bytes.argtypes = [ct.c_void_p, ct.c_char_p, ct.c_size_t, ct.c_int]
        lib.detector_from_bytes.restype = ct.c_void_p
        lib.detector_free.argtypes = [ct.c_void_p]
        lib.detector_free.restype = None
        self.run = lib.detector_run
        self.run.argtypes = [ct.c_void_p, ct.c_char_p, ct.c_size_t, ct.c_int, ct.c_int,
                             ct.c_int, ct.c_int, ct.c_float, ct.POINTER(ct.c_float), ct.c_size_t]
        self.run.restype = ct.c_int
        # Bound CPU competition with OCR on small Linux guests.
        small = sys.platform == 'linux' and len(os.sched_getaffinity(0)) <= 4
        self.live_edge = 512 if small else 640
        data = load_model()
        self.handle = lib.detector_from_bytes(api(), data, len(data), 1 if small else 4)
        if not self.handle:
            raise RuntimeError('DETECTOR_INIT_FAILED')
        finalize(self, lib.detector_free, self.handle)

    def predict(self, resized, cw, ch, gamma):
        raw = resized.tobytes()
        out = (ct.c_float * 900)()
        if not self.run(self.handle, raw, len(raw), *resized.size, cw, ch, gamma, out, len(out)):
            raise RuntimeError('DETECTOR_FAILED')
        for i in sorted(range(180), key=out.__getitem__, reverse=True):
            score = 1/(1+math.exp(-max(-50, min(50, out[i]))))
            if score < .45:
                break
            yield score, out[180+i*4:184+i*4]
