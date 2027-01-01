"""Operator-scoped window PNGs and H.264 recordings. App audio requires a separate grant."""
from contextlib import contextmanager
import json
import math
import os
from pathlib import Path
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

import live


def _destination(grant, name, suffix):
    if not grant or not grant.window or not grant.output:
        raise RuntimeError('EXPORT_DENIED')
    grant.check()
    if (not isinstance(name, str) or not name.endswith(suffix)
            or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_-]{0,95}', name[:-len(suffix)])
            or re.fullmatch(r'CON|PRN|AUX|NUL|(?:COM|LPT)[0-9]', name[:-len(suffix)], re.I)):
        raise RuntimeError('INVALID_MEDIA_NAME')
    dest = Path(grant.output)/name
    if os.path.lexists(dest):
        raise RuntimeError('OUTPUT_EXISTS')
    return dest


def _publish(grant, stage, dest):
    # Keep incomplete files private. A competing writer must never be replaced.
    stage.chmod(0o600)
    size = stage.stat().st_size
    if not size:
        raise RuntimeError('EXPORT_FAILED')
    grant.check()
    try:
        os.link(stage, dest)
    except FileExistsError:
        raise RuntimeError('OUTPUT_EXISTS') from None
    return size


def _capture_tree(grant, target):
    from worker import walk
    if sys.platform == 'darwin':
        native, _ = live.mac_capture_tree(grant, target)
    else:
        grant.check()
        if hasattr(target, 'pump'):
            target.pump()
        native, problems = target.native(False)
        if any(node.get('sensitive') for node in walk(native)):
            raise RuntimeError('CAPTURE_REDACTED')
        if set(problems) - {'polling'}:
            raise RuntimeError('CAPTURE_DENIED')
        grant.check()
        live.check(target)
    return native


def _frame(grant, target):
    from worker import mask_surface
    native = _capture_tree(grant, target)
    image, _ = live.capture(target, native)
    grant.check()
    if grant.masks:
        mask_surface(image, native[0], grant.masks)
    return image


def _video_pixels(image, pointer, masks):
    # Pointer updates arrive more often than desktop samples. Draw the
    # last verified point for each output timestamp, even on held frames.
    if pointer is None:
        return image.tobytes()
    from PIL import ImageDraw
    frame = image.copy()
    x, y = pointer
    draw = ImageDraw.Draw(frame)
    points = [(x+dx, y+dy) for dx, dy in (
        (0, 0), (0, 22), (6, 16), (11, 26), (16, 24), (11, 14), (20, 14))]
    draw.polygon(points, fill='black', outline='white', width=2)
    for x, y, w, h in masks:
        frame.paste((0, 0, 0), (x, y, x+w, y+h))
    return frame.tobytes()


def _screenshot(session, step):
    grant = session.grant
    dest = _destination(grant, step.get('name'), '.png')
    image = _frame(grant, session.target)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp)/'still.png'
        image.save(stage, format='PNG', compress_level=3)
        session.check_grant()
        size = _publish(grant, stage, dest)
    return dict(name=dest.name, width=image.width, height=image.height, bytes=size)


class Media:
    """One recorder per worker. Closing its input without stop discards the take."""

    def __init__(self):
        self._child = None

    @property
    def active(self):
        return self._child is not None

    def pointer(self, x, y):
        if self.active:
            try:
                # Best effort. Never wait for the encoder from an input handler.
                self._child.stdin.write(f'{x} {y}\n'.encode('ascii'))
            except OSError:
                pass

    def abort(self):
        child, self._child = self._child, None
        if child:
            child.stdin.close()
            try:
                child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
            child.stdout.close()

    def _response(self):
        try:
            reply = self._messages.get(timeout=10)
        except queue.Empty:
            raise RuntimeError('RECORDER_TIMEOUT') from None
        if not reply:
            raise RuntimeError('RECORDER_FAILED')
        if 'error' in reply:
            raise RuntimeError(reply['error'])
        return reply

    def _start(self, grant, step):
        if self.active:
            raise RuntimeError('ALREADY_RECORDING')
        if not grant or not grant.record:
            raise RuntimeError('RECORD_DENIED')
        dest = _destination(grant, step.get('name'), '.mp4')
        fps = step.get('fps', 10)
        if type(fps) is not int or not 1 <= fps <= 60:
            raise RuntimeError('INVALID_FPS')
        # Each native provider owns process-global state. Keep the recorder on
        # its own main thread, independent of the inspector and its OCR queue.
        child = self._child = subprocess.Popen(
            [sys.executable, '-B', '-u', str(Path(__file__).resolve())],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
        messages = self._messages = queue.SimpleQueue()

        def listen():
            try:
                for line in child.stdout:
                    messages.put(json.loads(line))
            finally:
                messages.put(None)

        threading.Thread(target=listen, daemon=True).start()
        try:
            request = json.dumps(dict(grant=grant._data, name=dest.name, fps=fps)).encode()+b'\n'
            if child.stdin.write(request) != len(request):
                raise RuntimeError('RECORDER_FAILED')
            reply = self._response()
            os.set_blocking(child.stdin.fileno(), False)
            return reply
        except BaseException:
            self.abort()
            raise

    def execute(self, session, step):
        try:
            session.check_grant()
            if step['op'] == 'screenshot':
                return _screenshot(session, step)
            if step['op'] == 'recordStart':
                return self._start(session.grant, step)
            if step['op'] != 'recordStop' or not self.active:
                raise RuntimeError('NOT_RECORDING')
            try:
                if self._child.poll() is None:
                    try:
                        if self._child.stdin.write(b'stop\n') != 5:
                            raise RuntimeError('RECORDER_FAILED')
                    except BrokenPipeError:
                        pass  # Return the recorder's original failure.
                return self._response()
            finally:
                self.abort()
        except OSError:
            raise RuntimeError('EXPORT_FAILED') from None


class _Controls:
    def __init__(self):
        from collections import deque
        self.path = deque(maxlen=512)
        self.pointer = self.stop = None
        self.done = threading.Event()
        threading.Thread(target=self._listen, daemon=True).start()

    def position(self, timestamp):
        while self.path and self.path[0][0] <= timestamp:
            self.pointer = self.path.popleft()[1]
        return self.pointer

    def _listen(self):
        try:
            # Avoid holding a buffered stdin lock during interpreter shutdown.
            for line in sys.stdin.buffer.raw:
                if line == b'stop\n':
                    self.stop = time.monotonic()
                    break
                x, y = line.split()
                self.path.append((time.monotonic(), (int(x), int(y))))
        finally:
            self.done.set()


@contextmanager
def _writer(encoder, stage, width, height, fps, pixel_format='rgb24'):
    cmd = [encoder, '-nostdin', '-v', 'error', '-n', '-f', 'rawvideo', '-pix_fmt', pixel_format,
           '-s', f'{width}x{height}', '-framerate', str(fps), '-i', 'pipe:0', '-an',
           '-vf', 'pad=ceil(iw/2)*2:ceil(ih/2)*2', '-pix_fmt', 'yuv420p', '-c:v', 'libx264',
           '-threads', '2', '-preset', 'ultrafast', '-crf', '18', '-movflags', '+faststart', str(stage)]
    process = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL)
    try:
        yield process.stdin
        process.stdin.close()
        if process.wait(timeout=5):
            raise RuntimeError('ENCODER_FAILED')
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        if not process.stdin.closed:
            try:
                process.stdin.close()
            except BrokenPipeError:
                pass


def _encode(control, grant, target, dest, stage, fps, encoder):
    before = time.monotonic()
    image = _frame(grant, target)
    latency = time.monotonic()-before
    width, height = image.size
    video = dict(name=dest.name, width=width+(width % 2), height=height+(height % 2), fps=fps)
    with _writer(encoder, stage, width, height, fps) as pipe:
        pixels = image.tobytes()
        pipe.write(pixels)
        pipe.flush()
        start = time.monotonic()
        frames = samples = 1
        print(json.dumps(dict(video, recording=True)), flush=True)
        while True:
            control.done.wait(max(0, start + frames/fps - latency - time.monotonic()))
            if not control.done.is_set():
                before = time.monotonic()
                fresh = _frame(grant, target)
                latency = .75*latency + .25*(time.monotonic()-before)
                if fresh.size != (width, height):
                    raise RuntimeError('STALE_FRAME')
                control.done.wait(max(0, start + frames/fps - time.monotonic()))
            finished = control.done.is_set()
            if finished and control.stop is None:
                raise RuntimeError('RECORDING_ABORTED')
            now = control.stop if finished else time.monotonic()
            # A slow capture holds the preceding frame for the intervening
            # ticks. Preserve elapsed playback time and report sample count.
            due = math.ceil((now-start)*fps) if finished else int((now-start)*fps)
            if due-frames > 3*fps:
                raise RuntimeError('ENCODER_OVERRUN')
            for _ in range(frames, due):
                position = control.position(start+frames/fps)
                pipe.write(_video_pixels(image, position, grant.masks))
                frames += 1
            if finished:
                break
            image = fresh
            position = control.position(start+frames/fps)
            pipe.write(_video_pixels(image, position, grant.masks))
            samples += 1
            frames += 1
    live.check(target)
    size = _publish(grant, stage, dest)
    return dict(video, recording=False, frames=frames, samples=samples,
                durationMs=round(1000*frames/fps), bytes=size)


def _check_mac_recording(grant, target, expected_size=None):
    roots, _ = live.mac_capture_tree(grant, target)
    scope, _, size = live.geometry(target, roots)
    if expected_size is not None and (scope != target.captured_scope or size != expected_size):
        raise RuntimeError('STALE_FRAME')
    target.captured_scope = scope
    live.check(target)
    grant.check()
    return size


def _record_mac(control, grant, target, dest, stage, fps):
    """Let ScreenCaptureKit synchronise a single window and its owner's audio."""
    import ctypes as ct
    from macos import ax
    if grant.masks or not grant.record or sys.platform != 'darwin':
        raise RuntimeError('RECORD_DENIED')
    # ScreenCaptureKit independently validates PID, window and pixel size.
    # No auxiliary still capture is needed to start or publish a movie.
    width, height = _check_mac_recording(grant, target)
    class Stats(ct.Structure):
        _fields_ = [('frames', ct.c_int64), ('samples', ct.c_int64),
                    ('sourceFrames', ct.c_int64), ('audioSamples', ct.c_int64),
                    ('maxGapMs', ct.c_double)]

    stats = Stats()
    ax.magister_record_begin.argtypes = [ct.c_uint32, ct.c_char_p, ct.c_int, ct.c_int,
                                         ct.c_int, ct.c_bool]
    ax.magister_record_begin.restype = ct.c_bool
    ax.magister_record_alive.restype = ct.c_bool
    ax.magister_record_end.argtypes = [ct.POINTER(Stats)]
    ax.magister_record_end.restype = ct.c_bool
    grant.check()
    if not ax.magister_record_begin(grant.window, os.fsencode(stage), fps, width, height, grant.app_audio):
        raise RuntimeError('NATIVE_RECORDING_UNAVAILABLE')
    meta = dict(name=dest.name, width=width, height=height, fps=fps, appAudio=grant.app_audio)
    try:
        grant.check()
        print(json.dumps(dict(meta, recording=True)), flush=True)
        while not control.done.wait(.05):
            if not ax.magister_record_alive():
                raise RuntimeError('NATIVE_RECORDING_FAILED')
            _check_mac_recording(grant, target, (width, height))
        if control.stop is None:
            raise RuntimeError('RECORDING_ABORTED')
    finally:
        ok = ax.magister_record_end(ct.byref(stats))
    if not ok or stats.frames <= 0:
        raise RuntimeError('NATIVE_RECORDING_FAILED')
    _check_mac_recording(grant, target, (width, height))
    size = _publish(grant, stage, dest)
    if grant.app_audio:
        meta.update(audioSamples=stats.audioSamples, audioSampleRate=48000)
    return dict(meta, recording=False, durationMs=round(stats.frames*1000/fps), bytes=size,
                frames=stats.frames, samples=stats.samples, sourceFrames=stats.sourceFrames,
                heldFrames=stats.frames-stats.samples, maxSourceGapMs=round(stats.maxGapMs, 2))


def _record():
    from grants import Grant
    from worker import platform_api
    request = json.loads(sys.stdin.buffer.readline())
    control = _Controls()
    grant = Grant(request['grant']['app'])
    if grant._data != request['grant'] or not grant.record:
        raise RuntimeError('GRANT_REVOKED')
    dest = _destination(grant, request['name'], '.mp4')
    encoder = shutil.which(os.environ.get('MAGISTER_FFMPEG', 'ffmpeg'))
    native_mac = sys.platform == 'darwin' and (grant.app_audio or (
        request['fps'] > 30 and not grant.masks))
    if not encoder and not native_mac:
        raise RuntimeError('FFMPEG_UNAVAILABLE')
    target = platform_api().Target(dict(pid=grant.pid, mode='native',
                                        liveCapture=True, handle=grant.window))
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        if sys.platform == 'win32' and not grant.masks and (
                grant.app_audio or os.environ.get('MAGISTER_WINDOWS_CAPTURE_DLL')):
            from windows_record import record
            return record(control, grant, target, dest, Path(tmp), request['fps'], encoder)
        if native_mac or grant.app_audio:
            return _record_mac(control, grant, target, dest, Path(tmp)/'take.mp4', request['fps'])
        return _encode(control, grant, target, dest, Path(tmp)/'take.mp4', request['fps'], encoder)


if __name__ == '__main__':
    try:
        result = _record()
    except Exception as error:
        code = str(error) if isinstance(error, RuntimeError) else ''
        result = dict(error=code if code.isidentifier() and code.isupper() else 'RECORDER_FAILED')
    print(json.dumps(result), flush=True)
