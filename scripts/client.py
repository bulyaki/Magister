"""Minimal, independent JSON-RPC MCP client. No SDK or server internals."""
import json
import os
import subprocess
import time


class Client:
    def __init__(self):
        self.p = subprocess.Popen([os.getenv('MAGISTER_BIN', 'magister'), 'mcp'],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.seq = 0
        self.request('initialize', dict(protocolVersion='2025-11-25', capabilities={},
                                       clientInfo=dict(name='magister-smoke', version='1')))
        self.send(dict(method='notifications/initialized'))
        tools = self.request('tools/list', {})['tools']
        assert {t['name'] for t in tools} == {'magister_'+name for name in
                                               ('open','snapshot','changes','find','status','close',
                                                'act','run_scenario','screenshot','record_start','record_stop')}

    def send(self, msg):
        self.p.stdin.write(json.dumps(dict(jsonrpc='2.0', **msg)).encode()+b'\n')
        self.p.stdin.flush()

    def request(self, method, params):
        self.seq += 1
        start = time.perf_counter_ns()
        self.send(dict(id=self.seq, method=method, params=params))
        while True:
            raw = self.p.stdout.readline()
            self.elapsed = (time.perf_counter_ns()-start)/1e6
            self.size = len(raw)
            assert raw, self.p.poll()
            data = json.loads(raw)
            if 'id' in data:
                assert data['id'] == self.seq and 'result' in data, data
                return data['result']

    def call(self, tool, **args):
        r = self.request('tools/call', dict(name='magister_'+tool, arguments=args))
        assert not r.get('isError'), r
        value = r['structuredContent']
        assert json.loads(r['content'][0]['text']) == value
        return value

    def stop(self):
        self.p.stdin.close()
        self.p.wait(timeout=5)
        assert self.p.returncode == 0
