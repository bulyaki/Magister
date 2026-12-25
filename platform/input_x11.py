"""Direct synthetic events to one local X11 client. No XTest or cursor warps."""
import os
from Xlib import X, XK, error
from Xlib.ext import res
from Xlib.protocol import event, request
from interaction import check_path, motion
from linux_display import x11_client

_KEYS = dict(escape=XK.XK_Escape, enter=XK.XK_Return, tab=XK.XK_Tab, space=XK.XK_space,
             backspace=XK.XK_BackSpace, delete=XK.XK_Delete, left=XK.XK_Left,
             right=XK.XK_Right, up=XK.XK_Up, down=XK.XK_Down, home=XK.XK_Home,
             end=XK.XK_End, pageup=XK.XK_Prior, pagedown=XK.XK_Next)


class _Surface:
    def __init__(self, session, display, root):
        self.session = session
        self.d = display
        self.root = root
        self.window = session.grant.window
        ext = request.QueryExtension(display=display, name=res.extname)
        if not ext.present:
            raise RuntimeError('INPUT_DENIED')
        self.res = dict(display=display, opcode=ext.major_opcode)
        version = res.QueryVersion(**self.res, client_major=1, client_minor=2)
        if (version.server_major, version.server_minor) < (1, 2):
            raise RuntimeError('INPUT_DENIED')
        self.focus = request.GetInputFocus(display=display).focus

    def owned(self, xid):
        # A foreign embedded child can share the approved window's ancestry.
        spec = dict(client=xid, mask=res.LocalClientPIDMask)
        ids = res.QueryClientIds(**self.res, specs=[spec]).ids
        if (len(ids) != 1 or ids[0].spec.mask != res.LocalClientPIDMask
                or list(ids[0].value) != [self.session.grant.pid]):
            raise RuntimeError('TARGET_CHANGED')

    def within(self, xid):
        for _ in range(32):
            if not xid or xid == self.root:
                break
            self.owned(xid)
            if xid == self.window:
                return
            xid = request.QueryTree(display=self.d, window=xid).parent
        raise RuntimeError('TARGET_NOT_FOCUSED')

    def guard(self):
        self.session.check_grant()
        xid = request.GetInputFocus(display=self.d).focus
        if xid != self.focus or xid in (X.NONE, X.PointerRoot):
            raise RuntimeError('TARGET_NOT_FOCUSED')
        self.within(xid)
        pointer = request.QueryPointer(display=self.d, window=self.window)
        if not pointer.same_screen or pointer.mask & (X.ShiftMask | X.ControlMask |
                X.Mod1Mask | X.Mod4Mask | X.Button1Mask | X.Button2Mask | X.Button3Mask):
            raise RuntimeError('INPUT_BUSY')

    def translate(self, destination, point):
        p = request.TranslateCoords(display=self.d, src_wid=self.window, dst_wid=destination,
                                    src_x=point[0], src_y=point[1])
        if not p.same_screen:
            raise RuntimeError('TARGET_CHANGED')
        return p

    def hit(self, point):
        xid = self.root
        inside = False
        for _ in range(32):
            if xid == self.window:
                inside = True
            p = self.translate(xid, point)
            if inside:
                self.owned(xid)
                if not p.child:
                    return xid
            if not p.child:
                break
            xid = p.child
        raise RuntimeError('TARGET_OCCLUDED')

    def send(self, xid, point, kind, detail, state):
        root = self.translate(self.root, point)
        pos = self.translate(xid, point)
        if not all(-32768 <= n <= 32767 for n in (root.x, root.y, pos.x, pos.y)):
            raise RuntimeError('POINT_OUT_OF_BOUNDS')
        message = kind(time=X.CurrentTime, detail=detail, root=self.root, window=xid,
                       child=X.NONE, root_x=root.x, root_y=root.y, event_x=pos.x,
                       event_y=pos.y, state=state, same_screen=1)
        # Event mask zero addresses only the creator of the destination XID.
        self.within(xid)
        if request.GetInputFocus(display=self.d).focus != self.focus:
            raise RuntimeError('TARGET_NOT_FOCUSED')
        errors = error.CatchError()
        request.SendEvent(display=self.d, destination=xid, propagate=False,
                          event_mask=0, event=message, onerror=errors)
        focus = request.GetInputFocus(display=self.d).focus  # process the asynchronous error
        if errors.get_error():
            raise RuntimeError('INPUT_DENIED')
        if focus != self.focus:
            raise RuntimeError('TARGET_NOT_FOCUSED')

    def mouse(self, point, kind, detail=0, state=0, *, held=None, expected=None):
        check_path(self.session, point, point)
        self.guard()
        hit = self.hit(point)
        if expected and hit != expected:
            raise RuntimeError('TARGET_CHANGED')
        self.send(held or hit, point, kind, detail, state)
        self.session.virtual_pointer = point
        if self.session.media is not None:
            self.session.media.pointer(*point)
        return hit

    def keyboard(self, step):
        first = self.d.info.min_keycode
        mapping = request.GetKeyboardMapping(display=self.d, first_keycode=first,
                                              count=self.d.info.max_keycode-first+1)
        codes = {}
        for keycode, row in enumerate(mapping.keysyms, first):
            for level, symbol in enumerate(row[:2]):
                if symbol:
                    codes.setdefault(symbol, (keycode, X.ShiftMask if level else 0))
        if step['op'] == 'key':
            symbols = [_KEYS[step['key']]]
        else:
            symbols = [ord(c) if ord(c) < 256 else 0x01000000 | ord(c) for c in step['text']]
        # Reject the whole string before posting if its keyboard layout cannot
        # express it. Never remap the server keyboard or use the clipboard.
        if any(symbol not in codes for symbol in symbols):
            raise RuntimeError('UNSUPPORTED_KEY')
        for symbol in symbols:
            self.guard()
            key, state = codes[symbol]
            self.send(self.focus, (0, 0), event.KeyPress, key, state)
            self.send(self.focus, (0, 0), event.KeyRelease, key, state)

    def pointer(self, step):
        op, point = step['op'], step['point']
        duration = 0 if op == 'drag' else step.get('durationMs', 0)
        start = getattr(self.session, 'virtual_pointer', None) if duration else None
        if not start:
            start, duration = point, 0
        check_path(self.session, start, point)
        for pos in motion(start, point, duration):
            hit = self.mouse(pos, event.MotionNotify)
        if op == 'scroll':
            button = 4 if step['delta'] > 0 else 5
            mask = X.Button4Mask if button == 4 else X.Button5Mask
            for _ in range(abs(step['delta'])):
                self.mouse(point, event.ButtonPress, button, expected=hit)
                self.mouse(point, event.ButtonRelease, button, mask, expected=hit)
        elif op in ('click', 'drag'):
            self.mouse(point, event.ButtonPress, 1, expected=hit)
            if op == 'drag':
                check_path(self.session, point, step['to'])
                for pos in motion(point, step['to'], step.get('durationMs', 300)):
                    self.mouse(pos, event.MotionNotify, state=X.Button1Mask, held=hit)
            self.mouse(pos, event.ButtonRelease, 1, X.Button1Mask, held=hit)


def execute(session, step):
    if os.getenv('WAYLAND_DISPLAY') or os.getenv('XDG_SESSION_TYPE') == 'wayland' or not os.getenv('DISPLAY'):
        raise RuntimeError('INPUT_UNSUPPORTED')
    try:
        session.check_grant()
        d, geometry = x11_client(session.grant.pid, session.grant.window)
        try:
            surface = _Surface(session, d, geometry.root)
            if step['op'] in ('key', 'type'):
                surface.keyboard(step)
            else:
                surface.pointer(step)
        finally:
            d.close()
    except (OSError, error.XError, error.DisplayError, error.ConnectionClosedError):
        raise RuntimeError('INPUT_DENIED') from None
    return dict(op=step['op'], dispatched=True)
