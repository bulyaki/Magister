"""Exercise opt-in live grants on the demo as an ordinary third-party process.

Only the test driver reads the fixture metadata. Neither the CLI nor MCP
server receives a fixture path, legacy PID binding or SDK endpoint hint.
Run from the checkout with the vision interpreter and MAGISTER_BIN set.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from tempfile import TemporaryDirectory

from client import Client
from exercise import exe, fixture, locate, replay, transition

APP = 'TestDesk'
SOURCE = dict(darwin='ax', win32='uia', linux='atspi')[sys.platform]


def cli(*args, denied=False):
    p = subprocess.run([exe, *args], capture_output=True, timeout=25)
    if denied:
        assert p.returncode and not p.stdout, (args[0], p.returncode)
        return json.loads(p.stderr)['error']
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


def refused(c, code, tool, **args):
    reply = c.request('tools/call', dict(name='magister_'+tool, arguments=args))
    assert reply.get('isError'), (tool, 'unexpected access')
    assert reply['structuredContent']['error'] == code, reply['structuredContent']


def inspect(mode, base, grant, c):
    refused(c, 'TARGET_NOT_GRANTED', 'open', app='Unapproved')
    status = c.call('open', app=APP)
    assert status['grant'] == grant
    sid = status['session']
    before = c.call('snapshot', session=sid)
    assert not locate(before, 'Project JSON')
    export, = locate(before, 'Export')
    assert before['capabilities']['capture'] == (mode == 'capture')
    assert not any(before['capabilities'][k] for k in ('semantic', 'pointer', 'keyboard', 'record'))
    # Seeing pixels or supplying a publisher does not grant input or export.
    refused(c, 'CAPABILITY_DENIED', 'act', session=sid, rev=before['rev'],
            step=dict(op='move', point=[10, 10]))
    refused(c, 'CAPABILITY_DENIED', 'screenshot', session=sid, name='private.png')
    refused(c, 'CAPABILITY_DENIED', 'record_start', session=sid, name='private.mp4')
    source = dict(native=SOURCE, capture='ocr', sdk='sdk')[mode]
    assert source in export['sources'], export['sources']
    if mode == 'sdk':
        assert export['key'] == 'file.export'
        assert c.call('find', session=sid, selector={'key': 'file.export'})['matches'][0]['id'] == export['id']
        redacted, = [n for n in replay.index(before)[0].values()
                     if n['sensitive'] and 'sdk' in n['sources']]
        assert not {'name', 'key', 'value'}.intersection(redacted)
        assert 'Private demo' not in json.dumps(before) and 'private.demo' not in json.dumps(before)

    transition(base)
    after = c.call('snapshot', session=sid, refresh=True)
    project, = locate(after, 'Project JSON')
    assert source in project['sources']
    assert locate(after, 'Export')[0]['id'] == export['id']
    changes = c.call('changes', session=sid, cached=True, **{'from': before['rev']})
    assert changes['kind'] == 'changes'
    restored = before
    for delta in changes['deltas']:
        restored = replay.apply(restored, delta)
    assert restored == after
    if mode == 'sdk':
        assert 'Private demo' not in json.dumps(changes)
        assert locate(after, 'Export')[0]['expanded']

    assert cli('revoke', '--app', APP)['revoked']
    # The first post-revocation request must itself be denied, even if it
    # could be answered entirely from cached state.
    tool, args = dict(native=('find', {'selector': {'name': 'Export'}}),
                      capture=('changes', {'from': before['rev'], 'cached': True}),
                      sdk=('snapshot', {'subtree': export['id']}))[mode]
    refused(c, 'GRANT_REVOKED', tool, session=sid, **args)
    refused(c, 'SESSION_CLOSED', 'status', session=sid)
    assert cli('snapshot', '--app', APP, denied=True) == 'TARGET_NOT_GRANTED'
    print(mode, source, 'stable identity, exact delta and revocation passed', flush=True)


def run(mode):
    if mode not in ('native', 'capture', 'sdk'):
        raise ValueError(mode)
    with TemporaryDirectory() as work:
        directory = Path(work).resolve()
        os.environ['MAGISTER_GRANTS'] = str(directory/'grants')
        endpoint = str(directory/'publisher')
        if mode == 'sdk':
            os.environ['MAGISTER_DEMO_SDK'] = endpoint
        with fixture('canvas' if mode == 'capture' else mode) as base:
            for key in ('MAGISTER_APP', 'MAGISTER_PID', 'MAGISTER_FIXTURE', 'MAGISTER_DEMO_SDK'):
                os.environ.pop(key, None)
            info = json.loads((base/'surface.json').read_bytes())
            args = ['grant', '--app', APP, '--pid', str(info['pid'])]
            if mode == 'sdk':
                reason = cli('grant', '--app', APP, '--pid', str(os.getpid()), '--sdk', endpoint, denied=True)
                assert reason == 'PUBLISHER_CHANGED', reason
                print('Different publisher PID rejected', reason, flush=True)
                args += ['--sdk', endpoint]
            elif mode == 'capture':
                assert info['handle'], 'The test requires a window handle'
                args += ['--window', str(info['handle'])]
            grant = cli(*args)
            assert grant['app'] == APP and grant['pid'] == info['pid']
            assert grant['capture'] == (mode == 'capture') and grant['sdk'] == (mode == 'sdk')
            assert cli('grants')['grants'] == [dict(grant, status='active')]
            c = Client()
            try:
                inspect(mode, base, grant, c)
                if mode == 'capture':
                    # A mask covers Export only. The second caption must
                    # still be recognised in the newly granted surface.
                    width = info['size'][0]
                    masked = cli(*args, '--mask', f"0,0,{width},{round(104*info['scale'])}")
                    assert masked['maskCount'] == 1
                    tree = cli('snapshot', '--app', APP)
                    assert tree['capabilities']['capture'] and not locate(tree, 'Export')
                    item, = locate(tree, 'Project JSON')
                    assert 'ocr' in item['sources']
                    assert cli('revoke', '--app', APP)['revoked']
                    print('Selective pixel mask passed', flush=True)
                if mode == 'native':
                    cli(*args)
                    status = c.call('open', app=APP)
                    cli('revoke', '--app', APP)
                    cli(*args)
                    # A new grant under the same alias must never revive
                    # a session that belonged to the revoked grant.
                    refused(c, 'GRANT_REVOKED', 'status', session=status['session'])
                    refused(c, 'SESSION_CLOSED', 'snapshot', session=status['session'])
                    cli('revoke', '--app', APP)
                    print('Alias replacement invalidated the old session', flush=True)
                assert cli('grants')['grants'] == []
            finally:
                c.stop()


def applications():
    """Read newly launched, unmodified programs with no legacy PID binding."""
    from verify_live import disposable, APP_CONTROLS, check_controls
    for key in ('MAGISTER_APP', 'MAGISTER_PID', 'MAGISTER_FIXTURE', 'MAGISTER_DEMO_SDK'):
        os.environ.pop(key, None)
    with TemporaryDirectory() as work:
        os.environ['MAGISTER_GRANTS'] = str(Path(work).resolve()/'grants')
        for extra in (False, True):
            with disposable(extra) as (pid, name, source):
                time.sleep(1.6)
                grant = cli('grant', '--app', APP, '--pid', str(pid))
                c = Client()
                try:
                    status = c.call('open', app=APP)
                    assert status['grant'] == grant and not grant['capture'] and not grant['sdk']
                    sid = status['session']
                    before = c.call('snapshot', session=sid)
                    after = c.call('snapshot', session=sid, refresh=True)
                    assert not after['capabilities']['capture']
                    check_controls(name, source, before, after, APP_CONTROLS[name])
                    assert cli('revoke', '--app', APP)['revoked']
                    refused(c, 'GRANT_REVOKED', 'status', session=sid)
                finally:
                    c.stop()


if __name__ == '__main__':
    for case in sys.argv[1:] or ['native', 'capture', 'sdk']:
        if case == 'applications':
            applications()
        else:
            run(case)
