import os
from branches import Branches
from geometry import local_box
from linux_display import sway_window, wayland_scale, x11_capture, x11_scale


def bindings(single):
    if single:
        try:
            import linux_atspi
        except (ImportError, OSError, AttributeError):
            pass  # Older library or missing symbol. Use the full GI path.
        else:
            return linux_atspi, None
    import gi
    gi.require_version('Atspi', '2.0')
    from gi.repository import Atspi, GLib
    return Atspi, GLib


def probe():
    Atspi, GLib = bindings(False)
    Atspi.init()
    Atspi.set_timeout(500, 1000)
    sources = 0
    if os.getenv('WAYLAND_DISPLAY'):
        try:
            import wayland
            sources = wayland.available()
        except (ImportError, GLib.Error):
            pass
    return dict(atspi=bool(Atspi.get_desktop_count()),
                x11=bool(os.getenv('DISPLAY')), wayland=bool(os.getenv('WAYLAND_DISPLAY')),
                capture='XComposite or XDG ScreenCast', portal=bool(sources),
                portalWindow=bool(sources & 2))


class Target:
    def __init__(self, info, single=False):
        self.single = single and info.get('mode') == 'canvas' and not os.getenv('WAYLAND_DISPLAY')
        Atspi, GLib = bindings(self.single)
        self.atspi, self.glib = Atspi, GLib
        Atspi.init()
        Atspi.set_timeout(500, 1000)
        self.transform = {}
        self.stream = None
        self.portal_canvas = bool(os.getenv('WAYLAND_DISPLAY') and info.get('mode') == 'canvas')
        self.logical = None
        self.isolated = os.getenv('MAGISTER_WAYLAND_CAPTURE') == 'isolated-sway'
        self.branches = Branches()
        self.pending = set()
        self.bounds = set()
        self.origins = []
        self.traversal = {}
        self.notifications = 0
        self.pid = info['pid']
        self.handle = info.get('handle')
        self.border = info.get('border')
        desk = Atspi.get_desktop(0)

        def matching_apps():
            return [obj for i in range(desk.get_child_count())
                    if (obj := desk.get_child_at_index(i)) and obj.get_process_id() == self.pid]

        self.apps = matching_apps()
        self.window_retries = 0
        if (not self.handle and info.get('mode') == 'native'
                and not any(app.get_child_count() for app in self.apps)):
            self.await_window(matching_apps)
        self.dirty = True
        self.events = False
        self.chromium = False
        # Paint changes have no AT-SPI event. Re-read this surface on the
        # bounded poll interval and keep the portal on its own event loop.
        if self.portal_canvas or self.single:
            return
        # Chromium can replace the entire renderer tree during startup or
        # navigation. libatspi has crashed while dispatching the old document's
        # events. Use the worker's bounded polling path for this toolkit only.
        for app in self.apps:
            try:
                if (app.get_toolkit_name() or '').casefold() == 'chromium':
                    self.chromium = True
                    return
            except (AttributeError, GLib.Error):
                pass
        self.listener = Atspi.EventListener.new(self.changed, None)
        for app in self.apps:
            try:
                self.events |= bool(self.listener.register_with_app('object', None, app))
            except (AttributeError, TypeError, GLib.Error):
                pass

    def await_window(self, matching_apps):
        # The PID can precede both registry membership and the first frame.
        # Only wait during the first seconds of this process's lifetime.
        import time

        def started():
            try:
                with open(f'/proc/{self.pid}/stat', 'rb') as stat:
                    # Field 22, after a parenthesized name that can contain ')'.
                    return int(stat.read().rsplit(b')', 1)[1].split()[19])
            except (OSError, ValueError, IndexError):
                return None

        birth = started()
        if birth is None:
            return
        deadline = birth/os.sysconf('SC_CLK_TCK') + 2.5
        context = self.glib.MainContext.default()
        while (remaining := deadline-time.clock_gettime(time.CLOCK_BOOTTIME)) > 0:
            time.sleep(min(.04, remaining))
            if started() != birth:
                raise RuntimeError('TARGET_CHANGED')
            self.window_retries += 1
            # Before subscribing to any object events, drain the registry's
            # pending additions. Once a window appears Chromium stays on polls.
            for _ in range(32):
                if not context.iteration(False):
                    break
            self.apps = matching_apps()
            if any(app.get_child_count() for app in self.apps):
                return

    def discover(self):
        previous = self.transform
        mapping = None
        self.logical = None
        if len(self.apps) == 1:
            app = self.apps[0]
            sizes = []
            count = app.get_child_count()
            for i in range(min(count, 16)):
                win = app.get_child_at_index(i)
                if win and win.get_process_id() == self.pid and win.get_component_iface():
                    win.clear_cache()
                    r = win.get_extents(self.atspi.CoordType.WINDOW)
                    sizes.append((r.width, r.height))
            if count == 1 and sizes:
                self.logical = sizes[0]
            if os.getenv('WAYLAND_DISPLAY'):
                mapping = wayland_scale(self.pid, sizes) if len(sizes) == count else None
            elif os.getenv('DISPLAY') and sizes and len(sizes) == count:
                mappings = [x11_scale(self.pid, self.handle if count == 1 else None, size)
                            for size in sizes]
                if all(m == mappings[0] for m in mappings):
                    mapping = mappings[0]
        self.known_scale = mapping is not None
        self.transform = mapping or dict(scale=1, origin=None, scaleSource='unknown')
        self.scales = [w['scale'] for w in self.transform.get('windows', [self.transform])]
        self.scale = self.scales[0]
        if not all(.25 <= scale <= 8 for scale in self.scales):
            raise RuntimeError('INVALID_SCALE')
        return self.transform != previous

    def identity(self, obj):
        if not self.chromium:
            return ('atspi', obj)
        # Proxies belong to the current document. Retaining them across
        # navigation can release defunct GObjects during ID reconciliation.
        app = obj.app
        if app and app.bus_name and obj.path:
            return ('atspi', app.bus_name, obj.path)
        return None

    def changed(self, event, *_):
        if len(self.pending)+len(self.bounds) >= 256 or not event.source or 'defunct' in event.type:
            self.pending.add(None)
        elif event.type == 'object:bounds-changed':
            self.bounds.add(('atspi', event.source))
        else:
            self.pending.add(('atspi', event.source))
        self.notifications += 1
        self.dirty = True

    def pump(self):
        if self.single or self.chromium:
            return False
        if self.portal_canvas:
            if self.stream:
                self.stream.check_open()
            return False
        ctx = self.glib.MainContext.default()
        for _ in range(64):
            if not ctx.iteration(False):
                break
        return self.dirty

    def native(self, partial):
        pending, self.pending = self.pending, set()
        bounds, self.bounds = self.bounds, set()
        self.dirty = False
        if not self.apps:
            return [], ['atspi_missing']
        if self.discover():
            partial = False
            if self.stream:
                self.stream.close()
                self.stream = None
        issues = [] if self.events or self.single else ['polling']
        if not self.known_scale:
            issues.append('unverified_scale')
        remaining = 50000
        origins = []

        def walk(el, depth, origin=None, scale=None):
            nonlocal remaining
            remaining -= 1
            if depth > 64 or remaining < 0:
                raise RuntimeError('TREE_LIMIT')
            if not el or el.get_process_id() != self.pid:
                issues.append('atspi_partial')
                return None
            # GTK can leave hidden descendants in its accessibility cache.
            el.clear_cache()
            role = el.get_role_name()
            private = role == 'password text'
            state = el.get_state_set()
            if depth and not state.contains(self.atspi.StateType.VISIBLE):
                return None
            n = dict(role={'frame': 'window', 'button': 'button', 'push button': 'button', 'menu item': 'menuItem',
                           'label': 'text', 'menu': 'menu'}.get(role, 'unknown'),
                     enabled=state.contains(self.atspi.StateType.ENABLED),
                     visible=state.contains(self.atspi.StateType.SHOWING), sensitive=private,
                     identity=self.identity(el), sources=['atspi'], children=[])
            if not depth:
                scale = self.scales[len(origins)] if len(self.scales) > 1 else self.scale
            if el.get_component_iface():
                r = el.get_extents(self.atspi.CoordType.WINDOW)
                if origin is None:
                    origin = r.x, r.y
                if r.width > 0 and r.height > 0:
                    n['box'] = local_box((r.x, r.y, r.width, r.height), origin, scale)
            if not depth:
                origins.append(origin)
            if not private:
                n['name'] = el.get_name() or ''
                n['children'] = [c for i in range(el.get_child_count())
                                 if (c := walk(el.get_child_at_index(i), depth+1, origin, scale))]
            return n

        def branch(node, depth, window):
            el = node['identity'][1]
            return walk(el, depth, self.origins[window], self.scale)

        roots = None
        probes = 0
        if partial and self.events and len(self.scales) == 1:
            try:
                # GTK emits bounds-changed up the ancestor chain even for a
                # label edit. Verify those rectangles before widening scope.
                for key in bounds-pending:
                    path = self.branches.paths.get(key)
                    if not path or not self.origins[path[0]]:
                        pending.add(None)
                        break
                    node = self.branches.roots[path[0]]
                    for i in path[1:]:
                        node = node['children'][i]
                    x, y = self.origins[path[0]]
                    el = key[1]
                    el.clear_cache()
                    r = el.get_extents(self.atspi.CoordType.WINDOW)
                    probes += 1
                    if node.get('box') != local_box((r.x, r.y, r.width, r.height), (x, y), self.scale):
                        pending.add(key)
                roots = self.branches.refresh(pending, branch)
            except self.glib.Error:
                pass  # A disappearing event source requires parent enumeration.
        reused = 0
        if roots is None or 'atspi_partial' in issues:
            roots = [w for app in self.apps for i in range(app.get_child_count())
                     if (w := walk(app.get_child_at_index(i), 0))]
            self.origins = origins
        else:
            reused = self.branches.reused
        self.traversal = dict(reads=50000-remaining, reused=reused, boundsChecks=probes)
        if self.window_retries:
            self.traversal['windowRetries'] = self.window_retries
            self.window_retries = 0
        return self.branches.install(roots, self.events and 'atspi_partial' not in issues), issues

    def capture(self):
        if os.getenv('WAYLAND_DISPLAY'):
            return self.capture_wayland()
        if not self.handle or not os.getenv('DISPLAY'):
            raise RuntimeError('CAPTURE_DENIED')
        return x11_capture(self.pid, self.handle), self.transform

    def capture_wayland(self):
        import wayland
        if not self.logical or not self.apps or self.apps[0].get_process_id() != self.pid:
            raise RuntimeError('TARGET_GONE')
        expected = tuple(round(v*self.scale) for v in self.logical)
        if self.isolated:
            scope = sway_window(self.pid, isolated=True)
            if not scope or scope != self.transform or tuple(scope['logical']) != self.logical:
                raise RuntimeError('PORTAL_SCOPE_MISMATCH')
        elif not self.border:
            raise RuntimeError('PORTAL_SCOPE_MISMATCH')
        try:
            if not self.stream:
                self.stream = wayland.Stream(self.isolated)
            image = self.stream.capture(expected, self.border, self.scale)
            if self.isolated and scope != sway_window(self.pid, isolated=True):
                raise RuntimeError('STALE_FRAME')
            transform = dict(self.transform, capture='portal')
            if not self.isolated:
                # The markers attest the client extent in stream pixels, even
                # when GDK rounded a fractional compositor scale up to 2.
                transform.update(scale=round(4*image.width/self.logical[0])/4,
                                 scaleSource='portal', logical=list(self.logical))
            return image, transform
        except Exception as e:
            if self.stream:
                self.stream.close()
                self.stream = None
            if isinstance(e, self.glib.Error):
                raise RuntimeError('PORTAL_UNAVAILABLE') from e
            raise
