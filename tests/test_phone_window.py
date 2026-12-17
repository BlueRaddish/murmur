"""Native setup UI checks; run on an inactive desktop to preserve user focus."""
import os
from pathlib import Path
import sys
import tempfile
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
panel.window.destroy(); root.destroy()
print('phone setup: input switch, busy guard, cancel, hide/reopen and layout passed')
