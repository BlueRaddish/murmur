"""Native setup UI checks; run on an inactive desktop to preserve user focus."""
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import tkinter as tk

isolated=tempfile.TemporaryDirectory(prefix='murmur-phone-ui-')
os.environ['APPDATA']=isolated.name
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import murmur
from phone_input import Companion
import phone_window

root=tk.Tk(); root.withdraw()
app=murmur.Murmur.__new__(murmur.Murmur)
app.phone=Companion(); app.recording=False; app.pending=0
app.ctl=threading.RLock()
cfg=dict(murmur.DEFAULTS)
app.cfg=cfg; app.recorder=murmur.Recorder()
saves=[]
import window
errors=[]
root.report_callback_exception=lambda *args: errors.append(args)
address='AA:BB:CC:DD:EE:FF'
device=dict(name="Galaxy S10",address=address,paired=True,nearby=True)
phone_window.companion_devices=lambda inquiry=False: [device]
win=window.AppWindow(root,window.History(Path(isolated.name)/'history.jsonl',7),cfg,
                     lambda c:saves.append(dict(c)),get_app=lambda:app,theme='light')
win.show()
root.update()
win.win.event_generate('<Control-Key-5>')
root.update()
pane=win.connections
panel=pane.session
def wait(condition):
    end=time.monotonic()+8
    while not condition() and time.monotonic()<end:
        root.update()
        assert not errors, errors
        time.sleep(.02)
    root.update()
    assert condition(), (errors,app.phone.status)
    assert not errors,errors

def click(key):
    button=pane.actions[key]
    assert button.on, key
    button.f.event_generate('<Button-1>',x=5,y=5)
    button.f.event_generate('<ButtonRelease-1>',x=5,y=5)
    root.update()

def capture(name):
    if len(sys.argv)>1:
        import ctypes as C
        from PIL import ImageGrab
        u=C.WinDLL('user32')
        u.GetAncestor.argtypes=[C.c_void_p,C.c_uint]
        u.GetAncestor.restype=C.c_void_p
        path=Path(sys.argv[1])
        ImageGrab.grab(window=u.GetAncestor(win.win.winfo_id(),2)).save(path.with_stem(path.stem+name))

assert win.view=='devices'
wait(lambda: address in pane.actions and not pane.scanning)
capture('')
assert sum(isinstance(c,tk.Toplevel) for c in root.winfo_children())==1
assert not pane.share and 'share_history' not in cfg
win.ctl['share_history'].event_generate('<Button-1>')
root.update()
assert pane.share and 'share_history' not in cfg and not saves
calls=[]
def fail(address,stream,**kwargs):
    calls.append((address,kwargs['share_history'],kwargs['lab']))
    raise OSError('Test phone offline')
original=app.phone.connect
app.phone.connect=fail
click(address)
wait(lambda: 'Test phone offline' in panel.error and address in pane.actions)
assert calls==[(address,True,False)] and not pane.share and not saves
click('more')
capture('-options')
click('Open Lab')
click(address)
wait(lambda: len(calls)==2 and not panel.connecting)
assert calls[-1]==(address,False,True)
app.phone.connect=original
win._escape()
root.update()
assert pane.page=='devices'
panel.error=''
# Successful connection result selects the actual consuming recorder type.
def succeed(address,stream,**kwargs):
    calls.append((address,kwargs['share_history'],kwargs['lab']))
    app.phone.connected=True
    app.phone.share_history=kwargs['share_history']
    app.phone._status('Phone connected')
app.phone.connect=succeed
# Activate the row with the keyboard just as the device becomes available.
pane.actions[address].f.focus_force()
root.update()
pane.actions[address].f.event_generate('<Return>')
wait(lambda: cfg['phone_enabled'] and 'Use PC microphone' in pane.actions)
assert calls[-1]==(address,False,False) and len(calls)==3
capture('-connected')
assert cfg['phone_enabled'] and isinstance(app.recorder,murmur.PhoneRecorder) and len(saves)==1
# Reconnect belongs to one paired phone. Losing the link while the pane is
# hidden must recover without sharing history or interrupting pending speech.
assert not panel.auto_enabled
phone_window.paired_devices=lambda: [device]
first=panel.links[address]
win.ctl[('auto',address)].event_generate('<Button-1>')
wait(lambda: panel.auto_enabled and panel.job is not None)
assert saves[-1]['phone_reconnect_devices']==[address]
cfg_file=Path(isolated.name)/'saved.json'
murmur.save_config(cfg_file,cfg)
assert murmur.load_config(cfg_file)['phone_reconnect_devices']==[address]
time.sleep(.1); root.update()
capture('-auto')
app.phone.share_history=True
app.phone.close()
app.pending=1
wait(lambda: address in pane.actions and not pane.scanning)
assert pane.actions[address].f['text']=='Reconnect'
capture('-retry')
win.hide()
panel.schedule_retry(0)
root.update()
assert not panel.connecting and first.retry_job and len(calls)==3
app.pending=0
phone_window.paired_devices=lambda: [dict(device,address='00:00:00:00:00:01')]
panel.schedule_retry(0)
wait(lambda: first.retry_delay==10 and not panel.connecting)
assert len(calls)==3 and first.retry_job and 'paired' in first.error
phone_window.paired_devices=lambda: [device]
app.phone.connect=fail
panel.schedule_retry(0)
wait(lambda: first.retry_delay==20 and not panel.connecting)
assert len(calls)==4 and first.retry_job
app.phone.connect=succeed
panel.schedule_retry(0)
wait(lambda: app.phone.connected and not panel.connecting)
assert calls[-1]==(address,False,False) and len(calls)==5
assert first.retry_delay==5 and not app.phone.share_history and len(saves)==2
assert not win.win.winfo_ismapped()
win.show()
wait(lambda: 'Use PC microphone' in pane.actions)
app.phone.connect=original
app.pending=1; panel.use_pc(); root.update()
assert cfg['phone_enabled'] and 'Finish' in panel.error, 'Blocked action feedback disappeared on next tick'
app.pending=0; panel.use_pc()
assert not cfg['phone_enabled'] and type(app.recorder) is murmur.Recorder
assert not app.phone.connected and len(saves)==3
assert not panel.auto_enabled and not panel.links and not cfg['phone_reconnect']
# A cancelled lookup cannot start the socket after the user has switched off.
started=threading.Event()
finish=threading.Event()
def slow_lookup():
    started.set()
    assert finish.wait(5)
    return [device]
phone_window.paired_devices=slow_lookup
cfg.update(phone_enabled=True,phone_reconnect_devices=[address])
panel.targets.add(address)
panel.schedule_retry(0)
wait(lambda: started.is_set() and ('cancel',address) in pane.actions)
click(('cancel',address))
finish.set()
wait(lambda: not panel.connecting and address in pane.actions)
assert not panel.auto_enabled and not panel.links and not app.phone.connected
panel.use_pc()
phone_window.paired_devices=lambda: [device]
app._capture_starting=True
assert not panel.available(), 'Input switching was allowed during microphone startup'
app._capture_starting=False

# A real concurrent capture-control owner must prevent a source switch without
# blocking Tk; a state check alone has a check/use race here.
early=panel.link_for(address)
app.phone.connected=True; app.recorder=murmur.PhoneRecorder(app.phone); cfg['phone_enabled']=True
held=threading.Event(); release=threading.Event()
def hold_control():
    with app.ctl:
        held.set(); release.wait(3)
owner=threading.Thread(target=hold_control); owner.start(); assert held.wait(1)
before=time.monotonic(); panel.use_pc()
assert time.monotonic()-before<.2 and cfg['phone_enabled']
release.set(); owner.join(1); assert not owner.is_alive()

# A reconnect result must keep the same live phone recorder, not disconnect the
# first phone-button take merely because it started before the next UI tick.
active_recorder=app.recorder; app.recording=True
early.connecting=True; early.result=(True,'')
panel.watch()
wait(lambda: early.live)
assert app.phone.connected and app.recorder is active_recorder and cfg['phone_enabled']
app.recording=False; panel.use_pc()

win.hide()
root.update()
assert not pane.active and not win.win.winfo_ismapped()
win.show()
wait(lambda: address in pane.actions and not pane.scanning)
win.win.geometry('600x480')
root.update()
click('more')
capture('-narrow')
assert max(b.f.winfo_rootx()+b.f.winfo_width() for b in pane.actions.values())<=win.win.winfo_rootx()+win.win.winfo_width()
# The QR listener must be explicit, cancellable, and must leave PC input alone.
import phone_web
phone_web.local_addresses=lambda:['127.0.0.1']
original_init=phone_web.BrowserStream.__init__
phone_web.BrowserStream.__init__=lambda self:original_init(self,isolated.name)
click('Set up Wi-Fi')
assert not panel.connecting
capture('-wifi')
click('Create one-time QR code')
wait(lambda: pane.qr_image is not None)
assert panel.connecting and not cfg['phone_enabled']
assert pane.qr.winfo_width()>=pane.qr_image.width()
browser=pane.request.browser
click('Cancel')
wait(lambda: not panel.connecting and pane.qr_image is None)
assert browser.closed.is_set() and not cfg['phone_enabled']
win._escape()
root.update()
assert pane.page=='devices'
# Leaving with a pending QR must revoke the listener and drop any sharing choice.
click('Set up Wi-Fi')
win.ctl['share_history'].event_generate('<Button-1>')
click('Create one-time QR code')
wait(lambda: pane.qr_image is not None)
browser=pane.request.browser
win.go('history')
assert browser.closed.is_set() and not pane.share
win.go('devices')
cfg['theme']='dark'
win._rebuild()
pane=win.connections
wait(lambda: address in pane.actions and not pane.scanning)
assert pane.session is panel and not pane.share
capture('-dark')
# Connect two Mic phones via their actual rows, keeping one link private.
from unittest.mock import patch
other='11:22:33:44:55:66'
devices=[device,dict(device,address=other,name='Pixel 8')]
phone_window.companion_devices=lambda inquiry=False: devices
phone_window.paired_devices=lambda: devices
pane.scan()
wait(lambda: other in pane.actions and not pane.scanning)
def connect_phone(self, address, stream=None, **kwargs):
    assert not kwargs['lab'] and not kwargs['cancelled']()
    self.connected=True
    self.share_history=kwargs['share_history']
    self._status('Phone connected')
del app.phone.connect  # remove the earlier single-phone override
with patch.object(Companion, 'connect', connect_phone):
    click(address)
    wait(lambda: ('disconnect',address) in pane.actions)
    one=panel.links[address]
    assert not one.phone.share_history and other in pane.actions
    win.ctl['share_history'].event_generate('<Button-1>')
    click(other)
    wait(lambda: ('disconnect',other) in pane.actions)
    two=panel.links[other]
    assert one.live and two.live and app.phones==(one.phone,two.phone)
    assert two.phone.share_history and not one.phone.share_history
    for target in (address, other):
        win.ctl['auto',target].event_generate('<Button-1>')
        wait(lambda: target in panel.targets)
    assert sorted(cfg['phone_reconnect_devices'])==sorted([address,other])
    time.sleep(.25); root.update()
    capture('-two')
    click(('select',other))
    wait(lambda: app.phone is two.phone and ('select',address) in pane.actions)
    # Losing the desktop microphone falls back to the remaining link.
    two.phone.close()
    wait(lambda: app.phone is one.phone and two.retry_job is not None)
    panel.schedule_retry(0)
    wait(lambda: two.live and len(app.phones)==2)
    assert not two.phone.share_history and app.phone is one.phone
    # A restart tries both saved devices with separate fresh handshakes.
    panel.shutdown()
    app.phone_session=panel=phone_window.PhoneSession(root,app,cfg,lambda c:saves.append(dict(c)))
    pane.session=panel
    panel.schedule_retry(0)
    wait(lambda: len(app.phones)==2 and ('disconnect',other) in pane.actions
         and ('disconnect',address) in pane.actions and not panel.connecting)
    assert not any(p.share_history for p in app.phones)
    pane.render()
    root.update()
    click(('disconnect',other))
    wait(lambda: len(app.phones)==1 and other in pane.actions)
    assert panel.targets=={address} and app.phone is panel.links[address].phone
    click('Use PC microphone')
    wait(lambda: not panel.links and not app.phones)
    assert not panel.targets and not cfg['phone_enabled']
phone_window.companion_devices=lambda inquiry=False: []
pane.scan()
wait(lambda: not pane.scanning)
assert 'Pair in Windows' in pane.actions and address not in pane.actions
phone_window.companion_devices=lambda inquiry=False: [dict(device,paired=False)] if inquiry else []
pane.scan()
wait(lambda: not pane.scanning and address in pane.actions)
assert pane.actions[address].f['text']=='Pair in Windows'
assert not errors,errors
win.hide()
win._cancel_all()
root.destroy()
print('Devices: scan, one-click, per-session history, Lab, switch, capture guards, QR, cancel, theme and layout passed')
