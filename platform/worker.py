"""One isolated provider per session. Input and media need explicit operator grants."""
import collections
from math import dist
from geometry import clip
import json
import os
import sys
import time
from pathlib import Path

# Tesseract and BLAS can each start their own thread team. Keep one
# thread per task alongside the detector's explicitly bounded ORT pool.
os.environ.setdefault('OMP_THREAD_LIMIT', '1')
os.environ.setdefault('OPENBLAS_NUM_THREADS', '1')
clock = time.perf_counter


def foreground_inference():
    # Darwin creates Python pool threads at default QoS even for a foreground
    # CLI request. Only the disposable snapshot worker needs user-initiated QoS.
    import ctypes
    ctypes.CDLL(None).pthread_set_qos_class_self_np(0x19, 0)  # QOS_CLASS_USER_INITIATED


def load_ocr():
    from model_loader import ocr
    return ocr()


def load_linux_ocr():
    try:
        from linux_ocr import OCR
    except (ImportError, AttributeError, OSError):
        if 'MAGISTER_TESSERACT_LIBRARY' in os.environ:
            raise RuntimeError('OCR_LIBRARY_UNAVAILABLE') from None
        return load_ocr()  # Some wheels keep the C ABI private.
    return OCR()


class OneShotTasks:
    # A disposable process runs at most four jobs, each joined once.
    # Start both model loads without importing the reusable executor.
    @staticmethod
    def submit(fn):
        from threading import Thread

        class Task(Thread):
            def run(self):
                try:
                    self.value = fn()
                except Exception as error:
                    self.error = error

            def result(self):
                self.join()
                if hasattr(self, 'error'):
                    raise self.error
                return self.value

        task = Task()
        task.start()
        return task


def load_detector(tasks=None):
    from model_loader import detector
    return detector(tasks)


def platform_api():
    if sys.platform == 'darwin':
        import macos as api
    elif sys.platform == 'win32':
        import windows as api
    else:
        import linux as api
    return api


def doctor():
    result = dict(platform=sys.platform, readOnlyByDefault=True, models={})
    try:
        result.update(platform_api().probe())
    except Exception:
        result.update(native='unavailable')
    try:
        import tesserocr
        import model_loader as models
        models.verified('eng.traineddata', models.ENG)
        result['models']['ocr'] = tesserocr.tesseract_version().splitlines()[0]
        if sys.platform == 'linux' and 'MAGISTER_TESSERACT_LIBRARY' in os.environ:
            from linux_ocr import lib
            result['models']['snapshotOcr'] = lib.TessVersion().decode()
        if (models.MODELS/'nano.onnx').exists():
            import onnxruntime
            models.verified('nano.onnx', models.NANO)
            result['models']['detector'] = 'Aether v6 Nano, CPU ORT '+onnxruntime.__version__
        else:
            result['models']['detector'] = 'geometry_only'
    except Exception:
        result['models']['issue'] = 'missing_or_unverified'
    return result


def seed():
    path = Path(os.environ['MAGISTER_FIXTURE'])/'surface.json'
    if path.stat().st_size > 1048576:
        raise RuntimeError('PUBLISHER_LIMIT')
    info = json.loads(path.read_bytes())
    if info['version'] != 1 or info['mode'] not in ('native', 'canvas', 'sdk'):
        raise RuntimeError('INVALID_FIXTURE')
    return info


def walk(nodes):
    for n in nodes:
        yield n
        yield from walk(n.get('children', []))


def sanitize(n, secret=False):
    n['sensitive'] = bool(secret or n.get('sensitive'))
    if n['sensitive']:
        for k in ('name', 'value', 'key'):
            n.pop(k, None)
    for child in n.get('children', []):
        sanitize(child, n['sensitive'])


class PublishedSurface:
    """An SDK grant authorizes only the application-supplied surface."""
    notifications = 0
    transform = dict(origin=None, scale=1)

    def __init__(self, grant):
        from publisher import Client
        self.client = Client(grant.sdk, grant.pid, grant.pin)

    def native(self, partial):
        frame = self.client.read()
        self.traversal = dict(publisherSequence=frame['sequence'])
        return [dict(role='window', sources=['sdk'], identity='published',
                     box=[0, 0, *frame['size']], children=frame['children'])], []


def mask_surface(image, surface, masks):
    # Redact before any resize, OCR, detector or frame fingerprint. Suppress
    # overlapping native labels too, including unlocated and aggregate labels.
    from vision import overlap
    for x, y, w, h in masks:
        if x+w > image.width or y+h > image.height:
            raise RuntimeError('MASK_OUT_OF_BOUNDS')
        image.paste((0, 0, 0), (x, y, x+w, y+h))
    for n in walk([surface]):
        if not n.get('box') or any(overlap(n['box'], mask) for mask in masks):
            for field in ('name', 'value', 'key'):
                n.pop(field, None)


class Session:
    def __init__(self):
        self.target = self.info = self.engine = self.last = None
        self.ids = {}
        self.counter = 0
        self.poll = self.full = 0
        self.visual = {}
        self.loading = None
        self.grant = None
        self.media = None
        # A continuously animating viewport changes OCR on every sample.
        # Keep native selectors stable while preserving all grant, mask and
        # window geometry checks on screenshots and input.
        self.native_controls = os.getenv('MAGISTER_NATIVE_CONTROLS') == '1'
        self.monitor = None
        self.regions = {}
        self.counts = collections.Counter()
        self.strategy = 'native'

    def abort_media(self):
        if self.media:
            self.media.abort()

    def execute(self, step):
        self.check_grant()
        if not self.last or not self.grant.window or not self.last['capabilities']['capture']:
            raise RuntimeError('WINDOW_GRANT_REQUIRED')
        if step.get('op') in ('screenshot', 'recordStart', 'recordStop'):
            from media import Media
            if self.media is None:
                self.media = Media()
            result = self.media.execute(self, step)
        else:
            from interaction import execute
            result = execute(self, step)
        self.check_grant()
        return result

    def check_grant(self):
        if not self.grant:
            raise RuntimeError('TARGET_NOT_GRANTED')
        self.grant.check()
        if self.grant.sdk:
            self.target.client.check()
        elif self.grant.window:
            import live
            live.check(self.target)
        elif sys.platform == 'darwin':
            import macos
            if not macos.ax.magister_trusted():
                raise RuntimeError('NATIVE_UNAVAILABLE')

    def identify(self, root):
        nodes = list(walk([root]))
        counts = collections.Counter(n.get('identity') for n in nodes)
        identities = {}
        for n in nodes:
            key = n.pop('identity', None)
            if key is not None and counts[key] == 1 and key in self.ids:
                n['id'] = self.ids[key]
            else:
                self.counter += 1
                n['id'] = 'n'+str(self.counter)
            if key is not None and counts[key] == 1:
                identities[key] = n['id']
            n.setdefault('children', [])
            n.update(actions=[], occluded=None)
            n.setdefault('visible', None)
            n.setdefault('enabled', None)
        self.ids = identities

    def observe(self, request):
        try:
            return self._observe(request)
        except RuntimeError as error:
            # Only retry a read. Never resubmit a gesture, media operation,
            # permission check or a read against a moved/pinned window.
            if (str(error) != 'STALE_FRAME' or 'app' not in request or 'execute' in request
                    or not self.grant or not self.grant.window or not self.target):
                raise
            self.check_grant()
            self.counts['staleReads'] += 1
            return self._observe(dict(request, fresh=True))

    def _observe(self, request):
        if request.get('abortMedia'):
            self.abort_media()
            return dict(recording=False)
        if 'execute' in request:
            return self.execute(request['execute'])
        if request.get('checkGrant'):
            self.check_grant()
            return dict(granted=True, inspection=dict(method=self.strategy, counts=dict(self.counts)),
                        watchdog=self.monitor.status() if self.monitor else None)
        if request.get('checkPortal'):
            if not self.target or not getattr(self.target, 'stream', None):
                raise RuntimeError('PORTAL_CLOSED')
            self.target.stream.check_open()
            return dict(granted=True)
        start = clock()
        times = dict(native=0, detection=0, ocr=0, grouping=0, capture=0)
        issues = []
        image = None
        regions = None
        self.strategy = 'image' if 'image' in request else 'native'
        transform = {}
        native = []
        info = None
        fixture = False
        if 'image' in request:
            import vision
            image = vision.load(request['image'])
            issues += ['inferred_hierarchy', 'no_live_target']
            root = dict(role='image', sources=['system'], identity='image', children=[])
        else:
            app = request['app']
            # A configured registry is authoritative. Never fall through to
            # a legacy environment binding after expiry, rejection or revoke.
            if 'MAGISTER_GRANTS' in os.environ:
                from grants import Grant
                if self.grant is None:
                    self.grant = Grant(app)
                elif self.grant.public()['app'] != app:
                    raise RuntimeError('TARGET_CHANGED')
                self.grant.check()
                info = dict(pid=self.grant.pid, mode='native', sequence=1,
                            handle=self.grant.window, liveCapture=bool(self.grant.window))
            elif app == 'StudioDemo' and 'MAGISTER_FIXTURE' in os.environ:
                fixture = True
                info = seed()
            elif app == os.environ.get('MAGISTER_APP') and os.environ.get('MAGISTER_PID'):
                info = dict(pid=int(os.environ['MAGISTER_PID']), mode='native', sequence=1)
            else:
                raise RuntimeError('TARGET_NOT_GRANTED')
            use_vision = info.get('liveCapture') and not self.native_controls
            if info['mode'] == 'canvas' and self.engine is None and self.loading is None:
                # Xlib imports its transport dynamically while the loader
                # threads resolve the installed model bindings. Finish the
                # importlib bootstrap before any of those concurrent imports.
                import importlib.util
                single_linux = sys.platform == 'linux' and request.get('oneShot')
                if single_linux:
                    # The CLI discards this process after one bounded tree.
                    # Avoid cyclic scans of the concurrently growing module
                    # dictionaries during imports. Reference counting stays on.
                    import gc
                    gc.disable()
                # Only model initialization runs concurrently. Neither task
                # receives pixels, native handles or access to the other model.
                if single_linux:
                    pool = OneShotTasks()
                    detection = pool.submit(lambda: load_detector(pool))
                    self.loading = (pool.submit(load_linux_ocr), detection, pool)
                else:
                    from concurrent.futures import ThreadPoolExecutor
                    foreground = sys.platform == 'darwin' and request.get('oneShot')
                    pool = ThreadPoolExecutor(max_workers=2,
                                              initializer=foreground_inference if foreground else None)
                    self.loading = (pool.submit(load_ocr), pool.submit(load_detector), pool)
            if self.grant and self.grant.sdk and not self.target:
                self.target = PublishedSurface(self.grant)
                self.info = info
            elif not self.target:
                api = platform_api()
                if sys.platform == 'linux' and request.get('oneShot'):
                    self.target = api.Target(info, single=True)
                else:
                    self.target = api.Target(info)
                self.info = info
            elif any(info.get(k) != self.info.get(k) for k in ('pid', 'handle', 'mode', 'border')) or info['sequence'] < self.info['sequence']:
                raise RuntimeError('TARGET_CHANGED')
            dirty = False
            if self.last and hasattr(self.target, 'pump'):
                dirty = self.target.pump()
                if (not self.grant and not request.get('fresh') and info == self.info and not dirty
                        and clock()-self.poll < .2):
                    return dict(unchanged=True, notifications=self.target.notifications)
            t = clock()
            # Events are hints. Forced refreshes and a periodic full traversal
            # bound staleness even under a continuous stream of partial updates.
            partial = bool(dirty and not request.get('fresh') and t-self.full < 1
                           and info['mode'] == 'native' and not info.get('liveCapture') and self.info == info)
            last_full = self.full
            self.poll = self.full = 0  # a failed observation must never enable reuse
            if info.get('liveCapture') and sys.platform == 'darwin':
                import live
                native, problems = live.mac_capture_tree(self.grant, self.target, pinned=False)
            else:
                native, problems = self.target.native(partial)
            if not self.target.traversal.get('reused'):
                last_full = t
            times['native'] = (clock()-t)*1000
            transform = getattr(self.target, 'transform', {})
            issues += problems
            if not fixture and not native:
                raise RuntimeError('NATIVE_UNAVAILABLE')
            root = dict(role='application', name=app, sources=['system'], identity='app', children=native)
            if info.get('liveCapture'):
                import live
                if any(n.get('sensitive') for n in walk(native)):
                    raise RuntimeError('CAPTURE_REDACTED')
                if set(problems) - {'polling'}:
                    raise RuntimeError('CAPTURE_DENIED')
                self.grant.check()
                t = clock()
                import inspection
                scope, transform, size = live.geometry(self.target, native)
                if use_vision:
                    regions = inspection.plan(walk(native), size, request.get('need'))
                if regions is not None or self.grant.masks:
                    image, transform = live.capture(self.target, native, (scope, transform, size))
                    self.counts['captures'] += 1
                    if self.grant.masks:
                        mask_surface(image, native[0], self.grant.masks)
                        issues.append('capture_redacted')
                    times['capture'] = (clock()-t)*1000
                    if regions is not None:
                        issues += ['inferred_hierarchy', 'visual_fallback']
                    else:
                        image = None
                else:
                    self.target.captured_scope = scope
                if regions is None:
                    self.regions.clear()
                    self.visual.clear()
                watch = os.getenv('MAGISTER_WATCHDOG', 'geometry')
                if (not self.monitor and not request.get('oneShot') and watch in ('geometry', 'visual')
                        and (self.grant.pointer or self.grant.keyboard or watch == 'visual')):
                    from watchdog import Monitor
                    self.monitor = Monitor(self.grant, watch)
            elif self.grant and self.grant.sdk:
                self.strategy = 'sdk'
            elif fixture:
                if len(native) > 1:
                    raise RuntimeError('AMBIGUOUS_WINDOW')
                if not native:
                    native.append(dict(role='window', sources=['system'], identity='surface', children=[]))
                surface = native[0]
                # Legacy fixture metadata is never used by a registry grant.
                if info['mode'] == 'sdk':
                    for item in info['items']:
                        node = {k: item[k] for k in ('key', 'name', 'role', 'enabled', 'expanded', 'visible', 'box', 'sensitive') if k in item}
                        node.update(identity=('sdk', node['key']), sources=['sdk'], children=[])
                        surface['children'].append(node)
                    transform = dict(scale=info['scale'], origin=None)
                    surface['box'] = [0, 0, *info['size']]
                elif info['mode'] == 'canvas' or not surface['children']:
                    if any(n.get('sensitive') for n in walk(native)):
                        issues.append('capture_redacted')
                    else:
                        t = clock()
                        image, transform = self.target.capture()
                        if ('offscreen_window' in issues and info['mode'] == 'canvas'
                                and not image.getbbox()):
                            import vision
                            image = vision.load(Path(os.environ['MAGISTER_FIXTURE'])/'render.png')
                            issues.append('fixture_offscreen_render')
                            transform = dict(origin=None, scale=info['scale'])
                        times['capture'] = (clock()-t)*1000
                        issues += ['inferred_hierarchy', 'visual_fallback']
                        surface['box'] = [0, 0, *image.size]
        if image is not None:
            import vision
            if not self.engine:
                self.engine = vision.Engine(self.loading)
                self.loading = None
            retain = not request.get('oneShot')
            nodes, metrics = [], {}
            if regions:
                import inspection
                nodes, metrics = inspection.read_regions(self.engine, image, regions, self.regions)
                self.strategy = 'regional'
                self.counts['reusedRegions'] += metrics['reusedRegions']
                self.counts['ocrRegions'] += len(regions)-metrics['reusedRegions']
            need = request.get('need')
            if not nodes or (need and not any(n.get('name') == need for n in walk(native+nodes))):
                self.strategy = 'full'
                detected, full_metrics = self.engine.inspect(image, adaptive=bool(info),
                                                    scale=transform.get('scale', 1), cache=retain)
                nodes = detected
                metrics.update(full_metrics)
                if self.engine.method != 'onnx':
                    issues.append(self.engine.method)
            times.update(metrics)
            dest = native[0] if native else root
            known = list(walk(dest['children']))
            previous = self.visual if transform == getattr(self, 'transform', None) else {}
            self.visual = {}
            if retain:
                labels = collections.Counter(n.get('name') for n in walk(nodes))
            # A detected container may have no label of its own. Stable,
            # unique descendant labels can disambiguate a jittering box.
            def evidence(n):
                if n.get('name'):
                    return n['name'] if labels[n['name']] == 1 else None
                names = tuple(c['name'] for c in walk(n['children']) if c.get('name'))
                return names if names and all(labels[k] == 1 for k in names) else None

            for n in walk(nodes) if retain else ():
                # Retain the original estimate for an unchanged, visually stable crop.
                x, y, w, h = n['box']
                # A detector may alternate between a label and its enclosing
                # button. Require unique text, overlap and stable original pixels.
                label = evidence(n)
                matches = [old for old in previous.values() if label
                           and old['label'] == label and old['role'] == n['role']
                           and vision.overlap(old['box'], n['box']) >
                           .85*min(vision.area(old['box']), vision.area(n['box']))]
                if len(matches) == 1:
                    old = matches[0]
                    a, b, c, d = old['box']
                    thumb = image.crop((a,b,a+c,b+d)).convert('L').resize((24,12)).tobytes()
                    if dist(thumb, old['thumb']) < 18:
                        n.update(box=old['box'], confidence=old['confidence'])
                        x,y,w,h = old['box']
                key = ('pixels', n.get('name'), tuple(n['box']))
                n['identity'] = key
                self.visual[key] = dict(label=label, role=n['role'], box=n['box'], confidence=n['confidence'],
                                        thumb=image.crop((x,y,x+w,y+h)).convert('L').resize((24,12)).tobytes())
            for n in nodes:
                if not any(k.get('box') and vision.overlap(k['box'], n['box']) > .75*vision.area(n['box'])
                           and k.get('name') == n.get('name') for k in known):
                    dest['children'].append(n)
            dest['incomplete'] = True
            if not nodes:
                issues.append('unresolved_region')
            if not native:
                root['box'] = [0, 0, *image.size]
        if transform.get('capture') == 'portal':
            self.target.stream.check_open()
        if fixture and seed() != info:
            raise RuntimeError('STALE_FRAME')
        spaces = []
        for i, top in enumerate(native or [root]):
            rect = top.get('box')
            if rect:
                width, height = map(round, rect[2:])
                spaces.append(dict(id=f'p{i}', unit='surface_px', width=width, height=height,
                                   inputMapped=bool(self.grant and self.grant.pointer)))
            for n in walk([top]):
                box = n.pop('box', None)
                if box and rect:
                    clipped = clip(box, width, height)
                    if clipped:
                        n.update(box=clipped, space=f'p{i}')
                    else:
                        issues.append('bounds_unavailable')
        sanitize(root)
        self.identify(root)
        self.info = info
        issues = sorted(set(issues))
        snap = dict(origin='image' if not info else 'live', coverage='unknown' if not info else
                    ('partial' if issues else 'provider'), issues=issues, spaces=spaces, root=root,
                    capabilities=dict(inspect=True, capture=bool(info and (info.get('liveCapture') or
                                      (image and 'fixture_offscreen_render' not in issues))), semantic=False,
                                      pointer=bool(self.grant and self.grant.pointer),
                                      keyboard=bool(self.grant and self.grant.keyboard and not self.grant.masks),
                                      record=bool(self.grant and self.grant.record)))
        self.counts[self.strategy] += 1
        times['provider'] = (clock()-start)*1000
        notifications = getattr(self.target, 'notifications', 0)
        traversal = getattr(self.target, 'traversal', None)
        if info:
            self.poll, self.full = start, last_full
        if self.grant:
            self.check_grant()
        if snap == self.last and transform == getattr(self, 'transform', None):
            return dict(unchanged=True, timings=times, notifications=notifications, traversal=traversal)
        self.last, self.transform = snap, transform
        result = dict(snapshot=snap, transform=transform, timings=times, notifications=notifications, traversal=traversal)
        if self.grant:
            result['grant'] = self.grant.public()
        return result


if __name__ == '__main__':
    session = Session()
    for line in sys.stdin:
        try:
            request = json.loads(line)
            if 'manage' in request:
                from grants import manage
                response = manage(request['manage'])
            else:
                response = doctor() if 'doctor' in request else session.observe(request)
            print(json.dumps(response, allow_nan=False, separators=(',', ':')), flush=True)
        except Exception as error:
            session.abort_media()
            if os.getenv('MAGISTER_FIXTURE_DEBUG') and os.getenv('MAGISTER_FIXTURE'):
                import traceback
                traceback.print_exc()
            code = str(error) if isinstance(error, RuntimeError) else 'PROVIDER_ERROR'
            print(json.dumps(dict(error=code if code.isidentifier() and code.isupper() else 'PROVIDER_ERROR')), flush=True)
    session.abort_media()
