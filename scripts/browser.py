"""Check an isolated multi-process Chromium application through the browser PID."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from client import Client
from exercise import locate, replay
from verify_live import check_controls

gpu = '--gpu' in sys.argv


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


def inspect(browser, base):
    assert browser.poll() is None and renderer(browser.pid), 'no separate renderer'
    os.environ.update(MAGISTER_APP='BrowserTest', MAGISTER_PID=str(browser.pid))
    c = Client()
    try:
        opened = c.call('open', app='BrowserTest')
        if 'startupRecovery' in opened:
            print('Native startup recovered once after', opened['startupRecovery'], flush=True)
        sid = opened['session']
        before = c.call('snapshot', session=sid, refresh=True)
        nodes, _ = replay.index(before)
        print('Browser with renderer', sys.platform, len(nodes), 'nodes', before['issues'], flush=True)
        assert not before['capabilities']['capture']
        source = dict(darwin='ax', win32='uia', linux='atspi')[sys.platform]
        if gpu:
            labels = [n.get('name','') or '' for n in nodes.values() if n['role'] == 'button']
            devices = [name[4:] for name in labels if name.startswith('GPU ')]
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
        assert not locate(before, 'Package ready') and not locate(before, 'Hidden control')
        (base/'ready.svg').write_text('<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"/>')
        for _ in range(16):
            time.sleep(.25)
            delta = c.call('changes', session=sid, **{'from': before['rev']})
            after = c.call('snapshot', session=sid)
            if locate(after, 'Package ready'):
                break
        labels = ['Keep selection', 'Prepare package']+[f'Channel {i}' for i in range(1, 65)]
        first, last = check_controls('Chromium WebGL' if gpu else 'Chromium', source, before, after,
                                     dict.fromkeys(labels, 'button'), {'Prepare package': 'Package ready'})
        for controls in (first, last):
            assert controls['Keep selection'].get('box') and controls['Prepare package'].get('box')
        updated = last['Prepare package']
        assert not locate(after, 'Prepare package') and not locate(after, 'Hidden control')
        assert c.call('snapshot', session=sid, subtree=updated['id'])['root'] == updated
        if delta['kind'] == 'changes':
            result = before
            for d in delta['deltas']:
                result = replay.apply(result, d)
            assert result == after
        else:
            assert delta['kind'] == 'resync' and after['rev'] > before['rev']
        print(source, 'renderer edit', delta['kind'], 'stable button and sibling', flush=True)
        c.call('close', session=sid)
    finally:
        c.stop()


def run():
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
        const probe = new Image();
        probe.onload = () => {
          clearInterval(timer);
          if (draw(true)) document.getElementById('target').textContent='Package ready';
        };
        const timer=setInterval(()=>probe.src='ready.svg?'+Date.now(),200);
        </script>""")
        flags = ['--no-first-run', '--no-default-browser-check', '--disable-background-networking',
                 '--disable-extensions', '--disable-sync', '--force-renderer-accessibility',
                 '--user-data-dir='+str(base/'profile'), '--app='+page.as_uri()+('#gpu' if gpu else '')]
        if sys.platform == 'linux':
            flags.append('--ozone-platform='+('wayland' if os.getenv('WAYLAND_DISPLAY') else 'x11'))
        with subprocess.Popen([exe, *flags], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as browser:
            try:
                for _ in range(30):
                    if browser.poll() is not None:
                        raise RuntimeError(f'browser exited with {browser.returncode}')
                    time.sleep(.4)
                    if renderer(browser.pid):
                        break
                time.sleep(1.5)
                inspect(browser, base)
            finally:
                if browser.poll() is None:
                    browser.terminate()
                try:
                    browser.wait(timeout=6)
                except subprocess.TimeoutExpired:
                    browser.kill()
                    browser.wait()
                time.sleep(.4)


if __name__ == '__main__':
    run()
