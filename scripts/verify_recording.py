"""Check a local Magister MP4 with FFprobe, full FFmpeg decoding and NumPy.

Encoded timestamps measure playback cadence. Image differences measure visual
activity only. Neither can determine how often the OS delivered a new frame.
"""
import argparse
from fractions import Fraction
import json
import math
import os
from pathlib import Path
import subprocess
import sys

import numpy as np


def probe(movie):
    encoder = os.getenv('MAGISTER_FFMPEG') or 'ffmpeg'
    default_probe = str(Path(encoder).with_name('ffprobe' + Path(encoder).suffix))
    query = ['-v', 'error', '-show_entries',
             'packet=stream_index,pts,duration:packet_side_data=skip_samples:'
             'stream=index,codec_name,codec_type,'
             'time_base,width,height,sample_rate,channels,start_time,duration',
             '-of', 'json', str(movie)]
    meta = json.loads(subprocess.check_output(
        [os.getenv('MAGISTER_FFPROBE') or default_probe, *query]))
    for stream in meta['streams']:
        tick = float(Fraction(stream['time_base']))
        # H.264 B-frames can be stored out of presentation order.
        packets = sorted((p for p in meta['packets'] if p['stream_index'] == stream['index']),
                         key=lambda packet: packet['pts'])
        if not packets:
            raise ValueError('Empty stream')
        pts, lengths = np.asarray([(p['pts'], p['duration']) for p in packets],
                                  dtype=np.float64).T * tick
        stream['priming'] = sum(d.get('skip_samples', 0)
                                for d in packets[0].get('side_data_list', []))
        stream.update(pts=pts, lengths=lengths, tick=tick,
                      duration=float(stream['duration']), start=float(stream['start_time']))
    return meta['streams']


def decoded(movie, block, *output):
    command = [os.getenv('MAGISTER_FFMPEG') or 'ffmpeg', '-nostdin', '-v', 'error',
               '-xerror', '-threads', '2', '-i', str(movie), '-threads', '1',
               *output, 'pipe:1']
    with subprocess.Popen(command, stdout=subprocess.PIPE) as proc:
        try:
            while chunk := proc.stdout.read(block):
                yield chunk
            if proc.wait():
                raise RuntimeError('FFmpeg decode failed')
        finally:
            if proc.poll() is None:
                proc.kill()


def video_check(movie, video, args, failures):
    pts = video['pts']
    times = pts - pts[0]
    tick = video['tick']
    fps = args.fps
    durations = np.diff(times)
    if len(pts) < 2 or np.any(durations <= 0) or video['duration'] <= 0:
        raise ValueError('Invalid video timestamps')
    errors = np.abs(times - np.arange(len(times))/fps)
    slack = tick + 1e-6
    cadence_errors = int(np.count_nonzero(np.abs(durations - 1/fps) > slack))
    duration = video['duration']
    if (cadence_errors or errors.max() > slack or abs(duration-len(pts)/fps) > slack
            or abs(video['start']-pts[0]) > slack):
        failures.append('video cadence')
    if duration + slack < args.min_seconds:
        failures.append('duration')

    # Keep one thumbnail at a time and preserve all timestamps, including holds.
    size = 160*90
    frames = decoded(movie, size, '-map', '0:v:0', '-vf',
                     'scale=160:90:flags=area,format=gray', '-fps_mode', 'passthrough',
                     '-enc_time_base:v', '1/1000000', '-f', 'rawvideo')
    prior = None
    motion = []
    for raw in frames:
        if len(raw) != size:
            raise ValueError('Partial video frame')
        current = np.frombuffer(raw, np.uint8).astype(np.int16)
        if prior is not None:
            motion.append(np.abs(current-prior).mean())
        prior = current
    if len(motion)+1 != len(pts) or prior is None:
        raise ValueError('Video decode count disagrees with packet count')
    changes = np.asarray(motion)
    # Low residuals can be compression noise. A static UI can legitimately hold.
    changed = changes >= .10
    boundaries = np.concatenate(([0.], times[1:][changed], [duration]))
    windows = []
    for i in range(math.floor(duration + 1e-6)):
        start, end = np.searchsorted(times, [i-1e-7, i+1-1e-7])
        # Attribute the gap at a second boundary to the arriving frame.
        left, right = max(0, start-1), max(0, end-1)
        windows.append(dict(second=i, frames=int(end-start),
                            maxGapMs=round(float(durations[left:right].max(initial=0))*1000, 4),
                            changed=int(changed[left:right].sum())))
    counts = [w['frames'] for w in windows]
    result = dict(codec=video['codec_name'], width=video['width'], height=video['height'],
                  frames=len(pts), durationSeconds=duration, fps=round(len(pts)/duration, 5),
                  minFramesPerFullSecond=min(counts, default=None),
                  maxFramesPerFullSecond=max(counts, default=None),
                  fullSeconds=len(counts), targetFps=fps, intervalErrors=cadence_errors,
                  maxGridErrorMs=round(float(errors.max())*1000, 4),
                  maxGapMs=round(float(durations.max())*1000, 4),
                  changedThumbnails=int(changed.sum()), identicalThumbnails=int((changes == 0).sum()),
                  longestLowMotionSeconds=round(float(np.diff(boundaries).max()), 4))
    if args.windows:
        result['windows'] = windows
    return result


def levels(power):
    # Silence has no finite dB representation.
    return [round(10*math.log10(x), 2) if x else None for x in power]


def audio_check(movie, audio, video, args, failures):
    rate = int(audio['sample_rate'])
    channels = audio['channels']
    if rate != args.audio_rate or channels != 2:
        failures.append('audio format')
    total = np.zeros(channels)
    count = 0
    windows = []
    for raw in decoded(movie, 4*rate*channels, '-map', '0:a:0', '-f', 'f32le'):
        pcm = np.frombuffer(raw, '<f4').reshape(-1, channels)
        if not np.isfinite(pcm).all():
            raise ValueError('Invalid audio samples')
        power = np.einsum('ij,ij->j', pcm, pcm, dtype=np.float64)
        total += power
        count += len(pcm)
        windows.append(power / len(pcm))
    if not count:
        raise ValueError('No decoded audio')
    rms = levels(total/count)
    if any(x is None or x < -70 for x in rms):
        failures.append('silent channel')
    # ScreenCaptureKit's AAC track can include all 2,112 priming samples in
    # its duration even when its declared start has already skipped them.
    audible_start = audio['pts'][0] + audio['priming']/rate
    start = audible_start - video['start']
    end = start + count/rate - video['duration']
    if max(abs(start), abs(end)) * 1000 > args.max_skew_ms:
        failures.append('audio/video timeline mismatch')
    # MP4 may shorten the final packet's duration or report discarded padding.
    span = audio['pts'][-1] + audio['lengths'][-1] - audible_start
    if abs(count/rate-span) > audio['lengths'].max() + 1/rate:
        failures.append('audio sample count')
    gaps = np.diff(audio['pts']) - audio['lengths'][:-1]
    if np.any(np.abs(gaps) > 1.01/rate):
        failures.append('audio timestamp discontinuity')
    active = [i for i, power in enumerate(windows) if power.max() >= 1e-7]
    result = dict(codec=audio['codec_name'], channels=channels, sampleRate=rate,
                  samplesPerChannel=count, durationSeconds=round(count/rate, 6), rmsDbfs=rms,
                  audibleWindows=len(active), totalWindows=len(windows),
                  firstAudibleSecond=active[0] if active else None,
                  lastAudibleSecond=active[-1] if active else None,
                  startOffsetMs=round(start*1000, 3), endOffsetMs=round(end*1000, 3),
                  maxPacketDiscontinuityMs=round(float(np.abs(gaps).max(initial=0))*1000, 4))
    if args.windows:
        result['rmsDbfsBySecond'] = [levels(power) for power in windows]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('movie', type=Path)
    parser.add_argument('--fps', type=int, default=60)
    parser.add_argument('--audio-rate', type=int, default=48000)
    parser.add_argument('--silent', action='store_true', help='Require video with no audio track')
    parser.add_argument('--min-seconds', type=float, default=0)
    parser.add_argument('--max-skew-ms', type=float, default=100)
    parser.add_argument('--windows', action='store_true', help='Include per-second detail')
    args = parser.parse_args()
    if args.fps <= 0 or args.audio_rate <= 0 or args.min_seconds < 0 or args.max_skew_ms < 0:
        parser.error('Expected positive rates and nonnegative time limits')
    movie = args.movie.resolve(strict=True)
    failures = []
    streams = probe(movie)
    video, = [s for s in streams if s['codec_type'] == 'video']
    audio = [s for s in streams if s['codec_type'] == 'audio']
    result = dict(video=video_check(movie, video, args, failures))
    if len(audio) != (0 if args.silent else 1):
        failures.append('audio track count')
    elif audio:
        result['audio'] = audio_check(movie, audio[0], video, args, failures)
    print(json.dumps(dict(ok=not failures, failures=failures, **result), allow_nan=False))
    return int(bool(failures))


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as error:
        print(json.dumps(dict(ok=False, failures=[str(error)])))
        sys.exit(1)
