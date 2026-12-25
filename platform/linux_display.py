"""Match compositor geometry to the granted PID. Never use desktop DPI as a per-window scale."""
import json
import os
import struct


def sway_query(command):
    import socket

    # Sway's local i3 IPC. Only geometry is retained. Never log window titles.
    def receive(n):
        data = stream.read(n)
        if len(data) != n:
            raise OSError('short compositor reply')
        return data

    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(.3)
        client.connect(os.environ['SWAYSOCK'])
        client.sendall(struct.pack('=6sII', b'i3-ipc', 0, command))
        with client.makefile('rb') as stream:
            magic, size, kind = struct.unpack('=6sII', receive(14))
            if magic != b'i3-ipc' or kind != command or size > 8388608:
                raise OSError('invalid compositor reply')
            return json.loads(receive(size))


def sway_window(pid, isolated=False, sizes=()):
    if not os.getenv('SWAYSOCK') or not os.getenv('WAYLAND_DISPLAY'):
        return None
    try:
        stack = [(sway_query(4), None)]
        matches = []
        while stack:
            node, output = stack.pop()
            if node['type'] == 'output':
                output = node['name']
            for child in node.get('nodes', [])+node.get('floating_nodes', []):
                stack.append((child, output))
            if node.get('pid') == pid and node.get('visible'):
                matches.append((node['rect'], node.get('window_rect'), output))
            elif isolated and node.get('pid') and node.get('visible'):
                return None
        if not matches or (isolated and len(matches) != 1):
            return None
        active = {o['name']: o for o in sway_query(3) if o['active']}
        windows = []
        for rect, client, name in matches:
            output = active[name]
            if isolated and (len(active) != 1 or os.getenv('WLR_BACKENDS') != 'headless'
                             or name != 'HEADLESS-1' or rect != output['rect']
                             or output.get('make') not in ('headless', 'Unknown', None)):
                return None
            origin = [rect['x'], rect['y']]
            if client and client['width'] and client['height']:
                origin = [origin[0]+client['x'], origin[1]+client['y']]
                rect = client
            windows.append(dict(origin=origin, logical=[rect['width'], rect['height']],
                                scale=output['scale'], scaleSource='sway', output=name))
        if len(windows) == 1 and len(sizes) <= 1:
            return windows[0]
        # AT-SPI and Sway enumerate independently. Match unique client
        # dimensions, never assume that the compositor uses AT-SPI order.
        by_size = {tuple(w['logical']): w for w in windows}
        if len(set(sizes)) == len(sizes) == len(by_size) == len(windows):
            return dict(windows=[by_size[size] for size in sizes])
        if len({w['output'] for w in windows}) == 1 and len(windows) == len(sizes):
            return dict(origin=None, scale=windows[0]['scale'], scaleSource='sway', output=name)
        return None
    except (OSError, KeyError, ValueError, TypeError, RecursionError):
        return None


def x11_client(pid, handle, *, capture=False):
    # A known XID needs no keymap or enumeration of unrelated extensions.
    # Use raw resource IDs on this short-lived protocol connection.
    from Xlib import Xatom
    from Xlib.protocol import display, request

    class Connection(display.Display):
        resource_classes = {}

    d = Connection()
    try:
        # Pipeline independent metadata requests. No redirect, pixmap or
        # pixels until the owner and extension replies have been checked.
        atom_request = request.InternAtom(display=d, name='_NET_WM_PID', only_if_exists=True, defer=True)
        if capture:
            metadata = request.QueryExtension(display=d, name='Composite', defer=True)
        else:
            metadata = request.GetGeometry(display=d, drawable=handle, defer=True)
        atom_request.reply()
        atom = atom_request.atom
        if atom:
            prop = request.GetProperty(display=d, window=handle, property=atom, type=Xatom.CARDINAL,
                                       delete=False, long_offset=0, long_length=1)
            if (prop.property_type == Xatom.CARDINAL and not prop.bytes_after and prop.value
                    and prop.value[0] == 32 and list(prop.value[1]) == [pid]):
                metadata.reply()
                return d, metadata
        raise RuntimeError('CAPTURE_DENIED')
    except Exception:
        d.close()
        raise


def xcb_transport():
    try:
        import linux_xcb
        return linux_xcb
    except (ImportError, OSError, AttributeError):
        return None


def x11_capture(pid, handle):
    transport = xcb_transport()
    if transport:
        return transport.read(pid, handle, pixels=True)
    from Xlib import X
    from Xlib.protocol import request
    from Xlib.ext import composite
    from PIL import Image
    d, ext = x11_client(pid, handle, capture=True)
    try:
        if not ext.present:
            raise RuntimeError('CAPTURE_DENIED')
        args = dict(display=d, opcode=ext.major_opcode)
        version = composite.QueryVersion(**args, major_version=0, minor_version=4)
        if (version.major_version, version.minor_version) < (0, 2):
            raise RuntimeError('CAPTURE_DENIED')
        composite.RedirectWindow(**args, window=handle, update=composite.RedirectAutomatic)
        pixmap = d.allocate_resource_id()
        composite.NameWindowPixmap(**args, window=handle, pixmap=pixmap)
        g = request.GetGeometry(display=d, drawable=pixmap)
        if g.width*g.height > 20000000 or g.depth not in (24, 32):
            raise RuntimeError('SIZE_LIMIT')
        reply = request.GetImage(display=d, drawable=pixmap, x=0, y=0, width=g.width,
                                 height=g.height, plane_mask=0xffffffff, format=X.ZPixmap)
        return Image.frombytes('RGB', (g.width, g.height), reply.data, 'raw', 'BGRX')
    finally:
        d.close()


def x11_scale(pid, handle, logical):
    # GTK exposes logical coordinates over AT-SPI. Compare the actual client
    # pixel size on both axes, never the dimensions of a WM decoration.
    if not logical or min(logical) <= 0:
        return None
    if handle and (transport := xcb_transport()):
        width, height = transport.read(pid, handle, pixels=False)
        scale = width/logical[0]
        if .25 <= scale <= 8 and abs(height-scale*logical[1]) <= 1:
            return dict(origin=None, scale=scale, scaleSource='x11')
        return None
    try:
        from Xlib import error, Xatom
        from Xlib.protocol import request
    except ImportError:
        return None
    try:
        if handle:
            d, g = x11_client(pid, handle)
            try:
                scale = g.width/logical[0]
                if .25 <= scale <= 8 and abs(g.height-scale*logical[1]) <= 1:
                    return dict(origin=None, scale=scale, scaleSource='x11')
                return None
            finally:
                d.close()
        from Xlib import display
        d = display.Display()
        try:
            root = d.screen().root
            clients = root.get_full_property(d.intern_atom('_NET_CLIENT_LIST'), Xatom.WINDOW)
            windows = ([d.create_resource_object('window', i) for i in clients.value]
                       if clients else root.query_tree().children)
            owner = d.intern_atom('_NET_WM_PID')
            scales = set()
            for w in windows[:512]:
                prop = w.get_full_property(owner, Xatom.CARDINAL)
                if prop and len(prop.value) == 1 and prop.value[0] == pid:
                    g = w.get_geometry()
                    scale = g.width/logical[0]
                    if .25 <= scale <= 8 and abs(g.height-scale*logical[1]) <= 1:
                        scales.add(scale)
            if len(scales) == 1:
                return dict(origin=None, scale=scales.pop(), scaleSource='x11')
        finally:
            d.close()
    except (OSError, error.XError, error.DisplayError, error.ConnectionClosedError):
        pass
    return None


def wayland_scale(pid, sizes):
    if os.getenv('SWAYSOCK'):
        return sway_window(pid, sizes=sizes)
    # Without a window-to-output API only a uniform display layout can be
    # used. A client-side GDK_SCALE override is not compositor evidence.
    if os.getenv('GDK_SCALE'):
        return None
    try:
        import gi
        gi.require_version('Gdk', '3.0')
        from gi.repository import Gdk
        display = Gdk.Display.get_default()
        if display:
            scales = {display.get_monitor(i).get_scale_factor()
                      for i in range(display.get_n_monitors())}
            if len(scales) == 1:
                return dict(origin=None, scale=scales.pop(), scaleSource='gdk')
    except (ImportError, ValueError, AttributeError):
        pass
    return None
