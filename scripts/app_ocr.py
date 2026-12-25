"""Run python scripts/app_ocr.py from the repo root on Linux.

Score exact seeded lines in real GTK windows. The rest of the application
chrome is unlabelled, so this measures subset recall, not whole-window precision.
"""
from collections import Counter
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time


DOCUMENT = ('Render preview', 'Project settings', 'Save a copy', 'Export selection',
            'Audio output', 'Window layout', 'Open recent', 'Close project')
DIALOG = ('Check preview', 'Keep preview', 'Discard preview')
PROMPT = ('Save the', 'current project', 'before closing')


def wrapped(label, lines):
    """Report two aligned lines separately without crediting an exact hit."""
    words = label.split()
    for split in range(1, len(words)):
        upper, lower = ' '.join(words[:split]), ' '.join(words[split:])
        for text, (x, y, _, h) in lines:
            if text != upper:
                continue
            for other, (u, v, _, height) in lines:
                if other == lower and abs(x-u) <= h/2 and h <= v-y <= h+height:
                    return True
    return False


def capture(app):
    from Xlib import X, Xatom, display, error
    from linux_display import x11_capture

    d = display.Display()
    try:
        owner = d.intern_atom('_NET_WM_PID')
        deadline = time.monotonic()+10
        while time.monotonic() < deadline:
            if app.poll() is not None:
                raise RuntimeError('Test application exited during startup')
            windows = []
            for w in d.screen().root.query_tree().children:
                try:
                    prop = w.get_full_property(owner, Xatom.CARDINAL)
                    if (prop and list(prop.value) == [app.pid]
                            and w.get_attributes().map_state == X.IsViewable):
                        windows.append(w.id)
                except error.BadWindow:
                    continue
            if len(windows) == 1:
                # Let the initial layout and GTK transitions finish. The
                # capture provider checks the owner again before reading.
                time.sleep(.6)
                if app.poll() is None:
                    return x11_capture(app.pid, windows[0])
            time.sleep(.05)
        raise TimeoutError('No unique visible test window')
    finally:
        d.close()


def measure():
    sys.path[:0] = ['scripts', 'platform']
    from exercise import exe, replay

    base = Path.home()
    document = base/'Sample.txt'
    document.write_text('\n\n'.join(DOCUMENT)+'\n', encoding='utf-8')
    question = ['zenity', '--question', '--title=Compatibility',
                '--ok-label='+DIALOG[1], '--cancel-label='+DIALOG[2]]
    dialog = question+['--text='+DIALOG[0]]
    three = question+['--text='+'\n'.join(PROMPT), '--width=480']
    cases = [('document', ['mousepad', '--disable-server', document], DOCUMENT),
             ('default', dialog, DIALOG), ('wide', dialog+['--width=480'], DIALOG),
             ('three-line', three, (' '.join(PROMPT), *DIALOG[1:]))]
    for scale in (1, 2):
        for layout, command, expected in cases:
            with subprocess.Popen(command, env=dict(os.environ, GDK_SCALE=str(scale))) as app:
                try:
                    image = capture(app)
                finally:
                    if app.poll() is None:
                        app.terminate()
                        try:
                            app.wait(timeout=3)
                        except subprocess.TimeoutExpired:
                            app.kill()
            path = base/'window.png'
            image.save(path)
            tree = json.loads(subprocess.check_output([exe, 'inspect-image', path], timeout=30))
            nodes, _ = replay.index(tree)
            lines = [(n['name'], n['box']) for n in nodes.values()
                     if 'ocr' in n['sources'] and n.get('box') and n.get('name') and not n['sensitive']]
            names = Counter(text for text, _ in lines)
            if layout == 'three-line' and names[expected[0]] == 1:
                # Only credit one grouped caption retaining each line and its box.
                names[expected[0]] = sum(
                    n.get('name') == expected[0] and 'ocr' in n['sources']
                    and tuple(c.get('name') for c in n['children']
                              if c.get('box') and 'ocr' in c['sources']) == PROMPT
                    for n in nodes.values())
            print(json.dumps(dict(app=command[0], layout=layout, scale=scale, pixels=image.size,
                                  expected=len(expected), matched=sum(names[s] == 1 for s in expected),
                                  missing=[s for s in expected if not names[s]],
                                  wrapped=[s for s in expected if not names[s] and wrapped(s, lines)],
                                  duplicate=[s for s in expected if names[s] > 1])), flush=True)
            if not names:
                raise RuntimeError('No OCR labels in test window')


if __name__ == '__main__':
    # Always launch a new private display and session bus. Never use the
    # caller's desktop, application instances or saved editor state.
    with tempfile.TemporaryDirectory() as folder:
        env = dict(os.environ, HOME=folder, GDK_BACKEND='x11', GSK_RENDERER='cairo',
                   GTK_A11Y='none', NO_AT_BRIDGE='1', GSETTINGS_BACKEND='memory',
                   LC_ALL='C.UTF-8', LANGUAGE='C', XDG_RUNTIME_DIR=folder)
        for key in ('XDG_CONFIG_HOME', 'XDG_CACHE_HOME', 'XDG_DATA_HOME', 'XDG_STATE_HOME',
                    'WAYLAND_DISPLAY', 'DISPLAY', 'DBUS_SESSION_BUS_ADDRESS', 'XAUTHORITY'):
            env.pop(key, None)
        # A private bus without service activation keeps desktop services
        # (including the document portal's FUSE mount) out of the test home.
        config = Path(folder)/'bus.conf'
        config.write_text(f'''<busconfig><type>session</type><listen>unix:tmpdir=/tmp</listen>
            <policy context="default"><allow user="{os.getuid()}"/><allow own="*"/>
            <allow send_destination="*"/><allow receive_sender="*"/></policy></busconfig>''')
        subprocess.run(['dbus-run-session', '--config-file='+str(config), '--',
                        'xvfb-run', '-a', '-s', '-screen 0 2400x1600x24',
                        sys.executable, '-c', 'from scripts.app_ocr import measure; measure()'],
                       env=env, check=True)
