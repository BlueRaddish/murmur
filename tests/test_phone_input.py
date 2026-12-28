"""Run directly. Real stream framing + recorder transitions; optional local TTS decode.

The stream peer below is not a physical Bluetooth/Android microphone test.
"""
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import wave
from unittest.mock import MagicMock,patch,call

isolated = tempfile.TemporaryDirectory(prefix='murmur-phone-check-')
os.environ['APPDATA'] = isolated.name
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
import murmur
from phone_input import Companion
from phone_protocol import CONTROL,PCM,MAX_FRAME,Writer,read_frame,control

def eventually(predicate,seconds=5):
    deadline=time.monotonic()+seconds
    while not predicate() and time.monotonic()<deadline:
        time.sleep(.01)
    assert predicate(), 'Timed out waiting for expected state'

class Fragmented:
    def __init__(self,data): self.data=data
    def recv(self,n):
        result,self.data=self.data[:min(n,2)],self.data[min(n,2):]
        return result

payload=b'{"op":"hello"}'
assert control(read_frame(Fragmented(struct.pack('!IB',len(payload)+1,CONTROL)+payload))[1])['op']=='hello'
for bad in (struct.pack('!I',0),struct.pack('!I',MAX_FRAME+1),struct.pack('!IB',1,77),b'\0\0'):
    try: read_frame(Fragmented(bad))
    except (ValueError,EOFError): pass
    else: raise AssertionError('Malformed frame was accepted')

class SocketPeer:
    def __init__(self,pcm=None,lab=False,listening=False):
        self.options = {"listening": True} if listening else {}
        self.lab=lab
        self.pc,self.phone=socket.socketpair()
        self.pc.settimeout(8); self.phone.settimeout(8)
        self.writer=Writer(self.phone)
        self.allow_end=threading.Event(); self.allow_end.set()
        self.allow_start=threading.Event(); self.allow_start.set()
        self.start_seen=threading.Event()
        self.sessions=[]; self.errors=[]; self.messages=[]
        self.pcm=pcm if pcm is not None else np.arange(1000,dtype=np.int16).tobytes()
        self.closed=False
        self.thread=threading.Thread(target=self.run,daemon=True); self.thread.start()
    def connect(self,address): pass
    def recv(self,n): return self.pc.recv(n)
    def sendall(self,data): self.pc.sendall(data)
    def close(self):
        self.closed=True
        for s in (self.pc,self.phone):
            try: s.shutdown(socket.SHUT_RDWR)
            except OSError: pass
            s.close()
    def run(self):
        try:
            self.writer.command('hello',version=1,rate=16000,format='s16le-mono',lab=self.lab,**self.options)
            self.messages.append(control(read_frame(self.phone)[1]))
            assert self.messages[0]['op']=='hello_ack'
            while True:
                kind,data=read_frame(self.phone); message=control(data)
                self.messages.append(message)
                op=message['op']
                if op=='ping': self.writer.command('pong')
                elif op=='start':
                    token=uuid.UUID(message['id']); self.sessions.append(token)
                    self.start_seen.set()
                    assert self.allow_start.wait(5)
                    self.writer.command('started',id=str(token))
                    if len(self.sessions)>1:
                        self.writer.send(PCM,self.sessions[-2].bytes+b'\xff\x7f'*17)
                    split=(len(self.pcm)//4)*2
                    for i in range(0,split,640): self.writer.send(PCM,token.bytes+self.pcm[i:min(i+640,split)])
                elif op=='stop':
                    assert self.allow_end.wait(5)
                    token=uuid.UUID(message['id'])
                    split=(len(self.pcm)//4)*2
                    for i in range(split,len(self.pcm),640): self.writer.send(PCM,token.bytes+self.pcm[i:i+640])
                    self.writer.command('ended',id=str(token))
                elif op not in ('state','complete','enter_result','library','listening_ack'): raise AssertionError(op)
        except (EOFError,OSError):
            pass
        except Exception as exc:
            self.errors.append(repr(exc))

def app_for(bridge):
    app=murmur.Murmur.__new__(murmur.Murmur)
    app.cfg=dict(murmur.DEFAULTS,phone_enabled=True,streaming=False)
    app.phone=bridge; bridge.on_action=app._phone_action; bridge.on_lost=app._phone_lost; bridge.on_ready=app._phone_ready
    app.recorder=murmur.PhoneRecorder(bridge)
    app.ctl=threading.RLock(); app.lock=threading.Lock()
    app.recording=app.persistent=False; app.pending=0; app.take=None
    app._preparing=None; app.chord_arming=None; app.chord_stop_take=None
    app.plugins=None; app.voice_epoch=0; app.state='idle'
    app.on_state=lambda state:None
    app.on_text=lambda text:None
    app.texts=[]; app.audio_seen=[]
    app.typist=type('Sink',(),{'type':lambda _,text:app.texts.append(text)})()
    def transcribe(audio,prev=''):
        app.audio_seen.append(audio.copy()); return 'Stream fixture sentence.'
    app.transcribe=transcribe
    return app

def check_listening():
    first, second = Companion(), Companion()
    app = app_for(first)
    app.phones = (first, second)
    app.cfg.update(voice_enter_phrase='desktop only', model='private')
    saved = app.cfg.copy()
    desktop = dict(continuous_input=False, voice_enter_enabled=False, voice_enter_phrase='desktop only')
    mobile = dict(continuous_input=True, voice_enter_enabled=True, voice_enter_phrase='green radish')
    events = []
    class Sink:
        target = staticmethod(lambda: 42)
        def phone_key(self, text=None, *, expected=None):
            assert expected == 42
            events.append(text or '<Enter>')
            return True
    app.typist = Sink()
    def update(peer, settings, applied, ok=True):
        offset = len(peer.messages)
        peer.writer.command('listening', settings=settings)
        replies = lambda: [m for m in peer.messages[offset:] if m['op'] == 'listening_ack']
        eventually(replies)
        assert replies() == [dict(op='listening_ack', ok=ok, settings=applied)], replies()

    a, b = SocketPeer(b'', listening=True), SocketPeer(b'', listening=True)
    try:
        for phone, peer, name in ((first, a, 'Galaxy'), (second, b, 'Browser 1')):
            app._configure_phone(phone)
            phone.device_name = name
            phone.connect('fixture', lambda:peer)
            eventually(lambda:peer.messages)
            assert peer.messages[0]['listening'] == desktop
            assert phone.listening is None
        app.start(True)
        assert not app.recording and not a.sessions
        update(a, dict(mobile, voice_enter_phrase=' green   radish '), mobile)
        for bad in (None, {}, dict(mobile, model='tiny'), dict(mobile, continuous_input=1),
                    dict(mobile, voice_enter_enabled='true'), dict(mobile, voice_enter_phrase='!'),
                    dict(mobile, voice_enter_phrase='a'*81)):
            update(a, bad, mobile, False)
        update(b, desktop, desktop)
        assert app.phone_listening() == ('Galaxy', mobile)
        app.start(True)
        eventually(lambda:app.state == 'persistent')
        assert app.take.flow and app.take.flow.phrase == ('green', 'radish')
        update(a, desktop, mobile, False)
        with app.ctl:
            app.take.flow.target = 42
            app._paste_passage(app.take, 'Desktop only.')
            app._paste_passage(app.take, 'Green radish!', deadline=time.monotonic()+5)
        assert events == ['Desktop only.', '<Enter>'], events
        app.stop()
        eventually(lambda: not app.pending and first.session is None)
        b.writer.command('request_start', continuous=True)
        eventually(lambda:app.state == 'persistent')
        assert app.phone_listening() == ('Browser 1', desktop) and not app.take.flow
        app.stop()
        eventually(lambda: not app.pending and second.session is None)
        app._select_phone(first)
        assert app.phone_listening() == ('Galaxy', mobile)
        a.close()
        eventually(lambda:not first.connected)
        assert app.phone_listening() is None and app._listening_settings() is app.cfg
        legacy = SocketPeer(b'')
        first.connect('fixture', lambda:legacy)
        eventually(lambda:legacy.messages)
        assert 'listening' not in legacy.messages[0] and app.phone_listening() is None
        assert app.cfg == saved and not (a.errors or b.errors or legacy.errors)
    finally:
        first.close()
        second.close()

check_listening()

# Recreate a desktop launch with a saved device and run the real timer and
# framing against two socket peers. No window or live Bluetooth link required.
def check_recovery():
    import tkinter as tk
    from phone_window import session_for
    root=tk.Tcl()
    bridge=Companion()
    app=app_for(bridge)
    address='10:20:30:40:50:60'
    app.cfg.update(phone_address=address,phone_reconnect=address)
    saves=[]
    panel=session_for(root,app,app.cfg,lambda cfg:saves.append(dict(cfg)))
    def pump(predicate):
        def progress():
            root.eval('update')
            return predicate()
        eventually(progress,seconds=8)
    peers=[]
    def factory(lab):
        assert not lab
        peers.append(SocketPeer())
        return peers[-1]
    with patch('phone_bluetooth.BluetoothStream',side_effect=factory), patch(
            'phone_window.paired_devices',return_value=[dict(address=address)]):
        panel.schedule_retry(0)
        pump(lambda: bridge.connected and not panel.connecting and peers[0].messages)
        assert not peers[0].messages[0]['history'] and not saves
        peers[0].close()
        pump(lambda: not bridge.connected)
        pump(lambda: len(peers)==2 and bridge.connected and not panel.connecting and peers[1].messages)
        assert not peers[1].messages[0]['history'] and not peers[1].messages[0]['paste']
        assert not saves and panel.job is not None
        panel.use_pc()
        assert not panel.links and peers[1].closed
        assert saves[-1]['phone_reconnect']==''
    print('Saved-device startup and dropped Bluetooth session recovered over socket fixtures')

check_recovery()

def check_concurrent_phones():
    from phone_library import identity
    from types import SimpleNamespace
    first,second=Companion(),Companion()
    app=app_for(first)
    app.listener=None
    app.phones=(first,second)
    app.typist.phone_key=MagicMock(return_value=True)
    for phone in app.phones:
        app._configure_phone(phone)
    a,b=SocketPeer(),SocketPeer(np.arange(1000,2000,dtype=np.int16).tobytes(),lab=True)
    try:
        first.connect('phone',lambda:a,share_history=True)
        second.connect('lab',lambda:b,lab=True)
        eventually(lambda:a.messages and b.messages)
        assert all(p.messages[0]['enter'] for p in (a,b))
        item=dict(t=1,text='Same transcript',draft=dict(prompts=['Lab only']))
        history=SimpleNamespace(items=[item],prune=lambda:None)
        for peer,key in [(a,'phone'),(b,'lab')]:
            peer.writer.command('library',action='detail',request=key,id=identity(item))
        eventually(lambda:all(not p.library.empty() for p in app.phones))
        app._serve_phone_history(history,lambda _:None)
        for peer,key,expected in [(a,'phone',[]),(b,'lab',['Lab only'])]:
            eventually(lambda:len(peer.messages)>=2)
            assert peer.messages[1]['request']==key and peer.messages[1]['prompts']==expected

        def paste(text):
            assert text==item['text']
            b.writer.command('request_enter')
            eventually(lambda:any(m['op']=='enter_result' for m in b.messages))
            assert not next(m['ok'] for m in b.messages if m['op']=='enter_result')
            return True
        app.typist.phone_key.side_effect=paste
        a.writer.command('library',action='paste',request='paste',id=identity(item))
        eventually(lambda:not first.library.empty())
        app._serve_phone_history(history,lambda _:None)
        app.typist.phone_key.assert_called_once_with(item['text'])
        app.typist.phone_key.reset_mock(side_effect=True)
        b.writer.command('request_start')
        eventually(lambda:app.state=='persistent' and app.recorder.total==500)
        assert app.phone is second and app.recording and not a.sessions
        take=second.session
        a.writer.command('request_stop')
        a.writer.command('request_start')
        a.writer.command('request_enter')
        eventually(lambda:any(m['op']=='enter_result' and not m['ok'] for m in a.messages))
        eventually(lambda:any(m.get('state')=='error' for m in a.messages))
        assert app.phone is second and app.recording and second.session==take
        assert not app.typist.phone_key.called
        b.writer.command('request_stop')
        eventually(lambda:app.state=='idle' and not app.pending)
        assert np.array_equal(app.audio_seen[-1],np.arange(1000,2000,dtype=np.float32)/32768)

        a.writer.command('request_start')
        eventually(lambda:app.state=='persistent' and app.recorder.total==500)
        assert app.phone is first
        first.on_request('request_stop',first.generation,uuid.uuid4())
        second.on_request('request_stop',second.generation,take)
        b.close()
        eventually(lambda:not second.connected)
        second.on_lost()
        assert app.recording and app.phone is first
        a.writer.command('request_stop')
        eventually(lambda:app.state=='idle' and not app.pending)
        assert len(app.audio_seen)==2
        assert np.array_equal(app.audio_seen[-1],np.arange(1000,dtype=np.float32)/32768)
        assert not a.errors and not b.errors,(a.errors,b.errors)
        app.quit()
        assert not first.connected and not second.connected
    finally:
        first.close(); second.close(); a.close(); b.close()
    print('Concurrent Mic and Lab socket peers kept control, audio and history isolated')

check_concurrent_phones()

# Exercise the Windows shortcut path without touching the operator's desktop.
typist=murmur.Typist.__new__(murmur.Typist)
typist.kb=MagicMock()
with patch.object(murmur.ctypes.windll.user32,'GetForegroundWindow',return_value=10) as focus, \
     patch.object(typist,'foreground_is_ours',return_value=False) as ours, \
     patch.object(typist,'modifiers_down',return_value=False) as held, \
     patch.object(murmur.pyperclip,'copy') as copy:
    held.return_value=True
    assert not typist.phone_key()
    held.return_value=False
    ours.return_value=True
    assert not typist.phone_key('example')
    ours.return_value=False
    assert typist.phone_key()
    assert typist.kb.tap.call_args_list==[call(murmur.Key.enter)] and not copy.called
    focus.side_effect=[10,20]
    assert not typist.phone_key('changed focus')
    assert not typist.kb.pressed.called
    focus.side_effect=None
    assert typist.phone_key('whole transcript')
    copy.assert_called_with('whole transcript')
    typist.kb.pressed.assert_called_once_with(murmur.Key.ctrl)
    assert typist.kb.tap.call_args_list==[call(murmur.Key.enter),call('v')]

peer=SocketPeer(); bridge=Companion()
keys=[]
def enter():
    return app._phone_enter()
bridge.on_enter=enter
bridge.set_palette(*murmur.phone_palette(dict(color='#AbC',color_busy='bad value',haze=True,secret='private')))
bridge.connect('fixture',lambda:peer)
eventually(lambda:peer.messages)
assert peer.messages[0]['palette']==dict(record='#aabbcc',busy='#ffaa32',haze=True)
bridge.set_palette(*murmur.phone_palette(dict(color='#012345',color_busy='#6789AB',haze=False)))
eventually(lambda:len(peer.messages)>1)
palette=dict(record='#012345',busy='#6789ab',haze=False)
assert peer.messages[1]==dict(op='ping',palette=palette)
app=app_for(bridge)
app.typist.phone_key=lambda:keys.append('enter') or True
assert peer.messages[0]['enter'] is True
def press(count,ok):
    peer.writer.command('request_enter')
    results=lambda:[m['ok'] for m in peer.messages if m['op']=='enter_result']
    eventually(lambda:len(results())==count)
    assert results()[-1] is ok
try:
    press(1,True)
    app.start(True); assert app.recording
    eventually(lambda:app.recorder.total==500)
    assert next(m for m in peer.messages if m['op']=='start')['palette']==palette
    eventually(lambda:app.state=='persistent')
    token=bridge.session
    press(2,True)
    assert app.recording and token==bridge.session and keys==['enter']*2
    peer.allow_end.clear()
    before=time.monotonic(); app.stop()
    assert time.monotonic()-before<.2,'Network stop blocked the caller / keyboard hook'
    assert not app.recording and app._remote_finishing
    app.start(True); assert not app.recording,'A new take overlapped tail draining'
    assert not app._phone_enter()
    peer.allow_end.set(); eventually(lambda:app.pending==0)
    expected=np.arange(1000,dtype=np.int16).astype(np.float32)/32768
    assert len(app.audio_seen)==1 and np.array_equal(app.audio_seen[0],expected),'Stop lost tail PCM'
    assert getattr(app.recorder,'_lease',None) is None
    app.start(True); eventually(lambda:app.recorder.total==500)
    app.stop(); eventually(lambda:app.pending==0)
    assert len(app.audio_seen)==2 and np.array_equal(app.audio_seen[-1],expected),'Stale session audio leaked'
    app.start(True); app.discard(); eventually(lambda:app.pending==0)
    assert len(app.texts)==2,'Discard finalized a transcript'
    app.start(True); eventually(lambda:app.recorder.total==500); peer.close()
    eventually(lambda:not app.recording and app.pending==0)
    assert not bridge.connected and len(app.texts)==2
    assert not app.recorder._chunks and app.recorder.dropped == app.recorder.total
    assert getattr(app.recorder,'_lease',None) is None,'Disconnect retained capture lease'
    assert keys==['enter']*2, 'Unexpected automatic or delayed Enter'
    assert not peer.errors,peer.errors
finally:
    bridge.close(); peer.close()

new_peer=SocketPeer(); bridge.connect('fixture',lambda:new_peer)
generation=bridge.generation
bridge._lost(generation-1,'stale failure')
assert bridge.connected,'An old connection failure closed the new connection'
bridge.close(); new_peer.close()

slow=SocketPeer(); slow.allow_start.clear()
bridge=Companion(); bridge.connect('fixture',lambda:slow)
app=app_for(bridge)
try:
    before=time.monotonic(); app.start(True)
    assert time.monotonic()-before<.2,'Start held capture control while awaiting the phone'
    assert app.recording and app.state=='arming' and not bridge.started.is_set()
    assert slow.start_seen.wait(1) and not slow.allow_start.is_set()
    before=time.monotonic(); app.stop()
    assert time.monotonic()-before<.2,'Release blocked behind the phone readiness handshake'
    assert not app.recording
    slow.allow_start.set(); eventually(lambda:app.pending==0)
    assert not app.recording,'Late phone readiness restarted a released take'
finally:
    slow.allow_start.set(); bridge.close(); slow.close()

bad_peer=SocketPeer(); bad_bridge=Companion()
# A real framed peer with the wrong rate must fail handshake.
bad_peer.close()
a,b=socket.socketpair()
Writer(b).command('hello',version=1,rate=48000,format='s16le-mono')
class Bad:
    connect=lambda self,address:None
    recv=lambda self,n:a.recv(n)
    sendall=lambda self,data:a.sendall(data)
    close=lambda self:a.close()
try:
    try: bad_bridge.connect('fixture',Bad)
    except ValueError: pass
    else: raise AssertionError('Wrong audio format was accepted')
    assert not bad_bridge.connected
finally: a.close(); b.close()

result={'fragmentation_and_bad_frames':True,'tail_drain':True,'nonblocking_start_and_stop':True,'release_before_phone_ready':True,'stale_audio_and_connection':True,'discard_and_disconnect':True,'capture_lease_released':True,'real_bluetooth':False}
if '--speech' in sys.argv:
    wav=Path(isolated.name)/'speech.wav'
    ps=Path(isolated.name)/'speech.ps1'
    ps.write_text("Add-Type -AssemblyName System.Speech\n$s=New-Object System.Speech.Synthesis.SpeechSynthesizer\n$s.SetOutputToWaveFile('"+str(wav).replace("'","''")+"')\n$s.Speak('please rebase the branch onto main and run the tests')\n$s.Dispose()\n")
    subprocess.run(['powershell','-NoProfile','-File',str(ps)],check=True,capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW)
    with wave.open(str(wav)) as source:
        pcm=np.frombuffer(source.readframes(source.getnframes()),dtype='<i2').astype(np.float32)/32768
        pcm=murmur.resample(pcm,source.getframerate(),16000)
    wire_pcm=(np.clip(pcm,-1,1)*32767).astype('<i2').tobytes()
    app=murmur.Murmur(dict(murmur.DEFAULTS,model='tiny.en',phone_enabled=True,streaming=False),'rebase, main')
    peer=SocketPeer(wire_pcm)
    app.phone.connect('fixture',lambda:peer)
    texts=[]; app.typist=type('Sink',(),{'type':lambda _,text:texts.append(text)})()
    try:
        app.start(True); assert app.recording
        app.stop(); eventually(lambda:app.pending==0,40)
        assert texts and 'rebase' in texts[0].lower() and 'main' in texts[0].lower(),texts
        result['local_tts_through_phone_framing_to_whisper']=texts[0]
    finally: app.quit(); peer.close()

    # Keep the same authenticated link running through natural pauses.
    # Verify the actual Silero + Whisper path with a sink, never a real paste.
    app = murmur.Murmur(dict(murmur.DEFAULTS,model='tiny.en',phone_enabled=True,streaming=False),'rebase, main')
    peer = SocketPeer(b'')
    app.phone.connect('fixture',lambda:peer)
    class LiveSink:
        target = staticmethod(lambda: 42)
        foreground_is_ours = modifiers_down = staticmethod(lambda: False)
        def phone_key(self,text=None,*,expected=None):
            assert expected == 42
            events.append(text or '<Enter>')
            return True
    app.typist = LiveSink()
    events,history = [],[]
    app.on_text = history.append
    def transmit(data):
        for i in range(0,len(data),640):
            peer.writer.send(PCM,peer.sessions[-1].bytes+data[i:i+640])
    try:
        assert peer.messages[0]['continuous']
        peer.writer.command('request_start',continuous=True)
        eventually(lambda: app.state=='persistent')
        assert next(m['continuous'] for m in peer.messages if m['op']=='start')
        transmit(wire_pcm + bytes(32000*2))
        eventually(lambda:len(history)==1,45)
        assert app.recording and events==history and 'rebase' in events[0].lower(),events
        transmit(wire_pcm)
        peer.writer.command('request_enter',id=str(peer.sessions[-1]))
        eventually(lambda:any(m['op']=='enter_result' for m in peer.messages),45)
        reply=next(m for m in peer.messages if m['op']=='enter_result')
        assert reply['ok'] and reply['id']==str(peer.sessions[-1]),reply
        assert app.recording and len(events)==3 and events[2]=='<Enter>',events
        assert events[1].startswith(' ') and 'rebase' in events[1].lower(),events
        transmit(wire_pcm)
        peer.writer.command('request_stop')
        eventually(lambda: not app.recording and not app.pending,45)
        assert len(history)==3 and len(events)==4 and events[3]==history[2],events
        assert 'rebase' in history[2].lower() and not peer.errors,events
        result['continuous_pause_enter_and_stop']=events[:]

        # Reuse the first locally decoded passage as a custom command. This
        # exercises the same PCM and decoder without relying on punctuation.
        app.cfg.update(voice_enter_enabled=True, voice_enter_phrase=history[0])
        peer.writer.command('request_start',continuous=True)
        eventually(lambda: app.state=='persistent')
        transmit(wire_pcm + bytes(32000*2))
        eventually(lambda: len(events)>4,45)
        assert app.recording and events[4:]==['<Enter>'] and len(history)==3,events
        peer.writer.command('request_stop')
        eventually(lambda: not app.recording and not app.pending,45)
        assert events[4:]==['<Enter>'] and len(history)==3 and not peer.errors,events
        result['continuous_spoken_enter']=True
    finally: app.quit(); peer.close()

print(json.dumps(result))
