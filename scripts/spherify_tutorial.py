"""Record a captioned Spherify lesson on a private copy of Tea With Uncertainty.

Requires the licensed application and the operator's own complete project bundle.
The app, source media, recordings and screenshots are not distributed here.
Use python scripts/spherify_tutorial.py /path/to/the/song.spherify
on a Mac with the standard 1440 x 952 Spherify workspace.
"""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import tempfile
import time
from xml.etree import ElementTree as ET

from PIL import ImageChops, ImageStat

from client import Client
from spherify_performance import (ALIAS, SONG, TRANSPORT, Performance, click, launch,
                                  playing, position, require, shot, wait, walk)


SIMULATION = 'Enable Acoustic Simulation'
LIVE = '[Pro Active] Live acoustic propagation enabled'
LENGTH = 220


def timestamp(ms):
    seconds, ms = divmod(ms, 1000)
    minutes, seconds = divmod(seconds, 60)
    return f'{minutes//60:02}:{minutes%60:02}:{seconds:02},{ms:03}'


def subtitles(events, duration_ms):
    blocks = []
    for i, event in enumerate(events):
        start = event['startMs']
        end = events[i+1]['startMs'] if i+1 < len(events) else duration_ms
        require(start < end <= duration_ms, 'Cue falls outside the recording')
        blocks.append(f"{i+1}\n{timestamp(start)} --> {timestamp(end)}\n{event['caption']}\n")
    return '\n'.join(blocks)


class Tutorial(Performance):
    @contextmanager
    def cue(self, seconds, name, caption):
        # Use a common clock. Selector latency in one scene must not push every
        # later scene back, or make two captions flash up in rapid succession.
        deadline = self.epoch + seconds
        if self.events:
            earliest = self.epoch + self.events[-1]['startMs']/1000 + (.75 if self.quick else 4)
            time.sleep(max(0, (earliest if self.quick else max(earliest, deadline)) - time.monotonic()))
        start = time.monotonic()
        event = dict(name=name, caption=caption, plannedMs=seconds*1000,
                     startMs=round((start-self.epoch)*1000))
        if not self.quick:
            event['lateMs'] = max(0, event['startMs']-event['plannedMs'])
        self.events.append(event)
        print(f"{event['startMs']/1000:7.3f}s  {name}", flush=True)
        try:
            yield event
            event['verified'] = True
        finally:
            event['actionMs'] = round((time.monotonic()-start)*1000)
            (self.run/'cues.json').write_text(json.dumps(self.events, indent=2))

    def progress(self, name):
        image = self.frame(name)
        value = position(image)
        require(playing(image) and value > self.last, f'Playback did not advance at {name}')
        self.last = value
        self.events[-1]['position'] = round(value, 5)

    def venue(self, name, tag):
        # Verify both ends of each listening interval. Some venue presets can
        # be selected visually even when the current rate only allows offline use.
        self.steps(wait(LIVE), dict(op='click', target=dict(role='button', name=name)),
                   dict(op='cue', holdMs=400), wait(name, role='button', checked=True),
                   wait(LIVE), shot(tag))
        self.progress(tag)

    def viewport(self, maximised):
        box = [981, 130, 22, 22] if maximised else [980, 131, 22, 22]
        controls = [n for n in walk(self.snapshot()['root'])
                    if n['role'] == 'button' and n.get('box') == box]
        require(len(controls) == 1 and bool(controls[0].get('checked')) == maximised,
                f'Unexpected perspective control at {box}')

    def orbit(self, tag, reverse=False):
        # The lower margin is empty. Drag there to orbit rather than grabbing
        # an editable sound object, then compare only the 3D viewport.
        a, b = [240, 728], [780, 728]
        if reverse:
            a, b = b, a
        duration = 1500 if self.quick else 7000
        self.steps(wait(LIVE), shot(tag+'-start'))
        report = self.steps(dict(op='drag', point=a, to=b, durationMs=duration), wait(LIVE), shot(tag))
        before, after = self.frame(tag+'-start'), self.frame(tag)
        diff = ImageChops.difference(before, after).crop((125, 175, 985, 750))
        motion = max(ImageStat.Stat(diff).mean)
        elapsed = report['steps'][0]['elapsedMs']
        require(motion > .35 and elapsed >= duration-50, 'Incomplete camera orbit')
        self.events[-1].update(motion=round(motion, 3), dragMs=elapsed)
        self.progress(tag)

    def lesson(self, quick):
        self.epoch, self.quick, self.events, self.last = time.monotonic(), quick, [], 0
        with self.cue(0, 'welcome', 'Audition a mix in virtual venues\nwith Spherify'):
            self.steps(shot('welcome'))
            self.frame('welcome')
        with self.cue(6, 'open', 'Open the song from Recent Project Edits.\nCheck its name in the title bar.'):
            self.prepare()
        with self.cue(15, 'listen', 'Press Play in the bottom transport.\nListen for one clear sound to follow.'):
            self.steps(click(TRANSPORT), dict(op='cue', holdMs=450), shot('playing'))
            require(playing(self.frame('playing')), 'Playback did not start')
        with self.cue(24, 'stage', 'Choose Stage at the top. The dots show\nwhere sounds sit around the listener.'):
            self.steps(dict(op='click', point=[177, 60]), wait('stageLayoutTwo'), shot('stage'))
        with self.cue(33, 'reference', 'Open Acoustic Environment on the right.\nThe unchecked box gives us a reference.'):
            self.steps(dict(op='click', point=[1350, 112]), wait(SIMULATION, checked=False),
                       shot('reference'))
            self.progress('reference')
        with self.cue(43, 'small-room', 'Enable Acoustic Simulation. Small Room\nadds walls, furniture and reflections.'):
            self.steps(click(SIMULATION), dict(op='cue', holdMs=650), wait(SIMULATION, checked=True),
                       wait('Small Room', checked=True), wait(LIVE), shot('small-room'))
            self.progress('small-room')
        with self.cue(53, 'split', 'Choose the second layout at bottom left.\nCompare the plan and perspective views.'):
            self.steps(click('stageLayoutTwo'), dict(op='cue', holdMs=350),
                       wait('stageLayoutTwo', checked=True), shot('split'))
            self.viewport(False)
        with self.cue(62, 'perspective', 'Maximise the right view using the two\noverlapping rectangles in its corner.'):
            self.steps(dict(op='click', point=[991, 142]), shot('perspective'))
            self.viewport(True)
        with self.cue(71, 'orbit', 'Drag across empty space to orbit.\nFollow the blue paths to the walls.'):
            self.orbit('orbit')
        with self.cue(82, 'bypass', 'Uncheck the simulation box. Listen to\nthe same mix without the room effect.'):
            self.steps(click(SIMULATION), wait(SIMULATION, checked=False), shot('bypass'))
            self.progress('bypass')
        with self.cue(92, 'restore', 'Switch it back on. Check for the green\nmessage confirming live propagation.'):
            self.steps(click(SIMULATION), wait(SIMULATION, checked=True),
                       wait('Small Room', checked=True), wait(LIVE), shot('restore'))
            self.progress('restore')
        with self.cue(102, 'studio', 'Above the transport, pick the third icon\nin the A.E. row for Small Studio.'):
            self.venue('Small Studio', 'studio')
        with self.cue(114, 'garden', 'Pick the tree icon for Small Open Garden.\nLook at the space above the listener.'):
            self.venue('Small Open Garden', 'garden')
        with self.cue(126, 'control-studio', 'Choose Compact Control Studio to hear\nthe mix in an enclosed space again.'):
            self.venue('Compact Control Studio', 'control-studio')
        with self.cue(138, 'return-orbit', 'Drag back across the empty margin.\nFind the mixing desk and side walls.'):
            self.orbit('return-orbit', reverse=True)
        with self.cue(149, 'medium-room', 'Try Medium Room. Can you still pick out\nthe sound you chose at the beginning?'):
            self.venue('Medium Room', 'medium-room')
        with self.cue(162, 'return-room', 'Pick the house icon for Small Room.\nHow clear is that sound now?'):
            self.venue('Small Room', 'return-room')
        with self.cue(173, 'restore-split', 'Use the overlapping rectangles again\nto bring both views back.'):
            self.viewport(True)
            self.steps(dict(op='click', point=[992, 141]), wait('stageLayoutTwo', checked=True),
                       shot('restore-split'))
            self.viewport(False)
        with self.cue(182, 'single', 'Select the first layout at bottom left\nto return to a single stage view.'):
            self.steps(click('stageLayoutSingle'), wait('stageLayoutSingle', checked=True), shot('single'))
        with self.cue(190, 'reference-again', 'Turn simulation off for a final check\nagainst the original mix.'):
            self.steps(wait(LIVE), click(SIMULATION), wait(SIMULATION, checked=False), shot('reference-again'))
            self.progress('reference-again')
        with self.cue(200, 'pause', 'Press Pause. The playhead stays here\nso you can resume from this point.'):
            self.steps(click(TRANSPORT), dict(op='cue', holdMs=400), shot('paused'),
                       dict(op='cue', holdMs=800), shot('held'))
            before, after = self.frame('paused'), self.frame('held')
            # The thumb turns grey at pause. Check that the filled rail is
            # still present and that the timecode stays fixed across captures.
            clock = (418, 882, 562, 907)
            rail = after.crop((425, 869, 425+round(900*self.last), 875)).convert('L')
            require(not playing(before) and not playing(after) and rail.getextrema()[1] > 130
                    and not ImageChops.difference(before, after).crop(clock).getbbox(),
                    'Playhead did not pause')
        with self.cue(209, 'home', 'Return to Home. For your next comparison,\nfollow a different sound in the mix.'):
            self.steps(dict(op='click', point=[68, 63]), wait('Album Timeline'),
                       wait('Spherify — '+SONG, role='window'), shot('home'))
            require(not playing(self.frame('home')), 'Playback resumed')
        end = self.epoch + max(LENGTH, self.events[-1]['startMs']/1000 + 4)
        time.sleep(.75 if quick else max(0, end-time.monotonic()))
        self.elapsed = round((time.monotonic()-self.epoch)*1000)

    def finish(self, movie):
        result = movie['steps'][0]['result']
        duration = result['durationMs']
        require(result['appAudio'] and result['fps'] == 60, 'Expected 60 fps and application audio')
        stats = self.diagnostics()
        guard = stats['watchdog'] or {}
        require(guard.get('checks', 0) and guard.get('captures', 0)
                and guard.get('state') in ('clear', 'covered'), 'Visual watchdog was unavailable')
        (self.run/'frames'/'Tutorial.srt').write_text(subtitles(self.events, duration), encoding='utf-8')
        summary = dict(quick=self.quick, cues=len(self.events), elapsedMs=self.elapsed,
                       durationMs=duration, recordingDriftMs=duration-self.elapsed)
        if not self.quick:
            summary.update(targetMs=LENGTH*1000, maxCueDelayMs=max(e['lateMs'] for e in self.events))
        (self.run/'result.json').write_text(json.dumps(summary, indent=2))
        print(summary, flush=True)
        require(abs(duration-self.elapsed) < 1000, 'Recording clock diverged from the lesson')
        if not self.quick:
            require(abs(self.elapsed-LENGTH*1000) < 1000, 'Lesson overran the planned duration')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project', type=Path)
    parser.add_argument('--quick', action='store_true', help='Rehearse every cue with shorter holds and drags')
    args = parser.parse_args()
    require(args.project.name == SONG+'.spherify' and args.project.is_dir(), 'Expected the song bundle')
    run = Path(tempfile.mkdtemp(prefix='tutorial-', dir=os.environ['AGENT_BUILD_DIR']))
    print(run, flush=True)
    with launch(run, args.project, True) as proc:
        os.environ.pop('MAGISTER_NATIVE_CONTROLS', None)
        os.environ['MAGISTER_WATCHDOG'] = 'visual'
        client = Client()
        try:
            tour = Tutorial(run, client)
            os.environ['MAGISTER_WATCHDOG'] = 'off'
            recorder = Client()
            try:
                sid = recorder.call('open', app=ALIAS)['session']
                recorder.call('record_start', session=sid, name='Tutorial.mp4', fps=60)
                try:
                    tour.lesson(args.quick)
                finally:
                    movie = recorder.call('record_stop', session=sid)
                    (run/'movie.json').write_text(json.dumps(movie, indent=2))
                tour.finish(movie)
            finally:
                recorder.stop()
        finally:
            client.stop()
    # The launch context revokes the grant, requests a normal application
    # quit and waits for the process. Check the settings it actually saved.
    settings = run/'home/Library/Application Support/Sonus Immersivus/Spherify/Spherify.settings'
    flags = ET.parse(settings).findall("./VALUE[@name='mcp.server.enabled']")
    shutdown = dict(exitCode=proc.returncode, mcpDisabled=[v.get('val') for v in flags] == ['0'])
    (run/'shutdown.json').write_text(json.dumps(shutdown, indent=2))
    require(proc.returncode == 0 and shutdown['mcpDisabled'], shutdown)
    print(shutdown, flush=True)


if __name__ == '__main__':
    main()
