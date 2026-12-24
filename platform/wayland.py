"""One XDG ScreenCast grant and its restricted PipeWire connection per worker."""
import os
import secrets
import time
import gi
from gi.repository import Gio, GLib

BUS = 'org.freedesktop.portal.Desktop'
PATH = '/org/freedesktop/portal/desktop'
CAST = 'org.freedesktop.portal.ScreenCast'
V = GLib.Variant


def available():
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    value = bus.call_sync(BUS, PATH, 'org.freedesktop.DBus.Properties', 'Get',
                          V('(ss)', (CAST, 'AvailableSourceTypes')), None,
                          Gio.DBusCallFlags.NONE, 1500, None)
    return value.unpack()[0]


def window_box(pixels, size, stride, expected, border, scale):
    # A window stream can use a larger backing buffer (Mutter) or include
    # compositor decorations (KWin). Never guess offsets or accept a desktop
    # crop. The isolated demo paints a per-launch challenge at both corners.
    w, h = expected
    if not border:
        if size != expected:
            raise RuntimeError('PORTAL_GEOMETRY_MISMATCH')
        return (0, 0, w, h)
    if (not 1 <= scale <= 8 or not isinstance(border, str)
            or len(border) != 96 or any(c not in '0123456789abcdef' for c in border)):
        raise RuntimeError('PORTAL_SCOPE_MISMATCH')
    colors = bytes.fromhex(border)
    # GDK exposes integer backing scale. A portal may instead resample to
    # output pixels. A four-unit cell has an integral extent at quarter steps.
    logical = round(w/scale), round(h/scale)
    if logical[0] < 32 or logical[1] < 8:
        raise RuntimeError('PORTAL_SCOPE_MISMATCH')
    # Locate the first intact run, allowing one filtered pixel at each edge.
    # Bound the scan even on uniform or adversarial content.
    first = colors[:3]*2
    pos = -1
    for _ in range(128):
        pos = pixels.find(first, pos+1)
        if pos < 0:
            break
        row, offset = divmod(pos, stride)
        if offset % 3:
            continue
        for cell in range(4, 33):
            width, height = (round(v*cell/4) for v in logical)
            if width > size[0] or height > size[1]:
                break
            for x in (offset//3, offset//3-1):
                for y in (row, row-1):
                    if x < 0 or y < 0 or x+width > size[0] or y+height > size[1]:
                        continue
                    if _markers_match(pixels, stride, colors, cell, x, y, width, height):
                        return x, y, x+width, y+height
    raise RuntimeError('PORTAL_SCOPE_MISMATCH')


def _markers_match(pixels, stride, colors, cell, x, y, width, height):
    # Do not slide a damaged strip out of the tested interior or crop away
    # any intact corner pixels when the outer edge was resampled.
    left = (y+cell//2)*stride+x*3
    top = y*stride+(x+cell//2)*3
    right = (y+height-cell//2)*stride+(x+width)*3
    bottom = (y+height)*stride+(x+width-cell//2)*3
    if ((x and pixels[left-3:left] == colors[:3]) or
            (y and pixels[top-stride:top-stride+3] == colors[:3]) or
            pixels[right:right+3] == colors[-3:] or
            pixels[bottom:bottom+3] == colors[-3:]):
        return False
    for i in range(16):
        left = x + (cell*i if i < 8 else width-cell*(16-i))
        top = y if i < 8 else y+height-cell
        run = colors[3*i:3*i+3]*(cell-2)
        for row in range(top+1, top+cell-1):
            pos = row*stride+(left+1)*3
            if pixels[pos:pos+len(run)] != run:
                return False
    return True


class Stream:
    def __init__(self, isolated=False):
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        # Portal callbacks must not dispatch GDK or AT-SPI events inside a
        # consent request. Those callbacks can invalidate the current read.
        self.context = GLib.MainContext.new()
        self.session = self.pipeline = None
        self.closed = False
        self.subscription = None
        self.owner_watches = []
        self.fd = None
        # Ordinary desktops can only grant one user-selected window. The
        # private integration compositor has just the test window on output 1.
        kind = 1 if isolated else 2
        if not available() & kind:
            raise RuntimeError('PORTAL_SOURCE_UNSUPPORTED')
        try:
            # The public portal can survive a crashed desktop backend without
            # closing its session. Retire cached reads on either owner loss.
            names = [BUS]
            if isolated:
                names.append("org.freedesktop.impl.portal.desktop.wlr")
            for desktop in os.getenv('XDG_CURRENT_DESKTOP', '').lower().split(':'):
                if desktop in ('gnome', 'kde'):
                    names.append('org.freedesktop.impl.portal.desktop.'+desktop)
            for name in names:
                self.owner_watches.append(self.subscribe(
                    'org.freedesktop.DBus', 'org.freedesktop.DBus', 'NameOwnerChanged',
                    '/org/freedesktop/DBus', name, Gio.DBusSignalFlags.NONE, self.owner_changed))
            token = 's'+secrets.token_hex(12)
            response = self.request('CreateSession', (), dict(session_handle_token=V('s', token)))
            self.session = response['session_handle']
            self.subscription = self.subscribe(
                BUS, 'org.freedesktop.portal.Session', 'Closed', self.session, None,
                Gio.DBusSignalFlags.NONE, self.revoked)
            self.request('SelectSources', (self.session,), dict(types=V('u', kind),
                         multiple=V('b', False), cursor_mode=V('u', 1)))
            result = self.request('Start', (self.session, ''), {})
            streams = result.get('streams', [])
            if len(streams) != 1 or streams[0][1].get('source_type') != kind:
                raise RuntimeError('PORTAL_SCOPE_MISMATCH')
            self.node, properties = streams[0]
            self.serial = properties.get('pipewire-serial')
        except Exception:
            self.close()
            raise

    def subscribe(self, *args):
        self.context.push_thread_default()
        try:
            return self.bus.signal_subscribe(*args)
        finally:
            self.context.pop_thread_default()

    def revoked(self, *_):
        self.closed = True

    def owner_changed(self, bus, sender, path, interface, signal, parameters):
        if parameters.unpack()[1]:
            self.closed = True

    def request(self, method, args, options):
        token = 'm'+secrets.token_hex(12)
        sender = self.bus.get_unique_name()[1:].replace('.', '_')
        path = f'{PATH}/request/{sender}/{token}'
        options['handle_token'] = V('s', token)
        response = []

        def receive(bus, sender, path, interface, signal, parameters):
            response.append(parameters.unpack())

        subscription = self.subscribe(
            BUS, 'org.freedesktop.portal.Request', 'Response', path, None,
            Gio.DBusSignalFlags.NONE, receive)
        try:
            sig = ('', 'o', 'os')[len(args)]
            handle, = self.bus.call_sync(BUS, PATH, CAST, method, V('('+sig+'a{sv})', (*args, options)),
                                         None, Gio.DBusCallFlags.NONE, 2000, None).unpack()
            if handle != path:
                raise RuntimeError('PORTAL_REQUEST_MISMATCH')
            end = time.monotonic() + (150 if method == 'Start' else 3)
            while not response and not self.closed and time.monotonic() < end:
                if not self.context.iteration(False):
                    time.sleep(.002)
            if not response:
                self.bus.call(BUS, path, 'org.freedesktop.portal.Request', 'Close', None,
                              None, Gio.DBusCallFlags.NONE, 500, None, None)
                raise RuntimeError('PORTAL_CLOSED' if self.closed else 'PORTAL_TIMEOUT')
            status, results = response[0]
            if status:
                raise RuntimeError('CAPTURE_DENIED' if status == 1 else 'PORTAL_FAILED')
            return results
        finally:
            self.bus.signal_unsubscribe(subscription)

    def connect(self):
        reply, fds = self.bus.call_with_unix_fd_list_sync(
            BUS, PATH, CAST, 'OpenPipeWireRemote', V('(oa{sv})', (self.session, {})),
            None, Gio.DBusCallFlags.NONE, 2000, None, None)
        self.fd = fds.get(reply.unpack()[0])
        node, serial = self.node, self.serial
        gi.require_version('Gst', '1.0')
        gi.require_version('GstVideo', '1.0')
        from gi.repository import Gst, GstVideo
        Gst.init(None)
        self.gst, self.video = Gst, GstVideo
        self.pipeline = Gst.parse_launch(
            'pipewiresrc name=source num-buffers=1 ! videoconvert ! '
            'video/x-raw,format=RGB ! appsink name=frames enable-last-sample=false sync=false max-buffers=1 drop=true')
        source = self.pipeline.get_by_name('source')
        source.set_property('fd', self.fd)
        if serial is not None:
            source.set_property('target-object', str(serial))
        else:
            source.set_property('path', str(node))
        self.sink = self.pipeline.get_by_name('frames')
        if self.pipeline.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
            raise RuntimeError('PIPEWIRE_START_FAILED')

    def check_open(self):
        for _ in range(64):
            if not self.context.iteration(False):
                break
        if self.closed or self.bus.is_closed():
            raise RuntimeError('PORTAL_CLOSED')

    def capture(self, expected, border=None, scale=1):
        self.check_open()
        # Keep the portal grant, but acquire a single current frame for each
        # request. A paused client must not consume a queued pre-edit buffer.
        try:
            self.connect()
            return self.frame(expected, border, scale)
        finally:
            self.disconnect()

    def frame(self, expected, border, scale):
        from PIL import Image
        sample = self.sink.emit('try-pull-sample', 2*self.gst.SECOND)
        self.check_open()
        if not sample:
            raise RuntimeError('PIPEWIRE_TIMEOUT')
        info = self.video.VideoInfo.new_from_caps(sample.get_caps())
        size = info.width, info.height
        if min(size) < 1 or info.width*info.height > 20000000:
            raise RuntimeError('PORTAL_GEOMETRY_MISMATCH')
        buffer = sample.get_buffer()
        stride = info.stride[0]
        if stride < info.width*3 or buffer.get_size() < stride*info.height:
            raise RuntimeError('INVALID_FRAME')
        pixels = buffer.extract_dup(0, stride*info.height)
        self.check_open()
        box = window_box(pixels, size, stride, expected, border, scale)
        frame = Image.frombytes('RGB', size, pixels, 'raw', 'RGB', stride)
        return frame if box == (0, 0, *size) else frame.crop(box)

    def disconnect(self):
        if self.pipeline:
            self.pipeline.set_state(self.gst.State.NULL)
            self.pipeline = None
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def close(self):
        self.closed = True
        self.disconnect()
        if self.subscription:
            self.bus.signal_unsubscribe(self.subscription)
            self.subscription = None
        for watch in self.owner_watches:
            self.bus.signal_unsubscribe(watch)
        self.owner_watches.clear()
        if self.session:
            try:
                self.bus.call_sync(BUS, self.session, 'org.freedesktop.portal.Session', 'Close',
                                   None, None, Gio.DBusCallFlags.NONE, 500, None)
            except GLib.Error:
                pass
            self.session = None
