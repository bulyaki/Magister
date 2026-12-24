"""Match compositor geometry to the granted PID. Never use desktop DPI as a per-window scale."""
import json
import os
import socket
import struct


def sway_query(command):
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


def x11_scale(pid, handle, logical):
    # GTK exposes logical coordinates over AT-SPI. Compare the actual client
    # pixel size on both axes, never the dimensions of a WM decoration.
    if not logical or min(logical) <= 0:
        return None
    try:
        from Xlib import display, Xatom, error
    except ImportError:
        return None
    try:
        d = display.Display()
        try:
            root = d.screen().root
            if handle:
                windows = [d.create_resource_object('window', handle)]
            else:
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
