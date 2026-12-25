"""Read one authenticated surface. The outer grant also pins process lifetime."""
import hmac
import json
import os
import struct

from magister_sdk import _MAX, _address, _apply, _connect, _mac, _require, _secret, _tree


def _exchange(directory, pid, expected, mode, base):
    try:
        key = _secret(directory)
        identity = _mac(key, b'pin:' + str(pid).encode()).hex()
        if expected is not None and not hmac.compare_digest(identity, expected):
            raise RuntimeError('PUBLISHER_CHANGED')
        with _connect(_address(key), pid) as stream:
            challenge = stream.receive(32)
            header = struct.pack('!cQ', mode, base) + os.urandom(32)
            proof = _mac(key, b'Q'+challenge+header)
            stream.send(header+proof)
            size, = struct.unpack('!I', stream.receive(4))
            _require(0 < size <= _MAX)
            tag = stream.receive(32)
            data = stream.receive(size)
            _require(hmac.compare_digest(tag, _mac(key, b'A'+proof+data)))
            stream.send(b'.')
        reply = json.loads(data.decode('utf-8'))
        _require(type(reply) is dict)
        if reply.get('kind') == 'stale':
            raise RuntimeError('PUBLISHER_STALE')
        return identity, reply
    except (OSError, EOFError):
        raise RuntimeError('PUBLISHER_UNAVAILABLE') from None
    except (TypeError, RecursionError, ValueError):
        raise RuntimeError('PUBLISHER_INVALID') from None


def pin(directory, pid):
    identity, reply = _exchange(directory, pid, None, b'P', 0)
    if reply != {'kind': 'hello'}:
        raise RuntimeError('PUBLISHER_INVALID')
    return identity


def _nodes(tree):
    # Never return mutable references into the patch base. The worker attaches
    # observation IDs, applies redaction and clips rectangles in place.
    result = []
    for item in tree:
        node = dict(item, identity=('sdk', item['key']), sources=['sdk'],
                    children=_nodes(item.get('children', [])))
        if 'box' in item:
            node['box'] = item['box'].copy()
        if item.get('sensitive'):
            node.pop('key')
        result.append(node)
    return result


class Client:
    def __init__(self, directory, pid, pin):
        if not pin:
            raise RuntimeError('PUBLISHER_INVALID')
        self._target = directory, pid, pin
        self._sequence = 0
        self._keys = self._retired = set()

    def check(self):
        _, reply = _exchange(*self._target, b'C', self._sequence)
        if reply != {'kind': 'alive'}:
            raise RuntimeError('PUBLISHER_INVALID')
        return True

    def read(self):
        _, reply = _exchange(*self._target, b'R', self._sequence)
        try:
            seq = reply['sequence']
            _require(type(seq) is int and 0 < seq <= (1 << 63)-1)
            if reply['kind'] == 'unchanged':
                _require(seq == self._sequence)
            else:
                _require(seq > self._sequence)
                if reply['kind'] == 'seed':
                    size = reply['size']
                    tree, index = _tree(size, reply['children'])
                else:
                    _require(reply['kind'] == 'patch' and self._sequence and seq == self._sequence+1
                             and type(reply['base']) is int and reply['base'] == self._sequence)
                    size = self._size
                    tree, index = _apply(size, self._tree, reply['edits'])
                _require(self._retired.isdisjoint(index))
                retired = self._retired.union(self._keys - index.keys())
                _require(len(retired) <= 50000)
                self._sequence, self._size, self._tree = seq, size, tree
                self._keys, self._retired = set(index), retired
            return dict(sequence=seq, size=self._size.copy(), children=_nodes(self._tree))
        except (KeyError, TypeError, ValueError, RecursionError):
            raise RuntimeError('PUBLISHER_INVALID') from None
