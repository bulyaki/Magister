"""Launch only dedicated fixtures and verify observed transitions with the kit replayer."""
import contextlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from client import Client
sys.path.insert(0, 'docs/reference/v0.1')
import replay

exe = os.getenv('MAGISTER_BIN', 'magister')


@contextlib.contextmanager
def fixture(mode):
    with tempfile.TemporaryDirectory() as folder:
        base = Path(folder)
        os.environ['MAGISTER_FIXTURE'] = folder
        p = subprocess.Popen([sys.executable, 'demo/studio.py', mode])
        try:
            # The first GTK app on a fresh runner can block on activation of
            # the accessibility bus. This wait precedes all inspection timers.
            deadline = time.monotonic()+20
            while not (base/'surface.json').is_file():
                if p.poll() is not None:
                    raise RuntimeError(f'StudioDemo {mode} exited during startup ({p.returncode})')
                if time.monotonic() >= deadline:
                    raise TimeoutError(f'StudioDemo {mode} did not publish its window within 20 s')
                time.sleep(.04)
            time.sleep(.25)
            yield base
        finally:
            (base/'stop').touch()
            try:
                p.wait(timeout=3)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()


def transition(base, opened=True):
    sequence = json.loads((base/'surface.json').read_bytes())['sequence']
    if opened:
        (base/'open').touch()
    else:
        (base/'open').unlink()
    for attempt in range(100):
        try:
            current = json.loads((base/'surface.json').read_bytes())['sequence']
        except PermissionError:
            # Windows can deny an open while StudioDemo replaces the file.
            # Stay within the existing poll budget and surface persistent errors.
            if sys.platform != 'win32' or attempt == 99:
                raise
            time.sleep(.04)
            continue
        if current > sequence:
            time.sleep(.2)
            return
        time.sleep(.04)
    raise TimeoutError('studio did not change')


def locate(state, name):
    nodes, _ = replay.index(state)
    return [n for n in nodes.values() if n.get('name') == name]


def run(mode, dest):
    with fixture(mode) as base:
        c = Client()
        watcher = None
        try:
            opened = c.call('open', app='StudioDemo')
            sid = opened['session']
            def call(tool, **args):
                return c.call(tool, session=sid, **args)
            before = call('snapshot')
            assert len(locate(before, 'Export')) == 1 and not locate(before, 'Project JSON'), before
            old = locate(before, 'Export')[0]
            assert call('changes', **{'from':1})['kind'] == 'unchanged'
            assert call('find', selector={'name':'Export'})['matches'][0]['id'] == old['id']
            assert call('snapshot', subtree=old['id'])['root'] == old
            assert call('status')['rev'] == 1
            if mode in ('complex', 'large'):
                if os.getenv('MAGISTER_WAYLAND_CAPTURE') == 'isolated-sway':
                    scale = float(os.getenv('MAGISTER_TEST_SCALE', '1'))
                    width, height = (1200, 720) if mode == 'large' else (540, 290)
                    assert opened['transform']['scale'] == scale
                    assert opened['transform']['capture'] == 'portal'
                    assert before['spaces'][0]['width'] == round(width*scale)
                    assert before['spaces'][0]['height'] == round(height*scale)
                assert call('snapshot', refresh=True) == before
                costs = call('status')['timingsMs']
                assert costs['capture'] > 0 and costs['frameReuse'] > 0 and costs['detection'] == 0
            if mode == 'sdk':
                watcher = subprocess.Popen([exe,'watch','--app','StudioDemo','--count','2'], stdout=subprocess.PIPE)
                baseline = json.loads(watcher.stdout.readline())
                assert locate(baseline, 'Export')
            transition(base)
            change = call('changes', **{'from':1})
            after = call('snapshot')
            print(mode, 'sources',old['sources'], 'coverage',opened['coverage'],'issues',opened['issues'],
                  'ms',round(c.elapsed,3), 'change', change['kind'],flush=True)
            assert len(locate(after, 'Project JSON')) == 1, after
            if mode in ('complex', 'large'):
                expected = {'Export', 'Validate'}
                if mode == 'large':
                    expected.update('Import Archive Preview Publish Balance History Review Restore Settings Details '
                                    'Search Compare Cancel Filters Refresh Summary Report Options Record Browse Library Save'.split())
                    assert before['spaces'][0]['width'] >= 1200
                    assert before['spaces'][0]['height'] >= 720
                for label in expected:
                    a, = locate(before, label)
                    b, = locate(after, label)
                    assert a['id'] == b['id'], label
                for tree, expected in [(before, expected), (after, expected | {'Project JSON'})]:
                    assert tree['capabilities']['capture'] and 'flat_panels' not in tree['issues']
                    nodes, _ = replay.index(tree)
                    labels = [n['name'] for n in nodes.values() if 'ocr' in n['sources']]
                    assert sorted(labels) == sorted(expected), labels
            if mode == 'native' and os.getenv('MAGISTER_REQUIRE_NATIVE'):
                expected = {'darwin':'ax', 'win32':'uia', 'linux':'atspi'}[sys.platform]
                assert old['sources'] == [expected] and old['role'] == 'button', old
                item = locate(after, 'Project JSON')[0]
                assert expected in item['sources'] and item['role'] == 'menuItem', item
                assert 'visual_fallback' not in after['issues'] and not after['capabilities']['capture']
                assert 'offscreen_window' not in after['issues']
                for node, expected_y in [(old, 40), (item, 115)]:
                    scale = after['spaces'][0]['width']/540
                    assert abs(node['box'][0]/scale-50) <= 4 and abs(node['box'][1]/scale-expected_y) <= 4
                status = call('status')
                print('notifications', status['notifications'], 'transform', status['transform'],flush=True)
                (dest/'native-status.json').write_text(json.dumps(status,indent=2)+'\n')
                assert status['notifications'] > 0, status
            if mode == 'sdk' or old['sources'] == ['uia']:
                assert locate(after, 'Project JSON')[0]['role'] == 'menuItem'
            assert locate(after,'Export')[0]['id'] == old['id']
            assert change['kind'] == 'changes', (before,after)
            assert replay.apply(before, change['deltas'][0]) == after
            assert call('changes', **{'from':0,'cached':True})['kind'] == 'resync'
            assert call('close')['closed']
            assert c.request('tools/call',dict(name='magister_status',arguments={'session':sid}))['isError']
            for suffix,value in [('live',before),('after',after),('delta',change['deltas'][0])]:
                (dest/f'{mode}-{suffix}.json').write_text(json.dumps(value,indent=2)+'\n')
            if watcher:
                rest, _ = watcher.communicate(timeout=8)
                assert watcher.returncode == 0 and len(rest.splitlines()) == 1
                delta = json.loads(rest)
                assert locate(replay.apply(baseline,delta),'Project JSON')
                (dest/'changes.jsonl').write_bytes(json.dumps(baseline).encode()+b'\n'+rest)
        finally:
            c.stop()
            if watcher and watcher.poll() is None:
                watcher.kill()
                watcher.wait()


def images(dest):
    from PIL import Image, ImageDraw, ImageFont
    font = {'darwin':'/System/Library/Fonts/Supplemental/Arial.ttf',
            'win32':'C:/Windows/Fonts/arial.ttf'}.get(sys.platform,'/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf')
    for ext,x,y,label in [('png',115,110,'Render Preview'),('jpg',1210,725,'Save Archive')]:
        path = dest/('independent.'+ext)
        image = Image.new('RGB',(1920,1080),'white')
        draw = ImageDraw.Draw(image)
        draw.rectangle((x,y,x+420,y+95),fill='#e2e8f0')
        draw.text((x+35,y+22),label,font=ImageFont.truetype(font,40),fill='#102030')
        image.save(path,quality=95)
        out = dest/f'image-{ext}.json'
        subprocess.run([exe,'inspect-image',path,'--out',out],check=True)
        result = json.loads(out.read_bytes())
        hits = locate(result,label)
        assert len(hits) == 1 and abs(hits[0]['box'][0]-x)<80 and abs(hits[0]['box'][1]-y)<60, result
        assert result['origin']=='image' and sum(result['capabilities'].values())==1
        print(ext,label,hits[0]['box'],flush=True)
        if ext == 'png':
            # Exercise both live routing decisions on an independent drawing.
            sys.path.insert(0, 'platform')
            import vision
            engine = vision.Engine()
            rows, _ = engine.inspect(image, adaptive=True)
            assert engine.method == 'flat_panels' and rows[0]['name'] == label
            assert engine.session is None and rows[0]['box'] == [x, y, 421, 96]
            draw.rectangle((18, 500, 66, 549), fill='blue')
            engine.inspect(image, adaptive=True)
            assert engine.method == ('onnx' if (vision.MODELS/'nano.onnx').exists() else 'geometry_only')


if __name__=='__main__':
    dest = Path(os.getenv('MAGISTER_SAMPLES','samples'))/sys.platform
    dest.mkdir(exist_ok=True,parents=True)
    for mode in sys.argv[1:] or ['images','native','canvas','sdk']:
        if mode=='images':
            images(dest)
        else:
            run(mode,dest)
