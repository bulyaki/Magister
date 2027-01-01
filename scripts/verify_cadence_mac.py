"""Measure actual changing frames in an opt-in Magister recording on macOS 15+.

From the checkout run python scripts/verify_cadence_mac.py --seconds 30.
--audio plays a quiet 997 Hz diagnostic tone and grants this process's audio.
The fixture stays behind other windows by default and accepts no user input.
"""
import argparse
import json
import math
import os
from pathlib import Path
import select
import subprocess
import tempfile
import time

import numpy as np

from client import Client
from verify_granted import cli
from verify_recording import decoded, probe


def measure(movie):
    video, = [stream for stream in probe(movie) if stream['codec_type'] == 'video']
    # The middle of the frame intersects all 18 cells, even with the title bar.
    # Average each cell independently, preserving duplicate frames in the MP4.
    codes = []
    for row in decoded(movie, 18, '-an', '-vf', 'crop=iw:8:0:ih/2-4,scale=18:1:flags=area',
                       '-fps_mode', 'passthrough', '-pix_fmt', 'gray', '-f', 'rawvideo'):
        if len(row) != 18 or row[0] - row[-1] < 150:
            raise ValueError(f'Unreadable counter at frame {len(codes)}')
        midpoint = (row[0]+row[-1])/2
        codes.append(sum((v > midpoint) << i for i, v in enumerate(row[1:-1])))
    if len(codes) != len(video['pts']) or len(codes) < 2:
        raise ValueError('Empty or truncated video')
    gaps = [(b-a) & 0xffff for a, b in zip(codes, codes[1:])]
    if max(gaps) >= 32768 or not any(gaps):
        raise ValueError('Counter moved backwards or never changed')
    fresh = [True, *(g > 0 for g in gaps)]
    # Count only complete seconds and never treat a duplicate at a boundary as fresh.
    seconds = [0] * math.floor(video['duration'])
    for pts, changed in zip(video['pts'], fresh):
        index = math.floor(pts - video['pts'][0] + 1e-8)
        if index < len(seconds):
            seconds[index] += changed
    return dict(width=video['width'], height=video['height'], duration=video['duration'],
                frames=len(codes), freshFrames=sum(fresh), repeatedFrames=gaps.count(0),
                freshHz=sum(fresh)/video['duration'], freshPerSecond=seconds,
                # On a display above 60 Hz a 60 fps recording will normally skip ticks.
                skippedDisplayTicks=sum(max(g-1, 0) for g in gaps))


def tone_check(movie):
    # Test the recorded signal, including on hosts with a quiet output device.
    # A non-empty AAC track alone does not establish successful app capture.
    block = 48000*2*4
    frequencies = []
    for raw in decoded(movie, block, '-map', '0:a:0', '-f', 'f32le'):
        if len(raw) == block:
            samples = np.frombuffer(raw, '<f4').reshape(-1, 2)
            power = np.abs(np.fft.rfft(samples, axis=0))
            frequencies.append(np.argmax(power, axis=0))
    if not frequencies or not np.all(np.abs(np.array(frequencies)-997) <= 1):
        raise ValueError('Expected 997 Hz on both recorded channels')
    return len(frequencies)


def record(run, info, args):
    alias = 'Cadence'
    cli('grant', '--app', alias, '--pid', str(info['pid']), '--window', str(info['window']),
        '--record', '--output', str(run/'frames'), '--ttl', str(math.ceil(args.seconds)+60),
        *(['--record-app-audio'] if args.audio else []))
    try:
        client = Client()
        try:
            sid = client.call('open', app=alias)['session']
            client.call('record_start', session=sid, name='Cadence.mp4', fps=60)
            time.sleep(args.seconds)
            result = client.call('record_stop', session=sid)
            client.call('close', session=sid)
            return result
        finally:
            client.stop()
    finally:
        cli('revoke', '--app', alias)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seconds', type=float, default=30)
    parser.add_argument('--audio', action='store_true', help='Play and capture the quiet test tone')
    parser.add_argument('--front', action='store_true', help='Order in front without taking focus')
    args = parser.parse_args()
    if not 2 <= args.seconds <= 300:
        parser.error('Expected 2 to 300 seconds')
    root = Path(os.environ['AGENT_BUILD_DIR'])/'cadence-mac'
    root.mkdir(exist_ok=True)
    run = Path(tempfile.mkdtemp(dir=root, prefix='take-'))
    print(run, flush=True)
    binary = root/'fixture'
    source = Path('demo/cadence_mac.m')
    if not binary.exists() or source.stat().st_mtime_ns > binary.stat().st_mtime_ns:
        subprocess.run(['xcrun', 'clang', '-fobjc-arc', '-mmacosx-version-min=15.0', '-O2',
                        '-Wall', '-Wextra', '-Werror', '-framework', 'AppKit', '-framework',
                        'AVFoundation', '-framework', 'QuartzCore', str(source), '-o', str(binary)],
                       check=True)
    for key in ('MAGISTER_APP', 'MAGISTER_PID', 'MAGISTER_FIXTURE', 'MAGISTER_DEMO_SDK'):
        os.environ.pop(key, None)
    os.environ.update(MAGISTER_GRANTS=str(run/'grants'), MAGISTER_WATCHDOG='off')
    with subprocess.Popen([str(binary), str(int(args.audio)), str(int(args.front))],
                          stdout=subprocess.PIPE) as app:
        try:
            if not select.select([app.stdout], [], [], 12)[0]:
                raise TimeoutError('No display link updates from the fixture')
            info = json.loads(app.stdout.readline())
            if info['pid'] != app.pid or info['window'] <= 0:
                raise ValueError('Fixture did not publish its own window')
            print(info, flush=True)
            result = record(run, info, args)
        finally:
            if app.poll() is None:
                app.terminate()
    movie = run/'frames'/'Cadence.mp4'
    measured = measure(movie)
    meta = result['steps'][0]['result']
    if (measured['frames'] != meta['frames'] or measured['duration'] < args.seconds - 1/60
            or abs(measured['duration'] - measured['frames']/60) > .001):
        raise ValueError('Recording is short or its decoded duration disagrees with the frame count')
    if args.audio:
        measured['toneSeconds'] = tone_check(movie)
    elif any(stream['codec_type'] == 'audio' for stream in probe(movie)):
        raise ValueError('Silent grant produced an audio track')
    report = dict(source=info, movie=str(movie), recording=result, measured=measured)
    (run/'report.json').write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps(report), flush=True)


if __name__ == '__main__':
    main()
