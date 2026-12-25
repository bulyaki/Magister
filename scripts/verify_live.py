"""Scoped live acceptance checks. Only launch disposable applications."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from client import Client
from exercise import fixture, locate, transition, replay


def wait_for(predicate):
    for _ in range(150):
        if predicate():
            return
        time.sleep(.04)
    raise TimeoutError('application did not settle')


def branch():
    with fixture('native') as base:
        transition(base)
        c = Client()
        try:
            status = c.call('open', app='StudioDemo')
            sid = status['session']
            before = c.call('snapshot', session=sid, refresh=True)
            sibling, = locate(before, 'Project JSON')
            old, = locate(before, 'Export')
            assert old['sources'] == [dict(darwin='ax', win32='uia', linux='atspi')[sys.platform]]
            (base/'rename').touch()
            wait_for((base/'renamed').exists)
            time.sleep(.24)
            delta = c.call('changes', session=sid, **{'from': 1})
            after = c.call('snapshot', session=sid)
            status = c.call('status', session=sid)
            stats = status['traversal']
            print('branch', status['notifications'], stats, delta['kind'], flush=True)
            assert len(delta.get('deltas', [])) == 1
            assert replay.apply(before, delta['deltas'][0]) == after
            assert locate(after, 'Project JSON') == [sibling]
            assert locate(after, 'Save copy')[0]['id'] == old['id']
            assert status['notifications'] and stats['reads'] and stats['reused']
            assert c.call('snapshot', session=sid, refresh=True) == after
            full = c.call('status', session=sid)['traversal']
            assert full['reused'] == 0 and full['reads'] > stats['reads'], full
            print('full', full)
            c.call('close', session=sid)
        finally:
            c.stop()


def check_controls(app, source, before, after, expected, renamed=None):
    """Score known controls only. A matching text child is not a duplicate button."""
    renamed = renamed or {}

    def measure(tree, changes):
        nodes, _ = replay.index(tree)
        by_name = {}
        for n in nodes.values():
            if not n['sensitive'] and n.get('name'):
                by_name.setdefault(n['name'], []).append(n)
        matched = {}
        failures = dict(missing=[], wrongRole=[], duplicate=[], wrongSource=[])
        for key, role in expected.items():
            name = changes.get(key, key)
            named = by_name.get(name, [])
            hits = [n for n in named if n['role'] == role]
            if not named:
                failures['missing'].append(name)
            elif not hits:
                failures['wrongRole'].append(name)
            elif len(hits) > 1:
                failures['duplicate'].append(name)
            elif source not in hits[0]['sources']:
                failures['wrongSource'].append(name)
            else:
                matched[key] = hits[0]
        return matched, dict(matched=len(matched), bounded=sum(bool(n.get('box')) for n in matched.values()),
                             **failures)

    first, baseline = measure(before, {})
    last, observed = measure(after, renamed)
    stable = sum(first[k]['id'] == last[k]['id'] for k in first.keys() & last.keys())
    print('Native controls', json.dumps(dict(app=app, source=source, expected=len(expected),
          before=baseline, after=observed, stable=stable), separators=(',', ':')), flush=True)
    assert stable == len(expected), 'Missing, ambiguous, misclassified or unstable native controls'
    return first, last


# These are declared subsets of the English interfaces. Do not derive a
# denominator from whatever the tested provider happens to enumerate.
APP_CONTROLS = {
    'Calculator': dict.fromkeys(list('0123456789')+['Add', 'Subtract', 'Multiply', 'Divide', 'Equals'], 'button'),
    'Utilities/Grapher': dict.fromkeys(['Cancel', 'Choose'], 'button'),
    'charmap.exe': {'Select': 'button', 'Copy': 'button', 'Advanced view': 'checkBox'},
    'iexpress.exe': dict.fromkeys(['Next >', 'Cancel'], 'button'),
    # GTK exposes top-level entries that own submenus as AT-SPI menus.
    'mousepad': dict.fromkeys(['File', 'Edit', 'Search', 'View', 'Document', 'Help'], 'menu'),
    'zenity': {'Keep preview': 'button', 'Discard preview': 'button', 'Check preview': 'text'},
}


@contextmanager
def disposable(extra=False):
    if sys.platform == 'darwin':
        import AppKit as A
        name = 'Utilities/Grapher' if extra else 'Calculator'
        url = A.NSURL.fileURLWithPath_('/System/Applications/'+name+'.app')
        prior = {p.processIdentifier() for p in A.NSWorkspace.sharedWorkspace().runningApplications()}
        app, error = A.NSWorkspace.sharedWorkspace().launchApplicationAtURL_options_configuration_error_(
            url, A.NSWorkspaceLaunchNewInstance | A.NSWorkspaceLaunchWithoutActivation,
            {A.NSWorkspaceLaunchConfigurationArguments: ['-ApplePersistenceIgnoreState', 'YES']}, None)
        assert app and app.processIdentifier() not in prior, error
        try:
            yield app.processIdentifier(), name, 'ax'
        finally:
            app.terminate()
    else:
        program, source = {
            'win32': ([str(Path(os.environ.get('SystemRoot', 'C:/Windows'))/'System32'/('iexpress.exe' if extra else 'charmap.exe'))], 'uia'),
            'linux': (['zenity', '--question', '--text=Check preview', '--title=Compatibility',
                       '--ok-label=Keep preview', '--cancel-label=Discard preview']
                      if extra else ['mousepad', '--disable-server'], 'atspi'),
        }[sys.platform]
        env = dict(os.environ, LC_ALL='C.UTF-8', LANGUAGE='C') if sys.platform == 'linux' else None
        with subprocess.Popen(program, stdout=subprocess.DEVNULL, env=env) as app:
            try:
                yield app.pid, Path(program[0]).name, source
            finally:
                if app.poll() is None:
                    app.terminate()


def application(extra=False):
    with disposable(extra) as (pid, name, source):
        time.sleep(1.6)
        os.environ.update(MAGISTER_APP='Compatibility', MAGISTER_PID=str(pid))
        c = Client()
        try:
            status = c.call('open', app='Compatibility')
            sid = status['session']
            before = c.call('snapshot', session=sid, refresh=True)
            after = c.call('snapshot', session=sid, refresh=True)
            nodes, _ = replay.index(after)
            prior, _ = replay.index(before)
            named = [n for n in nodes.values() if n.get('name') and n.get('box')
                     and source in n['sources'] and n['role'] != 'window' and not n['sensitive']]
            stable = [n for n in named if prior.get(n['id'], {}).get('name') == n['name']]
            print(name, 'nodes', len(nodes), 'named with bounds', len(named),
                  'stable', len(stable), 'issues', after['issues'], 'spaces', after['spaces'])
            assert len(stable) >= 2 and not after['capabilities']['capture']
            check_controls(name, source, before, after, APP_CONTROLS[name])
            item = stable[0]
            hits = c.call('find', session=sid, selector={'name': item['name']})['matches']
            assert any(hit['id'] == item['id'] for hit in hits)
            assert c.call('snapshot', session=sid, subtree=item['id'])['root'] == item
            c.call('close', session=sid)
        finally:
            c.stop()


def popup():
    # Bind only the process. No publisher metadata is available to the inspector.
    with fixture('popup') as base:
        pid = json.loads((base/'surface.json').read_bytes())['pid']
        os.environ.update(MAGISTER_APP='DialogCheck', MAGISTER_PID=str(pid))
        c = Client()
        try:
            sid = c.call('open', app='DialogCheck')['session']
            before = c.call('snapshot', session=sid)
            main, = locate(before, 'Export')
            assert len(before['spaces']) == 1 and not locate(before, 'Use settings')
            retired = set()
            for opening in (True, False, True, False):
                path = base/'open'
                path.touch() if opening else path.unlink()
                time.sleep(.35)
                change = c.call('changes', session=sid, **{'from': before['rev']})
                after = c.call('snapshot', session=sid)
                controls = locate(after, 'Use settings')
                print('popup', opening, change['kind'], len(after['spaces']), len(controls),
                      after['issues'], flush=True)
                assert change['kind'] == 'resync' and len(after['spaces']) == 1+int(opening)
                assert not after['capabilities']['capture']
                anchor, = locate(after, 'Export')
                assert anchor['id'] == main['id'] and anchor['box'] == main['box']
                if opening:
                    item, = controls
                    assert item['role'] == 'button' and item['space'] != anchor['space']
                    if os.getenv('MAGISTER_MIXED_TEST'):
                        assert 'unverified_scale' not in after['issues']
                        sizes = {s['id']: s['width'] for s in after['spaces']}
                        assert sizes[anchor['space']] == 540 and sizes[item['space']] == 600, sizes
                    assert item['id'] not in retired and item['sources'] == main['sources']
                    assert c.call('snapshot', session=sid, subtree=item['id'])['root'] == item
                    retired.add(item['id'])
                else:
                    assert not controls
                    for node in retired:
                        r = c.request('tools/call', dict(name='magister_snapshot',
                                      arguments=dict(session=sid, subtree=node)))
                        assert r['isError'] and 'UNKNOWN_NODE' in str(r)
                before = after
            c.call('close', session=sid)
        finally:
            c.stop()


def x11_owner():
    sys.path.insert(0, 'platform')
    from linux_display import x11_capture, x11_scale
    info = json.loads((Path(os.environ['MAGISTER_FIXTURE'])/'surface.json').read_bytes())
    pid, xid = info['pid'], info['handle']
    for read in (x11_capture, lambda owner, window: x11_scale(owner, window, (540, 290))):
        try:
            read(os.getpid(), xid)
        except RuntimeError as error:
            assert str(error) == 'CAPTURE_DENIED'
        else:
            raise AssertionError('X11 accepted a window owned by another PID')
    assert x11_scale(pid, xid, (540, 290))['scale'] == 1
    assert x11_capture(pid, xid).size == (540, 290)


def canvas_cli():
    """Require native AT-SPI evidence as well as visual inference in a cold CLI read."""
    assert sys.platform == 'linux' and os.getenv('DISPLAY') and not os.getenv('WAYLAND_DISPLAY')
    with fixture('complex') as base:
        # Use the provider interpreter. The GTK launcher can have a different
        # Python environment from the capture and vision dependencies.
        subprocess.run([os.getenv('MAGISTER_PYTHON', sys.executable), '-B', __file__, 'x11_owner'],
                       check=True)
        command = [os.getenv('MAGISTER_BIN', 'magister'), 'snapshot', '--app', 'StudioDemo']
        # A mistyped operator override must not silently benchmark the wheel.
        invalid = subprocess.run(command, capture_output=True,
                                 env=dict(os.environ, MAGISTER_TESSERACT_LIBRARY='relative.so'))
        assert invalid.returncode and b'OCR_LIBRARY_UNAVAILABLE' in invalid.stderr, invalid.stderr
        for opened in (False, True):
            if opened:
                transition(base)
            raw = subprocess.check_output(command)
            state = json.loads(raw)
            window, = state['root']['children']
            assert window['role'] == 'window' and window['sources'] == ['atspi']
            assert window['name'] == 'StudioDemo' and window['visible'] and window['enabled']
            assert window['box'] == [0, 0, 540, 290] and state['capabilities']['capture']
            for label in ('Export', 'Validate'):
                item, = locate(state, label)
                assert 'ocr' in item['sources']
            assert len(locate(state, 'Project JSON')) == int(opened)
    print('Cold X11 canvas has native and visual evidence before and after edit')


def portal_stop(fractional=False):
    """Wait for external revocation and probe the cache before any fresh read."""
    with fixture('complex') as base:
        c = Client()
        try:
            status = c.call('open', app='StudioDemo')
            sid = status['session']
            assert status['transform']['capture'] == 'portal'
            before = c.call('snapshot', session=sid)
            assert locate(before, 'Export')
            if fractional:
                desktop = os.environ['XDG_CURRENT_DESKTOP']
                if desktop == 'GNOME':
                    from gi.repository import Gio
                    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
                    name = 'org.gnome.Mutter.DisplayConfig'
                    state = bus.call_sync(name, '/org/gnome/Mutter/DisplayConfig', name,
                                          'GetCurrentState', None, None, 0, 2000, None).unpack()
                    scales = {output[2] for output in state[2]}
                else:
                    assert desktop == 'KDE'
                    state = json.loads(subprocess.check_output(['kscreen-doctor', '-j'], timeout=5))
                    scales = {output['scale'] for output in state['outputs'] if output['enabled']}
                output_scale, = scales
                transform = status['transform']
                space = before['spaces'][0]
                size = space['width'], space['height']
                print(desktop, 'output', output_scale, 'stream', size, transform, flush=True)
                assert output_scale % 1 and transform['scaleSource'] == 'portal'
                assert transform['logical'] == [540, 290]
                assert size == tuple(round(v*transform['scale']) for v in transform['logical'])
                assert c.call('snapshot', session=sid, refresh=True) == before
                transition(base)
                change = c.call('changes', session=sid, **{'from': 1})
                after = c.call('snapshot', session=sid)
                assert change['kind'] == 'changes' and replay.apply(before, change['deltas'][0]) == after
                assert len(locate(after, 'Project JSON')) == 1
                for label in ('Export', 'Validate'):
                    old, = locate(before, label)
                    new, = locate(after, label)
                    assert old['id'] == new['id']
                print('Fractional capture and replay passed', flush=True)
                if desktop == 'GNOME':
                    c.call('close', session=sid)
                    return
            print('Sharing active. Stop sharing now.', flush=True)
            def query(tool, **kw):
                return c.request('tools/call', dict(name='magister_'+tool, arguments=dict(session=sid, **kw)))
            for _ in range(600):
                time.sleep(.2)
                reply = query('snapshot')
                if reply.get('isError'):
                    break
            assert reply.get('isError') and reply['structuredContent'] == {'error':'PORTAL_CLOSED'}, reply.get('structuredContent', {}).get('error')
            for tool, kw in [('changes', {'from':1, 'cached':True}), ('find', {'selector':{'name':'Export'}}),
                             ('status', {}), ('snapshot', {'refresh':True})]:
                reply = query(tool, **kw)
                assert reply.get('isError') and reply['structuredContent'] == {'error':'SESSION_CLOSED'}
            print('Revoked, cached and fresh reads rejected', flush=True)
        finally:
            c.stop()


def portal_bounds():
    """Decorated, row-padded window at integer and fractional stream scales."""
    sys.path.insert(0, 'platform')
    from wayland import window_box
    for cell in (4, 5, 6, 7, 8):
        token = os.urandom(48)
        stride = 100*3+4
        buf = bytearray(65*stride)
        for i in range(16):
            x = 7 + (i if i < 8 else 10-16+i)*cell
            y = 11 if i < 8 else 11+4*cell
            inset = cell % 2
            for row in range(inset, cell-inset):
                pos = (y+row)*stride+(x+inset)*3
                buf[pos:pos+3*(cell-2*inset)] = token[3*i:3*i+3]*(cell-2*inset)

        def read(key):
            return window_box(buf, (100, 65), stride, (80, 40), key, 2)

        assert read(token.hex()) == (7, 11, 7+10*cell, 11+5*cell)
        for key in (' '*96, os.urandom(48).hex(), token.hex()):
            if key == token.hex():
                buf[(y+cell//2)*stride+(x+cell//2)*3] ^= 1  # Opposite marker.
            try:
                read(key)
            except RuntimeError as error:
                assert str(error) == 'PORTAL_SCOPE_MISMATCH'
            else:
                raise AssertionError('accepted a different or incomplete window')
    print('Wayland bounds, padding and wrong-window rejection passed')


def geometry():
    """Synthetic display layouts through the production coordinate functions."""
    from collections import namedtuple
    sys.path.insert(0, 'platform')
    from geometry import ax_transform, uia_transform, uia_box, clip, local_box
    screens = [(0, 0, 1920, 1080, 2), (-1280, 0, 1280, 1024, 1),
               (0, 1080, 1920, 1080, 1)]
    for x, y, factor in [(-350, 100, 1), (-150, 100, 2), (100, -250, 1), (100, -40, 2)]:
        mapping = ax_transform((x, y, 540, 290), screens)
        assert mapping['scale'] == factor
        box = local_box((x+50, y+40, 210, 56), mapping['origin'], mapping['scale'])
        assert box == [v*factor for v in (50, 40, 210, 56)]
    assert ax_transform((-4000, 0, 10, 10), screens)['scale'] is None
    rect = namedtuple('Rect', 'left top right bottom')
    for dpi, x, y, expected in [(96, 0, 0, 100), (120, -800, 0, 125),
                                (144, -900, -50, 150), (192, 200, -600, 200)]:
        mapping = uia_transform(rect(x, y, x+800, y+500), dpi)
        assert mapping['scale'] == expected/100
        box = uia_box(rect(x+10, y+20, x+10+expected, y+60), mapping)
        assert box == [10, 20, expected, 40]
    assert clip([-2, 0, 12.6, 5], 25, 20) == [0, 0, 11, 5]
    assert clip([10.6, 0, 14.4, 5], 25, 20) == [11, 0, 14, 5]
    print('AX and UIA mixed-scale coordinate replay passed')


def displays(mode='native'):
    """Move the AppKit test window across the actual attached displays."""
    import AppKit as A
    screens = A.NSScreen.screens()
    assert len(screens) > 1, 'multiple displays required'
    with fixture(mode) as base:
        c = Client()
        try:
            sid = c.call('open', app='StudioDemo')['session']
            before = c.call('snapshot', session=sid)
            old, = locate(before, 'Export')
            for i in [*range(1, len(screens)), 0]:
                (base/'screen').write_text(str(i))
                (base/'screen').replace(base/'move')
                wait_for(lambda: not (base/'move').exists())
                time.sleep(.2)
                change = c.call('changes', session=sid, **{'from': before['rev']})
                after = c.call('snapshot', session=sid)
                node, = locate(after, 'Export')
                mapping = c.call('status', session=sid)['transform']
                if mode == 'native':
                    mapping = mapping['windows'][0]
                scale = screens[i].backingScaleFactor()
                print('Mac display', i, mapping, change['kind'], node['box'])
                assert change['kind'] == 'resync'
                if mode == 'native':
                    assert node['id'] == old['id']
                else:
                    assert after['capabilities']['capture'] and 'ocr' in node['sources']
                    assert len(locate(after, 'Validate')) == 1
                    assert after['spaces'][0]['height'] == 290*scale
                assert mapping['scale'] == scale and after['spaces'][0]['width'] == 540*scale
                assert mapping['origin'][0] == screens[i].frame().origin.x+140
                assert abs(node['box'][0]/scale-50) <= 4 and abs(node['box'][1]/scale-40) <= 4
                before = after
            c.call('close', session=sid)
        finally:
            c.stop()


def mixed():
    """Move only our disposable fixture on an isolated four-output compositor."""
    with fixture('native') as base:
        def info():
            return json.loads((base/'surface.json').read_bytes())
        pid = info()['pid']
        assert info()['scale'] == 1
        os.environ.update(MAGISTER_APP='ScaleCheck', MAGISTER_PID=str(pid))
        c = Client()
        try:
            status = c.call('open', app='ScaleCheck')
            sid = status['session']
            assert c.call('status', session=sid)['transform']['scaleSource'] == 'sway'
            before = c.call('snapshot', session=sid)
            old, = locate(before, 'Export')
            assert old['sources'] == ['atspi']
            for output, scale in [(2, 2), (3, 1.25), (4, 1.5), (1, 1)]:
                cmd = f'[pid={pid} title="^StudioDemo$"] move container to output HEADLESS-{output}'
                result = json.loads(subprocess.check_output(['swaymsg', '-r', cmd]))
                assert result and result[0]['success']
                # GTK3 rounds the buffer scale up. Use the compositor's
                # fractional output scale for visible pixel coordinates.
                wait_for(lambda: info()['scale'] == (1 if scale == 1 else 2))
                time.sleep(.24)
                changes = c.call('changes', session=sid, **{'from': before['rev']})
                after = c.call('snapshot', session=sid)
                control, = locate(after, 'Export')
                status = c.call('status', session=sid)
                print('scale', status['transform'], changes['kind'], control['box'])
                assert changes['kind'] == 'resync' and after['rev'] == before['rev']+1
                assert control['id'] == old['id'] and status['transform']['scale'] == scale
                assert status['transform']['scaleSource'] == 'sway' and 'unverified_scale' not in after['issues']
                x, y, w, h = old['box']
                left, top = round(x*scale), round(y*scale)
                assert control['box'] == [left, top, round((x+w)*scale)-left, round((y+h)*scale)-top]
                assert after['spaces'][0]['width'] == 540*scale
                assert after['spaces'][0]['height'] == round(290*scale)
                assert status['traversal']['reused'] == 0
                before = after
            c.call('close', session=sid)
        finally:
            c.stop()


if __name__ == '__main__':
    for check in sys.argv[1:]:
        {'branch': branch, 'application': application, 'mixed': mixed, 'canvas_cli': canvas_cli, 'portal_bounds': portal_bounds, 'portal_stop': portal_stop,
         'x11_owner': x11_owner, 'portal_fractional': lambda: portal_stop(True),
         'geometry': geometry, 'displays': displays, 'display_canvas': lambda: displays('complex'),
         'popup': popup, 'extra': lambda: application(True)}[check]()
