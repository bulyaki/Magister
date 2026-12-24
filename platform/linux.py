import os
from branches import Branches
from geometry import local_box
import gi
gi.require_version('Atspi', '2.0')
from gi.repository import Atspi, GLib
Atspi.init()
Atspi.set_timeout(500, 1000)


def probe():
    return dict(atspi=bool(Atspi.get_desktop_count()),
                x11=bool(os.getenv('DISPLAY')), wayland=bool(os.getenv('WAYLAND_DISPLAY')),
                capture='XComposite only for verified X11 fixtures', portal=False)


class Target:
    def __init__(self, info):
        self.set_scale(info.get('scale'))
        self.branches = Branches()
        self.pending = set()
        self.bounds = set()
        self.origins = []
        self.traversal = {}
        self.notifications = 0
        self.pid = info['pid']
        self.handle = info.get('handle')
        desk = Atspi.get_desktop(0)
        self.apps = [obj for i in range(desk.get_child_count())
                     if (obj := desk.get_child_at_index(i)) and obj.get_process_id() == self.pid]
        self.dirty = True
        self.listener = Atspi.EventListener.new(self.changed, None)
        self.events = False
        for app in self.apps:
            try:
                self.events |= bool(self.listener.register_with_app('object', None, app))
            except (AttributeError, TypeError, GLib.Error):
                pass

    def set_scale(self, scale):
        self.known_scale = scale is not None
        self.scale = scale if scale is not None else 1
        if not 0.25 <= self.scale <= 8:
            raise RuntimeError('INVALID_SCALE')
        self.transform = dict(scale=self.scale, origin=None)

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
        ctx = GLib.MainContext.default()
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
        issues = [] if self.events else ['polling']
        if not self.known_scale:
            issues.append('unverified_scale')
        remaining = 50000
        origins = []

        def walk(el, depth, origin=None):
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
            if depth and not state.contains(Atspi.StateType.VISIBLE):
                return None
            n = dict(role={'frame': 'window', 'button': 'button', 'push button': 'button', 'menu item': 'menuItem',
                           'label': 'text', 'menu': 'menu'}.get(role, 'unknown'),
                     enabled=state.contains(Atspi.StateType.ENABLED),
                     visible=state.contains(Atspi.StateType.SHOWING), sensitive=private,
                     identity=('atspi', el), sources=['atspi'], children=[])
            if el.get_component_iface():
                r = el.get_extents(Atspi.CoordType.WINDOW)
                if origin is None:
                    origin = r.x, r.y
                if r.width > 0 and r.height > 0:
                    n['box'] = local_box((r.x, r.y, r.width, r.height), origin, self.scale)
            if not depth:
                origins.append(origin)
            if not private:
                n['name'] = el.get_name() or ''
                n['children'] = [c for i in range(el.get_child_count())
                                 if (c := walk(el.get_child_at_index(i), depth+1, origin))]
            return n

        def branch(node, depth, window):
            el = node['identity'][1]
            return walk(el, depth, self.origins[window])

        roots = None
        probes = 0
        if partial and self.events:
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
                    r = el.get_extents(Atspi.CoordType.WINDOW)
                    probes += 1
                    if node.get('box') != local_box((r.x, r.y, r.width, r.height), (x, y), self.scale):
                        pending.add(key)
                roots = self.branches.refresh(pending, branch)
            except GLib.Error:
                pass  # A disappearing event source requires parent enumeration.
        reused = 0
        if roots is None or 'atspi_partial' in issues:
            roots = [w for app in self.apps for i in range(app.get_child_count())
                     if (w := walk(app.get_child_at_index(i), 0))]
            self.origins = origins
        else:
            reused = self.branches.reused
        self.traversal = dict(reads=50000-remaining, reused=reused, boundsChecks=probes)
        return self.branches.install(roots, self.events and 'atspi_partial' not in issues), issues

    def capture(self):
        if not self.handle or not os.getenv('DISPLAY') or os.getenv('WAYLAND_DISPLAY'):
            raise RuntimeError('PORTAL_REQUIRED')
        from Xlib import display, X, Xatom
        from Xlib.ext import composite
        from PIL import Image
        d = display.Display()
        try:
            w = d.create_resource_object('window', self.handle)
            owner = w.get_full_property(d.intern_atom('_NET_WM_PID'), Xatom.CARDINAL)
            if not owner or owner.value[0] != self.pid or not d.has_extension('Composite'):
                raise RuntimeError('CAPTURE_DENIED')
            w.composite_redirect_window(composite.RedirectAutomatic)
            d.sync()
            pixmap = w.composite_name_window_pixmap()
            g = pixmap.get_geometry()
            if g.width*g.height > 20000000 or g.depth not in (24, 32):
                raise RuntimeError('SIZE_LIMIT')
            pixels = pixmap.get_image(0, 0, g.width, g.height, X.ZPixmap, 0xffffffff)
            image = Image.frombytes('RGB', (g.width, g.height), pixels.data, 'raw', 'BGRX')
            return image, self.transform
        finally:
            d.close()
