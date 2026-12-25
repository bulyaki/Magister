"""Time one changed control on a granted, 1,000-control SDK surface."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root/'sdk/python'), str(root/'scripts')]
from magister_sdk import Publisher
from client import Client
from verify_granted import cli


def measure(pub, endpoint):
    pub.seed([1000, 1000], [
        dict(key=f'f{i}', name=f'Field {i}', role='button',
             box=[i % 25 * 40, i // 25 * 25, 40, 25]) for i in range(1000)])
    cli('grant', '--app', 'Bench', '--pid', str(os.getpid()), '--sdk', str(endpoint))
    c = Client()
    try:
        status = c.call('open', app='Bench')
        opening = c.elapsed
        sid, rev = status['session'], status['rev']
        edits, reads = [], []
        for i in range(50):
            label = f'Renamed {i}'
            start = time.perf_counter_ns()
            pub.update('f500', name=label)
            edits.append((time.perf_counter_ns()-start)/1e6)
            result = c.call('changes', session=sid, **{'from': rev})
            reads.append(c.elapsed)
            assert result['kind'] == 'changes' and len(result['deltas']) == 1
            assert json.dumps(label) in json.dumps(result['deltas'][0])
            rev += 1
        assert c.call('status', session=sid)['rev'] == rev
        def times(values):
            return dict(zip(('p50', 'p95', 'max'), (round(sorted(values)[i], 3) for i in (24, 47, 49))))
        print(json.dumps(dict(openMs=round(opening, 3), publishMs=times(edits), changesMs=times(reads))))
    finally:
        c.stop()


if __name__ == '__main__':
    with TemporaryDirectory() as tmp:
        private = Path(tmp).resolve()
        os.environ['MAGISTER_GRANTS'] = str(private/'grants')
        endpoint = private/'bench'
        with Publisher(endpoint) as surface:
            measure(surface, endpoint)
