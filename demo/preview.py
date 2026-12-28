"""Try the local SDK and the real MCP server without touching a desktop."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'sdk/python'), str(ROOT/'scripts')]
from magister_sdk import Publisher
from client import Client


def nodes(node):
    yield node
    for child in node.get('children', []):
        yield from nodes(child)


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def show(label, value):
    encoded = json.dumps(value, ensure_ascii=False, separators=(',', ':'))
    print(f'\n{label}  ({len(encoded.encode())} bytes of compact JSON)')
    print(json.dumps(value, indent=2))


def run(directory):
    app = 'Dispatch'
    endpoint = directory/'surface'
    os.environ.update(MAGISTER_GRANTS=str(directory/'grants'), MAGISTER_PYTHON=sys.executable,
                      MAGISTER_WATCHDOG='off')
    exe = os.environ['MAGISTER_BIN']

    def cli(*args):
        return json.loads(subprocess.check_output([exe, *args], timeout=15))

    with Publisher(endpoint, ttl=60) as ui:
        sequence = ui.seed([480, 240], [
            dict(key='job', role='group', name='Monthly report', children=[
                dict(key='format', role='text', name='PDF', visible=True),
                dict(key='export', role='button', name='Export', enabled=True,
                     visible=True, box=[24, 140, 120, 44]),
                dict(key='status', role='text', name='Ready', visible=True)
            ])
        ])
        cli('grant', '--app', app, '--pid', str(os.getpid()), '--sdk', str(endpoint), '--ttl', '60')
        try:
            client = Client()
            try:
                session = client.call('open', app=app)['session']

                def call(tool, **kwargs):
                    return client.call(tool, session=session, **kwargs)

                before = call('snapshot')
                check(not any(before['capabilities'][k] for k in ('pointer', 'keyboard', 'capture', 'record')),
                      'Unexpected desktop access')
                show('1 / Read the published window', before)
                match, = call('find', selector={'key': 'export'})['matches']
                button, = (n for n in nodes(before['root']) if n['id'] == match['id'])
                check(button['name'] == 'Export' and button['enabled'], 'Export is missing')
                show('2 / Find the Export button', button)
                # The sample application changes its own state. The SDK is read-only.
                ui.patch(sequence, [dict(key='export', enabled=False), dict(key='status', name='Exporting')])
                delta = call('changes', **{'from': before['rev']})
                check(delta['kind'] == 'changes' and delta['deltas'], 'Expected an incremental edit')
                show('3 / The sample starts an export. Read only the changes', delta)
                after = call('snapshot')
                by_key = {n.get('key'): n for n in nodes(after['root'])}
                check(by_key['export']['id'] == button['id'] and by_key['export']['enabled'] is False
                      and by_key['status']['name'] == 'Exporting', 'Update did not reach the agent')
                call('close')
            finally:
                client.stop()
        finally:
            cli('revoke', '--app', app)
        check(not cli('grants')['grants'], 'Temporary access remains')
    print('\nPASS  Same button ID, now disabled. Status changed to Exporting. Access revoked.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bin', type=Path, default=ROOT/('magister.exe' if os.name == 'nt' else 'magister'))
    args = parser.parse_args()
    os.environ['MAGISTER_BIN'] = str(args.bin.resolve(strict=True))
    with TemporaryDirectory() as tmp:
        run(Path(tmp).resolve())
