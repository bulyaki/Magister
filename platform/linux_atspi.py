"""Synchronous libatspi bindings for a disposable X11 snapshot worker.

Keep the shared traversal, including its sensitivity checks, without loading
the GI event machinery. Each getter returning a GObject transfers one ref.
"""
import ctypes as ct
from weakref import finalize


class CoordType:
    WINDOW = 1


class StateType:
    # Stable AtspiStateType ABI values from atspi-constants.h.
    ENABLED, SHOWING, VISIBLE = 8, 25, 30


class Rect(ct.Structure):
    _fields_ = [(field, ct.c_int) for field in ('x', 'y', 'width', 'height')]


lib = ct.CDLL('libatspi.so.0')
ptr, integer = ct.c_void_p, ct.c_int
error_out = ct.POINTER(ptr)


def bind(name, result, *args):
    fn = getattr(lib, name)
    fn.restype, fn.argtypes = result, args
    return fn


init = bind('atspi_init', integer)
set_timeout = bind('atspi_set_timeout', None, integer, integer)
desktop = bind('atspi_get_desktop', ptr, integer)
child = bind('atspi_accessible_get_child_at_index', ptr, ptr, integer, error_out)
count = bind('atspi_accessible_get_child_count', integer, ptr, error_out)
pid = bind('atspi_accessible_get_process_id', ct.c_uint, ptr, error_out)
clear = bind('atspi_accessible_clear_cache', None, ptr)
role = bind('atspi_accessible_get_role_name', ptr, ptr, error_out)
name = bind('atspi_accessible_get_name', ptr, ptr, error_out)
component = bind('atspi_accessible_get_component_iface', ptr, ptr)
extents = bind('atspi_component_get_extents', ptr, ptr, integer, error_out)
states = bind('atspi_accessible_get_state_set', ptr, ptr)
contains = bind('atspi_state_set_contains', integer, ptr, integer)
unref = bind('g_object_unref', None, ptr)
free = bind('g_free', None, ptr)
error_free = bind('g_error_free', None, ptr)


def checked(fn, *args):
    error = ptr()
    result = fn(*args, ct.byref(error))
    if error:
        error_free(error)
        # libatspi can return an allocated empty string or invalid rectangle
        # alongside a D-Bus error. Those results are still transfer-full.
        if result and fn in (name, role, extents):
            free(result)
        elif result and fn is child:
            unref(result)
        raise RuntimeError('ATSPI_READ_FAILED')
    return result


def text(fn, obj):
    data = checked(fn, obj)
    if not data:
        raise RuntimeError('ATSPI_READ_FAILED')
    try:
        return ct.string_at(data).decode('utf-8')
    finally:
        free(data)


class Reference:
    def __init__(self, address):
        if not address:
            raise RuntimeError('ATSPI_READ_FAILED')
        self.address = address
        finalize(self, unref, address)


class StateSet(Reference):
    def contains(self, state):
        return bool(contains(self.address, state))


class Accessible(Reference):
    def get_child_at_index(self, index):
        return Accessible(checked(child, self.address, index))

    def get_child_count(self):
        n = checked(count, self.address)
        if n < 0:
            raise RuntimeError('ATSPI_READ_FAILED')
        return n

    def get_process_id(self):
        return checked(pid, self.address)

    def clear_cache(self):
        clear(self.address)

    def get_role_name(self):
        return text(role, self.address)

    def get_name(self):
        return text(name, self.address)

    def get_state_set(self):
        return StateSet(states(self.address))

    def get_component_iface(self):
        # Components implement this interface on the same GObject.
        iface = component(self.address)
        if iface:
            unref(iface)
        return bool(iface)

    def get_extents(self, coord):
        data = checked(extents, self.address, coord)
        if not data:
            raise RuntimeError('ATSPI_READ_FAILED')
        try:
            return Rect.from_buffer_copy(ct.string_at(data, ct.sizeof(Rect)))
        finally:
            free(data)


def get_desktop(index):
    return Accessible(desktop(index))
