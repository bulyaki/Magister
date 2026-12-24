"""Load each verified model independently of the other inference backend."""
import hashlib
import os
from pathlib import Path

MODELS = Path(os.environ.get('MAGISTER_MODELS', 'models'))
NANO = '572a31466a8cb8ea4199c6bebc9a03c2b1af6939af9621a60be4ff71ccfb264e'
ENG = '7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2'


def verified(name, digest):
    path = MODELS / name
    with path.open('rb') as file:
        if hashlib.file_digest(file, 'sha256').hexdigest() != digest:
            raise RuntimeError('MODEL_DIGEST_MISMATCH')
    return path


def ocr():
    import tesserocr as tess
    verified('eng.traineddata', ENG)
    return tess.PyTessBaseAPI(path=str(MODELS), lang='eng', psm=tess.PSM.SPARSE_TEXT)


def detector():
    if not (MODELS/'nano.onnx').exists():
        return None
    from native_detector import Detector, available
    paths = available()
    if paths:
        return Detector(paths, verified('nano.onnx', NANO))
    import onnxruntime as ort
    opts = ort.SessionOptions()
    # The exported detector already has a fixed, optimized inference graph.
    # Avoid rerunning costly graph rewrites on every worker start.
    opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_DISABLE_ALL
    opts.intra_op_num_threads = 4
    opts.add_session_config_entry('session.intra_op.allow_spinning', '0')
    return ort.InferenceSession(str(verified('nano.onnx', NANO)), opts,
                                providers=['CPUExecutionProvider'])
