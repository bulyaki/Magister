"""Check an isolated multi-process Chromium application through the browser PID."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from client import Client
from exercise import locate, replay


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


def inspect(browser, base):
    assert browser.poll() is None and renderer(browser.pid), 'no separate renderer'
    os.environ.update(MAGISTER_APP='BrowserTest', MAGISTER_PID=str(browser.pid))
    c = Client()
    try:
        opened = c.call('open', app='BrowserTest')
        sid = opened['session']
        before = c.call('snapshot', session=sid, refresh=True)
        nodes, _ = replay.index(before)
        print('Browser with renderer', sys.platform, len(nodes), 'nodes', before['issues'], flush=True)
        assert not before['capabilities']['capture']
        source = dict(darwin='ax', win32='uia', linux='atspi')[sys.platform]
        def button(tree, name):
            matches = [n for n in locate(tree, name) if n['role'] == 'button']
            assert len(matches) == 1, (name, len(matches))
            node, = matches
            assert source in node['sources'] and node.get('box')
            return node
        anchor = button(before, 'Keep selection')
        old = button(before, 'Prepare package')
        (base/'ready.svg').write_text('<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"/>')
        for _ in range(16):
            time.sleep(.25)
            delta = c.call('changes', session=sid, **{'from': before['rev']})
            after = c.call('snapshot', session=sid)
            if locate(after, 'Package ready'):
                break
        updated = button(after, 'Package ready')
        assert not locate(after, 'Prepare package')
        assert button(after, 'Keep selection')['id'] == anchor['id']
        assert updated['id'] == old['id']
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
        <section></section><script>
        for(let i=1;i<=64;i++){
          const b=document.createElement('button');
          b.textContent='Channel '+i;
          document.querySelector('section').appendChild(b);
        }
        const probe = new Image();
        probe.onload = () => {
          clearInterval(timer);
          document.getElementById('target').textContent='Package ready';
        };
        const timer=setInterval(()=>probe.src='ready.svg?'+Date.now(),200);
        </script>""")
        flags = ['--no-first-run', '--no-default-browser-check', '--disable-background-networking',
                 '--disable-extensions', '--disable-sync', '--force-renderer-accessibility',
                 '--user-data-dir='+str(base/'profile'), '--app='+page.as_uri()]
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
