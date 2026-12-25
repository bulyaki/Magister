"""Linux one-shot OCR through the installed binding's Tesseract 5 C API.

Load the installed extension or an explicitly selected LSTM-only build. Its C entry points
can initialize the model while the capture thread imports Pillow. The normal
Python binding is still used when the symbols are private or unavailable.
ABI reference: https://github.com/tesseract-ocr/tesseract/blob/5.5.0/include/tesseract/capi.h
"""
import ctypes as c
import hashlib
import os
import sys
from importlib.machinery import ExtensionFileLoader, PathFinder
from importlib.util import find_spec
from weakref import finalize

from model_loader import ENG, MODELS

ENG_BYTES = 4_113_088


def library_path():
    if 'MAGISTER_TESSERACT_LIBRARY' in os.environ:
        path = os.environ['MAGISTER_TESSERACT_LIBRARY']
        if not os.path.isabs(path):
            raise RuntimeError('OCR_LIBRARY_UNAVAILABLE')
        return path
    spec = find_spec('tesserocr')
    if spec and spec.submodule_search_locations:
        spec = PathFinder.find_spec('tesserocr.tesserocr', spec.submodule_search_locations)
    if not spec or not isinstance(spec.loader, ExtensionFileLoader) or not spec.origin:
        raise ImportError('No Tesseract extension')
    return spec.origin


def backend():
    path = library_path()
    # CDLL's constructor holds the interpreter lock during dlopen. Loading
    # Tesseract also maps its codec dependencies. Let capture and model
    # verification run in Python while the dynamic linker does that work.
    # Keep the handle for the lifetime of this one-shot process, as CDLL does.
    load = c.CDLL(None).dlopen
    load.argtypes = [c.c_char_p, c.c_int]
    load.restype = c.c_void_p
    sys.audit('ctypes.dlopen', path)
    handle = load(os.fsencode(path), os.RTLD_NOW | os.RTLD_LOCAL)
    if not handle:
        raise ImportError('Cannot load Tesseract extension')
    library = c.CDLL(path, handle=handle)
    library.TessVersion.restype = c.c_char_p
    library.TessVersion.argtypes = []
    version = library.TessVersion() or b''
    if 'MAGISTER_TESSERACT_LIBRARY' in os.environ and version != b'5.5.4':
        raise RuntimeError('OCR_LIBRARY_UNAVAILABLE')
    if not version.startswith(b'5.'):
        raise ImportError('Unsupported Tesseract ABI')
    return library


lib = backend()
ptr, num, string = c.c_void_p, c.c_int, c.c_char_p


def bind(name, result, *args):
    f = getattr(lib, 'Tess'+name)
    f.restype, f.argtypes = result, args
    return f


create = bind('BaseAPICreate', ptr)
init = bind('BaseAPIInit5', num, ptr, string, num, string, num, ptr, num, ptr, ptr, c.c_size_t, num)
delete = bind('BaseAPIDelete', None, ptr)
set_mode = bind('BaseAPISetPageSegMode', None, ptr, num)
get_mode = bind('BaseAPIGetPageSegMode', num, ptr)
set_image = bind('BaseAPISetImage', None, ptr, string, num, num, num, num)
recognize = bind('BaseAPIRecognize', num, ptr, ptr)
iterate = bind('BaseAPIGetIterator', ptr, ptr)
page = bind('ResultIteratorGetPageIterator', ptr, ptr)
advance = bind('ResultIteratorNext', num, ptr, num)
bbox = bind('PageIteratorBoundingBox', num, ptr, num, *([c.POINTER(num)]*4))
label = bind('ResultIteratorGetUTF8Text', ptr, ptr, num)
confidence = bind('ResultIteratorConfidence', c.c_float, ptr, num)
free_text = bind('DeleteText', None, ptr)
free_it = bind('ResultIteratorDelete', None, ptr)
clear = bind('BaseAPIClear', None, ptr)


class OCR:
    def __init__(self):
        # Supply exactly the bytes verified here. Init5 consumes the buffer
        # synchronously, without a second file lookup or read. Bound the read
        # to the pinned model length plus one byte to reject trailing data.
        with (MODELS/'eng.traineddata').open('rb') as model:
            data = model.read(ENG_BYTES+1)
        if len(data) != ENG_BYTES or hashlib.sha256(data).hexdigest() != ENG:
            raise RuntimeError('MODEL_DIGEST_MISMATCH')
        self.p = create()
        if not self.p:
            raise RuntimeError('OCR_INIT_FAILED')
        finalize(self, delete, self.p)
        if init(self.p, data, len(data), b'eng', 3, None, 0, None, None, 0, 0):  # OEM_DEFAULT
            raise RuntimeError('OCR_INIT_FAILED')
        self.SetPageSegMode(11)  # PSM_SPARSE_TEXT

    def GetPageSegMode(self):
        return get_mode(self.p)

    def SetPageSegMode(self, mode):
        set_mode(self.p, mode)

    def read_lines(self, buf, width, height, region):
        if not (0 < width <= 32768 and 0 < height <= 32768 and
                width*height == len(buf) <= 20000000):
            raise RuntimeError('IMAGE_SIZE_LIMIT')
        set_image(self.p, buf, width, height, 1, width)
        rows = []
        it = None
        try:
            if recognize(self.p, None):
                raise RuntimeError('OCR_FAILED')
            it = iterate(self.p)
            if not it:
                return rows
            rect = [num() for _ in range(4)]
            level = 2  # RIL_TEXTLINE
            iterator = page(it)
            while iterator and bbox(iterator, level, *rect):
                line = label(it, level)
                if not line:
                    break
                try:
                    name = c.string_at(line).decode().strip()
                finally:
                    free_text(line)
                x, y, r, b = [n.value for n in rect]
                score = confidence(it, level)/100
                if name and score >= .3 and r > x and b > y:
                    rows.append(region([x, y, r-x, b-y], score, name))
                if len(rows) > 4096:
                    raise RuntimeError('TREE_LIMIT')
                if not advance(it, level):
                    break
            return rows
        finally:
            if it:
                free_it(it)
            clear(self.p)
