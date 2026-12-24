"""Direct, batched UIAutomationCore reads. No CLR startup for native queries."""
import ctypes as ct
from ctypes import wintypes as wt
import sys
sys.coinit_flags = 0  # UIA callbacks use a multithreaded apartment.
from comtypes import COMObject, COMError
from comtypes.client import CreateObject, GetModule

uia = GetModule('UIAutomationCore.dll')
user = ct.windll.user32
kernel = ct.windll.kernel32
kernel.OpenProcess.restype = wt.HANDLE
user.GetWindow.restype = wt.HWND
user.SetProcessDPIAware()
roles = {getattr(uia, k): k[4].lower()+k[5:-13] for k in dir(uia)
         if k.startswith('UIA_') and k.endswith('ControlTypeId')}


def probe():
    return dict(uia=True, capture='PrintWindow_requires_window', events='visible_windows_only')


class Events(COMObject):
    _com_interfaces_ = [uia.IUIAutomationStructureChangedEventHandler,
                        uia.IUIAutomationPropertyChangedEventHandler]
    count = 0

    def HandleStructureChangedEvent(self, this, sender, change, runtime_id):
        self.count += 1
        return 0

    def HandlePropertyChangedEvent(self, this, sender, prop, value):
        self.count += 1
        return 0


def owner(handle):
    pid = wt.DWORD()
    user.GetWindowThreadProcessId(wt.HWND(handle), ct.byref(pid))
    return pid.value


def main_window(pid):
    windows = []

    @ct.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def visit(handle, context):
        if owner(handle) == pid and user.IsWindowVisible(wt.HWND(handle)) and not user.GetWindow(wt.HWND(handle), 4):
            windows.append(handle)
        return True
    user.EnumWindows(visit, 0)
    if len(windows) != 1:
        raise RuntimeError('AMBIGUOUS_WINDOW' if windows else 'TARGET_GONE')
    return windows[0]


class Target:
    def __init__(self, info):
        self.pid = info['pid']
        self.hwnd = info.get('handle') or main_window(self.pid)
        # A process handle pins the identity even if the PID is reused.
        self.process = kernel.OpenProcess(0x00100000, False, self.pid)
        self.check()
        self.api = CreateObject(uia.CUIAutomation, interface=uia.IUIAutomation)
        self.cache = self.api.CreateCacheRequest()
        self.cache.TreeScope = uia.TreeScope_Subtree
        self.cache.TreeFilter = self.api.RawViewCondition
        for prop in ('Name', 'ControlType', 'BoundingRectangle', 'IsEnabled', 'IsOffscreen',
                     'IsPassword', 'ProcessId', 'RuntimeId', 'NativeWindowHandle'):
            self.cache.AddProperty(getattr(uia, 'UIA_'+prop+'PropertyId'))
        self.listener = Events()
        self.events = False
        self.seen = 0
        if user.IsWindowVisible(wt.HWND(self.hwnd)):
            self.subscribe()

    @property
    def notifications(self):
        return self.listener.count

    def subscribe(self):
        root = self.api.ElementFromHandle(self.hwnd)
        props = (ct.c_int*5)(uia.UIA_NamePropertyId, uia.UIA_BoundingRectanglePropertyId,
                             uia.UIA_IsEnabledPropertyId, uia.UIA_IsOffscreenPropertyId,
                             uia.UIA_IsPasswordPropertyId)
        try:
            self.api.AddStructureChangedEventHandler(root, uia.TreeScope_Subtree, None,
                self.listener.QueryInterface(uia.IUIAutomationStructureChangedEventHandler))
            self.api.AddPropertyChangedEventHandlerNativeArray(root, uia.TreeScope_Subtree, None,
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

    def native(self):
        self.check()
        self.seen = self.notifications
        root = self.api.ElementFromHandleBuildCache(self.hwnd, self.cache)
        bounds = root.CachedBoundingRectangle
        self.transform = dict(origin=[bounds.left, bounds.top],
                              scale=user.GetDpiForWindow(wt.HWND(self.hwnd))/96)
        remaining = 50000
        issues = [] if self.events else ['polling']

        def walk(el, depth):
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
                n['box'] = [r.left-bounds.left, r.top-bounds.top, r.right-r.left, r.bottom-r.top]
            if not n['sensitive']:
                n['name'] = el.CachedName or ''
                children = el.GetCachedChildren()
                if children:
                    for i in range(children.Length):
                        child = walk(children.GetElement(i), depth+1)
                        if child:
                            n['children'].append(child)
            return n

        tree = walk(root, 0)
        if not tree:
            raise RuntimeError('TARGET_CHANGED')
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
        self.check()
        return [tree], issues

    def capture(self):
        import clr
        clr.AddReference('System.Drawing')
        from System.Drawing import Bitmap, Graphics
        from System.Drawing.Imaging import ImageFormat
        from System.IO import MemoryStream
        from PIL import Image
        from io import BytesIO
        self.check()
        rect = (ct.c_long*4)()
        handle = ct.c_void_p(self.hwnd)
        if not user.GetWindowRect(handle, ct.byref(rect)):
            raise RuntimeError('CAPTURE_FAILED')
        w, h = rect[2]-rect[0], rect[3]-rect[1]
        if w*h > 20000000 or min(w, h) <= 0:
            raise RuntimeError('SIZE_LIMIT')
        bitmap = Bitmap(w, h)
        graphics = Graphics.FromImage(bitmap)
        stream = MemoryStream()
        try:
            dc = graphics.GetHdc()
            try:
                if not user.IsWindowVisible(handle):
                    # WM_PRINTCLIENT asks only this HWND to render into a private DC.
                    user.SendMessageTimeoutW(handle, 0x0318, ct.c_void_p(dc.ToInt64()), 12, 2, 1000, None)
                elif not user.PrintWindow(handle, ct.c_void_p(dc.ToInt64()), 2):
                    raise RuntimeError('CAPTURE_FAILED')
            finally:
                graphics.ReleaseHdc(dc)
            self.check()
            bitmap.Save(stream, ImageFormat.Png)
            return Image.open(BytesIO(bytes(stream.ToArray()))).convert('RGB'), dict(
                origin=list(rect[:2]), scale=user.GetDpiForWindow(handle)/96)
        finally:
            graphics.Dispose()
            bitmap.Dispose()
            stream.Dispose()
