"""Operator-run Mac acceptance scenario. All UI reads and input go through Magister."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from xml.etree import ElementTree as ET

if os.name != "nt":
    import AppKit
    import Quartz
from PIL import Image, ImageChops, ImageStat

from client import Client

APP = Path('/Applications/Spherify.app/Contents/MacOS/Spherify')
ALIAS = 'Performance'
SONG = 'Tea With Uncertainty'
TRANSPORT = 'transport-play-pause'
VENUES = ['Small Room', 'Small Studio', 'Compact Control Studio', 'Medium Room',
          'Medium Studio', 'Coupled Studio + Iso Booth', 'Small Concert Venue',
          'Small Open Garden', 'Small Open Garden with Swimming Pool',
          'Outdoor Plaza + Barrier Wall', 'Large Concert Venue',
          'Symphony Concert Hall', 'Cathedral', 'Football Stadium']


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def cli(*args):
    return json.loads(subprocess.check_output([os.getenv('MAGISTER_BIN', 'magister'), *args],
                                               timeout=30))


def watch_window(proc):
    # Stage Manager can keep a newly launched window offstage until activation.
    for _ in range(120):
        require(proc.poll() is None, 'Spherify exited during startup')
        owner = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(proc.pid)
        if owner and owner.isFinishedLaunching():
            owner.activateWithOptions_(AppKit.NSApplicationActivateIgnoringOtherApps)
            time.sleep(.4)
            windows = [w for w in Quartz.CGWindowListCopyWindowInfo(
                Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements, 0)
                if w['kCGWindowOwnerPID'] == proc.pid and w['kCGWindowLayer'] == 0
                and w.get('kCGWindowName') == 'Spherify'
                and w['kCGWindowBounds']['Width'] >= 1400]
            if len(windows) == 1 and owner.isActive():
                return windows[0]['kCGWindowNumber']
        time.sleep(.25)
    raise RuntimeError('No unique foreground Spherify window')


@contextmanager
def launch(run, source, record):
    require(not AppKit.NSRunningApplication.runningApplicationsWithBundleIdentifier_(
        'com.spherify.app'), 'Close the existing Spherify instance before this isolated test')
    home = run/'home'
    settings = home/'Library/Application Support/Sonus Immersivus/Spherify'
    settings.mkdir(parents=True)
    # A blank registry probes every system plug-in, including ones the
    # operator already quarantined. Keep those exclusions in the test home.
    cache = Path.home()/'Library/Application Support/Sonus Immersivus/plugins.xml'
    registry = (ET.parse(cache).getroot() if cache.is_file()
                else ET.Element('PLUGIN_MANAGER_CACHE'))
    require(registry.tag == 'PLUGIN_MANAGER_CACHE', 'Unexpected plug-in cache format')
    excluded = registry.find('QUARANTINE_LIST')
    if excluded is None:
        excluded = ET.SubElement(registry, 'QUARANTINE_LIST')
    # Massive 1.7.0 crashes its scanner at shutdown on this Mac. The stem
    # project needs no instruments, even on a Mac with no previous cache.
    massive = '/Library/Audio/Plug-Ins/VST3/Massive.vst3'
    if Path(massive).exists() and not any(p.get('path') == massive for p in excluded):
        ET.SubElement(excluded, 'PLUGIN', path=massive)
    ET.ElementTree(registry).write(settings.parent/'plugins.xml', encoding='utf-8')
    project = home/'Documents'/source.name
    shutil.copytree(source, project)
    prefs = ET.Element('PROPERTIES')
    for name, value in [('recentProjects', str(project)), ('mcp.server.enabled', '0')]:
        ET.SubElement(prefs, 'VALUE', name=name, val=value)
    ET.ElementTree(prefs).write(settings/'Spherify.settings', encoding='utf-8')
    os.environ['MAGISTER_GRANTS'] = str(run/'grants')
    with (run/'app.log').open('w') as log:
        proc = subprocess.Popen([str(APP)], stdout=log, stderr=log,
                                env=dict(os.environ, HOME=str(home), CFFIXED_USER_HOME=str(home)))
    try:
        window = watch_window(proc)
        print('Foreground Spherify', proc.pid, window, flush=True)
        cli('grant', '--app', ALIAS, '--pid', str(proc.pid), '--window', str(window),
            '--pointer', '--output', str(run/'frames'), '--ttl', '600',
            *(['--record', '--record-app-audio'] if record else []))
        try:
            yield proc
        finally:
            cli('revoke', '--app', ALIAS)
    finally:
        if proc.poll() is None:
            owner = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(proc.pid)
            if owner:
                owner.terminate()
            proc.wait(timeout=20)


def walk(node):
    yield node
    for child in node['children']:
        yield from walk(child)


def click(name):
    return dict(op='click', target=dict(name=name))


def wait(name, role=None, **expect):
    target = dict(name=name)
    if role:
        target['role'] = role
    return dict(op='wait', target=target, expect=expect, timeoutMs=6000)


def shot(name):
    return dict(op='screenshot', name=name+'.png')


def blue(image, x, y):
    r, g, b = image.getpixel((x, y))
    return b > 200 and b > r+80


def playing(image):
    return blue(image, 150, 875)


def position(image):
    # Right edge of the blue seek thumb, relative to the start of the rail.
    edge = max((x for x in range(420, 1374) if blue(image, x, 873)), default=424)
    return max(0, (edge-424)/945)


class Performance:
    perspective_x = 980
    def __init__(self, run, client):
        self.run = run
        self.client = client
        self.session = client.call('open', app=ALIAS)['session']
        self.refresh_ms = []
        self.retries = 0

    def diagnostics(self):
        status = self.client.call('status', session=self.session)
        summary = dict(inspection=status.get('inspection'), watchdog=status.get('watchdog'),
                       refreshMs=self.refresh_ms, staleRetries=self.retries)
        (self.run/'inspection.json').write_text(json.dumps(summary, indent=2))
        return summary

    def frame(self, name):
        with Image.open(self.run/'frames'/(name+'.png')) as image:
            require(image.size == (1440, 952), 'Unexpected Spherify layout')
            return image.convert('RGB')

    def snapshot(self):
        began = time.monotonic()
        snap = self.client.call('snapshot', session=self.session, refresh=True)
        self.refresh_ms.append(round((time.monotonic()-began)*1000, 3))
        require(len(snap['spaces']) == 1 and (snap['spaces'][0]['width'],
                snap['spaces'][0]['height']) == (1440, 952), 'Unexpected window geometry')
        return snap

    def steps(self, *steps):
        if len(steps) == 1 and steps[0]['op'] == 'screenshot':
            report = self.client.call('screenshot', session=self.session, name=steps[0]['name'])
        else:
            for attempt in range(5):
                snap = self.snapshot()
                args = dict(session=self.session, rev=snap['rev'], steps=steps)
                result = self.client.request('tools/call', dict(name='magister_run_scenario', arguments=args))
                report = result['structuredContent']
                if not result.get('isError'):
                    break
                # Only a stale pre-dispatch revision can be re-observed.
                # Never repeat an action that may have reached the application.
                require(report.get('error') == 'STALE_REVISION' and report.get('completed') == 0
                        and report.get('failedStep') == 0 and report.get('steps') == [], report)
                self.retries += 1
        require(report.get('ok') and report['completed'] == len(steps), report)
        with (self.run/'steps.jsonl').open('a') as out:
            print(json.dumps(dict(steps=steps, report=report)), file=out)
        return report

    def prepare(self):
        # The title is custom-painted. Use OCR only here, before playback.
        nodes = list(walk(self.snapshot()['root']))
        matches = [n for n in nodes if n.get('name', '').lstrip(' @•●¢') == SONG
                   and n.get('box', [0])[0] > 720]
        require(len(matches) == 1, 'Missing or ambiguous recent project')
        x, y, w, h = matches[0]['box']
        self.steps(shot('recent'), dict(op='click', point=[x+w//2, y+h//2]),
                   wait('Spherify — '+SONG, role='window'), wait(TRANSPORT, enabled=True), shot('loaded'))
        require(not playing(self.frame('loaded')), 'Unexpected initial transport state')

    def start(self):
        self.steps(wait('Spherify — '+SONG, role='window'), click(TRANSPORT), dict(op='cue', holdMs=400),
                   shot('playing'))
        self.started = time.monotonic()
        require(playing(self.frame('playing')), 'Playback did not start')
        # The custom workspace and side-panel tabs have no native names.
        self.steps(dict(op='click', point=[177, 60]), wait('stageLayoutTwo'),
                   dict(op='click', point=[1350, 112]), wait('Enable Acoustic Simulation', checked=False),
                   click('Enable Acoustic Simulation'), dict(op='cue', holdMs=650),
                   wait('Small Room', checked=True),
                   wait('[Pro Active] Live acoustic propagation enabled'),
                   click('stageLayoutTwo'), dict(op='cue', holdMs=350), wait('stageLayoutTwo', checked=True))
        # In the side-by-side layout the right view is perspective. Select its
        # maximise button only after verifying the pair of viewport controls.
        controls = [n for n in walk(self.snapshot()['root']) if n['role'] == 'button'
                    and n.get('box', []) == [self.perspective_x, 131, 22, 22]]
        require(len(controls) == 1, 'Missing perspective viewport')
        self.steps(dict(op='click', point=[self.perspective_x+11, 142]), shot('perspective'))
        require(any(n.get('box') == [self.perspective_x+1, 130, 22, 22] and n.get('checked')
                    for n in walk(self.snapshot()['root'])), 'Perspective did not maximise')

    def perform(self, one_rotation=False):
        self.start()
        last = 0
        change = time.monotonic()
        # Reverse at the largest room rather than jumping straight to the smallest.
        order = VENUES + VENUES[-2:0:-1]
        events = []
        for index in range(32):
            if last >= .987:
                # The transport can reset to zero at EOF. Don't start a new
                # preset or an eight-second drag with only a few seconds left.
                for poll in range(18):
                    name = f'ending{poll}'
                    self.steps(shot(name))
                    if not playing(self.frame(name)):
                        break
                    time.sleep(.25)
                else:
                    raise RuntimeError('Expected playback to stop near the end')
                break
            venue = order[index % len(order)]
            tag = f'room{index:02}'
            if index:
                self.steps(dict(op='click', target=dict(role='button', name=venue)),
                           dict(op='cue', holdMs=320),
                           dict(op='wait', target=dict(role='button', name=venue),
                                expect=dict(checked=True), timeoutMs=2000))
            now = time.monotonic()
            if index:
                change = now
            self.steps(shot(tag+'-before'))
            before = self.frame(tag+'-before')
            if not playing(before):
                require(last > .95, 'Playback stopped early')
                break
            # Leave time for the next capture and selector refresh.
            duration = min(10000, max(1000, round((change+8.4-time.monotonic())*1000)))
            # At 0.5 degrees per pixel, 540 px leaves a visibly distinct end view.
            remaining = 252.88 - (time.monotonic()-self.started) - 1.2
            duration = min(duration, max(500, round(remaining*1000)))
            if one_rotation:
                duration = 10000
            # Orbit through the empty lower margin, clear of the upper
            # overlay area and the editable objects in the centre.
            start, finish = [240, 728], [780, 728]
            if index % 2:
                start, finish = finish, start
            drag = self.steps(dict(op='drag', point=start, to=finish, durationMs=duration), shot(tag+'-after'))
            after = self.frame(tag+'-after')
            diff = ImageChops.difference(before, after).crop((125, 175, 985, 750))
            motion = max(ImageStat.Stat(diff).mean)
            active = playing(after)
            progress = position(after)
            event = dict(venue=venue, seconds=round(change-self.started, 2), dragMs=duration,
                         motion=round(motion, 3), playing=active, position=round(progress, 4))
            status = self.diagnostics()
            print(event, status['inspection'], status['watchdog'], flush=True)
            events.append(event)
            (self.run/'venues.json').write_text(json.dumps(events, indent=2))
            require(motion > .35, 'Camera did not move')
            if one_rotation:
                actual = drag['steps'][0]['elapsedMs']
                require(actual >= duration - 50, 'Camera drag ended early')
                require(active and progress > position(before), 'Playback did not advance during rotation')
                # Finish the take now. The launch context closes the test app.
                break
            if not active:
                require(max(last, position(before), progress) > .95, 'Playback stopped early')
                break
            require(progress > last, 'Playback stalled or restarted')
            last = progress
        else:
            raise RuntimeError('Transport never stopped')
        elapsed = time.monotonic()-self.started
        if not one_rotation:
            require(248 < elapsed < 270 and len(events) >= len(VENUES), 'Unexpected end time')
        stats = self.diagnostics()
        guard = stats['watchdog'] or {}
        require(guard.get('checks', 0) and guard.get('captures', 0)
                and guard.get('state') in ('clear', 'covered'), 'Watchdog did not run')
        result = dict(naturalStop=not one_rotation, elapsedSeconds=elapsed,
                      intervals=len(events), venues=len({e['venue'] for e in events}))
        if one_rotation:
            result.update(dragElapsedMs=actual)
        (self.run/'result.json').write_text(json.dumps(result))
        if one_rotation:
            print(f'PASS: one rotation in {actual:.0f} ms', flush=True)
            return
        print(f'PASS: natural stop after {elapsed:.2f}s, {len(events)} venue intervals', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project', type=Path)
    parser.add_argument('--one-rotation', action='store_true', help='Finish after one 10-second drag in Small Room')
    parser.add_argument('--record', action='store_true',
                        help='Record the Spherify window and application audio on macOS 15+')
    args = parser.parse_args()
    require(args.project.name == SONG+'.spherify' and args.project.is_dir(), 'Expected the song bundle')
    run = Path(tempfile.mkdtemp(prefix='performance-', dir=os.environ['AGENT_BUILD_DIR']))
    print(run, flush=True)
    with launch(run, args.project, args.record):
        os.environ.pop('MAGISTER_NATIVE_CONTROLS', None)
        os.environ['MAGISTER_WATCHDOG'] = 'visual'
        client = Client()
        try:
            tour = Performance(run, client)
            tour.prepare()
            if not args.record:
                tour.perform(args.one_rotation)
                return
            # Record independently of the automation and its visual monitor.
            os.environ['MAGISTER_WATCHDOG'] = 'off'
            recorder = Client()
            try:
                sid = recorder.call('open', app=ALIAS)['session']
                recorder.call('record_start', session=sid, name='Performance.mp4', fps=60)
                tour.perform(args.one_rotation)
                movie = recorder.call('record_stop', session=sid)
                (run/'movie.json').write_text(json.dumps(movie, indent=2))
                print(movie, flush=True)
            finally:
                recorder.stop()
        finally:
            client.stop()


if __name__ == '__main__':
    main()
