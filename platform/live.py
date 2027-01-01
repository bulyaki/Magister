"""Checks for operator-approved window capture, independent of fixture metadata."""
import os
import sys
import time


def _mac(target):
    import macos
    import Quartz as cg
    if (not macos.ax.magister_alive() or not macos.ax.magister_trusted()
            or not cg.CGPreflightScreenCaptureAccess()):
        raise RuntimeError('CAPTURE_DENIED')
    # Request metadata only for this window, never a list of desktop titles.
    rows = cg.CGWindowListCopyWindowInfo(cg.kCGWindowListOptionIncludingWindow, target.handle)
    if not rows or len(rows) != 1:
        raise RuntimeError('TARGET_GONE')
    row = rows[0]
    if (row.get(cg.kCGWindowNumber) != target.handle or row.get(cg.kCGWindowOwnerPID) != target.pid
            or not row.get(cg.kCGWindowIsOnscreen) or row.get(cg.kCGWindowLayer) != 0
            or not row.get(cg.kCGWindowSharingState) or not row.get(cg.kCGWindowAlpha)):
        raise RuntimeError('CAPTURE_DENIED')
    rect = row[cg.kCGWindowBounds]
    return tuple(rect[k] for k in ('X', 'Y', 'Width', 'Height'))


def _windows(target):
    from windows import user, wt, ct, app_windows
    target.check()
    hwnd = wt.HWND(target.hwnd)
    affinity = wt.DWORD()
    if (user.IsIconic(hwnd) or not user.IsWindowVisible(hwnd)
            or not user.GetWindowDisplayAffinity(hwnd, ct.byref(affinity)) or affinity.value):
        raise RuntimeError('CAPTURE_DENIED')
    if (app_windows(target.pid, pinned=target.hwnd) != [target.hwnd]
            or app_windows(target.pid, target.hwnd, pinned=target.hwnd)):
        raise RuntimeError('AMBIGUOUS_WINDOW')
    (x, y, right, bottom), dpi = target.geometry()
    return x, y, right-x, bottom-y, dpi


def _x11(target):
    if os.getenv('WAYLAND_DISPLAY') or os.getenv('XDG_SESSION_TYPE') == 'wayland':
        # A generic portal's source ID cannot attest this particular XID.
        raise RuntimeError('PORTAL_SCOPE_MISMATCH')
    if not os.getenv('DISPLAY'):
        raise RuntimeError('CAPTURE_DENIED')
    from Xlib import X
    from Xlib.ext import res
    from Xlib.protocol import request
    from linux_display import x11_client
    d, rect = x11_client(target.pid, target.handle)
    try:
        # _NET_WM_PID is a client-supplied hint. Require the local credential
        # reported by the X server for the client that owns this resource.
        ext = request.QueryExtension(display=d, name=res.extname)
        if not ext.present:
            raise RuntimeError('CAPTURE_DENIED')
        args = dict(display=d, opcode=ext.major_opcode)
        version = res.QueryVersion(**args, client_major=1, client_minor=2)
        if (version.server_major, version.server_minor) < (1, 2):
            raise RuntimeError('CAPTURE_DENIED')
        spec = dict(client=target.handle, mask=res.LocalClientPIDMask)
        ids = res.QueryClientIds(**args, specs=[spec]).ids
        attrs = request.GetWindowAttributes(display=d, window=target.handle)
        if (len(ids) != 1 or ids[0].spec.mask != res.LocalClientPIDMask
                or list(ids[0].value) != [target.pid] or attrs.map_state != X.IsViewable
                or rect.root == target.handle):
            raise RuntimeError('CAPTURE_DENIED')
        p = request.TranslateCoords(display=d, src_wid=target.handle, dst_wid=rect.root,
                                    src_x=0, src_y=0)
        return p.x, p.y, rect.width, rect.height
    finally:
        d.close()


def _scope(target):
    try:
        if sys.platform == 'win32':
            return _windows(target)
        if not target.handle or not 0 < target.handle <= 0xffffffff:
            raise RuntimeError('CAPTURE_DENIED')
        if sys.platform == 'darwin':
            return _mac(target)
        return _x11(target)
    except RuntimeError:
        raise
    except Exception as error:
        # Missing ownership API, stale handles and malformed native replies
        # must not trigger a broader capture or expose native error text.
        raise RuntimeError('CAPTURE_DENIED') from error


def check(target):
    current = _scope(target)
    if getattr(target, 'captured_scope', current) != current:
        raise RuntimeError('STALE_FRAME')
    return True


def geometry(target, native):
    if len(native) != 1:
        raise RuntimeError('AMBIGUOUS_WINDOW')
    box = native[0].get('box')
    if not box or box[:2] != [0, 0] or native[0].get('visible') is False:
        raise RuntimeError('CAPTURE_DENIED')
    transform = target.transform
    if 'windows' in transform:
        window, = transform['windows']
        transform = window
    if not transform or not transform.get('scale') or transform.get('scaleSource') == 'unknown':
        raise RuntimeError('CAPTURE_DENIED')
    before = _scope(target)
    x, y, w, h = before[:4]
    if transform.get('origin') is not None and transform['origin'] != [x, y]:
        raise RuntimeError('STALE_FRAME')
    factor = transform['scale'] if sys.platform == 'darwin' else 1
    size = round(w*factor), round(h*factor)
    if tuple(map(round, box[2:])) != size:
        raise RuntimeError('STALE_FRAME')
    return before, transform, size


def capture(target, native, checked=None):
    before, transform, size = checked or geometry(target, native)
    image, mapping = target.capture()
    if (before != _scope(target) or image.size != size or mapping.get('scale') != transform['scale']
            or mapping.get('origin') != transform.get('origin')):
        raise RuntimeError('STALE_FRAME')
    target.captured_scope = before
    return image, mapping


def mac_capture_tree(grant, target, *, pinned=True):
    from worker import walk
    # Use fresh AX reads for every capture path. AX may
    # return a mixed tree while controls are being removed or reparented.
    # Only retry incomplete reads, never trust or merge the partial data.
    grant.check()
    scope = _scope(target)
    if pinned and getattr(target, 'captured_scope', scope) != scope:
        raise RuntimeError('STALE_FRAME')
    for attempt in range(3):
        grant.check()
        if attempt and _scope(target) != scope:
            raise RuntimeError('STALE_FRAME')
        target.pump()
        roots, issues = target.native(False)
        if any(n.get('sensitive') for n in walk(roots)):
            raise RuntimeError('CAPTURE_REDACTED')
        problems = set(issues) - {'polling'}
        busy = not roots and problems == {'ax_busy'}
        partial = len(roots) == 1 and problems and problems <= {'ax_partial', 'ax_duplicate_reference'}
        if busy or partial:
            if attempt == 2:
                raise RuntimeError('INCOMPLETE_CAPTURE_TREE')
            time.sleep(.01 * (attempt + 1))
            continue
        if problems:
            raise RuntimeError('CAPTURE_DENIED')
        grant.check()
        if _scope(target) != scope:
            raise RuntimeError('STALE_FRAME')
        return roots, issues
