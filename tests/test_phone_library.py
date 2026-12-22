"""Lab shares only the selected fields, only after an explicit connection."""
import json
from pathlib import Path
import socket
import sys
import tempfile
import time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from window import History
from phone_library import PAGE,reply
from phone_protocol import Writer,read_frame,control,MAX_FRAME
from phone_input import Companion

def wait(test):
    deadline = time.monotonic()+4
    while not test() and time.monotonic()<deadline:
        time.sleep(.01)
    assert test()

class Fixture:
    def __init__(self,lab):
        self.pc,self.mobile=socket.socketpair()
        self.mobile.settimeout(3)
        self.writer=Writer(self.mobile)
        self.writer.command('hello',version=1,rate=16000,format='s16le-mono',lab=lab)
    def connect(self,address):pass
    def recv(self,n):return self.pc.recv(n)
    def sendall(self,data):self.pc.sendall(data)
    def close(self):
        try:self.pc.shutdown(socket.SHUT_RDWR)
        except OSError:pass
        self.pc.close()

with tempfile.TemporaryDirectory() as temp:
    history=History(Path(temp)/'scratch.jsonl',7)
    for i in range(PAGE+3):
        history.append('Sample '+str(i))
    history.items[-1].update(draft={'prompts':['Example prompt.'],'vault_ctx':'PRIVATE CONTEXT','notes':'PRIVATE NOTES'})
    history.items[0]['t']=0
    opened=[]
    def handle(msg):return reply(history,msg,opened.append)
    def exchange(**message):
        peer.writer.command('library',request='token',**message)
        wait(lambda:not link.library.empty())
        link.serve_library(handle)
        _,payload=read_frame(peer.mobile)
        assert b'PRIVATE' not in payload and b'vault' not in payload and b'notes' not in payload
        obj=control(payload)
        assert obj['op']=='library' and obj['request']=='token'
        return obj
    link=Companion()
    for lab in (True,False):
        peer=Fixture(lab)
        try:link.connect('test',lambda:peer,lab=not lab)
        except ValueError:pass
        else:raise AssertionError('Mismatched device mode accepted')
        peer.mobile.close()
    peer=Fixture(False)
    link.connect('regular',lambda:peer)
    assert control(read_frame(peer.mobile)[1])['op']=='hello_ack'
    peer.writer.command('library',request='x',action='list')
    wait(lambda:not link.connected)
    assert link.library.empty() and not opened
    peer.mobile.close()
    peer=Fixture(False)
    link.connect('regular',lambda:peer,share_history=True)
    ack=control(read_frame(peer.mobile)[1])
    assert ack['history'] and ack['paste'] and not link.lab
    pasted=[]
    def handle(msg):return reply(history,msg,paste=lambda text:pasted.append(text) or True)
    row=exchange(action='list')['items'][0]
    assert not row['drafted']
    assert not exchange(action='detail',id=row['id'])['prompts']
    assert exchange(action='open',id=row['id'])['error']
    assert exchange(action='paste',id=row['id'],text='untrusted')['pasted']
    assert pasted==[history.items[-1]['text']]
    link.close()
    assert not link.share_history
    peer.mobile.close()
    def handle(msg):return reply(history,msg,opened.append,lambda text:pasted.append(text) or True)
    peer=Fixture(True)
    link.connect('experimental',lambda:peer,lab=True)
    assert control(read_frame(peer.mobile)[1])['op']=='hello_ack'
    a=exchange(action='list',offset=0)
    assert a['more'] and len(a['items'])==PAGE and a['items'][0]['drafted']
    b=exchange(action='list',offset=PAGE)
    assert not b['more'] and len(b['items'])==2 and b['items'][-1]['text']=='Sample 1'
    key=a['items'][0]['id']
    assert exchange(action='detail',id=key)['prompts']==['Example prompt.']
    assert exchange(action='open',id=key)['opened'] and opened==[history.items[-1]]
    assert exchange(action='list',offset=-1)['error']
    history.items[-1]['text']='Changed'
    assert exchange(action='open',id=key)['error'] and len(opened)==1
    history.append('🌍'*70000)
    history.items[-1]['draft']={'prompts':['🌍'*60000]*15}
    huge=exchange(action='detail',id=exchange(action='list')['items'][0]['id'])
    assert huge['truncated'] and len(json.dumps(huge))<MAX_FRAME
    full=huge['text']
    page=huge
    while 'next' in page:
        assert page['next']==len(full)
        page=exchange(action='detail',id=huge['id'],offset=page['next'])
        assert len(json.dumps(page))<MAX_FRAME and page['text']
        full+=page['text']
    assert full==history.items[-1]['text']
    assert exchange(action='detail',id=huge['id'],offset=-1)['error']
    assert exchange(action='paste',id=key)['error'] and len(pasted)==1
    assert exchange(action='paste',id=huge['id'])['pasted'] and pasted[-1]==full
    peer.writer.command('library',request='stale',action='open',id=key)
    wait(lambda:not link.library.empty())
    link.close()
    link.serve_library(handle)
    assert len(opened)==1 and not link.lab
    peer.mobile.close()
print('Lab opt-in, redaction, paging, retention, stale IDs, bounded details, open and disconnect passed.')
