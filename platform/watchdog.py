"""Independent, read-only window monitor. Never return other windows' contents."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time


def intersection(a, b):
    x, y = max(a[0], b[0]), max(a[1], b[1])
    w = min(a[0]+a[2], b[0]+b[2])-x
    h = min(a[1]+a[3], b[1]+b[3])-y
    if w > 0 and h > 0:
        return [int(x-a[0]), int(y-a[1]), int(w), int(h)]


def above(window, rect):
    if sys.platform == 'darwin':
        import Quartz as cg
        flags = cg.kCGWindowListOptionOnScreenAboveWindow | cg.kCGWindowListExcludeDesktopElements
        rows = cg.CGWindowListCopyWindowInfo(flags, window)
        if rows is None:
            raise RuntimeError('STACK_UNAVAILABLE')
        for row in rows:
            if not row.get('kCGWindowAlpha') or row.get('kCGWindowLayer', 0) < 0:
                continue
            bounds = row['kCGWindowBounds']
            yield tuple(bounds[k] for k in ('X', 'Y', 'Width', 'Height'))
    elif sys.platform == 'win32':
        from windows import user, wt, ct
        user.GetWindow.restype = wt.HWND
        seen = {window}
        while True:
            window = user.GetWindow(wt.HWND(window), 3)  # GW_HWNDPREV
            if not window:
                return
            if window in seen or len(seen) > 4096:
                raise RuntimeError('STACK_UNAVAILABLE')
            seen.add(window)
            hwnd = wt.HWND(window)
            r = wt.RECT()
            if user.IsWindowVisible(hwnd) and not user.IsIconic(hwnd) and user.GetWindowRect(hwnd, ct.byref(r)):
                yield r.left, r.top, r.right-r.left, r.bottom-r.top
    else:
        from Xlib import display, X
        d = display.Display()
        try:
            root = d.screen().root
            stack = root.get_full_property(d.intern_atom('_NET_CLIENT_LIST_STACKING'), X.AnyPropertyType)
            if stack is None or window not in stack.value:
                raise RuntimeError('STACK_UNAVAILABLE')
            for handle in reversed(stack.value):
                if handle == window:
                    break
                obj = d.create_resource_object('window', int(handle))
                if obj.get_attributes().map_state == X.IsViewable:
                    p = root.translate_coords(obj, 0, 0)
                    r = obj.get_geometry()
                    yield p.x, p.y, r.width, r.height
        finally:
            d.close()


def warning(engine, image):
    # Only the granted, already masked window enters OCR. Never export text.
    return any(re.search(r'\b(warning|error|failed|attention|unexpectedly quit|not responding)\b',
                         n['name'], re.I) for n in engine.text(image))


class Monitor:
    def __init__(self, grant, mode):
        self.last = dict(state='starting', mode=mode)
        child = self.child = subprocess.Popen([sys.executable, '-B', '-u', str(Path(__file__).resolve())],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        child.stdin.write(json.dumps([grant._data, mode]).encode()+b'\n')
        child.stdin.flush()
        threading.Thread(target=self.listen, daemon=True).start()

    def listen(self):
        for line in self.child.stdout:
            self.last = json.loads(line)

    def status(self):
        data = self.last.copy()
        stamp = data.pop('stamp', None)
        if stamp:
            data['ageMs'] = round((time.monotonic()-stamp)*1000)
        if self.child.poll() is not None or data.get('ageMs', 0) > 3000:
            data['state'] = 'unavailable'
        return data


def monitor():
    from grants import Grant
    import live
    from worker import platform_api
    expected, mode = json.loads(sys.stdin.buffer.readline())
    grant = Grant(expected['app'])
    if grant._data != expected or not grant.window:
        return
    # Worker lifetime owns the pipe. A closed session cannot leave an
    # autonomous monitor behind, even while the next sample is pending.
    done = threading.Event()
    def closed():
        sys.stdin.buffer.raw.read(1)
        done.set()
    threading.Thread(target=closed, daemon=True).start()
    target = platform_api().Target(dict(mode='native', pid=grant.pid, handle=grant.window, liveCapture=True))
    engine = previous = None
    next_image = 0
    stats = dict(mode=mode, checks=0, captures=0, alerts=0, failures=0, visualFailures=0)
    while not done.is_set():
        grant.check()
        try:
            rect = live._scope(target)[:4]
            overlaps = [hit for b in above(grant.window, rect) if (hit := intersection(rect, b))]
            if live._scope(target)[:4] != rect:
                raise RuntimeError('STALE_FRAME')
            stats['checks'] += 1
            stats['overlaps'] = overlaps[:8]
            stats['state'] = 'covered' if overlaps else 'clear'
            changed = bool(overlaps) and overlaps != previous
            if changed:
                stats['alerts'] += 1
            previous = overlaps
        except Exception:
            stats.update(state='unavailable', overlaps=[], failures=stats['failures']+1)
            changed = False
        if mode == 'visual' and (time.monotonic() >= next_image or
                                 (changed and time.monotonic() >= next_image-4)):
            try:
                from media import _frame
                from vision import Engine
                engine = engine or Engine()
                frame = _frame(grant, target)
                stats['captures'] += 1
                detected = warning(engine, frame)
                if detected and not stats.get('warning'):
                    stats['alerts'] += 1
                stats['warning'] = detected
                del frame
            except Exception:
                stats.update(warning=None, visualFailures=stats['visualFailures']+1)
            next_image = time.monotonic()+5
        grant.check()
        if done.is_set():
            return
        print(json.dumps(dict(stats, stamp=time.monotonic())), flush=True)
        done.wait(.2)


if __name__ == '__main__':
    monitor()
