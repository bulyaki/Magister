"""Local measurements. MCP timer ends at the last byte, before client JSON parsing."""
import argparse
from contextlib import contextmanager
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from client import Client
from exercise import fixture, transition, exe, locate

out = Path(os.getenv('MAGISTER_SAMPLES','samples'))/sys.platform
out.mkdir(exist_ok=True, parents=True)
results = {}
now = time.perf_counter_ns


def record(name, values, size=None):
    ordered = sorted(values)
    result = dict(n=len(values), bytes=size)
    for q in [50,95,99]:
        result['p'+str(q)] = round(ordered[math.ceil(q*len(values)/100)-1], 5)
    if name.startswith('cold_'):
        result.update(maxMs=round(ordered[-1], 5), atOrAbove500ms=sum(t >= 500 for t in values))
    results[name] = result
    print(name, result, flush=True)
    (out/'bench.json').write_text(json.dumps(results, indent=2)+'\n')


def cpu_pressure():
    """Linux PSI counts microseconds with at least one runnable task waiting."""
    try:
        with open('/proc/pressure/cpu') as stream:
            for line in stream:
                if line.startswith('some '):
                    return int(line.split('total=', 1)[1])
    except (OSError, ValueError, IndexError):
        return None


def trials(name, count, func):
    times = []
    samples = []
    if sys.platform == 'linux':
        import resource
    for _ in range(count):
        if sys.platform == 'linux':
            before = resource.getrusage(resource.RUSAGE_CHILDREN)
            pressure = cpu_pressure()
            utc = time.time_ns()
        start = now()
        size = func()
        times.append((now()-start)/1e6)
        if sys.platform == 'linux':
            # Only the CLI and the worker it reaps exit here. The fixture
            # and CPU competitors stay alive until after this batch.
            after = resource.getrusage(resource.RUSAGE_CHILDREN)
            end_pressure = cpu_pressure()
            # UTC aligns with host traces. Only monotonic time measures the
            # request. PSI is guest-wide and may be unavailable on some kernels.
            waiting = None
            if pressure is not None and end_pressure is not None and end_pressure >= pressure:
                waiting = (end_pressure-pressure)/1000
            samples.append(dict(startUnixNs=utc, wallMs=times[-1], guestCpuPressureMs=waiting,
                                userMs=round(1000*(after.ru_utime-before.ru_utime), 5),
                                systemMs=round(1000*(after.ru_stime-before.ru_stime), 5),
                                involuntarySwitches=after.ru_nivcsw-before.ru_nivcsw,
                                majorFaults=after.ru_majflt-before.ru_majflt))
    record(name, times, size)
    if samples:
        (out/(name+'.json')).write_text(json.dumps(samples, indent=2)+'\n')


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
            if mode in ('canvas', 'complex', 'large'):
                assert b'"capture":true' in data and b'"ocr"' in data and b'fixture_offscreen_render' not in data
            if mode in ('complex', 'large'):
                assert b'Validate' in data and b'flat_panels' not in data and b'geometry_only' not in data
            if mode == 'large':
                assert b'Archive' in data and b'Library' in data and b'Save' in data
            return len(data)
        trials('cold_'+mode+'_cli',30,cold)
        c = Client()
        try:
            status = c.call('open',app='StudioDemo')
            if mode in ('complex', 'large'):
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
                assert tree['rev'] == 1
                times = c.call('status',session=sid)['timingsMs'] or {}
                if i>=5:
                    for k,v in times.items():
                        phases.setdefault(k,[]).append(v)
            record('fresh_'+mode,totals,size)
            for k,v in phases.items():
                if any(v):
                    record(mode+'_'+k,v)
            edits = []
            for i in range(10 if mode in ('complex', 'large') else 1):
                opened = i % 2 == 0
                transition(base, opened)
                changes = c.call('changes', session=sid, **{'from':i+1})
                edits.append(c.elapsed)
                size = c.size
                assert changes['kind'] == 'changes'
                tree = c.call('snapshot', session=sid)
                assert tree['rev'] == i+2 and bool(locate(tree, 'Project JSON')) == opened
                if mode in ('complex', 'large'):
                    assert c.call('status', session=sid)['timingsMs']['detection'] > 0
            record(mode+'_edit_after_settle', edits, size)
            c.call('close',session=sid)
        finally:
            c.stop()


@contextmanager
def contention(count):
    """Run bounded, single-threaded CPU competitors only for this measurement."""
    workers = []
    try:
        for _ in range(count):
            workers.append(subprocess.Popen([sys.executable, '-c',
                'import math,time; end=time.monotonic()+300\n'
                'while time.monotonic()<end: math.factorial(8000)']))
        if workers:
            time.sleep(.5)
            print('CPU competitors', count, 'logical CPUs', os.cpu_count(), flush=True)
        yield
        assert all(p.poll() is None for p in workers), 'load ended early'
    finally:
        for p in workers:
            if p.poll() is None:
                p.terminate()
            p.wait()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--load', type=int, choices=range(9), default=0)
    parser.add_argument('modes', nargs='+')
    args = parser.parse_args()
    with contention(args.load):
        for name in args.modes:
            if name == 'cache':
                mcp()
            elif name == 'images':
                images()
            else:
                live(name)
