"""Client-area messages only. Never move the shared cursor or change focus."""
from windows import ct, wt, user, owner
from interaction import check_path, motion


class _ThreadInfo(ct.Structure):
    _fields_ = [('size', wt.DWORD), ('flags', wt.DWORD), ('active', wt.HWND),
                ('focus', wt.HWND), ('capture', wt.HWND), ('menu', wt.HWND),
                ('move', wt.HWND), ('caret', wt.HWND), ('rect', wt.RECT)]


user.GetForegroundWindow.restype = user.GetAncestor.restype = user.WindowFromPoint.restype = wt.HWND
_KEYS = dict(escape=27, enter=13, tab=9, space=32, backspace=8, delete=46, left=37, up=38,
             right=39, down=40, home=36, end=35, pageup=33, pagedown=34)


def _post(hwnd, msg, wparam=0, lparam=0):
    if not user.PostMessageW(wt.HWND(hwnd), msg, wt.WPARAM(wparam), wt.LPARAM(lparam)):
        raise RuntimeError('INPUT_DENIED')


def _owned(session, hwnd):
    h = wt.HWND(hwnd)
    return (hwnd and owner(hwnd) == session.grant.pid
            and user.GetAncestor(h, 2) == session.grant.window)  # GA_ROOT


def _guard(session, dragging=None):
    session.check_grant()
    window = session.grant.window
    info = _ThreadInfo()
    info.size = ct.sizeof(info)
    if (user.GetForegroundWindow() != window or not user.GetGUIThreadInfo(0, ct.byref(info))
            or info.active != window or not _owned(session, info.focus)
            or info.menu or info.move or info.capture and info.capture != dragging):
        raise RuntimeError('TARGET_NOT_FOCUSED')
    # Do not combine the request with another user's modifiers or drag.
    if any(user.GetAsyncKeyState(vk) & 0x8000 for vk in (1, 2, 4, 16, 17, 18, 91, 92)):
        raise RuntimeError('INPUT_BUSY')
    return info.focus


def _packed(x, y):
    if not (-32768 <= x <= 32767 and -32768 <= y <= 32767):
        raise RuntimeError('POINT_OUT_OF_BOUNDS')
    return (x & 0xffff) | ((y & 0xffff) << 16)


def _mouse(session, point, msg, *, held=None, expected=None, delta=0):
    check_path(session, point, point)
    _guard(session, held)
    x, y = point
    dx, dy, _, _, dpi = session.target.captured_scope
    screen = wt.POINT(dx+x, dy+y)
    hit = user.WindowFromPoint(screen)
    if not _owned(session, hit) or (expected and hit != expected):
        raise RuntimeError('TARGET_OCCLUDED')
    hwnd = held or hit
    h = wt.HWND(hwnd)
    if not _owned(session, hwnd) or not user.IsWindowEnabled(h) or not user.IsWindowVisible(h):
        raise RuntimeError('TARGET_CHANGED')
    # A DPI-virtualized client would interpret the message in different units.
    if user.GetDpiForWindow(h) != dpi:
        raise RuntimeError('INVALID_SCALE')
    client = wt.POINT(screen.x, screen.y)
    rect = wt.RECT()
    if not user.ScreenToClient(h, ct.byref(client)) or not user.GetClientRect(h, ct.byref(rect)):
        raise RuntimeError('TARGET_CHANGED')
    if not held and not user.PtInRect(ct.byref(rect), client):
        raise RuntimeError('POINT_OUT_OF_BOUNDS')
    if delta:
        _post(hwnd, msg, (delta*120 & 0xffff) << 16, _packed(screen.x, screen.y))
    else:
        left = msg == 0x201 or (held is not None and msg == 0x200)
        _post(hwnd, msg, int(left), _packed(client.x, client.y))
    session.virtual_pointer = point
    if session.media is not None:
        session.media.pointer(x, y)
    return hwnd


def _keyboard(session, step):
    hwnd = _guard(session)
    if step['op'] == 'type':
        for char in step['text']:
            if _guard(session) != hwnd:
                raise RuntimeError('TARGET_NOT_FOCUSED')
            data = char.encode('utf-16-le')
            for i in range(0, len(data), 2):
                _post(hwnd, 0x102, int.from_bytes(data[i:i+2], 'little'), 1)  # WM_CHAR
        return
    vk = _KEYS[step['key']]
    scan = user.MapVirtualKeyW(vk, 0) << 16
    flags = 1 | scan | (0x01000000 if 33 <= vk <= 46 else 0)
    _post(hwnd, 0x100, vk, flags)  # WM_KEYDOWN
    if _owned(session, hwnd):
        _post(hwnd, 0x101, vk, flags | 0xc0000000)  # WM_KEYUP


def execute(session, step):
    op = step['op']
    if op in ('key', 'type'):
        _keyboard(session, step)
    else:
        point = step['point']
        duration = 0 if op == 'drag' else step.get('durationMs', 0)
        start = getattr(session, 'virtual_pointer', None) if duration else None
        if not start:
            start, duration = point, 0
        check_path(session, start, point)
        for pos in motion(start, point, duration):
            hit = _mouse(session, pos, 0x200)  # WM_MOUSEMOVE
        if op == 'scroll':
            _mouse(session, point, 0x20a, expected=hit, delta=step['delta'])
        elif op in ('click', 'drag'):
            try:
                _mouse(session, point, 0x201, expected=hit)  # WM_LBUTTONDOWN
                if op == 'drag':
                    check_path(session, point, step['to'])
                    for pos in motion(point, step['to'], step.get('durationMs', 300)):
                        _mouse(session, pos, 0x200, held=hit)
                _mouse(session, pos, 0x202, held=hit)  # WM_LBUTTONUP
            except Exception:
                # Cancel a possible capture without committing a click.
                session.target.check()
                if _owned(session, hit):
                    _post(hit, 0x1f)  # WM_CANCELMODE
                raise
    return dict(op=op, dispatched=True)
