"""Persistent HWND video with optional process-tree audio, on one MTA thread."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
import ctypes as ct
import json
import math
import os
import subprocess
import time

import live
from media import _capture_tree, _publish, _video_pixels, _writer


def _check(grant, target):
    native = _capture_tree(grant, target)
    scope, transform, size = live.geometry(target, native)
    if transform.get('origin') != list(scope[:2]) or transform['scale'] != scope[4]/96:
        raise RuntimeError('STALE_FRAME')
    if scope != getattr(target, 'captured_scope', scope):
        raise RuntimeError('STALE_FRAME')
    target.captured_scope = scope
    grant.check()
    return size


@contextmanager
def _stream(grant, size):
    path = os.environ.get('MAGISTER_WINDOWS_CAPTURE_DLL', '')
    if not os.path.isabs(path):
        raise RuntimeError('NATIVE_RECORDING_UNAVAILABLE')
    try:
        dll = ct.WinDLL(path)
        ptr = ct.c_void_p
        dll.magister_video_open.argtypes = [ptr, ct.c_uint32, ct.c_int, ct.c_int]
        dll.magister_video_open.restype = ptr
        dll.magister_video_read.argtypes = [ptr, ptr, ct.c_int]
        dll.magister_video_close.argtypes = [ptr]
        dll.magister_video_close.restype = None
        if grant.app_audio:
            dll.magister_audio_start.argtypes = [ptr]
            dll.magister_audio_read.argtypes = [ptr, ptr, ct.c_uint32, ct.POINTER(ct.c_int64)]
    except (OSError, AttributeError):
        raise RuntimeError('NATIVE_RECORDING_UNAVAILABLE') from None
    combase = ct.WinDLL('combase')
    if combase.RoInitialize(1) < 0:  # RO_INIT_MULTITHREADED
        raise RuntimeError('NATIVE_RECORDING_UNAVAILABLE')
    stream = None
    try:
        stream = dll.magister_video_open(grant.window, grant.pid, *size)
        if not stream:
            raise RuntimeError('WINDOW_CAPTURE_FAILED')
        yield dll, stream
    finally:
        if stream:
            dll.magister_video_close(stream)
        combase.RoUninitialize()


class _Audio:
    def __init__(self, dll, stream, output):
        self.read = dll.magister_audio_read
        self.stream = stream
        self.output = output
        self.buffer = ct.create_string_buffer(48000*4)
        self.offset = ct.c_int64()
        self.samples = 0
        status = dll.magister_audio_start(stream)
        if status < 0:
            raise RuntimeError(f'APP_AUDIO_UNAVAILABLE_{status & 0xffffffff:08X}')

    def drain(self, elapsed):
        while True:
            count = self.read(self.stream, self.buffer, len(self.buffer)//4, ct.byref(self.offset))
            if count < 0:
                raise RuntimeError('APP_AUDIO_FAILED')
            if not count:
                return
            # Reinsert gaps when the application stops rendering. Timestamp
            # jitter below one engine period must not split adjacent packets.
            offset = self.offset.value
            if offset > 48000*(elapsed+1):
                raise RuntimeError('APP_AUDIO_TIMESTAMP_INVALID')
            if offset > self.output.tell()//4 + 480:
                self.output.seek(offset*4)
            self.output.write(memoryview(self.buffer).cast('B')[:count*4])
            self.samples += count


def _pixels(buffer, size, pointer):
    if pointer is None:
        return buffer
    from PIL import Image
    # The overlay uses black and white, so it works on either channel order.
    image = Image.frombuffer('RGBX', size, buffer, 'raw', 'RGBX', 0, 1)
    return _video_pixels(image, pointer, ())


def _capture(control, grant, size, meta, pipe, pcm):
    fps = meta['fps']
    with _stream(grant, size) as (dll, stream):
        pixels = ct.create_string_buffer(size[0]*size[1]*4)
        if dll.magister_video_read(stream, pixels, 1):
            raise RuntimeError('WINDOW_CAPTURE_FAILED')
        grant.check()
        audio = _Audio(dll, stream, pcm) if pcm else None
        start = time.monotonic()
        pipe.write(pixels)
        frames = samples = 1
        print(json.dumps(dict(meta, recording=True)), flush=True)
        while True:
            remaining = start + frames/fps - time.monotonic()
            if remaining > 0:
                control.done.wait(min(.04, remaining) if audio else remaining)
            stopped = control.done.is_set()
            if stopped and control.stop is None:
                raise RuntimeError('RECORDING_ABORTED')
            elapsed = (control.stop if stopped else time.monotonic()) - start
            if audio:
                audio.drain(elapsed)
            due = math.ceil(elapsed*fps) if stopped else int(elapsed*fps)
            if due-frames > 3*fps:
                raise RuntimeError('ENCODER_OVERRUN')
            # Hold the last frame for missed ticks, never count those as samples.
            while frames < due:
                pipe.write(_pixels(pixels, size, control.position(start+frames/fps)))
                frames += 1
            if stopped:
                break
            if frames == due:
                status = dll.magister_video_read(stream, pixels, 0)
                if status not in (0, 4):  # 4 means no new compositor frame.
                    raise RuntimeError('WINDOW_CAPTURE_FAILED')
                samples += status == 0
                pipe.write(_pixels(pixels, size, control.position(start+frames/fps)))
                frames += 1
        if audio and not audio.samples:
            raise RuntimeError('APP_AUDIO_EMPTY')
        return frames, samples, audio.samples if audio else 0


def record(control, grant, target, dest, tmp, fps, encoder):
    if grant.masks or not grant.record:
        raise RuntimeError('RECORD_DENIED')
    size = _check(grant, target)
    width, height = size
    meta = dict(name=dest.name, width=width+width%2, height=height+height%2,
                fps=fps, appAudio=grant.app_audio)
    stage, raw = tmp/'video.mp4', tmp/'audio.pcm'
    with _writer(encoder, stage, width, height, fps, 'bgr0') as pipe, (
            raw.open('xb') if grant.app_audio else nullcontext()) as pcm:
        # Keep UI Automation in its original apartment. Never wait for a UIA
        # traversal on the video clock. A failed check discards the whole take.
        with ThreadPoolExecutor(max_workers=1) as worker:
            pending = worker.submit(_capture, control, grant, size, meta, pipe, pcm)
            try:
                while not pending.done() and not control.done.wait(.05):
                    _check(grant, target)
                frames, samples, audio_samples = pending.result()
            finally:
                control.done.set()
    _check(grant, target)
    if grant.app_audio:
        movie = tmp/'take.mp4'
        result = subprocess.run([
            encoder, '-nostdin', '-v', 'error', '-n', '-i', str(stage),
            '-f', 's16le', '-ar', '48000', '-ac', '2', '-i', str(raw),
            '-map', '0:v:0', '-map', '1:a:0', '-c:v', 'copy', '-c:a', 'aac',
            '-b:a', '192k', '-af', 'apad', '-t', str(frames/fps), '-movflags', '+faststart',
            str(movie)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=8)
        if result.returncode:
            raise RuntimeError('APP_AUDIO_MUX_FAILED')
        stage = movie
        meta.update(audioSamples=audio_samples, audioSampleRate=48000)
    live.check(target)
    return dict(meta, recording=False, frames=frames, samples=samples,
                durationMs=round(1000*frames/fps), bytes=_publish(grant, stage, dest))
