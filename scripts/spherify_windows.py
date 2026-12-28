"""Run the Magister Spherify tour on an interactive Windows desktop at 100% scale."""
import argparse
from contextlib import contextmanager
import ctypes as ct
from ctypes import wintypes as wt
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from xml.etree import ElementTree as ET

from PIL import Image

from spherify_performance import ALIAS, SONG, TRANSPORT, Client, Performance, cli, require, walk

user = ct.windll.user32
user.GetForegroundWindow.restype = wt.HWND


def main_window(proc):
    windows = []

    @ct.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def visit(handle, _):
        pid = wt.DWORD()
        hwnd = wt.HWND(handle)
        user.GetWindowThreadProcessId(hwnd, ct.byref(pid))
        if pid.value == proc.pid and user.IsWindowVisible(hwnd):
            title = ct.create_unicode_buffer(256)
            user.GetWindowTextW(hwnd, title, len(title))
            if title.value.startswith('Spherify'):
                windows.append(handle)
        return True

    user.EnumWindows(visit, 0)
    return windows[0] if len(windows) == 1 else None


def replace(path, expected, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data)
    tmp = Path(f.name)
    try:
        require(path.read_bytes() == expected, 'Settings changed concurrently')
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


@contextmanager
def launch(exe, project, run, record):
    # Windows JUCE resolves the profile via the shell, ignoring APPDATA overrides.
    running = subprocess.check_output(['tasklist', '/FI', 'IMAGENAME eq Spherify.exe', '/FO', 'CSV'])
    require(b'"spherify.exe"' not in running.lower(), 'Close the existing Spherify first')
    settings = Path(os.environ['APPDATA'])/'Sonus Immersivus/Spherify/Spherify.settings'
    original = settings.read_bytes()
    prefs = ET.fromstring(original)
    require(prefs.find("./VALUE[@name='mcp.server.enabled']").get('val') == '0',
            'Spherify MCP must be disabled')
    copy = run/project.name
    shutil.copytree(project, copy)
    prefs.find("./VALUE[@name='recentProjects']").set('val', str(copy))
    prefs.find("./VALUE[@name='windowBounds']").set('val', '300 250 1440 920')
    seeded = ET.tostring(prefs, encoding='utf-8', xml_declaration=True)
    (run/'settings.before').write_bytes(original)
    os.environ['MAGISTER_GRANTS'] = str(run/'grants')
    proc = window = None
    replace(settings, original, seeded)
    try:
        with (run/'app.log').open('w') as log:
            proc = subprocess.Popen([str(exe)], cwd=exe.parent, stdout=log, stderr=log)
        for _ in range(450):
            require(proc.poll() is None, 'Spherify exited during startup')
            window = main_window(proc)
            if window:
                break
            time.sleep(.2)
        require(window, 'No unique Spherify window')
        hwnd = wt.HWND(window)
        user.ShowWindow(hwnd, 9)
        user.SetWindowPos(hwnd, None, 300, 250, 1456, 983, 0x0040)
        user.SetForegroundWindow(hwnd)
        time.sleep(1.5)
        require(user.GetForegroundWindow() == window and user.GetDpiForWindow(hwnd) == 96,
                'Expected a foreground 100% scale window')
        if settings.read_bytes() == seeded:
            replace(settings, seeded, original)
        print('Test PID', proc.pid, 'window', window, flush=True)
        cli('grant', '--app', ALIAS, '--pid', str(proc.pid), '--window', str(window),
            '--pointer', '--output', str(run/'frames'), '--ttl', '750',
            *(['--record'] if record else []))
        try:
            yield
        finally:
            print(cli('revoke', '--app', ALIAS))
    finally:
        close_sent = forced = False
        started = time.monotonic()
        if proc and proc.poll() is None:
            if window and main_window(proc) == window:
                close_sent = bool(user.PostMessageW(wt.HWND(window), 0x10, 0, 0))
            try:
                proc.wait(timeout=12)
            except subprocess.TimeoutExpired:
                forced = True
                proc.terminate()
                proc.wait(timeout=10)
        elapsed = round((time.monotonic()-started)*1000)
        current = settings.read_bytes()
        if current != original:
            recent = ET.fromstring(current).find("./VALUE[@name='recentProjects']")
            require(current == seeded or str(copy) in recent.get('val', ''),
                    'External change to settings, keeping the current file')
            replace(settings, current, original)
        restored = settings.read_bytes() == original
        if proc:
            shutdown = dict(pid=proc.pid, closeSent=close_sent, forced=forced,
                            exitCode=proc.returncode, elapsedMs=elapsed, settingsRestored=restored)
            (run/'shutdown.json').write_text(json.dumps(shutdown, indent=2))
            print('Shutdown', shutdown, flush=True)
    # Check only after cleanup so an earlier scenario failure keeps its traceback.
    require(close_sent and not forced and proc.returncode == 0 and restored,
            f'Spherify did not shut down cleanly: {shutdown}')


class WindowsPerformance(Performance):
    # HWND includes the resize frame and caption. The Windows inspector
    # also leaves 56 fewer pixels for the perspective viewport.
    perspective_x = 924

    def frame(self, name):
        with Image.open(self.run/'frames'/(name+'.png')) as im:
            require(im.size == (1456, 983), 'Unexpected Win32 window size')
            return im.crop((8, 23, 1448, 975)).convert('RGB')

    def snapshot(self):
        began = time.monotonic()
        snap = self.client.call('snapshot', session=self.session, refresh=True)
        self.refresh_ms.append(round((time.monotonic()-began)*1000, 3))
        require(len(snap['spaces']) == 1 and (snap['spaces'][0]['width'],
                snap['spaces'][0]['height']) == (1456, 983), 'Unexpected window geometry')
        for node in walk(snap['root']):
            if 'box' in node:
                node['box'][0] -= 8
                node['box'][1] -= 23
        return snap

    def steps(self, *steps):
        commands = []
        for step in steps:
            cmd = dict(step)
            if cmd['op'] == 'wait' and cmd['target'].get('name') in (TRANSPORT, 'Spherify — '+SONG):
                cmd['timeoutMs'] = 100000  # Allow time for lossless stem decoding.
            for key in ('point', 'to'):
                if key in cmd:
                    x, y = cmd[key]
                    cmd[key] = [x+8, y+23]
            commands.append(cmd)
        return super().steps(*commands)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exe', type=Path)
    parser.add_argument('project', type=Path)
    parser.add_argument('--one-rotation', action='store_true', help='Finish after one 10-second drag in Small Room')
    parser.add_argument('--record', action='store_true', help='Capture silent window video')
    args = parser.parse_args()
    require(args.exe.name.lower() == 'spherify.exe' and args.exe.is_file(), 'Expected Spherify.exe')
    require(args.project.name == SONG+'.spherify' and args.project.is_dir(), 'Expected the song bundle')
    require(Path(os.environ['MAGISTER_WINDOWS_CAPTURE_DLL']).is_file(), 'Missing capture bridge')
    user.SetProcessDpiAwarenessContext(ct.c_void_p(-4))
    ct.windll.kernel32.SetThreadExecutionState(0x80000003)
    os.environ.update(MAGISTER_WINDOWS_UIA_CLICK='1', MAGISTER_WINDOWS_PARENT_DRAG='1',
                      MAGISTER_WATCHDOG='visual')
    os.environ.pop('MAGISTER_NATIVE_CONTROLS', None)
    run = Path(tempfile.mkdtemp(prefix='orbit-', dir=os.environ['AGENT_BUILD_DIR'])).resolve()
    print(run, flush=True)
    with launch(args.exe.resolve(), args.project, run, args.record):
        client = Client()
        try:
            tour = WindowsPerformance(run, client)
            tour.prepare()
            time.sleep(3)
            if not args.record:
                tour.perform(args.one_rotation)
                return
            os.environ['MAGISTER_WATCHDOG'] = 'off'
            recorder = Client()
            try:
                sid = recorder.call('open', app=ALIAS)['session']
                recorder.call('record_start', session=sid, name='Performance.mp4', fps=4)
                tour.perform(args.one_rotation)
                movie = recorder.call('record_stop', session=sid)
                (run/'movie.json').write_text(json.dumps(movie, indent=2))
                print(movie)
            finally:
                recorder.stop()
        finally:
            client.stop()


if __name__ == '__main__':
    main()
