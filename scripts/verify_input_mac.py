"""Interactive Mac smoke. Only the newly launched local fixture receives events."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from client import Client
from verify_granted import cli, refused


def verify_watchdog(call, exercise):
    # Cover an unrelated part of the test window without activating it.

    def until(predicate):
        deadline = time.monotonic()+8
        while time.monotonic() < deadline:
            status = call('status')['watchdog']
            if predicate(status):
                return status
            time.sleep(.12)
        raise AssertionError(status)

    until(lambda s: s.get('warning') and s.get('state') == 'clear')
    exercise(dict(op='type', text='!'))
    covered = until(lambda s: s.get('state') == 'covered' and s.get('overlaps'))
    assert any(w >= 100 and h >= 40 for _, _, w, h in covered['overlaps'])
    clear = until(lambda s: s.get('state') == 'clear')
    assert clear['alerts'] >= 2 and clear['checks'] > covered['checks']
    print('Parallel OCR warning, covering panel and recovery verified')


def check(directory, app):
    for _ in range(150):
        if (directory/'ready.json').exists():
            break
        assert app.poll() is None
        time.sleep(.05)
    info = json.loads((directory/'ready.json').read_text())
    assert info['pid'] == app.pid
    time.sleep(.6)
    output = directory/'media'
    alias = 'InputTest'
    os.environ['MAGISTER_GRANTS'] = str(directory/'private')
    args = ['grant', '--app', alias, '--pid', str(app.pid), '--window', str(info['window'])]
    cli(*args, '--pointer', '--keyboard', '--output', str(output), '--record')
    os.environ['MAGISTER_WATCHDOG'] = 'visual'
    c = Client()
    try:
        sid = c.call('open', app=alias)['session']
        def call(tool, **params):
            return c.call(tool, session=sid, **params)
        def exercise(*steps):
            rev = call('snapshot', refresh=True)['rev']
            result = call('run_scenario', rev=rev, steps=steps)
            assert result['completed'] == len(steps)
        def wait(label):
            return dict(op='wait', target=dict(name=label), timeoutMs=1600)
        point = info['point']
        refused(c, 'STALE_REVISION', 'act', session=sid, rev=0, step=dict(op='click', point=point))
        refused(c, 'OUT_OF_BOUNDS', 'run_scenario', session=sid, rev=1, steps=[
            dict(op='click', target=dict(name='Reveal')), dict(op='move', point=[90000, 80000])])
        assert len(call('find', selector=dict(name='Reveal'))['matches']) == 1
        exercise(dict(op='click', target=dict(name='Reveal', role='button')), wait('Visible'))
        print('Button verified')
        exercise(dict(op='drag', point=point, to=[point[0]+48, point[1]], durationMs=250), wait('Dragged'))
        print('Drag verified')
        exercise(dict(op='type', text='Cafe'), wait('Cafe'), dict(op='key', key='escape'), wait('Escape'))
        print('Typing and Escape verified')
        exercise(dict(op='type', text=' Warning'), wait('Cafe Warning'))
        verify_watchdog(call, exercise)
        exercise(dict(op='scroll', point=point, delta=2), wait('Scrolled'))
        print('Scroll verified')
        call('screenshot', name='result.png')
        refused(c, 'OUTPUT_EXISTS', 'screenshot', session=sid, name='result.png')
        call('record_start', name='abort.mp4')
        assert call('status')['recording']
        refused(c, 'ASSERTION_FAILED', 'run_scenario', session=sid,
                rev=call('snapshot', refresh=True)['rev'],
                steps=[dict(op='assert', target=dict(name='Absent'))])
        assert not call('status')['recording']
        assert [file.name for file in output.iterdir()] == ['result.png']
        print('Preflight, stale revision, overwrite and recording abort verified')
    finally:
        c.stop()
        cli('revoke', '--app', alias)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp:
        with subprocess.Popen([sys.executable, 'demo/input_mac.py', tmp]) as app:
            try:
                check(Path(tmp).resolve(), app)
            finally:
                if app.poll() is None:
                    app.terminate()
