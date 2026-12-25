"""Isolated, self-changing fixture. Only sdk mode publishes semantic nodes."""
import json
import os
import sys
import time
from pathlib import Path

base = Path(os.environ['MAGISTER_FIXTURE'])
base.mkdir(parents=True, exist_ok=True, mode=0o700)
large = sys.argv[1] == 'large'
width, height = (1200, 720) if large else (540, 290)
complex_scene = large or sys.argv[1] == 'complex'
popup_mode = sys.argv[1] == 'popup'
mode = {'large': 'canvas', 'complex': 'canvas', 'popup': 'native'}.get(sys.argv[1], sys.argv[1])
assert mode in ('native', 'canvas', 'sdk')
opened = renamed = False
generation = 0
# The window picker does not attest a PID. Two small independent colour
# strips let the inspector verify this test surface inside a padded stream.
border = None
if (sys.platform == 'linux' and mode == 'canvas' and os.getenv('WAYLAND_DISPLAY')
        and os.getenv('MAGISTER_WAYLAND_CAPTURE') != 'isolated-sway'):
    border = os.urandom(48)
labels = ['Export', 'Project JSON']
boxes = [(50, 40, 210, 56), (50, 115, 280, 56)]
publisher = None
if mode == 'sdk' and os.getenv('MAGISTER_DEMO_SDK'):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'sdk'/'python'))
    from magister_sdk import Publisher
    publisher = Publisher(os.environ['MAGISTER_DEMO_SDK'])
    heartbeat = time.monotonic()
    menu_instance = 0
    private_label = 'Private demo'
    private_box = (50, 190, 280, 56)


def controls():
    yield from zip(labels[:1+opened], boxes)
    if publisher:
        yield private_label, private_box
    if complex_scene:
        yield 'Validate', (50, 200, 210, 56)
    if large:
        for i, label in enumerate(('Import', 'Archive', 'Preview', 'Publish', 'Balance', 'History',
                                   'Review', 'Restore', 'Settings', 'Details', 'Search', 'Compare',
                                   'Cancel', 'Filters', 'Refresh', 'Summary', 'Report', 'Options',
                                   'Record', 'Browse', 'Library', 'Save')):
            if i < 6:
                yield label, (640+275*(i%2), 40+80*(i//2), 230, 56)
            else:
                yield label, (50+290*((i-6)%4), 345+85*((i-6)//4), 230, 56)


def graphics_rects():
    # Non-text geometry, unequal bar heights, coloured outlines and a track.
    if complex_scene:
        yield (0, 0, width, 9), (31, 48, 78)
        yield (334, 41, 176, 130), (224, 232, 245)
        for i, bar in enumerate((39, 61, 42, 90, 79, 100)):
            yield (351+i*24, 153-bar, 15, bar), (38, 94+i*13, 163)
        yield (334, 221, 176, 12), (211, 220, 238)
        yield (334, 221, 108, 12), (46, 117, 181)
        if large:
            yield (0, 295, width, 5), (46, 117, 181)
            yield (0, 310, width, 410), (245, 248, 252)


def publish(handle, scale=1):
    global generation
    generation += 1
    data = dict(version=1, pid=os.getpid(), handle=handle, mode=mode,
                scale=scale, size=[round(width*scale),round(height*scale)], sequence=generation)
    if border:
        data['border'] = border.hex()
    if mode == 'sdk':
        data['items'] = [
            dict(key='file.export' if i == 0 else 'export.project',
                 role='button' if i == 0 else 'menuItem', name=labels[i],
                 box=[round(v*scale) for v in box], enabled=True, visible=True,
                 **({'expanded': opened} if i == 0 else {}))
            for i, box in enumerate(boxes) if i == 0 or opened]
        if publisher:
            # Model the custom-drawn surface in physical window pixels. Never
            # reuse a retired menu key when creating the menu a second time.
            nodes = [dict(item) for item in data['items']]
            if opened:
                nodes[1]['key'] = f'export.project.{menu_instance}'
            nodes.append(dict(key='private.demo', name=private_label, role='text',
                              box=[round(v*scale) for v in private_box],
                              visible=True, sensitive=True))
            publisher.seed(data['size'], nodes)
    tmp = base / 'seed.tmp'
    tmp.write_text(json.dumps(data), encoding='utf8')
    tmp.replace(base / 'surface.json')


def signal():
    global opened, heartbeat, menu_instance
    if (base/'stop').exists():
        if publisher:
            publisher.close()
        sys.exit()
    if publisher and time.monotonic()-heartbeat >= 10:
        publisher.heartbeat()
        heartbeat = time.monotonic()
    value = (base/'open').exists()
    if value != opened:
        opened = value
        if publisher and opened:
            menu_instance += 1
        return True
    return False


def rename():
    # A localized change after both controls exist. No publisher update is
    # sent, so only the native provider can discover the new name.
    global renamed
    if not renamed and (base/'rename').exists():
        renamed = True
        return True
    return False


if sys.platform == 'darwin':
    import AppKit as A

    class Surface(A.NSView):
        def isFlipped(self):
            return True

        def drawRect_(self, rect):
            A.NSColor.whiteColor().setFill()
            A.NSRectFill(self.bounds())
            if mode != 'native':
                for (x, y, w, h), rgb in graphics_rects():
                    A.NSColor.colorWithSRGBRed_green_blue_alpha_(*[v/255 for v in rgb], 1).setFill()
                    A.NSRectFill(((x, y), (w, h)))
                for label, (x, y, w, h) in controls():
                    A.NSColor.colorWithCalibratedWhite_alpha_(0.90, 1).setFill()
                    A.NSRectFill(((x, y), (w, h)))
                    style = {A.NSFontAttributeName: A.NSFont.systemFontOfSize_(26),
                             A.NSForegroundColorAttributeName: A.NSColor.blackColor()}
                    A.NSString.stringWithString_(label).drawAtPoint_withAttributes_((x+24, y+11), style)

        def poll_(self, timer):
            if (base/'stop').exists():
                if publisher:
                    publisher.close()
                A.NSApp.stop_(None)
                A.NSApp.abortModal()
                os._exit(0)
            if (base/'move').exists():
                index = int((base/'move').read_text())
                (base/'move').unlink()
                frame = A.NSScreen.screens()[index].frame()
                window.setFrameOrigin_((frame.origin.x+140, frame.origin.y+220))
                publish(window.windowNumber(), window.backingScaleFactor())
            if buttons and rename():
                buttons[0].setTitle_('Save copy')
                A.NSAccessibilityPostNotificationWithUserInfo(
                    window, A.NSAccessibilityLayoutChangedNotification, {A.NSAccessibilityUIElementsKey: [buttons[0].cell()]})
                (base/'renamed').touch()
            if signal() or not generation:
                if buttons:
                    if popup_mode:
                        if opened:
                            window.addChildWindow_ordered_(panel, A.NSWindowAbove)
                            panel.orderFrontRegardless()
                        else:
                            if panel.parentWindow():
                                window.removeChildWindow_(panel)
                            panel.orderOut_(None)
                    else:
                        buttons[1].setHidden_(not opened)
                    A.NSAccessibilityPostNotification(window, A.NSAccessibilityLayoutChangedNotification)
                self.setNeedsDisplay_(True)
                self.displayIfNeeded()
                window.flushWindow()
                publish(window.windowNumber(), window.backingScaleFactor())

    app = A.NSApplication.sharedApplication()
    app.setActivationPolicy_(A.NSApplicationActivationPolicyAccessory)
    window = A.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
        ((140, 220), (width, height)), A.NSWindowStyleMaskBorderless, A.NSBackingStoreBuffered, False)
    window.setTitle_('StudioDemo')
    window.setHasShadow_(False)
    view = Surface.alloc().initWithFrame_(((0, 0), (width, height)))
    window.setContentView_(view)
    buttons = []
    if mode == 'native':
        for i, (x, y, w, h) in enumerate(boxes):
            b = A.NSButton.alloc().initWithFrame_(((x, y), (w, h)))
            b.setTitle_(labels[i])
            b.setBezelStyle_(A.NSBezelStyleRegularSquare)
            b.setBordered_(True)
            b.setButtonType_(A.NSButtonTypeMomentaryPushIn)
            b.setAppearance_(A.NSAppearance.appearanceNamed_(A.NSAppearanceNameAqua))
            b.setFont_(A.NSFont.systemFontOfSize_(23))
            b.setAccessibilityIdentifier_('control'+str(i))
            if i:
                b.setAccessibilityRole_(A.NSAccessibilityMenuItemRole)
            b.setHidden_(bool(i))
            view.addSubview_(b)
            buttons.append(b)
    if popup_mode:
        panel = A.NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            ((370, 300), (300, 150)), A.NSWindowStyleMaskTitled, A.NSBackingStoreBuffered, False)
        panel.setTitle_('Options')
        panel.setHidesOnDeactivate_(False)
        choice = A.NSButton.alloc().initWithFrame_(((32, 47), (200, 46)))
        choice.setTitle_('Use settings')
        panel.contentView().addSubview_(choice)
    window.orderFrontRegardless()
    A.NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
        .04, view, 'poll:', None, True)
    app.run()
elif sys.platform == 'win32':
    import clr
    import ctypes
    ctypes.windll.user32.SetProcessDPIAware()
    clr.AddReference('System.Windows.Forms')
    clr.AddReference('System.Drawing')
    from System.Windows.Forms import (Form, Button, Application, Timer, FormBorderStyle, AccessibleRole)
    from System.Drawing import Font, Brushes, Color, Size, Rectangle, PointF
    window = Form()
    window.Text = 'StudioDemo'
    window.FormBorderStyle = getattr(FormBorderStyle, 'None')
    window.ClientSize = Size(width, height)
    window.BackColor = Color.White
    font = Font('Segoe UI', 17)
    buttons = []
    if mode == 'native':
        for i, box in enumerate(boxes):
            b = Button()
            b.Name, b.Text, b.Font = 'control'+str(i), labels[i], font
            b.Bounds = Rectangle(*box)
            b.Visible = not i
            if i:
                b.AccessibleRole = AccessibleRole.MenuItem
            window.Controls.Add(b)
            buttons.append(b)
    else:
        def render(graphics):
            graphics.Clear(Color.White)
            from System.Drawing import SolidBrush
            for rect, rgb in graphics_rects():
                brush = SolidBrush(Color.FromArgb(*rgb))
                try:
                    graphics.FillRectangle(brush, Rectangle(*rect))
                finally:
                    brush.Dispose()
            for label, box in controls():
                graphics.FillRectangle(Brushes.Gainsboro, Rectangle(*box))
                graphics.DrawString(label, font, Brushes.Black, PointF(box[0]+20, box[1]+10))
        def draw(sender, event):
            render(event.Graphics)
        window.Paint += draw

    if popup_mode:
        panel = Form()
        panel.Text = 'Options'
        panel.ClientSize = Size(300, 150)
        panel.ShowInTaskbar = False
        choice = Button()
        choice.Text = 'Use settings'
        choice.Bounds = Rectangle(32, 47, 200, 46)
        panel.Controls.Add(choice)

    def tick(sender, event):
        if (base/'stop').exists():
            if publisher:
                publisher.close()
            window.Close()
        elif buttons and rename():
            buttons[0].Text = 'Save copy'
            ctypes.windll.user32.NotifyWinEvent(0x800C, ctypes.c_void_p(buttons[0].Handle.ToInt64()), -4, 0)
            (base/'renamed').touch()
        elif signal() or not generation:
            if popup_mode:
                if opened:
                    panel.Show(window)
                else:
                    panel.Hide()
            elif buttons:
                buttons[1].Visible = opened
            if not generation:
                ctypes.windll.user32.ShowWindow(ctypes.c_void_p(window.Handle.ToInt64()), 4)
            window.Refresh()
            if mode == 'canvas' and not ctypes.windll.user32.IsWindowVisible(window.Handle.ToInt32()):
                from System.Drawing import Bitmap, Graphics
                from System.Drawing.Imaging import ImageFormat
                bitmap = Bitmap(width, height)
                try:
                    graphics = Graphics.FromImage(bitmap)
                    try:
                        render(graphics)
                    finally:
                        graphics.Dispose()
                    tmp = base/'render.tmp'
                    bitmap.Save(str(tmp), ImageFormat.Png)
                    tmp.replace(base/'render.png')
                finally:
                    bitmap.Dispose()
            publish(window.Handle.ToInt64())

    timer = Timer()
    timer.Interval = 40
    timer.Tick += tick
    timer.Start()
    Application.Run(window)
else:
    import gi
    gi.require_version('Gtk', '3.0')
    from gi.repository import Gtk, GLib, Atk
    win = Gtk.Window(title='StudioDemo')
    win.set_decorated(False)
    win.set_default_size(width, height)
    panel = Gtk.Fixed()
    win.add(panel)
    buttons = []
    if mode == 'native':
        for i, (x, y, w, h) in enumerate(boxes):
            b = Gtk.Button(label=labels[i])
            b.set_size_request(w, h)
            if i:
                b.get_accessible().set_role(Atk.Role.MENU_ITEM)
            panel.put(b, x, y)
            buttons.append(b)
    else:
        area = Gtk.DrawingArea()
        area.set_size_request(width, height)

        def paint(widget, ctx):
            ctx.set_source_rgb(1, 1, 1)
            ctx.paint()
            for rect, rgb in graphics_rects():
                ctx.set_source_rgb(*[v/255 for v in rgb])
                ctx.rectangle(*rect)
                ctx.fill()
            for label, box in controls():
                ctx.set_source_rgb(.9, .9, .9)
                ctx.rectangle(*box)
                ctx.fill()
                ctx.set_source_rgb(0, 0, 0)
                ctx.set_font_size(24)
                ctx.move_to(box[0]+20, box[1]+35)
                ctx.show_text(label)
            if border:
                for i in range(16):
                    color = border[3*i:3*i+3]
                    ctx.set_source_rgb(*[v/255 for v in color])
                    ctx.rectangle(4*i if i < 8 else width-4*(16-i), 0 if i < 8 else height-4, 4, 4)
                    ctx.fill()
        area.connect('draw', paint)
        panel.put(area, 0, 0)
    win.show_all()
    if buttons:
        buttons[1].hide()

    if popup_mode:
        dialog = Gtk.Window(title='Options', transient_for=win)
        dialog.set_default_size(300, 150)
        choice = Gtk.Button(label='Use settings')
        dialog.add(choice)
    previous_scale = None

    def poll():
        global previous_scale
        if buttons and rename():
            buttons[0].set_label('Save copy')
            (base/'renamed').touch()
        if signal() or win.get_scale_factor() != previous_scale:
            previous_scale = win.get_scale_factor()
            if popup_mode:
                if opened:
                    dialog.show_all()
                else:
                    dialog.hide()
            elif buttons:
                buttons[1].set_visible(opened)
            win.queue_draw()
            surface = win.get_window()
            publish(surface.get_xid() if hasattr(surface, 'get_xid') else 0, win.get_scale_factor())
        return True

    GLib.timeout_add(40, poll)
    Gtk.main()
