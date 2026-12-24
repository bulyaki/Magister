"""Local measurements. MCP timer ends at the last byte, before client JSON parsing."""
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from client import Client
from exercise import fixture, transition, exe

out = Path(os.getenv('MAGISTER_SAMPLES','samples'))/sys.platform
out.mkdir(exist_ok=True, parents=True)
results = {}
now = time.perf_counter_ns


def record(name, values, size=None):
    ordered = sorted(values)
    result = dict(n=len(values), bytes=size)
    for q in [50,95,99]:
        result['p'+str(q)] = round(ordered[math.ceil(q*len(values)/100)-1], 5)
    results[name] = result
    print(name, result, flush=True)
    (out/'bench.json').write_text(json.dumps(results, indent=2)+'\n')


def trials(name, count, func):
    times = []
    for _ in range(count):
        start = now()
        size = func()
        times.append((now()-start)/1e6)
    record(name, times, size)


def mcp():
    with fixture('sdk') as base:
        # A synthetic publisher workload, never a detection or a visible-widget count.
        path = base/'surface.json'
        seed = json.loads(path.read_bytes())
        seed['items'] = [dict(key=f'b{i}',name=f'Item {i}',role='button',enabled=True,
                              visible=True,box=[i%50*10,i//50*10,8,8]) for i in range(1000)]
        path.write_text(json.dumps(seed))
        c = Client()
        try:
            sid = c.call('open', app='StudioDemo')['session']
            args = dict(session=sid)
            tree = c.call('snapshot', **args)
            assert len(tree['root']['children'][0]['children']) == 1000
            seed['items'][0]['enabled'] = False
            seed['sequence'] += 1
            path.write_text(json.dumps(seed))
            changes = c.call('changes', **args, **{'from':1})
            assert len(changes['deltas'][0]['ops'])==1
            for tool, extra in [('snapshot',{}),('changes',{'from':1,'cached':True})]:
                values = []
                for i in range(1012):
                    v = c.call(tool, **args, **extra)
                    if i >= 12:
                        values.append(c.elapsed)
                record('cached_'+tool,values,c.size)
                results['cached_'+tool]['payload'] = len(json.dumps(v,separators=(',',':')).encode())
            c.call('close', **args)
        finally:
            c.stop()


def images():
    path = out/'independent.png'
    assert path.is_file()

    def cold():
        data = subprocess.check_output([exe,'inspect-image',path])
        assert b'Render Preview' in data
        return len(data)
    trials('cold_png_cli',30,cold)
    sys.path.insert(0, 'platform')
    import vision
    engine = vision.Engine()
    im = vision.load(path)
    split = {}
    for i in range(105):
        nodes, times = engine.inspect(im)
        assert any(n.get('name')=='Render Preview' for n in nodes)
        if i >= 5:
            for k,v in times.items():
                split.setdefault(k,[]).append(v)
    for k,v in split.items():
        record('warm_1080p_'+k,v)


def live(mode):
    with fixture(mode) as base:
        def cold():
            data = subprocess.check_output([exe,'snapshot','--app','StudioDemo'])
            assert b'Export' in data
            if mode in ('canvas', 'complex'):
                assert b'"capture":true' in data and b'"ocr"' in data and b'fixture_offscreen_render' not in data
            if mode == 'complex':
                assert b'Validate' in data and b'flat_panels' not in data and b'geometry_only' not in data
            return len(data)
        trials('cold_'+mode+'_cli',30,cold)
        c = Client()
        try:
            status = c.call('open',app='StudioDemo')
            if mode == 'complex':
                assert status['timingsMs']['detection'] > 0
                assert not {'flat_panels', 'geometry_only'}.intersection(status['issues'])
            sid = status['session']
            totals = []
            phases = {}
            for i in range(105):
                tree = c.call('snapshot',session=sid,refresh=True)
                if i>=5:
                    totals.append(c.elapsed)
                    size = c.size
                times = c.call('status',session=sid)['timingsMs'] or {}
                if i>=5:
                    for k,v in times.items():
                        phases.setdefault(k,[]).append(v)
            record('fresh_'+mode,totals,size)
            for k,v in phases.items():
                if any(v):
                    record(mode+'_'+k,v)
            transition(base)
            changes = c.call('changes', session=sid, **{'from':1})
            assert changes['kind']=='changes'
            record(mode+'_edit_after_settle',[c.elapsed],c.size)
            c.call('close',session=sid)
        finally:
            c.stop()


if __name__ == '__main__':
    for name in sys.argv[1:]:
        if name == 'cache':
            mcp()
        elif name == 'images':
            images()
        else:
            live(name)
