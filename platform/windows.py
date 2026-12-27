"""Direct UIAutomationCore reads and window-scoped GDI or GPU capture."""
import ctypes as ct
import os
from ctypes import wintypes as wt
import sys
from threading import Lock
from branches import Branches
from geometry import uia_box, uia_transform
sys.coinit_flags = 0  # UIA callbacks use a multithreaded apartment.
from comtypes import COMObject, COMError
from comtypes.automation import VT_EMPTY
from comtypes.client import CreateObject, GetModule

uia = GetModule('UIAutomationCore.dll')
user = ct.windll.user32
kernel = ct.windll.kernel32
kernel.OpenProcess.restype = wt.HANDLE
user.GetWindow.restype = wt.HWND
user.GetForegroundWindow.restype = wt.HWND
user.MonitorFromWindow.restype = wt.HANDLE
user.SetThreadDpiAwarenessContext.restype = wt.HANDLE
# UIA returns physical screen pixels. Avoid DPI virtualization of HWND rectangles.
if not user.SetProcessDpiAwarenessContext(ct.c_void_p(-4)):
    if not user.SetThreadDpiAwarenessContext(ct.c_void_p(-4)):
        raise RuntimeError('DPI_CONTEXT_FAILED')
roles = {getattr(uia, k): k[4].lower()+k[5:-13] for k in dir(uia)
         if k.startswith('UIA_') and k.endswith('ControlTypeId')}


def probe():
    return dict(uia=True, capture='PrintWindow_requires_window', events='visible_windows_only')


class Events(COMObject):
    _com_interfaces_ = [uia.IUIAutomationStructureChangedEventHandler,
                        uia.IUIAutomationPropertyChangedEventHandler]
    def __init__(self):
        super().__init__()
        self.lock = Lock()
        self.pending = set()
        self.count = 0

    def note(self, sender):
        key = None
        try:
            rid = sender.GetCachedPropertyValue(uia.UIA_RuntimeIdPropertyId)
            if rid:
                key = ('uia', tuple(rid))
        except (COMError, ValueError, TypeError, AttributeError):
            pass
        with self.lock:
            self.pending.add(key if len(self.pending) < 256 else None)
            self.count += 1
        return 0

    def take(self):
        with self.lock:
            pending, self.pending = self.pending, set()
            return self.count, pending

    def HandleStructureChangedEvent(self, this, sender, change, runtime_id):
        # A child-added notification can identify the new child. Unknown
        # senders trigger a full traversal to recover its parent and order.
        return self.note(sender)

    def HandlePropertyChangedEvent(self, this, sender, prop, value):
        # UIA passes an [in] VARIANT by value. ctypes copies the header, but
        # UIA still owns the BSTR or SAFEARRAY it points to. Disarm only the
        # callback's own copy before comtypes.__del__ calls VariantClear.
        # Assigning value.value = None would free the payload immediately.
        if value._b_needsfree_:
            value.vt = VT_EMPTY
        return self.note(sender)


def owner(handle):
    pid = wt.DWORD()
    user.GetWindowThreadProcessId(wt.HWND(handle), ct.byref(pid))
    return pid.value


def app_windows(pid, parent=None, *, pinned=None):
    windows = []

    @ct.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def visit(handle, context):
        if owner(handle) == pid and user.IsWindowVisible(wt.HWND(handle)):
            # A window-scoped PrintWindow read excludes detached peers
            # (renderer helpers, tooltip and its shadows). Require exact
            # disjoint bounds and keep modal/foreground peers in scope.
            if pinned and handle != pinned:
                rect, frame, overlap = wt.RECT(), wt.RECT(), wt.RECT()
                h = wt.HWND(handle)
                if (user.IsWindowEnabled(wt.HWND(pinned))
                        and handle != user.GetForegroundWindow()
                        and user.GetWindowRect(h, ct.byref(rect))
                        and rect.right > rect.left and rect.bottom > rect.top
                        and user.GetWindowRect(wt.HWND(pinned), ct.byref(frame))
                        and not user.IntersectRect(ct.byref(overlap), ct.byref(rect), ct.byref(frame))):
                    return True
            if parent is None:
                if not user.GetWindow(wt.HWND(handle), 4):
                    windows.append(handle)
            elif handle != parent:
                current = user.GetWindow(wt.HWND(handle), 4)
                seen = set()
                while current and current not in seen:
                    if current == parent:
                        windows.append(handle)
                        break
                    if owner(current) != pid:
                        break
                    seen.add(current)
                    current = user.GetWindow(wt.HWND(current), 4)
        return True
    user.EnumWindows(visit, 0)
    return sorted(windows)


def launch_budget(pid):
    # Only a missing first window needs process creation time. Keep ordinary
    # UIA reads independent of PROCESS_QUERY_LIMITED_INFORMATION access.
    query = kernel.OpenProcess(0x1000, False, pid)
    if not query:
        return 0
    try:
        born, ended, system, cpu, now = (ct.c_uint64() for _ in range(5))
        if not kernel.GetProcessTimes(wt.HANDLE(query), ct.byref(born), ct.byref(ended),
                                      ct.byref(system), ct.byref(cpu)):
            return 0
        kernel.GetSystemTimeAsFileTime(ct.byref(now))
        age = (now.value-born.value)/10_000_000
        return 2.5-age if 0 <= age < 2.5 else 0
    finally:
        kernel.CloseHandle(wt.HANDLE(query))


class Target:
    def __init__(self, info):
        self.pid = info['pid']
        # A process handle pins the identity even if the PID is reused.
        self.process = kernel.OpenProcess(0x00100000, False, self.pid)
        if not self.process:
            raise RuntimeError('TARGET_GONE')
        self.window_retries = 0
        self.hwnd = info.get('handle') or self.main_window()
        self.live_capture = bool(info.get('liveCapture'))
        self.check()
        self.api = CreateObject(uia.CUIAutomation, interface=uia.IUIAutomation)
        self.cache = self.api.CreateCacheRequest()
        self.cache.TreeScope = uia.TreeScope_Subtree
        self.cache.TreeFilter = self.api.RawViewCondition
        for prop in ('Name', 'ControlType', 'BoundingRectangle', 'IsEnabled', 'IsOffscreen',
                     'IsPassword', 'ProcessId', 'RuntimeId', 'NativeWindowHandle',
                     'IsTogglePatternAvailable', 'ToggleToggleState',
                     'IsSelectionItemPatternAvailable', 'SelectionItemIsSelected'):
            self.cache.AddProperty(getattr(uia, 'UIA_'+prop+'PropertyId'))
        self.branches = Branches()
        self.elements = {}
        self.listener = Events()
        self.events = False
        self.seen = 0
        if user.IsWindowVisible(wt.HWND(self.hwnd)):
            self.subscribe()

    def main_window(self):
        import time
        windows = app_windows(self.pid)
        if not windows:
            deadline = time.monotonic()+launch_budget(self.pid)
            while not windows and (remaining := deadline-time.monotonic()) > 0:
                delay = min(40, max(1, int(remaining*1000)))
                if kernel.WaitForSingleObject(wt.HANDLE(self.process), delay) != 258:
                    raise RuntimeError('TARGET_GONE')
                self.window_retries += 1
                windows = app_windows(self.pid)
        if len(windows) != 1:
            raise RuntimeError('AMBIGUOUS_WINDOW' if windows else 'TARGET_GONE')
        return windows[0]

    @property
    def notifications(self):
        return self.listener.count

    def subscribe(self):
        root = self.api.ElementFromHandle(self.hwnd)
        event_cache = self.api.CreateCacheRequest()
        event_cache.TreeScope = uia.TreeScope_Element
        event_cache.AddProperty(uia.UIA_RuntimeIdPropertyId)
        props = (ct.c_int*5)(uia.UIA_NamePropertyId, uia.UIA_BoundingRectanglePropertyId,
                             uia.UIA_IsEnabledPropertyId, uia.UIA_IsOffscreenPropertyId,
                             uia.UIA_IsPasswordPropertyId)
        try:
            self.api.AddStructureChangedEventHandler(root, uia.TreeScope_Subtree, event_cache,
                self.listener.QueryInterface(uia.IUIAutomationStructureChangedEventHandler))
            self.api.AddPropertyChangedEventHandlerNativeArray(root, uia.TreeScope_Subtree, event_cache,
                self.listener.QueryInterface(uia.IUIAutomationPropertyChangedEventHandler), props, len(props))
            self.events = True
        except COMError:
            self.api.RemoveAllEventHandlers()

    def pump(self):
        self.check()
        return self.notifications != self.seen or not self.events

    def check(self):
        if (not self.process or kernel.WaitForSingleObject(wt.HANDLE(self.process), 0) != 258
                or owner(self.hwnd) != self.pid):
            raise RuntimeError('TARGET_GONE')

    def geometry(self, hwnd=None):
        handle = wt.HWND(hwnd or self.hwnd)
        rect = (ct.c_long*4)()
        # The target may be DPI unaware, in which case GetDpiForWindow
        # reports 96 even after the compositor scales it on another monitor.
        monitor = user.MonitorFromWindow(handle, 2)
        dx, dy = wt.UINT(), wt.UINT()
        if not monitor or ct.windll.shcore.GetDpiForMonitor(
                wt.HANDLE(monitor), 0, ct.byref(dx), ct.byref(dy)):
            raise RuntimeError('DPI_UNAVAILABLE')
        dpi = dx.value
        if not dpi or not user.GetWindowRect(handle, ct.byref(rect)):
            raise RuntimeError('TARGET_GONE')
        return tuple(rect), dpi

    def native(self, partial):
        self.check()
        self.seen, pending = self.listener.take()
        geometry = self.geometry()
        pinned = self.hwnd if self.live_capture else None
        owned = app_windows(self.pid, self.hwnd, pinned=pinned)
        elements = {}
        self.button_centres = {}
        remaining = 50000
        issues = [] if self.events else ['polling']

        def walk(el, depth):
            if depth and el.CachedNativeWindowHandle in owned:
                # A Win32 owned popup can also appear in the UIA raw tree.
                # Read it once, in its own pixel space below.
                return None
            nonlocal remaining
            remaining -= 1
            if depth > 64 or remaining < 0:
                raise RuntimeError('TREE_LIMIT')
            if el.CachedProcessId != self.pid:
                issues.append('foreign_subtree_excluded')
                return None
            r = el.CachedBoundingRectangle
            role = roles.get(el.CachedControlType, 'unknown')
            rid = el.GetCachedPropertyValue(uia.UIA_RuntimeIdPropertyId)
            n = dict(role=role, enabled=bool(el.CachedIsEnabled),
                     visible=False if el.CachedIsOffscreen else None, sensitive=bool(el.CachedIsPassword),
                     sources=['uia'], identity=('uia', tuple(rid)) if rid else None, children=[])
            if rid and self.events:
                elements[n['identity']] = el
            if role == 'pane' and el.CachedNativeWindowHandle and not n['sensitive']:
                # Some WinForms accessible roles are exposed as generic panes by UIA.
                handle = el.CachedNativeWindowHandle
                if owner(handle) == self.pid:
                    try:
                        acc = GetModule('oleacc.dll').IAccessible
                        obj = ct.POINTER(acc)()
                        ct.oledll.oleacc.AccessibleObjectFromWindow(
                            wt.HWND(handle), -4, ct.byref(acc._iid_), ct.byref(obj))
                        if obj and obj.accRole[0] == 12:  # ROLE_SYSTEM_MENUITEM
                            n['role'] = 'menuItem'
                            n['sources'].append('system')
                            n['fieldSource'] = {'role':'system'}
                    except (COMError, OSError, ValueError):
                        issues.append('legacy_role_unavailable')
            if r.right > r.left and r.bottom > r.top:
                n['box'] = uia_box(r, mapping)
            if not n['sensitive']:
                n['name'] = el.CachedName or ''
                # Unsupported UIA properties can return the default value
                # for Off. Require an advertised pattern before using it.
                if el.GetCachedPropertyValue(uia.UIA_IsTogglePatternAvailablePropertyId):
                    state = el.GetCachedPropertyValue(uia.UIA_ToggleToggleStatePropertyId)
                    if state in (0, 1):
                        n['checked'] = bool(state)
                elif el.GetCachedPropertyValue(uia.UIA_IsSelectionItemPatternAvailablePropertyId):
                    n['checked'] = bool(el.GetCachedPropertyValue(uia.UIA_SelectionItemIsSelectedPropertyId))
                if (self.live_capture and role in ('button', 'checkBox', 'radioButton')
                        and n['enabled'] and n['visible'] is not False and n.get('box')):
                    x, y, w, h = n['box']
                    self.button_centres.setdefault((x+w//2, y+h//2), []).append((el, role, n['box']))
                children = el.GetCachedChildren()
                if children:
                    for i in range(children.Length):
                        child = walk(children.GetElement(i), depth+1)
                        if child:
                            n['children'].append(child)
            return n

        if (partial and self.events and not owned and not getattr(self, 'owned', [])
                and geometry == getattr(self, 'previous', None)):
            mapping = self.transform

            def branch(node, depth, window):
                live = self.elements[node['identity']].BuildUpdatedCache(self.cache)
                return walk(live, depth)

            try:
                roots = self.branches.refresh(pending, branch)
            except (COMError, KeyError):
                roots = None
            if roots and not issues and geometry == self.geometry():
                self.check()
                self.traversal = dict(reads=50000-remaining, reused=self.branches.reused)
                result = self.branches.install(roots, True)
                self.elements.update(elements)
                self.elements = {k: v for k, v in self.elements.items() if k in self.branches.paths}
                return result, issues
            elements.clear()
        try:
            root = self.api.ElementFromHandleBuildCache(self.hwnd, self.cache)
        except COMError as error:
            # UIA can return E_FAIL as an opening renderer replaces its
            # document. Retry this read once, only on the original live HWND.
            if error.hresult != -2147467259 or launch_budget(self.pid) < .04:
                raise
            if kernel.WaitForSingleObject(wt.HANDLE(self.process), 40) != 258:
                raise RuntimeError('TARGET_GONE')
            self.check()
            root = self.api.ElementFromHandleBuildCache(self.hwnd, self.cache)
        bounds = root.CachedBoundingRectangle
        mapping = uia_transform(bounds, geometry[1])
        # Some custom providers expose only the client rectangle as their
        # UIA root. PrintWindow and pointer grants use the outer HWND.
        # Accept only an exact client match, independently measured by Win32.
        outer = geometry[0]
        client_root = False
        if self.live_capture and (bounds.left, bounds.top, bounds.right, bounds.bottom) != outer:
            hwnd = wt.HWND(self.hwnd)
            client, origin = wt.RECT(), wt.POINT()
            if not user.GetClientRect(hwnd, ct.byref(client)) or not user.ClientToScreen(hwnd, ct.byref(origin)):
                raise RuntimeError('STALE_FRAME')
            if ((origin.x, origin.y, origin.x + client.right, origin.y + client.bottom) !=
                    (bounds.left, bounds.top, bounds.right, bounds.bottom)):
                raise RuntimeError('STALE_FRAME')
            mapping['origin'] = list(outer[:2])
            client_root = True
        tree = walk(root, 0)
        if not tree:
            raise RuntimeError('TARGET_CHANGED')
        if client_root:
            tree['box'] = [0, 0, outer[2]-outer[0], outer[3]-outer[1]]
        if self.live_capture and not tree['sensitive'] and tree['role'] == 'window':
            caption = ct.create_unicode_buffer(4097)
            if user.GetWindowTextW(wt.HWND(self.hwnd), caption, len(caption)) and caption.value != tree.get('name'):
                tree.update(name=caption.value, fieldSource={'name': 'system'})
                tree['sources'].append('system')
        if not tree["children"] and (root.CachedIsOffscreen or not user.IsWindowVisible(wt.HWND(self.hwnd))):
            issues.append('offscreen_window')
            handle = user.GetWindow(wt.HWND(self.hwnd), 5)
            seen = set()
            while handle and handle not in seen:
                seen.add(handle)
                if owner(handle) == self.pid and user.GetWindowLongW(wt.HWND(handle), -16) & 0x10000000:
                    node = walk(self.api.ElementFromHandleBuildCache(handle, self.cache), 1)
                    if node:
                        tree['children'].append(node)
                handle = user.GetWindow(wt.HWND(handle), 2)
        roots, transforms = [tree], [mapping]
        for hwnd in owned:
            if owner(hwnd) != self.pid:
                raise RuntimeError('STALE_FRAME')
            initial = self.geometry(hwnd)
            popup = self.api.ElementFromHandleBuildCache(hwnd, self.cache)
            mapping = uia_transform(popup.CachedBoundingRectangle, initial[1])
            child = walk(popup, 0)
            if not child or owner(hwnd) != self.pid or initial != self.geometry(hwnd):
                raise RuntimeError('STALE_FRAME')
            roots.append(child)
            transforms.append(mapping)
        self.check()
        if owned != app_windows(self.pid, self.hwnd, pinned=pinned) or geometry != self.geometry():
            raise RuntimeError('STALE_FRAME')
        self.transform = dict(windows=transforms) if owned else transforms[0]
        self.owned = owned
        self.previous, self.elements = geometry, elements
        self.traversal = dict(reads=50000-remaining, reused=0)
        if self.window_retries:
            self.traversal['windowRetries'] = self.window_retries
            self.window_retries = 0
        return self.branches.install(roots, self.events and not issues and not owned), issues

    def capture(self):
        from PIL import Image
        self.check()
        rect, dpi = self.geometry()
        handle = wt.HWND(self.hwnd)
        w, h = rect[2]-rect[0], rect[3]-rect[1]
        if w*h > 20000000 or min(w, h) <= 0:
            raise RuntimeError('SIZE_LIMIT')
        library = os.environ.get('MAGISTER_WINDOWS_CAPTURE_DLL')
        if self.live_capture and library:
            if not os.path.isabs(library) or not user.IsWindowVisible(handle):
                raise RuntimeError('CAPTURE_DENIED')
            if not hasattr(self, '_gpu'):
                self._gpu = ct.WinDLL(library).magister_capture_window
                self._gpu.argtypes = [wt.HWND, wt.DWORD, ct.c_int, ct.c_int, ct.c_void_p]
                self._gpu.restype = ct.c_int
            pixels = ct.create_string_buffer(w*h*4)
            error = self._gpu(handle, self.pid, w, h, pixels)
            if error:
                raise RuntimeError('WINDOW_CAPTURE_FAILED_'+str(error))
            self.check()
            if (rect, dpi) != self.geometry():
                raise RuntimeError('STALE_FRAME')
            return Image.frombytes('RGB', (w, h), pixels.raw, 'raw', 'BGRX'), dict(
                origin=list(rect[:2]), scale=dpi/96)
        # A top-down BI_RGB DIB receives physical pixels without loading the
        # CLR, encoding a PNG, or copying through a managed byte array.
        gdi = ct.windll.gdi32
        gdi.CreateCompatibleDC.restype = wt.HDC
        gdi.CreateDIBSection.restype = gdi.SelectObject.restype = wt.HANDLE
        header = (ct.c_long*10)(40, w, -h, (32 << 16) | 1)
        bits = ct.c_void_p()
        dc = wt.HDC(gdi.CreateCompatibleDC(None))
        if not dc:
            raise RuntimeError('CAPTURE_FAILED')
        bitmap = old = None
        try:
            bitmap = gdi.CreateDIBSection(dc, ct.byref(header), 0, ct.byref(bits), None, 0)
            if not bitmap or not bits:
                raise RuntimeError('CAPTURE_FAILED')
            old = gdi.SelectObject(dc, wt.HANDLE(bitmap))
            if not old:
                raise RuntimeError('CAPTURE_FAILED')
            if not user.IsWindowVisible(handle):
                # A granted window can be hidden between scope validation
                # and PrintWindow. The offscreen route is fixture-only.
                if self.live_capture:
                    raise RuntimeError('CAPTURE_DENIED')
                user.SendMessageTimeoutW(handle, 0x0318, dc, 12, 2, 1000, None)
            elif not user.PrintWindow(handle, dc, 2):
                raise RuntimeError('CAPTURE_FAILED')
            gdi.GdiFlush()
            self.check()
            if (rect, dpi) != self.geometry():
                raise RuntimeError('STALE_FRAME')
            pixels = ct.string_at(bits, w*h*4)
            return Image.frombytes('RGB', (w, h), pixels, 'raw', 'BGRX'), dict(
                origin=list(rect[:2]), scale=dpi/96)
        finally:
            if old:
                gdi.SelectObject(dc, wt.HANDLE(old))
            if bitmap:
                gdi.DeleteObject(wt.HANDLE(bitmap))
            gdi.DeleteDC(dc)
