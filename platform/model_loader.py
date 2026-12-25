"""Load each verified model independently of the other inference backend."""
import os
import sys
from pathlib import Path

MODELS = Path(os.environ.get('MAGISTER_MODELS', 'models'))
NANO = '572a31466a8cb8ea4199c6bebc9a03c2b1af6939af9621a60be4ff71ccfb264e'
NANO_BYTES = 13_455_093
ENG = '7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2'


def verified(name, digest):
    import hashlib
    path = MODELS / name
    with path.open('rb') as file:
        if hashlib.file_digest(file, 'sha256').hexdigest() != digest:
            raise RuntimeError('MODEL_DIGEST_MISMATCH')
    return path


def linux_library(path):
    # CDLL(path) holds the interpreter lock while the dynamic linker maps
    # dependencies. Let other threads run capture and digest checks instead.
    # Keep the handle for the lifetime of the worker, as CDLL does.
    import ctypes as ct
    load = ct.CDLL(None).dlopen
    load.argtypes = [ct.c_char_p, ct.c_int]
    load.restype = ct.c_void_p
    sys.audit('ctypes.dlopen', path)
    handle = load(os.fsencode(path), os.RTLD_NOW | os.RTLD_LOCAL)
    if not handle:
        raise OSError('Cannot load inference library')
    return ct.CDLL(path, handle=handle)


def ocr():
    import tesserocr as tess
    verified('eng.traineddata', ENG)
    return tess.PyTessBaseAPI(path=str(MODELS), lang='eng', psm=tess.PSM.SPARSE_TEXT)


def detector_bytes():
    import hashlib
    # Keep the verified contents alive through session creation. Do not
    # reopen a mutable path after checking the model.
    with (MODELS/'nano.onnx').open('rb') as file:
        data = file.read(NANO_BYTES+1)
    if len(data) != NANO_BYTES or hashlib.sha256(data).hexdigest() != NANO:
        raise RuntimeError('MODEL_DIGEST_MISMATCH')
    return data


def detector(tasks=None):
    if not (MODELS/'nano.onnx').exists():
        return None
    # In a disposable worker start the bounded read before importing ctypes
    # and locating ORT. Keep the verified bytes private to this request.
    pending = tasks.submit(detector_bytes) if tasks else None
    from native_detector import Detector, available
    paths = available()
    if paths:
        return Detector(paths, pending.result if pending else detector_bytes)
    import onnxruntime as ort
    opts = ort.SessionOptions()
    # The exported detector already has a fixed, optimized inference graph.
    # Avoid rerunning costly graph rewrites on every worker start.
    opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_DISABLE_ALL
    opts.intra_op_num_threads = 4
    opts.add_session_config_entry('session.intra_op.allow_spinning', '0')
    model = pending.result() if pending else str(verified('nano.onnx', NANO))
    return ort.InferenceSession(model, opts,
                                providers=['CPUExecutionProvider'])
