"""Fixture-only Chromium DevTools pipe for renderer failure and reloading.

The inspector receives only the original browser PID. This helper has no
network endpoint and can only attach to the test page in its own browser.
"""
from contextlib import contextmanager, ExitStack
import json
import os
import queue
import subprocess
import sys
import threading
import time


@contextmanager
def launch_browser(command, exercise_loss):
    with ExitStack() as files:
        options = dict(stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if exercise_loss:
            # Chromium reads and writes NUL-delimited JSON over two inherited
            # pipes. Windows takes explicit handles, POSIX uses fd 3 and 4.
            command = [*command, '--remote-debugging-pipe', '--disable-breakpad']
            read, write = os.pipe()
            child_in = files.enter_context(os.fdopen(read, 'rb', buffering=0))
            send = files.enter_context(os.fdopen(write, 'wb', buffering=0))
            read, write = os.pipe()
            receive = files.enter_context(os.fdopen(read, 'rb', buffering=0))
            child_out = files.enter_context(os.fdopen(write, 'wb', buffering=0))
            fds = child_in.fileno(), child_out.fileno()
            if sys.platform == 'win32':
                import msvcrt
                handles = [msvcrt.get_osfhandle(fd) for fd in fds]
                for handle in handles:
                    os.set_handle_inheritable(handle, True)
                info = subprocess.STARTUPINFO()
                info.lpAttributeList = {'handle_list': handles}
                options['startupinfo'] = info
                command.append('--remote-debugging-io-pipes='+','.join(map(str, handles)))
            else:
                # Do the descriptor remap after close_fds, in a clean process
                # which execs Chromium with the very same PID.
                options['pass_fds'] = fds
                setup = ('import os,sys; '
                         'os.dup2(int(sys.argv[1]),3); os.dup2(int(sys.argv[2]),4); '
                         'os.execvp(sys.argv[3],sys.argv[3:])')
                command = [sys.executable, '-c', setup, *map(str, fds), *command]
        with subprocess.Popen(command, **options) as browser:
            try:
                pipe = None
                if exercise_loss:
                    child_in.close()
                    child_out.close()
                    pipe = DevTools(send, receive)
                yield browser, pipe
            finally:
                if browser.poll() is None:
                    browser.terminate()
                try:
                    browser.wait(timeout=6)
                except subprocess.TimeoutExpired:
                    browser.kill()
                    browser.wait()
                time.sleep(.4)


class DevTools:
    def __init__(self, send, receive):
        self.send = send
        self.replies = queue.Queue()
        self.session = None
        self.seq = 0
        threading.Thread(target=self.read, args=(receive,), daemon=True).start()

    def read(self, receive):
        pending = b''
        try:
            while chunk := receive.read(65536):
                *messages, pending = (pending+chunk).split(b'\0')
                for message in messages:
                    self.replies.put(json.loads(message))
                if len(pending) > 1_048_576:
                    raise ValueError('Oversized DevTools message')
        except (ValueError, OSError) as error:
            self.replies.put(error)
        finally:
            self.replies.put(EOFError('DevTools pipe closed'))

    def call(self, method, event=None, **params):
        self.seq += 1
        request = dict(id=self.seq, method=method, params=params)
        if self.session:
            request['sessionId'] = self.session
        self.send.write(json.dumps(request).encode()+b'\0')
        deadline = time.monotonic()+8
        while True:
            try:
                msg = self.replies.get(timeout=max(0, deadline-time.monotonic()))
            except queue.Empty:
                raise TimeoutError(event or method) from None
            if isinstance(msg, Exception):
                raise msg
            if msg.get('sessionId') != self.session:
                continue
            if msg.get('id') == self.seq:
                if 'error' in msg:
                    raise RuntimeError(method, msg['error'])
                if not event:
                    return msg['result']
            if event and msg.get('method') == event:
                return msg.get('params', {})

    def attach(self, page):
        # Retain this one target session across reloads. Never select another
        # page if the target exits instead of recovering.
        targets = self.call('Target.getTargets')['targetInfos']
        target, = [t['targetId'] for t in targets if t['type'] == 'page' and t['url'] == page]
        self.session = self.call('Target.attachToTarget', targetId=target, flatten=True)['sessionId']
        self.call('Inspector.enable')

    def lose(self):
        self.call('Page.crash', event='Inspector.targetCrashed')

    def reload(self):
        self.call('Page.reload', event='Inspector.targetReloadedAfterCrash', ignoreCache=True)
