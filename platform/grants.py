"""Short-lived read-only grants managed by the local operator, never by MCP.

MAGISTER_GRANTS must name a trusted private directory. The owner is the
authority, including other processes running as that user. On Windows the
operator must provision a private inherited ACL, for example under the user's
local profile. We check ownership and reject reparse points, not arbitrary ACLs.
"""
import ctypes as ct
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
import time
import uuid


_LIMIT = 16384
_ALIAS = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}')


if sys.platform == 'darwin':
    # PROC_PIDTBSDINFO, <sys/proc_info.h>. Keep the binding across cached reads.
    class _BSDInfo(ct.Structure):
        _fields_ = [('flags', ct.c_uint32), ('status', ct.c_uint32),
                    ('xstatus', ct.c_uint32), ('pid', ct.c_uint32),
                    ('ids', ct.c_uint32 * 8), ('names', ct.c_char * 48),
                    ('misc', ct.c_uint32 * 6), ('seconds', ct.c_uint64),
                    ('microseconds', ct.c_uint64)]

    _pidinfo = ct.CDLL('/usr/lib/libproc.dylib').proc_pidinfo
    _pidinfo.argtypes = [ct.c_int, ct.c_int, ct.c_uint64, ct.c_void_p, ct.c_int]


def _require(ok, code='INVALID_GRANT'):
    if not ok:
        raise RuntimeError(code)


def _integer(n, low, high):
    return type(n) is int and low <= n <= high


def _alias(app):
    _require(isinstance(app, str) and _ALIAS.fullmatch(app) and app != 'StudioDemo')
    # Also avoid case folding, reserved Windows names and alternate data streams.
    return hashlib.sha256(app.encode('ascii')).hexdigest() + '.grant'


def _windows_owned(path):
    from ctypes import wintypes as wt
    adv = ct.windll.advapi32
    owner, descriptor = ct.c_void_p(), ct.c_void_p()
    # SE_FILE_OBJECT, OWNER_SECURITY_INFORMATION
    if adv.GetNamedSecurityInfoW(str(path), 1, 1, ct.byref(owner), None, None, None,
                                 ct.byref(descriptor)):
        return False
    try:
        # Current process token pseudo-handle, TokenUser. SID_AND_ATTRIBUTES
        # starts with a PSID. The caller owns the token information buffer.
        token, needed = wt.HANDLE(-4), wt.DWORD()
        adv.GetTokenInformation(token, 1, None, 0, ct.byref(needed))
        if not 0 < needed.value < 65536:
            return False
        buf = ct.create_string_buffer(needed.value)
        return (adv.GetTokenInformation(token, 1, buf, len(buf), ct.byref(needed))
                and adv.EqualSid(owner, ct.c_void_p.from_buffer(buf)))
    finally:
        ct.windll.kernel32.LocalFree(descriptor)


def _private(path, info, directory):
    code = 'GRANT_DIRECTORY_UNSAFE' if directory else 'INVALID_GRANT'
    _require(stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode), code)
    if os.name == 'nt':
        _require(not info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
                 and _windows_owned(path), code)
    else:
        _require(info.st_uid == os.geteuid() and not info.st_mode & 0o077, code)


def _directory(create=False):
    location = os.environ.get('MAGISTER_GRANTS')
    _require(location and Path(location).is_absolute(), 'GRANT_DIRECTORY_REQUIRED')
    root = Path(location)
    try:
        if create:
            root.mkdir(mode=0o700, exist_ok=True)
        _private(root, root.lstat(), True)
    except FileNotFoundError:
        if create:
            raise RuntimeError('GRANT_DIRECTORY_UNSAFE') from None
        raise RuntimeError('TARGET_NOT_GRANTED') from None
    except OSError:
        raise RuntimeError('GRANT_DIRECTORY_UNSAFE') from None
    return root


def _birth(pid):
    """Identify a live process without reading its command line or window names."""
    try:
        if sys.platform == 'linux':
            # The command name can include ')' and is not necessarily UTF-8.
            fields = Path(f'/proc/{pid}/stat').read_bytes().rsplit(b')', 1)[1].split()
            _require(fields[0] not in (b'Z', b'X', b'x'), 'TARGET_GONE')
            boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
            return f'{boot}:{int(fields[19])}'
        if sys.platform == 'darwin':
            info = _BSDInfo()
            n = _pidinfo(pid, 3, 0, ct.byref(info), ct.sizeof(info))
            _require(n == ct.sizeof(info) and info.pid == pid and info.status != 5,
                     'TARGET_GONE')
            return f'{info.seconds}:{info.microseconds}'
        if sys.platform == 'win32':
            kernel = ct.windll.kernel32
            kernel.OpenProcess.restype = ct.c_void_p
            # SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION
            handle = ct.c_void_p(kernel.OpenProcess(0x101000, False, pid))
            _require(handle.value, 'TARGET_GONE')
            try:
                times = [ct.c_uint64() for _ in range(4)]
                _require(kernel.GetProcessTimes(handle, *(ct.byref(t) for t in times))
                         and kernel.WaitForSingleObject(handle, 0) == 258, 'TARGET_GONE')
                return str(times[0].value)
            finally:
                kernel.CloseHandle(handle)
    except (OSError, IndexError, ValueError):
        pass
    raise RuntimeError('TARGET_GONE')


def _validate(data):
    _alias(data['app'])
    _require(_integer(data['pid'], 1, 2**31-1))
    _require(_integer(data['ttl'], 1, 86400))
    window, masks, sdk = data['window'], data['masks'], data['sdk']
    _require(window is None or _integer(window, 1, 2**64-1))
    _require(isinstance(masks, list) and len(masks) <= 64 and (not masks or window is not None))
    for mask in masks:
        _require(isinstance(mask, list) and len(mask) == 4
                 and all(_integer(n, 0 if i < 2 else 1, 32768) for i, n in enumerate(mask)))
    if sdk is not None:
        _require(window is None and isinstance(sdk, str) and '\0' not in sdk
                 and len(sdk) <= 2048 and Path(sdk).is_absolute())


def _record(path):
    try:
        info = path.lstat()
        _private(path, info, False)
        _require(info.st_size <= _LIMIT and info.st_nlink == 1)
        flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
        with os.fdopen(os.open(path, flags | getattr(os, 'O_BINARY', 0)), 'rb') as file:
            _require(os.path.samestat(info, os.fstat(file.fileno())))
            raw = file.read(_LIMIT+1)
        _require(len(raw) <= _LIMIT)
        data = json.loads(raw)
        _require(isinstance(data, dict) and set(data) == {
            'version', 'id', 'app', 'pid', 'birth', 'issued', 'ttl', 'window', 'masks', 'sdk', 'pin'})
        _validate(data)
        _require(_integer(data['version'], 1, 1) and _alias(data['app']) == path.name
                 and _integer(data['issued'], 1, 2**63-1) and isinstance(data['birth'], str)
                 and isinstance(data['id'], str) and uuid.UUID(data['id']).version == 4)
        pin = data['pin']
        _require(pin is None if data['sdk'] is None else
                 isinstance(pin, str) and re.fullmatch('[a-f0-9]{64}', pin))
        return data
    except FileNotFoundError:
        raise RuntimeError('TARGET_NOT_GRANTED') from None
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        raise RuntimeError('INVALID_GRANT') from None


def _remaining(data):
    elapsed = time.time_ns() // 1_000_000 - data['issued']
    _require(0 <= elapsed < data['ttl']*1000, 'GRANT_EXPIRED')
    _require(_birth(data['pid']) == data['birth'], 'TARGET_CHANGED')
    return (data['ttl']*1000-elapsed)/1000


def _public(data):
    return dict(app=data['app'], pid=data['pid'], expiresUnixMs=data['issued']+data['ttl']*1000,
                window=data['window'], capture=data['window'] is not None,
                sdk=data['sdk'] is not None, maskCount=len(data['masks']))


class Grant:
    def __init__(self, app):
        self._file = _alias(app)
        self._data = data = _record(_directory()/self._file)
        self._deadline = time.monotonic() + _remaining(data)
        self.pid, self.window = data['pid'], data['window']
        self.masks = [list(mask) for mask in data['masks']]
        self.sdk, self.pin = data['sdk'], data['pin']

    def public(self):
        return _public(self._data)

    def check(self):
        try:
            current = _record(_directory()/self._file)
        except RuntimeError as error:
            if str(error) == 'TARGET_NOT_GRANTED':
                raise RuntimeError('GRANT_REVOKED') from None
            raise
        _require(self._data == current, 'GRANT_REVOKED')
        _require(time.monotonic() < self._deadline, 'GRANT_EXPIRED')
        _remaining(current)


def manage(request):
    _require(isinstance(request, dict))
    op = request.get('op')
    _require(op in ('grant', 'revoke', 'list'))
    if op == 'list':
        try:
            root = _directory()
        except RuntimeError as error:
            if str(error) == 'TARGET_NOT_GRANTED':
                return dict(grants=[])
            raise
        entries = []
        for path in root.glob('*.grant'):
            _require(len(entries) < 1024, 'GRANT_LIMIT')
            data = _record(path)
            entry = _public(data)
            try:
                _remaining(data)
                entry['status'] = 'active'
            except RuntimeError as error:
                entry['status'] = str(error)
            entries.append(entry)
        return dict(grants=sorted(entries, key=lambda x: x['app']))
    app = request.get('app')
    filename = _alias(app)
    if op == 'revoke':
        path = _directory()/filename
        try:
            path.unlink()
        except FileNotFoundError:
            raise RuntimeError('TARGET_NOT_GRANTED') from None
        except OSError:
            raise RuntimeError('GRANT_REVOKE_FAILED') from None
        return dict(app=app, revoked=True)
    data = dict(version=1, id=str(uuid.uuid4()), app=app, pid=request.get('pid'),
                ttl=request.get('ttl'), window=request.get('window'),
                masks=request.get('masks', []), sdk=request.get('sdk'), pin=None)
    _validate(data)
    root = _directory(create=True)
    data['birth'] = _birth(data['pid'])
    if data['sdk'] is not None:
        import publisher
        data['pin'] = publisher.pin(data['sdk'], data['pid'])
    data['issued'] = time.time_ns() // 1_000_000
    _remaining(data)
    raw = json.dumps(data, ensure_ascii=False).encode()
    _require(len(raw) <= _LIMIT)
    try:
        # Publish a complete record without replacing a concurrently created
        # grant. The private staging file and final name share a filesystem.
        staging = tempfile.NamedTemporaryFile(dir=root, delete=False)
        try:
            with staging:
                staging.write(raw)
            os.link(staging.name, root/filename)
        finally:
            os.unlink(staging.name)
    except FileExistsError:
        raise RuntimeError('GRANT_EXISTS') from None
    except OSError:
        raise RuntimeError('GRANT_WRITE_FAILED') from None
    return _public(data)
