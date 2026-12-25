"""Check an isolated Chromium application.

--launch opens at process registration, before waiting for a renderer.
--early probes the first renderer. --navigate deliberately changes documents
after open so the initial accessibility tree cannot already have the buttons.
--edits N renames the same button N times and moves it between edits.
--runs N repeats the complete start/edit/close cycle with fresh profiles.
--renderer-loss [N] crashes and reloads only the disposable page N times
in the same inspection session, running --edits after each reload.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from client import Client
from exercise import locate, replay
from renderer_loss import launch_browser
from verify_live import check_controls


def positive(value):
    count = int(value)
    if count < 1:
        raise argparse.ArgumentTypeError('expected a positive count')
    return count


def renderer(pid):
    # Only look below the browser we launched. Chromium for Linux may create
    # the renderer under a zygote instead of as an immediate child.
    if sys.platform == 'win32':
        script = (f'Get-CimInstance Win32_Process -Filter "ParentProcessId={pid}" | '
                  "Where-Object { $_.CommandLine -match '--type=renderer' } | "
                  'Select-Object -ExpandProperty ProcessId')
        return bool(subprocess.check_output(['powershell.exe', '-NoProfile', '-Command', script]).strip())
    for child in subprocess.run(['pgrep', '-P', str(pid)], capture_output=True).stdout.split():
        command = subprocess.run(['ps', '-ww', '-o', 'args=', '-p', child], capture_output=True).stdout
        if b'--type=renderer' in command or (b'--type=zygote' in command and renderer(int(child))):
            return True
    return False


def linux_gpu(renderer_name):
    """Corroborate a live WebGL renderer with a bound PCI graphics driver."""
    adapters = []
    for pci in sorted(Path('/sys/bus/pci/devices').glob('*')):
        try:
            if int((pci/'class').read_text(), 16) >> 16 != 3:
                continue
            vendor = int((pci/'vendor').read_text(), 16)
            driver = (pci/'driver').resolve(strict=True).name
            device = (pci/'device').read_text().strip()
        except (OSError, ValueError):
            continue
        adapters.append(f'{pci.name} {vendor:04x}:{device.removeprefix("0x")} {driver}')
        # A vendor string alone is insufficient, e.g. an Intel CPU in a
        # software renderer or a virtual device backed by another host.
        if ((vendor == 0x10de and driver in ('nouveau', 'nvidia') and
             any(k in renderer_name for k in ('nvidia', 'geforce'))) or
            (vendor == 0x1002 and driver in ('amdgpu', 'radeon') and
             any(k in renderer_name for k in ('amd', 'radeon'))) or
            (vendor == 0x8086 and driver in ('i915', 'xe') and 'intel' in renderer_name)):
            print('Matching Linux PCI adapter', adapters[-1], flush=True)
            return
    raise RuntimeError(f'No matching Linux PCI graphics driver for {renderer_name!r}. '
                       f'Bound display adapters: {adapters}')


def inspect(browser, base, started, ready, pipe):
    assert browser.poll() is None and (early or renderer(browser.pid)), 'no separate renderer'
    os.environ.update(MAGISTER_APP='BrowserTest', MAGISTER_PID=str(browser.pid))
    c = Client()
    try:
        labels = ['Keep selection', 'Prepare package']+[f'Channel {i}' for i in range(1, 65)]
        source = dict(darwin='ax', win32='uia', linux='atspi')[sys.platform]
        timing = dict(early=early, navigate=navigate, launch=launch)
        timing['registrationMs' if launch else 'rendererMs'] = round(1000*(ready-started))
        opening = time.monotonic()
        reply = c.request('tools/call', dict(name='magister_open', arguments=dict(app='BrowserTest')))
        timing.update(openMs=round(1000*(time.monotonic()-opening)))
        opened = reply['structuredContent']
        assert json.loads(reply['content'][0]['text']) == opened
        if reply.get('isError'):
            print('Browser startup', json.dumps(dict(timing, error=opened['error'])), flush=True)
            raise AssertionError(opened['error'])
        timing['recovery'] = opened.get('startupRecovery')
        if 'windowRetries' in (opened.get('traversal') or {}):
            timing['windowRetries'] = opened['traversal']['windowRetries']
        sid = opened['session']
        # Read the actual opening revision before forcing a fresh traversal.
        # A renderer process can exist before its controls reach accessibility.
        def count(tree):
            assert not tree['capabilities']['capture']
            if sys.platform == 'linux':
                assert 'polling' in tree['issues'], 'Chromium polling fallback not reported'
            if sys.platform == 'win32':
                assert 'polling' not in tree['issues'], 'Chromium UIA subscription unavailable'
            nodes, _ = replay.index(tree)
            names = {n.get('name') for n in nodes.values()
                     if n['role'] == 'button' and source in n['sources'] and not n['sensitive']}
            return len(names.intersection(labels))

        timing['atOpen'] = count(c.call('snapshot', session=sid))
        if navigate:
            assert timing['atOpen'] == 0
            signal(base/'navigate.svg')
        deadline = time.monotonic()+3
        reads = 0
        while True:
            before = c.call('snapshot', session=sid, refresh=True)
            reads += 1
            found = count(before)
            if found == len(labels) or not (early or navigate) or time.monotonic() >= deadline:
                break
            time.sleep(.05)
        timing.update(reads=reads, afterRefresh=found, elapsedMs=round(1000*(time.monotonic()-started)))
        print('Browser startup', json.dumps(timing), flush=True)
        assert found == len(labels), 'Renderer controls incomplete after startup'
        if launch:
            assert browser.poll() is None and renderer(browser.pid), 'no separate renderer'
        first_rev = before['rev']
        retired = set()
        live = labels.copy()
        replayed = notifications = 0
        if pipe:
            pipe.attach((base/'index.html').as_uri()+('#gpu' if gpu else ''))
        for generation in range(1, (args.renderer_loss or 1)+1):
            if pipe:
                before = verify_loss(c, sid, browser, pipe, before, live, count, retired, generation)
                # Reload restores the original captions, including the edited button.
                live = labels.copy()
            nodes, _ = replay.index(before)
            print('Browser with renderer', sys.platform, len(nodes), 'nodes', before['issues'], flush=True)
            assert not before['capabilities']['capture']
            if gpu:
                check_gpu(nodes)
            before, applied, events = verify_edits(c, sid, source, live, before, base, retired)
            replayed += applied
            notifications += events
        if pipe and before['rev'] - first_rev > 64:
            # A client lagging behind the 64-delta history cannot replay
            # only the surviving tail. It must receive a current resync.
            stale = c.call('changes', session=sid, cached=True, **{'from': first_rev})
            assert stale['kind'] == 'resync' and stale['rev'] == before['rev']
            assert c.call('snapshot', session=sid) == before
            print('Expired revision resync', first_rev, 'to', stale['rev'], flush=True)
        total = edits * (args.renderer_loss or 1)
        print('Chromium session', json.dumps(dict(edits=total, replayed=replayed, resync=total-replayed,
              notifications=notifications, stable=len(labels), losses=args.renderer_loss,
              retired=len(retired), finalRev=before['rev'])), flush=True)
        c.call('close', session=sid)
    finally:
        c.stop()


def check_gpu(nodes):
    names = [n.get('name','') or '' for n in nodes.values() if n['role'] == 'button']
    devices = [name[4:] for name in names if name.startswith('GPU ')]
    assert len(devices) == 1, 'no renderer label'
    device = devices[0].lower()
    print('WebGL renderer', devices[0], flush=True)
    if any(k in device for k in ('swiftshader', 'llvmpipe', 'softpipe', 'software',
                                 'basic render', 'warp', 'virgl', 'lavapipe')):
        raise RuntimeError('Software or virtual WebGL renderer: '+device)
    if sys.platform == 'linux':
        linux_gpu(device)
    else:
        assert any(k in device for k in ('apple m','nvidia','radeon','intel','geforce'))


def verify_loss(c, sid, browser, pipe, before, labels, count, retired, generation):
    def controls(tree):
        nodes, _ = replay.index(tree)
        return {key for key, n in nodes.items() if n.get('name') in labels and n['role'] == 'button'}

    def transition(previous, expected):
        deadline = time.monotonic()+6
        while True:
            assert browser.poll() is None, 'browser exited during renderer test'
            tree = c.call('snapshot', session=sid, refresh=True)
            if count(tree) == expected and tree['rev'] > previous['rev'] and (
                    expected or not controls(tree)):
                break
            if time.monotonic() >= deadline:
                raise TimeoutError(f'expected {expected} controls, got {count(tree)}')
            time.sleep(.05)
        diff = c.call('changes', session=sid, cached=True, **{'from': previous['rev']})
        if diff['kind'] == 'changes':
            for d in diff['deltas']:
                previous = replay.apply(previous, d)
            assert previous == tree
        else:
            assert diff['kind'] == 'resync' and diff['rev'] == tree['rev']
        return tree, diff['kind']

    old = controls(before)
    assert len(old) == len(labels)
    assert old.isdisjoint(retired), 'retired IDs were recycled'
    retired.update(old)
    started = time.monotonic()
    pipe.lose()
    lost, removal = transition(before, 0)
    assert retired.isdisjoint(replay.index(lost)[0])
    stale = c.request('tools/call', dict(name='magister_snapshot',
                      arguments=dict(session=sid, subtree=next(iter(old)))))
    assert stale.get('isError') and stale['structuredContent']['error'] == 'UNKNOWN_NODE', stale
    detected = time.monotonic()
    pipe.reload()
    recovered, restoration = transition(lost, len(labels))
    assert retired.isdisjoint(replay.index(recovered)[0]), 'retired IDs were recycled'
    print('Renderer recovery', json.dumps(dict(cycle=generation, beforeRev=before['rev'],
          lostRev=lost['rev'], restoredRev=recovered['rev'], lostMs=round(1000*(detected-started)),
          recoveryMs=round(1000*(time.monotonic()-detected)), removal=removal,
          restoration=restoration, retired=len(old), restored=count(recovered))), flush=True)
    return recovered


def verify_edits(c, sid, source, labels, before, base, retired):
    previous = labels[1]
    replayed = 0
    initial = notifications = c.call('status', session=sid)['notifications']
    for step in range(1, edits+1):
        name = 'Package ready' if step == 1 else f'Package {step}'
        assert not locate(before, name) and not locate(before, 'Hidden control')
        signal(base/f'ready{step}.svg')
        for _ in range(16):
            time.sleep(.25)
            delta = c.call('changes', session=sid, **{'from': before['rev']})
            after = c.call('snapshot', session=sid)
            current = c.call('status', session=sid)['notifications']
            if locate(after, name) and (source != 'uia' or current > notifications):
                break
        if source == 'uia':
            print('UIA notifications before and after edit', notifications, current, flush=True)
            assert current > notifications, f'Chromium edit {step} had no UIA notification'
        first, last = check_controls('Chromium WebGL' if gpu else 'Chromium', source, before, after,
                                     dict.fromkeys(labels, 'button'), {previous: name})
        for controls in (first, last):
            assert controls['Keep selection'].get('box') and controls[previous].get('box')
        updated = last[previous]
        if step > 1:
            assert first[previous]['box'] != updated['box'], f'stale bounds on edit {step}'
        assert not locate(after, previous) and not locate(after, 'Hidden control')
        assert not after['capabilities']['capture'] and after['rev'] > before['rev']
        assert retired.isdisjoint(replay.index(after)[0]), 'retired ID returned during edit'
        assert c.call('snapshot', session=sid, subtree=updated['id'])['root'] == updated
        if delta['kind'] == 'changes':
            result = before
            for d in delta['deltas']:
                result = replay.apply(result, d)
            assert result == after
            replayed += 1
        else:
            assert delta['kind'] == 'resync' and delta['rev'] == after['rev']
        print(source, 'renderer edit', delta['kind'], 'stable button and sibling', flush=True)
        before, previous, labels[1], notifications = after, name, name, current
        # A replacement renderer starts polling at step one again.
        (base/f'ready{step}.svg').unlink()
    return before, replayed, notifications-initial


def signal(path):
    path.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"/>')


def run():
    if launch and sys.platform == 'darwin':
        import AppKit
    default = {'darwin': '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
               'linux': 'chromium', 'win32': 'C:/Program Files/Google/Chrome/Application/chrome.exe'}
    exe = os.getenv('MAGISTER_BROWSER', default[sys.platform])
    with tempfile.TemporaryDirectory() as folder:
        base = Path(folder).resolve()
        page = base/'index.html'
        page.write_text("""<!doctype html><title>Magister fixture</title>
        <style>button{width:155px;height:38px;margin:3px}</style>
        <button>Keep selection</button><button id="target">Prepare package</button>
        <button hidden>Hidden control</button>
        <section></section><script>
        for(let i=1;i<=64;i++){
          const b=document.createElement('button');
          b.textContent='Channel '+i;
          document.querySelector('section').appendChild(b);
        }
        let draw = () => true;
        if (location.hash === '#gpu') {
          const canvas = document.createElement('canvas');
          document.body.insertBefore(canvas, document.querySelector('section'));
          const gl = canvas.getContext('webgl2', {preserveDrawingBuffer:true});
          const info = gl && gl.getExtension('WEBGL_debug_renderer_info');
          const name = info ? gl.getParameter(info.UNMASKED_RENDERER_WEBGL) : 'unavailable';
          const device = document.createElement('button');
          device.textContent = 'GPU ' + name;
          device.style.width = '100%';
          canvas.before(device);
          draw = (ready) => {
            if (!gl || gl.isContextLost()) return false;
            gl.clearColor(ready ? 0 : 1, ready ? 1 : 0, 0, 1);
            gl.clear(gl.COLOR_BUFFER_BIT);
            const p = new Uint8Array(4);
            gl.readPixels(10, 10, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, p);
            return gl.getError() === gl.NO_ERROR && p[+ready] === 255 && p[1-ready] === 0;
          };
          if (!draw(false)) throw Error('initial WebGL read failed');
        }
        function waitForEdit(step) {
          const probe = new Image();
          const check = () => probe.src='ready'+step+'.svg?'+Date.now();
          probe.onerror = () => setTimeout(check, 100);
          probe.onload = () => {
            if (!draw(step % 2 === 1)) throw Error('WebGL read failed');
            const target = document.getElementById('target');
            if (step > 1) {
              target.style.position = 'relative';
              target.style.left = step % 2 ? '0px' : '5px';
            }
            target.textContent = step === 1 ? 'Package ready' : 'Package '+step;
            if (step < EDIT_COUNT) waitForEdit(step+1);
          };
          check();
        }
        waitForEdit(1);
        </script>""".replace('EDIT_COUNT', str(edits)))
        if navigate:
            page = base/'start.html'
            page.write_text("""<!doctype html><title>Starting</title><p>Loading</p><script>
            const probe = new Image();
            probe.onload = () => location.replace('index.html'+location.hash);
            const check = () => probe.src='navigate.svg?'+Date.now();
            probe.onerror = () => setTimeout(check, 50);
            check();
            </script>""")
        flags = ['--no-first-run', '--no-default-browser-check', '--disable-background-networking',
                 '--disable-extensions', '--disable-sync', '--force-renderer-accessibility',
                 '--user-data-dir='+str(base/'profile'), '--app='+page.as_uri()+('#gpu' if gpu else '')]
        if sys.platform == 'linux':
            flags.append('--ozone-platform='+('wayland' if os.getenv('WAYLAND_DISPLAY') else 'x11'))
        started = time.monotonic()
        with launch_browser([exe, *flags], args.renderer_loss) as (browser, pipe):
            deadline = started+12
            while time.monotonic() < deadline:
                if browser.poll() is not None:
                    raise RuntimeError(f'browser exited with {browser.returncode}')
                if launch:
                    # AX binds an NSRunningApplication. Before registration
                    # a PID alone is insufficient to open a Mac target.
                    if (sys.platform != 'darwin' or
                            AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(browser.pid)):
                        break
                    time.sleep(.01)
                    continue
                time.sleep(.04 if early else .4)
                if renderer(browser.pid):
                    break
            else:
                raise RuntimeError('no process registration' if launch else 'no separate renderer')
            ready = time.monotonic()
            if not early:
                time.sleep(1.5)
            inspect(browser, base, started, ready, pipe)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ('gpu', 'launch', 'early', 'navigate'):
        parser.add_argument('--'+flag, action='store_true')
    parser.add_argument('--renderer-loss', type=positive, nargs='?', const=1, default=0)
    parser.add_argument('--edits', type=positive, default=1)
    parser.add_argument('--runs', type=positive, default=1)
    args = parser.parse_args()
    gpu, navigate, launch, edits = args.gpu, args.navigate, args.launch, args.edits
    early = launch or args.early or (navigate and sys.platform == 'linux')
    for cycle in range(1, args.runs+1):
        print('Chromium launch', cycle, 'of', args.runs, flush=True)
        run()
