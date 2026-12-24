"""Offline MCP lifecycle, including the file allowlist and a closed handle."""
from pathlib import Path
import os
import sys
from client import Client

path = str((Path(os.getenv('MAGISTER_SAMPLES', 'samples')) / sys.platform / 'independent.png').resolve())
os.environ['MAGISTER_IMAGE'] = path
c = Client()
try:
    denied = c.request('tools/call',dict(name='magister_open',arguments={'image':path+'.other'}))
    assert denied['isError']
    session = c.call('open', image=path)['session']
    tree = c.call('snapshot', session=session)
    assert tree['origin']=='image' and tree['capabilities']['pointer'] is False
    assert len(c.call('find',session=session,selector={'name':'Render Preview'})['matches']) == 1
    assert c.call('changes',session=session,**{'from':1})['kind']=='unchanged'
    assert c.call('status',session=session)['rev']==1
    assert c.call('close',session=session)['closed']
    assert c.request('tools/call',dict(name='magister_status',arguments={'session':session}))['isError']
    print('PASS image grant, MCP tools, close and rejection')
finally:
    c.stop()
