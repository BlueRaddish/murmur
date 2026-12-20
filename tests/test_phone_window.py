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
panel=phone_window.PhoneWindow(root,app,cfg,lambda config:saves.append(dict(config)))
root.update()
assert panel.window.winfo_ismapped()
panel.tick(); root.update()
if not panel.devices:
    assert str(panel.connect_button.cget('state'))=='disabled'

# Successful connection result selects the actual consuming recorder type.
app.phone.connected=True; panel.result=(True,'AA:BB:CC:DD:EE:FF')
panel.tick(); root.update()
assert cfg['phone_enabled'] and isinstance(app.recorder,murmur.PhoneRecorder) and len(saves)==1
app.pending=1; panel.use_pc(); panel.tick()
assert cfg['phone_enabled'] and 'Finish' in panel.state.get(), 'Blocked action feedback disappeared on next tick'
app.pending=0; panel.use_pc(); panel.tick()
assert not cfg['phone_enabled'] and type(app.recorder) is murmur.Recorder
assert not app.phone.connected and len(saves)==2
app._capture_starting=True
assert not panel.available(), 'Input switching was allowed during microphone startup'
app._capture_starting=False

# A real concurrent capture-control owner must prevent a source switch without
# blocking Tk; a state check alone has a check/use race here.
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
panel.result=(True,'AA:BB:CC:DD:EE:FF'); panel.tick()
assert app.phone.connected and app.recorder is active_recorder and cfg['phone_enabled']
app.recording=False; panel.use_pc(); panel.tick()

panel.window.withdraw(); root.update(); assert not panel.window.winfo_ismapped()
panel.window.deiconify(); root.update(); assert panel.window.winfo_ismapped()
root.update_idletasks()
bottom=max(child.winfo_rooty()+child.winfo_height() for child in panel.window.winfo_children()[0].winfo_children())
assert bottom<=panel.window.winfo_rooty()+panel.window.winfo_height(), 'Phone setup content clips'
if len(sys.argv)>1:
    import ctypes as C
    from PIL import ImageGrab
    u=C.WinDLL('user32')
    u.GetAncestor.argtypes=[C.c_void_p,C.c_uint]
    u.GetAncestor.restype=C.c_void_p
    ImageGrab.grab(window=u.GetAncestor(panel.window.winfo_id(),2)).save(sys.argv[1])
# The QR listener must be explicit, cancellable, and must leave PC input alone.
import phone_web
phone_web.local_addresses=lambda:['127.0.0.1']
original_init=phone_web.BrowserStream.__init__
phone_web.BrowserStream.__init__=lambda self:original_init(self,isolated.name)
panel.browser_setup()
root.update()
dialog=panel.web_dialog
controls=[]
def visit(parent):
    for child in parent.winfo_children():
        controls.append(child)
        visit(child)
visit(dialog)
assert not panel.connecting
next(c for c in controls if c.winfo_class()=='TButton' and 'QR' in c.cget('text')).invoke()
deadline=time.monotonic()+10
while not any(getattr(c,'image',None) for c in controls) and time.monotonic()<deadline:
    root.update()
    time.sleep(.05)
assert any(getattr(c,'image',None) for c in controls), app.phone.status
assert panel.connecting and not cfg['phone_enabled']
assert dialog.winfo_reqheight()<=dialog.winfo_screenheight()
next(c for c in controls if c.winfo_class()=='TButton' and c.cget('text')=='Close').invoke()
root.update()
assert panel.browser.closed.is_set() and not panel.connecting and not cfg['phone_enabled']
panel.window.destroy(); root.destroy()
print('phone setup: input switch, busy guard, cancel, hide/reopen and layout passed')
