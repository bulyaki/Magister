"""Focused publisher lifecycle checks. Run with Python 3.13+ from this checkout."""
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root/'sdk/python'), str(root/'platform')]
from magister_sdk import Publisher
from publisher import Client, pin


def denied(code, f, *args):
    try:
        f(*args)
    except (ValueError, RuntimeError) as exc:
        assert str(exc) == code, (code, exc)
    else:
        raise AssertionError(f'{code} expected')


def check(directory):
    pid = os.getpid()
    size = [300, 200]
    item = dict(key='file.export', role='button', name='Export', box=[5, 10, 80, 24])
    private = dict(key='private', role='group', sensitive=True, children=[
        dict(key='private.child', role='text', name='Sensitive caption', value='Sensitive value')])
    with Publisher(directory) as pub:
        denied('PUBLISHER_CHANGED', pin, directory, pid+1)
        identity = pin(directory, pid)
        client = Client(directory, pid, identity)
        denied('PUBLISHER_STALE', client.read)
        base = pub.seed(size, [item, private])
        item['name'] = 'Changed by caller'
        before = client.read()
        assert before['children'][0]['name'] == 'Export'
        assert 'private' not in str(before) and 'Sensitive' not in str(before)
        assert before['children'][1]['children'][0]['sensitive']
        before['children'][0]['box'][0] = 300
        before['children'][0].clear()
        denied('PUBLISHER_INVALID', pub.patch, base,
               [dict(key='file.export', name='Wrong'), dict(key='missing', name='Invalid')])
        denied('PUBLISHER_INVALID', pub.patch, base,
               [dict(key='file.export', name=['invalid']), dict(key='file.export', name='Valid')])
        denied('PUBLISHER_INVALID', pub.seed, size, [item, item])
        denied('PUBLISHER_INVALID', pub.seed, size, [dict(item, box=[0, 0, 301, 200])])
        denied('PUBLISHER_INVALID', pub.seed, size, [dict(item, sources=['system'])])
        denied('PUBLISHER_INVALID', pub.seed, size, [dict(item, sensitive='false')])
        assert client.read()['children'][0]['name'] == 'Export'
        assert client.read()['sequence'] == base
        second = Client(directory, pid, identity)
        assert second.read()['sequence'] == base
        pub.patch(base, [dict(key='file.export', name='Save', enabled=False)])
        denied('PUBLISHER_BASE_MISMATCH', pub.patch, base, [dict(key='file.export', name='Old')])
        patched = client.read()
        assert patched['sequence'] == base+1
        assert patched['children'][0]['name'] == 'Save'
        assert patched['children'][0]['box'][0] == 5
        pub.update('file.export', name='Save as')
        latest = second.read()  # Missed a patch. Must get a full seed.
        assert latest == client.read() and latest['children'][0]['name'] == 'Save as'
        pub.seed(size, [])
        denied('PUBLISHER_INVALID', pub.seed, size, [item])
        assert not client.read()['children']
        pub.heartbeat()
        assert client.check()
    denied('PUBLISHER_UNAVAILABLE', client.check)
    with Publisher(directory, ttl=.25) as replacement:
        replacement.seed(size, [item])
        denied('PUBLISHER_CHANGED', client.read)
        active = Client(directory, pid, pin(directory, pid))
        assert active.check()
        time.sleep(.3)
        denied('PUBLISHER_STALE', active.check)
        denied('PUBLISHER_STALE', active.read)
        denied('PUBLISHER_STALE', replacement.heartbeat)
        replacement.seed(size, [item])
        assert active.read()['sequence'] == 2


if __name__ == '__main__':
    with TemporaryDirectory() as workspace:
        check(Path(workspace)/'publisher')
    print('Publisher identity, atomic edits, skipped update, redaction, expiry and close passed')
