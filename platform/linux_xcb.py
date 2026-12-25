"""XCB transport for a granted X11 window. Never read root-window pixels.

Each operation owns a short-lived connection. The server releases the
redirect and named pixmap on disconnect. XCB replies use native byte order
and a 32-byte fixed header (xproto.h and composite.h).
"""
import ctypes as ct
from contextlib import contextmanager
import struct
import sys

if sys.byteorder != 'little':
    raise ImportError('BGRX capture requires little-endian pixels')

core = ct.CDLL('libxcb.so.1')
composite = ct.CDLL('libxcb-composite.so.0')
ptr, word, short, byte = ct.c_void_p, ct.c_uint32, ct.c_uint16, ct.c_uint8
free = ct.CDLL(None).free
free.argtypes, free.restype = [ptr], None


class Cookie(ct.Structure):
    _fields_ = [('sequence', word)]


def bind(name, result, *args):
    lib = composite if name.startswith('composite_') else core
    func = getattr(lib, 'xcb_'+name)
    func.restype, func.argtypes = result, args
    return func


def request(name, *args):
    send = bind(name, Cookie, ptr, *args)
    receive = bind(name+'_reply', ptr, ptr, Cookie, ptr)

    def issue(connection, *values):
        return receive, send(connection, *values)
    return issue


connect = bind('connect', ptr, ct.c_char_p, ptr)
disconnect = bind('disconnect', None, ptr)
failure = bind('connection_has_error', ct.c_int, ptr)
allocate = bind('generate_id', word, ptr)
check = bind('request_check', ptr, ptr, Cookie)
intern = request('intern_atom', byte, short, ct.c_char_p)
prop = request('get_property', byte, word, word, word, word, word)
geometry = request('get_geometry', word)
version = request('composite_query_version', word, word)
redirect = bind('composite_redirect_window_checked', Cookie, ptr, word, byte)
name_pixmap = bind('composite_name_window_pixmap_checked', Cookie, ptr, word, word)
image = request('get_image', byte, word, ct.c_int16, ct.c_int16, short, short, word)


@contextmanager
def reply(connection, pending):
    receive, cookie = pending
    data = receive(connection, cookie, None)
    if not data:
        raise RuntimeError('CAPTURE_DENIED')
    try:
        yield data
    finally:
        free(data)


def verify(connection, atom, handle, pid):
    # CARDINAL, exactly one 32-bit value, no trailing property bytes.
    with reply(connection, prop(connection, 0, handle, atom, 6, 0, 1)) as data:
        fields = struct.unpack_from('=xB2xIIII', ct.string_at(data, 32))
        if fields != (32, 1, 6, 0, 1) or word.from_address(data+32).value != pid:
            raise RuntimeError('CAPTURE_DENIED')


def read(pid, handle, *, pixels):
    if type(handle) is not int or not 0 < handle <= 0xffffffff:
        raise RuntimeError('CAPTURE_DENIED')
    connection = connect(None, None)
    if not connection:
        raise RuntimeError('CAPTURE_DENIED')
    try:
        if failure(connection):
            raise RuntimeError('CAPTURE_DENIED')
        owner = intern(connection, 1, 11, b'_NET_WM_PID')
        pending = version(connection, 0, 4) if pixels else geometry(connection, handle)
        with reply(connection, owner) as data:
            atom = word.from_address(data+8).value
        if not atom:
            raise RuntimeError('CAPTURE_DENIED')
        verify(connection, atom, handle, pid)
        if pixels:
            with reply(connection, pending) as data:
                if struct.unpack_from('=8xII', ct.string_at(data, 32)) < (0, 2):
                    raise RuntimeError('CAPTURE_DENIED')
            drawable = allocate(connection)
            if drawable in (0, 0xffffffff):
                raise RuntimeError('CAPTURE_DENIED')
            operations = (redirect(connection, handle, 0), name_pixmap(connection, handle, drawable))
            pending = geometry(connection, drawable)
        with reply(connection, pending) as data:
            depth, width, height = struct.unpack_from('=xB14xHH', ct.string_at(data, 32))
        if not pixels:
            return width, height
        for operation in operations:
            error = check(connection, operation)
            if error:
                free(error)
                raise RuntimeError('CAPTURE_DENIED')
        if depth not in (24, 32) or not 0 < width*height <= 20000000:
            raise RuntimeError('SIZE_LIMIT')
        # Recheck after naming the pixmap, before requesting its contents.
        verify(connection, atom, handle, pid)
        with reply(connection, image(connection, 2, drawable, 0, 0, width, height, 0xffffffff)) as data:
            bits, length = struct.unpack_from('=xB2xI', ct.string_at(data, 32))
            if bits != depth or length != width*height:
                raise RuntimeError('CAPTURE_DENIED')
            from PIL import Image
            buf = (byte * (length*4)).from_address(data+32)
            return Image.frombytes('RGB', (width, height), buf, 'raw', 'BGRX')
    finally:
        disconnect(connection)
