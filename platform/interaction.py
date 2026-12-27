"""Dispatch input only within a separately approved live window."""
from contextlib import contextmanager
import math
import os
import sys
import time


# macOS virtual key codes. Text uses Unicode events independently of layout.
_KEYS = dict(escape=53, enter=36, tab=48, space=49, backspace=51, delete=117,
             left=123, right=124, up=126, down=125, home=115, end=119,
             pageup=116, pagedown=121)


def _require(ok, code='INVALID_ACTION'):
    if not ok:
        raise RuntimeError(code)


def _intersects(start, finish, rect):
    # Clip the segment against each axis of the mask, including the half
    # pixel around each pixel centre. Intermediate rounded samples count.
    lo, hi = 0., 1.
    for a, b, origin, extent in zip(start, finish, rect[:2], rect[2:]):
        left, right = origin-.5, origin+extent-.5
        if a == b:
            if not left <= a <= right:
                return False
        else:
            first, last = (left-a)/(b-a), (right-a)/(b-a)
            lo, hi = max(lo, min(first, last)), min(hi, max(first, last))
            if lo > hi:
                return False
    return True


def check_path(session, start, finish):
    spaces = session.last['spaces']
    _require(len(spaces) == 1 and spaces[0]['unit'] == 'surface_px', 'AMBIGUOUS_WINDOW')
    for point in (start, finish):
        _require(type(point) in (list, tuple) and len(point) == 2 and all(type(n) is int for n in point))
        _require(0 <= point[0] < spaces[0]['width'] and 0 <= point[1] < spaces[0]['height'],
                 'POINT_OUT_OF_BOUNDS')
    _require(not any(_intersects(start, finish, rect) for rect in session.grant.masks),
             'MASKED_TARGET')


def motion(start, finish, duration_ms):
    """Ease between two validated points, skipping missed refresh intervals."""
    duration = duration_ms/1000
    begin = time.monotonic()
    frame = 1
    while duration:
        deadline = min(duration, frame/60)
        time.sleep(max(0, begin + deadline - time.monotonic()))
        elapsed = time.monotonic() - begin
        if elapsed >= duration:
            break
        t = elapsed/duration
        u = t*t*(3-2*t)
        yield tuple(round(a+(b-a)*u) for a, b in zip(start, finish))
        frame = max(frame+1, math.floor((time.monotonic()-begin)*60)+1)
    yield tuple(finish)


@contextmanager
def _lease():
    # Cooperating workers sharing this registry serialize complete gestures.
    # The kernel releases the lock on process exit, including an abnormal exit.
    # Never unlink the inode while another worker might hold its descriptor.
    import grants
    path = grants._directory()/'.input-lease'
    try:
        fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, 'O_NOFOLLOW', 0), 0o600)
    except OSError:
        raise RuntimeError('INPUT_LEASE_UNAVAILABLE') from None
    try:
        info = path.lstat()
        grants._private(path, info, False)
        _require(info.st_nlink == 1 and os.path.samestat(info, os.fstat(fd)), 'INPUT_LEASE_UNAVAILABLE')
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise RuntimeError('INPUT_BUSY') from None
        yield
    finally:
        os.close(fd)


def _validate(session, step):
    grant = session.grant
    _require(grant and grant.window and not grant.sdk, 'INPUT_NOT_GRANTED')
    _require(type(step) is dict)
    op = step.get('op')
    if op in ('key', 'type'):
        _require(grant.keyboard, 'KEYBOARD_NOT_GRANTED')
        _require(not grant.masks, 'MASKED_TARGET')
        if op == 'key':
            _require(set(step) == {'op', 'key'} and type(step['key']) is str and step['key'] in _KEYS)
        else:
            _require(set(step) == {'op', 'text'})
            text = step['text']
            _require(type(text) is str and 1 <= len(text) <= 256 and
                     all(ord(c) >= 32 and not 127 <= ord(c) <= 159 and
                         not 0xd800 <= ord(c) <= 0xdfff for c in text))
        return
    _require(op in ('move', 'click', 'drag', 'scroll'))
    _require(grant.pointer, 'POINTER_NOT_GRANTED')
    fields = {'op', 'point'}
    if op == 'scroll':
        fields.add('delta')
        _require(type(step.get('delta')) is int and 1 <= abs(step['delta']) <= 100)
    if op == 'drag':
        fields.add('to')
    _require(fields <= step.keys() <= fields | {'durationMs'})
    duration = step.get('durationMs', 0)
    _require(type(duration) is int and 0 <= duration <= (10_000 if op == 'drag' else 3000))
    check_path(session, step['point'], step.get('to', step['point']))


def execute(session, step):
    _validate(session, step)
    with _lease():
        session.check_grant()
        if sys.platform == 'darwin':
            return _Mac(session).dispatch(step)
        if sys.platform == 'win32':
            import input_windows as backend
        elif sys.platform == 'linux':
            import input_x11 as backend
        else:
            raise RuntimeError('INPUT_UNAVAILABLE')
        return backend.execute(session, step)


class _Mac:
    def __init__(self, session):
        import AppKit as app
        import Quartz as cg
        # Native-only inspection no longer initializes AppKit via capture.
        # Window hit testing still needs a WindowServer connection.
        app.NSApplication.sharedApplication().setActivationPolicy_(app.NSApplicationActivationPolicyProhibited)
        self.app, self.cg = app, cg
        self.session = session
        self.pid, self.window = session.grant.pid, session.grant.window
        self.owner = app.NSRunningApplication.runningApplicationWithProcessIdentifier_(self.pid)
        _require(self.owner is not None, 'TARGET_GONE')
        self.origin = session.transform['origin']
        self.scale = session.transform['scale']
        self.pressed = False
        self.top = cg.CGDisplayBounds(cg.CGMainDisplayID()).size.height
        _require(cg.CGPreflightPostEventAccess(), 'INPUT_DENIED')

    def _guard(self, point=None):
        # A compositor transition may briefly hide the hit-test result in
        # mid-drag. Never post into the obstruction. Recheck the entire
        # grant, geometry and focus before continuing the same gesture.
        deadline = time.monotonic() + .4
        while True:
            try:
                return self._guard_once(point)
            except RuntimeError as error:
                if (str(error) != 'TARGET_OCCLUDED' or not self.pressed
                        or time.monotonic() >= deadline):
                    raise
                time.sleep(.02)

    def _guard_once(self, point=None):
        self.session.check_grant()
        front = self.app.NSWorkspace.sharedWorkspace().frontmostApplication()
        _require(not self.owner.isTerminated() and front and front.processIdentifier() == self.pid,
                 'TARGET_NOT_FOCUSED')
        if point is None:
            return
        check_path(self.session, point, point)
        x, y = (origin+p/self.scale for origin, p in zip(self.origin, point))
        # AppKit measures from the bottom of the primary screen. Quartz and
        # AX use the top. Query only the topmost window number at this point.
        hit = self.app.NSWindow.windowNumberAtPoint_belowWindowWithWindowNumber_((x, self.top-y), 0)
        _require(hit == self.window, 'TARGET_OCCLUDED')
        return x, y

    def _post(self, event):
        _require(event is not None, 'INPUT_UNAVAILABLE')
        self.cg.CGEventSetFlags(event, 0)
        self.cg.CGEventPostToPid(self.pid, event)

    def _pointer(self, kind, point, *, delta=None, release=False):
        cg = self.cg
        if release:
            # A revoked or interrupted drag must still release the button at
            # the last verified point. Never redirect it to a replacement PID.
            if self.owner.isTerminated():
                return
        else:
            self._guard(point)
        # PID delivery bypasses WindowServer routing. AppKit reads the
        # embedded window number and top-left window-local position.
        # Setting the global Quartz location afterwards invalidates that
        # position. Use the global point only for the hit test above.
        mouse = self.app.NSEvent.mouseEventWithType_location_modifierFlags_timestamp_windowNumber_context_eventNumber_clickCount_pressure_(
            kind if delta is None else cg.kCGEventMouseMoved,
            (point[0]/self.scale, self.top-point[1]/self.scale), 0, time.monotonic(),
            self.window, None, 1, int(kind in (cg.kCGEventLeftMouseDown, cg.kCGEventLeftMouseUp)),
            float(kind in (cg.kCGEventLeftMouseDown, cg.kCGEventLeftMouseDragged)))
        event = mouse.CGEvent()
        if delta is not None:
            wheel = cg.CGEventCreateScrollWheelEvent(None, cg.kCGScrollEventUnitLine, 1, delta)
            cg.CGEventSetType(event, cg.kCGEventScrollWheel)
            for axis in (cg.kCGScrollWheelEventDeltaAxis1, cg.kCGScrollWheelEventFixedPtDeltaAxis1,
                         cg.kCGScrollWheelEventPointDeltaAxis1):
                cg.CGEventSetIntegerValueField(event, axis, cg.CGEventGetIntegerValueField(wheel, axis))
        for field in (cg.kCGMouseEventWindowUnderMousePointer,
                      cg.kCGMouseEventWindowUnderMousePointerThatCanHandleThisEvent):
            cg.CGEventSetIntegerValueField(event, field, self.window)
        self._post(event)
        if kind == cg.kCGEventLeftMouseDown:
            self.pressed = True
        self.session.virtual_pointer = tuple(point)
        if not release and self.session.media is not None:
            self.session.media.pointer(*point)

    def _gesture(self, step):
        cg = self.cg
        op = step['op']
        point = step['point']
        duration = step.get('durationMs', 300 if op == 'drag' else 0)
        previous = getattr(self.session, 'virtual_pointer', None)
        if previous and duration and op != 'drag':
            check_path(self.session, previous, point)
            for location in motion(previous, point, duration):
                self._pointer(cg.kCGEventMouseMoved, location)
        else:
            self._pointer(cg.kCGEventMouseMoved, point)
        if op == 'scroll':
            self._pointer(None, point, delta=step['delta'])
        if op in ('click', 'drag'):
            try:
                self._pointer(cg.kCGEventLeftMouseDown, point)
                if op == 'drag':
                    for location in motion(point, step['to'], duration):
                        self._pointer(cg.kCGEventLeftMouseDragged, location)
                else:
                    time.sleep(.025)
            finally:
                if self.pressed:
                    self._pointer(cg.kCGEventLeftMouseUp, self.session.virtual_pointer, release=True)

    def _keyboard(self, step):
        import ApplicationServices as ax
        cg = self.cg
        target = ax.AXUIElementCreateApplication(self.pid)
        ax.AXUIElementSetMessagingTimeout(target, .4)

        def attribute(element, key):
            status, result = ax.AXUIElementCopyAttributeValue(element, key, None)
            _require(status == 0 and result is not None, 'TARGET_NOT_FOCUSED')
            return result

        def check_focus():
            windows = attribute(target, ax.kAXWindowsAttribute)
            focused = attribute(target, ax.kAXFocusedWindowAttribute)
            _require(len(windows) == 1 and windows[0] == focused, 'TARGET_NOT_FOCUSED')
            element = attribute(target, ax.kAXFocusedUIElementAttribute)
            status, subrole = ax.AXUIElementCopyAttributeValue(element, ax.kAXSubroleAttribute, None)
            _require(status in (0, ax.kAXErrorAttributeUnsupported, ax.kAXErrorNoValue)
                     and subrole != ax.kAXSecureTextFieldSubrole, 'SENSITIVE_TARGET')
            self._guard()
            return element

        first = check_focus()
        for i, char in enumerate(step.get('text', (None,))):
            if i:
                _require(check_focus() == first, 'TARGET_NOT_FOCUSED')
            key = 0 if char else _KEYS[step['key']]
            down, up = (cg.CGEventCreateKeyboardEvent(None, key, value) for value in (True, False))
            if char:
                count = len(char.encode('utf-16-le'))//2
                for event in (down, up):
                    cg.CGEventKeyboardSetUnicodeString(event, count, char)
            self._post(down)
            if not self.owner.isTerminated():
                self._post(up)

    def dispatch(self, step):
        if step['op'] in ('key', 'type'):
            self._keyboard(step)
        else:
            self._gesture(step)
        return dict(op=step['op'], dispatched=True)
