"""Standalone Cocoa controls for testing real, process-targeted events."""
import json
import os
from pathlib import Path
import sys
import AppKit as A

base = Path(sys.argv[1])


class Pad(A.NSView):
    def acceptsFirstResponder(self):
        return True

    def mouseDown_(self, event):
        self.window().makeFirstResponder_(self)

    def mouseDragged_(self, event):
        self.result.setStringValue_('Dragged')

    def scrollWheel_(self, event):
        self.result.setStringValue_('Scrolled')

    def keyDown_(self, event):
        if event.keyCode() == 53:
            self.result.setStringValue_('Escape')
        else:
            self.typed += event.characters()
            self.result.setStringValue_(self.typed)
            if self.typed.endswith('Warning!'):
                rect = self.window().frame()
                panel = self.panel = A.NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
                    ((rect.origin.x+30, rect.origin.y+100), (110, 50)),
                    A.NSWindowStyleMaskNonactivatingPanel, A.NSBackingStoreBuffered, False)
                panel.setLevel_(A.NSFloatingWindowLevel)
                panel.orderFrontRegardless()
                panel.performSelector_withObject_afterDelay_('orderOut:', None, 2.0)


class Delegate(A.NSObject):
    def applicationDidFinishLaunching_(self, notification):
        window = self.window = A.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            ((0, 0), (560, 340)), A.NSWindowStyleMaskTitled, A.NSBackingStoreBuffered, False)
        window.setTitle_('Magister event test')
        pad = self.pad = Pad.alloc().initWithFrame_(((0, 0), (560, 340)))
        window.setContentView_(pad)
        button = self.button = A.NSButton.buttonWithTitle_target_action_('Reveal', self, 'reveal:')
        button.setFrame_(((40, 224), (140, 32)))
        pad.addSubview_(button)
        pad.typed = ''
        pad.result = A.NSTextField.labelWithString_('Waiting')
        pad.result.setFrame_(((215, 220), (290, 32)))
        pad.addSubview_(pad.result)
        window.center()
        window.makeKeyAndOrderFront_(None)
        A.NSApp.activateIgnoringOtherApps_(True)
        scale = window.backingScaleFactor()
        data = dict(pid=os.getpid(), window=window.windowNumber(), scale=scale,
                    point=[round(scale*160), round(scale*(window.frame().size.height-90))])
        (base/'ready.tmp').write_text(json.dumps(data))
        (base/'ready.tmp').replace(base/'ready.json')
        self.timer = A.NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            90, self, 'timeout:', None, False)

    def reveal_(self, sender):
        sender.setTitle_('Visible')
        self.pad.result.setStringValue_('Confirmed')

    def timeout_(self, timer):
        A.NSApp.terminate_(None)


app = A.NSApplication.sharedApplication()
app.setActivationPolicy_(A.NSApplicationActivationPolicyRegular)
delegate = Delegate.alloc().init()
app.setDelegate_(delegate)
app.run()
