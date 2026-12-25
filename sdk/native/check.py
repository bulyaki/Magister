"""Run from the checkout with MAGISTER_BIN pointing at the inspector."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/'scripts'))
from client import Client
from exercise import locate, replay
from verify_granted import cli, refused


def check(app, endpoint):
    assert app.stdout.readline().strip() == b'ready', app.poll()
    alias = 'NativePublisher'
    args = ('grant', '--app', alias, '--pid', str(app.pid), '--sdk', str(endpoint))
    grant = cli(*args)
    assert grant['sdk'] and not grant['capture']
    c = Client()
    try:
        sid = c.call('open', app=alias)['session']
        first = c.call('snapshot', session=sid)
        item, = locate(first, 'Export')
        assert item['sources'] == ['sdk'] and item['key'] == 'file.export'
        assert 'Private caption' not in json.dumps(first)
        # Use LF even if the embedded interpreter switches the Windows CRT
        # stream to binary mode.
        app.stdin.write(b'edit\n')
        app.stdin.flush()
        assert app.stdout.readline().strip() == b'updated', app.poll()
        after = c.call('snapshot', session=sid, refresh=True)
        edited, = locate(after, 'Save copy')
        assert edited['id'] == item['id'] and not locate(after, 'Export')
        changes = c.call('changes', session=sid, cached=True, **{'from': first['rev']})
        assert changes['kind'] == 'changes' and 'Private caption' not in json.dumps(changes)
        for delta in changes['deltas']:
            first = replay.apply(first, delta)
        assert first == after

        assert cli('revoke', '--app', alias)['revoked']
        refused(c, 'GRANT_REVOKED', 'snapshot', session=sid)
        refused(c, 'SESSION_CLOSED', 'status', session=sid)
        cli(*args)
        sid = c.call('open', app=alias)['session']
        app.stdin.write(b'close\n')
        app.stdin.flush()
        assert app.wait(timeout=10) == 0
        assert not (endpoint/'access'/'publisher.key').exists()
        refused(c, 'TARGET_GONE', 'status', session=sid)
        refused(c, 'SESSION_CLOSED', 'snapshot', session=sid)
    finally:
        c.stop()


if __name__ == '__main__':
    with TemporaryDirectory() as tmp:
        path = Path(tmp).resolve()
        endpoint = path/'publisher'
        os.environ['MAGISTER_GRANTS'] = str(path/'grants')
        with subprocess.Popen([sys.argv[1], str(endpoint)], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE) as app:
            try:
                check(app, endpoint)
            finally:
                if app.poll() is None:
                    app.terminate()
    print('C++ publisher, MCP patch replay, redaction, revocation and process exit passed')
