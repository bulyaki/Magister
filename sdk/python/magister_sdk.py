"""Opt-in local publisher for Magister. Standard-library Python 3.13+."""
from contextlib import contextmanager
import hmac
import json
import math
import os
from pathlib import Path
import re
import socket
import stat
import struct
import sys
import threading
import time

_VERSION = b"magister-publisher/1\0"
_MAX = 1 << 20
_TIMEOUT = 2
_TOKEN = re.compile(r'[a-zA-Z0-9_.-]{1,96}')
_STATES = {'visible', 'enabled', 'expanded'}
_EDIT = _STATES | {'name', 'value', 'box'}


def _require(condition):
    if not condition:
        raise ValueError('PUBLISHER_INVALID')


def _encode(value):
    data = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()
    _require(len(data) <= _MAX)
    return data


def _tree(size, children):
    """Validate and detach the tree on both sides of the transport."""
    _require(type(size) is list and len(size) == 2 and
             all(type(n) is int and 1 <= n <= 131072 for n in size))
    index = {}

    def visit(nodes, depth, private):
        _require(type(nodes) is list and depth <= 48 and len(nodes) <= 10000)
        result = []
        for node in nodes:
            _require(type(node) is dict and node.keys() <= _EDIT | {'role', 'key', 'sensitive', 'children'})
            key = node.get('key')
            _require(type(key) is str and _TOKEN.fullmatch(key) and key not in index and len(index) < 10000)
            role = node.get('role')
            _require(type(role) is str and _TOKEN.fullmatch(role))
            _require(type(node.get('sensitive', False)) is bool)
            hidden = private or node.get('sensitive', False)
            out = dict(key=key, role=role)
            if hidden:
                out['sensitive'] = True
            if 'box' in node:
                box = node['box']
                _require(type(box) is list and len(box) == 4 and all(type(v) is int for v in box))
                x, y, w, h = box
                _require(x >= 0 and y >= 0 and w > 0 and h > 0 and x+w <= size[0] and y+h <= size[1])
                out['box'] = box.copy()
            for field in _STATES.intersection(node):
                _require(node[field] is None or type(node[field]) is bool)
                out[field] = node[field]
            if not hidden:
                for field in ('name', 'value'):
                    if field in node:
                        value = node[field]
                        _require((type(value) is str and len(value) <= 4096) or
                                 (field == 'value' and (type(value) is bool or
                                  (type(value) is int and -(1 << 63) <= value < 1 << 63) or
                                  (type(value) is float and math.isfinite(value)))))
                        out[field] = value
            index[key] = out
            nested = visit(node.get('children', []), depth+1, hidden)
            if nested:
                out['children'] = nested
            result.append(out)
        return result

    return visit(children, 0, False), index


def _apply(size, children, edits):
    _require(type(edits) is list and 0 < len(edits) <= 10000)
    tree, index = _tree(size, children)
    for edit in edits:
        _require(type(edit) is dict and 'key' in edit and len(edit) > 1 and edit.keys() <= _EDIT | {'key'})
        key = edit['key']
        _require(type(key) is str and key in index and not index[key].get('sensitive'))
        # Validate every edit before encoding the ordered batch. A later
        # write to the same field must not hide an invalid earlier value.
        node = index[key]
        checked, _ = _tree(size, [dict(edit, role=node['role'])])
        node.update(checked[0])
    return tree, index


def _key_path(directory, create=False):
    root = Path(directory)
    _require(root.is_absolute())
    if create:
        root.mkdir(mode=0o700, exist_ok=True)
    folder = root / 'access'
    for path in (root, folder):
        if create and path == folder:
            # Windows 3.13+ restricts new mode 0700 directories to this
            # user and administrators. Never reuse an existing credential.
            folder.mkdir(mode=0o700)
        st = path.lstat()
        _require(stat.S_ISDIR(st.st_mode))
        if os.name == 'nt':
            _require(not st.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
        else:
            _require(st.st_uid == os.getuid() and st.st_mode & 0o077 == 0)
    return folder / 'publisher.key'


def _secret(directory):
    path = _key_path(directory)
    info = path.lstat()
    _require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
    if os.name == 'nt':
        _require(not info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    else:
        _require(info.st_uid == os.getuid() and info.st_mode & 0o077 == 0)
    fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) |
                 getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NONBLOCK', 0))
    with os.fdopen(fd, 'rb') as f:
        _require(os.path.samestat(info, os.fstat(fd)))
        key = f.read(33)
    _require(len(key) == 32)
    return key


def _mac(key, data):
    return hmac.digest(key, _VERSION + data, 'sha256')


def _address(key):
    name = 'magister-' + _mac(key, b'address').hex()[:40]
    # A full user directory can exceed sockaddr_un.sun_path on macOS.
    return (r'\\.\pipe' + '\\' + name if os.name == 'nt' else '/tmp/' + name + '.sock')


def _remaining(deadline):
    left = deadline-time.monotonic()
    if left <= 0:
        raise TimeoutError()
    return left


if os.name == 'nt':
    import _winapi as win
    import ctypes as ct
    from ctypes import wintypes as wt

    _peer = ct.WinDLL('kernel32', use_last_error=True).GetNamedPipeServerProcessId
    _peer.argtypes = [wt.HANDLE, ct.POINTER(wt.ULONG)]
    _peer.restype = wt.BOOL

    def _complete(op, deadline):
        try:
            if win.WaitForMultipleObjects([op.event], False, int(1000*_remaining(deadline))) != 0:
                raise TimeoutError()
        except BaseException:
            op.cancel()
            op.GetOverlappedResult(True)
            raise
        count, error = op.GetOverlappedResult(True)
        if error:
            raise OSError(error, 'Pipe error')
        return count

    def _pipe(address):
        # One duplex byte stream, local clients only, no additional instances.
        return win.CreateNamedPipe(address, win.PIPE_ACCESS_DUPLEX | win.FILE_FLAG_OVERLAPPED |
                                   win.FILE_FLAG_FIRST_PIPE_INSTANCE, 0x8, 1, 65536, 4096, 0, win.NULL)


class _Channel:
    def __init__(self, handle):
        self.handle = handle
        self.deadline = time.monotonic() + _TIMEOUT

    def send(self, data):
        if os.name == 'nt':
            op, _ = win.WriteFile(self.handle, data, overlapped=True)
            if _complete(op, self.deadline) != len(data):
                raise OSError('Short write')
        else:
            self.handle.settimeout(_remaining(self.deadline))
            self.handle.sendall(data)

    def receive(self, length):
        data = bytearray()
        while len(data) < length:
            n = length-len(data)
            if os.name == 'nt':
                op, _ = win.ReadFile(self.handle, n, overlapped=True)
                count = _complete(op, self.deadline)
                chunk = op.getbuffer()[:count]
            else:
                self.handle.settimeout(_remaining(self.deadline))
                chunk = self.handle.recv(n)
            if not chunk:
                raise EOFError()
            data.extend(chunk)
        return bytes(data)


@contextmanager
def _connect(address, pid):
    if os.name == 'nt':
        deadline = time.monotonic() + _TIMEOUT
        while True:
            try:
                # SECURITY_SQOS_PRESENT | SECURITY_IDENTIFICATION
                h = win.CreateFile(address, win.GENERIC_READ | win.GENERIC_WRITE, 0, win.NULL,
                                   win.OPEN_EXISTING, win.FILE_FLAG_OVERLAPPED | 0x110000, win.NULL)
                break
            except OSError as e:
                if e.winerror not in (2, win.ERROR_PIPE_BUSY):
                    raise
                time.sleep(min(.005, _remaining(deadline)))
        try:
            peer = wt.ULONG()
            if not _peer(h, ct.byref(peer)) or peer.value != pid:
                raise RuntimeError('PUBLISHER_CHANGED')
            yield _Channel(h)
        finally:
            win.CloseHandle(h)
    else:
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(_TIMEOUT)
            sock.connect(address)
            if sys.platform == 'darwin':
                peer = sock.getsockopt(0, 2)  # SOL_LOCAL, LOCAL_PEERPID
            else:
                peer, uid, _ = struct.unpack('iII', sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
                _require(uid == os.getuid())
            if peer != pid:
                raise RuntimeError('PUBLISHER_CHANGED')
            yield _Channel(sock)


class Publisher:
    """Create one instance per visible application surface. Explicitly close when hidden."""

    def __init__(self, directory, *, ttl=30):
        _require(type(ttl) in (int, float) and 0 < ttl <= 300)
        self._ttl = ttl
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._sequence = 0
        self._retired = set()
        self._index = {}
        self._full = self._delta = None
        self._key = os.urandom(32)
        self._address = _address(self._key)
        self._path = _key_path(directory, create=True)
        self._listener = None
        self._bound = False
        try:
            if os.name == 'nt':
                self._listener = _pipe(self._address)
            else:
                self._listener = socket.socket(socket.AF_UNIX)
                self._listener.bind(self._address)
                self._bound = True
                os.chmod(self._address, 0o600)
                self._listener.listen(8)
                self._listener.settimeout(.1)
            fd = os.open(self._path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, 'O_BINARY', 0), 0o600)
            with os.fdopen(fd, 'wb') as f:
                f.write(self._key)
            self._thread = threading.Thread(target=self._serve, daemon=True)
            self._thread.start()
        except BaseException:
            self.close()
            raise

    def _commit(self, size, children, edits=None):
        _require(not self._stop.is_set())
        if edits is None:
            tree, index = _tree(size, children)
        else:
            if time.monotonic() >= self._expires:
                raise ValueError('PUBLISHER_STALE')
            tree, index = _apply(size, children, edits)
        _require(self._retired.isdisjoint(index))
        retired = self._retired.union(self._index.keys() - index.keys())
        _require(len(retired) <= 50000)
        sequence = self._sequence+1
        # Sensitive keys become opaque instance-local IDs before serialisation.
        wire = tree
        if any(node.get('sensitive') for node in index.values()):
            wire, keys = _tree(size, tree)
            for k, node in keys.items():
                if node.get('sensitive'):
                    node['key'] = _mac(self._key, b'private:' + k.encode()).hex()
        full = _encode(dict(kind='seed', sequence=sequence, size=size, children=wire))
        delta = None
        if edits is not None:
            delta = _encode(dict(kind='patch', sequence=sequence, base=self._sequence, edits=edits))
        self._size, self._tree, self._index = size.copy(), tree, index
        self._retired = retired
        self._sequence, self._full, self._delta = sequence, full, delta
        self._expires = time.monotonic() + self._ttl
        return sequence

    def seed(self, size, children):
        with self._lock:
            return self._commit(size, children)

    def patch(self, base, edits):
        with self._lock:
            if type(base) is not int or not self._sequence or base != self._sequence:
                raise ValueError('PUBLISHER_BASE_MISMATCH')
            return self._commit(self._size, self._tree, edits)

    def update(self, key, **fields):
        with self._lock:
            if not self._sequence:
                raise ValueError('PUBLISHER_BASE_MISMATCH')
            return self._commit(self._size, self._tree, [dict(key=key, **fields)])

    def heartbeat(self):
        with self._lock:
            _require(not self._stop.is_set() and self._sequence)
            if time.monotonic() >= self._expires:
                raise ValueError('PUBLISHER_STALE')
            self._expires = time.monotonic() + self._ttl

    def _reply(self, mode, base):
        with self._lock:
            if self._stop.is_set():
                raise EOFError()
            if mode == b'P':
                return b'{"kind":"hello"}'
            if not self._sequence or time.monotonic() >= self._expires:
                return b'{"kind":"stale"}'
            if mode == b'C':
                return b'{"kind":"alive"}'
            _require(mode == b'R')
            if base == self._sequence:
                return _encode(dict(kind='unchanged', sequence=base))
            if self._delta and base+1 == self._sequence:
                return self._delta
            return self._full

    def _respond(self, stream):
        challenge = os.urandom(32)
        stream.send(challenge)
        request = stream.receive(73)
        _require(hmac.compare_digest(request[41:], _mac(self._key, b'Q'+challenge+request[:41])))
        mode, base = struct.unpack('!cQ', request[:9])
        body = self._reply(mode, base)
        stream.send(struct.pack('!I', len(body)) + _mac(self._key, b'A'+request[41:]+body) + body)
        stream.receive(1)  # Wait for the reader before closing a Windows pipe.

    def _serve(self):
        while not self._stop.is_set():
            try:
                if os.name == 'nt':
                    if self._listener is None:
                        # A slow previous reader may still hold the last
                        # instance. Avoid a busy loop until it is released.
                        time.sleep(.005)
                        self._listener = _pipe(self._address)
                    h = self._listener
                    try:
                        op = win.ConnectNamedPipe(h, overlapped=True)
                        _complete(op, time.monotonic()+.2)
                        self._respond(_Channel(h))
                    finally:
                        win.CloseHandle(h)
                        self._listener = None
                        if not self._stop.is_set():
                            self._listener = _pipe(self._address)
                else:
                    sock, _ = self._listener.accept()
                    with sock:
                        self._respond(_Channel(sock))
            except (OSError, EOFError, ValueError):
                continue

    def close(self):
        if self._stop.is_set():
            return
        self._stop.set()
        if hasattr(self, '_thread') and self._thread.is_alive():
            self._thread.join(_TIMEOUT+.5)
        if self._listener is not None:
            if os.name == 'nt':
                win.CloseHandle(self._listener)
            else:
                self._listener.close()
                if self._bound:
                    Path(self._address).unlink(missing_ok=True)
        self._path.unlink(missing_ok=True)
        self._path.parent.rmdir()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
