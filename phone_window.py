"""Small native setup surface; device work stays off the Tk event thread."""
import os
import threading
import tkinter as tk
from tkinter import ttk
from phone_bluetooth import paired_devices

class PhoneWindow:
    def __init__(self,root,app,cfg,on_save):
        self.app,self.cfg,self.on_save = app,cfg,on_save
        self.window = w = tk.Toplevel(root)
        w.title('Murmur · Phone microphone')
        w.geometry('640x490')
        w.minsize(600,460)
        self.result = None
        self.connecting = False
        self.connection_generation = 0
        self.devices = []
        body = ttk.Frame(w,padding=24)
        body.pack(fill='both',expand=True)
        ttk.Label(body,text='Phone microphone',font=('Segoe UI',20,'bold')).pack(anchor='w')
        ttk.Label(body,text='Use the built-in microphone on your Android phone.\nMurmur transcribes and types on this PC.',font=('Segoe UI',11),wraplength=540).pack(anchor='w',pady=(8,16))
        self.state = tk.StringVar(value=app.phone.status)
        ttk.Label(body,textvariable=self.state,wraplength=535).pack(anchor='w',fill='x',pady=(0,14))
        self.choice = ttk.Combobox(body,state='readonly')
        self.choice.pack(fill='x')
        buttons = ttk.Frame(body)
        buttons.pack(fill='x',pady=12)
        self.connect_button = ttk.Button(buttons,text='Connect & use phone',command=self.connect)
        self.connect_button.pack(side='left')
        self.disconnect_button = ttk.Button(buttons,text='Use PC microphone',command=self.use_pc)
        self.disconnect_button.pack(side='left',padx=8)
        ttk.Button(buttons,text='Refresh',command=self.refresh).pack(side='right')
        ttk.Button(body,text='Windows Bluetooth settings',command=lambda:os.startfile('ms-settings:bluetooth')).pack(anchor='w')
        ttk.Label(body,text='1. Pair the phone and PC in Bluetooth settings.\n2. In Murmur Mic, choose this PC and enable the link.\n3. Connect here. Record on the phone or use Ctrl+Win.\n\nClosing this panel leaves the link available. Quitting Murmur ends it.',wraplength=535,justify='left').pack(anchor='w',pady=(15,0))
        self.refresh()
        w.protocol('WM_DELETE_WINDOW',w.withdraw)
        w.after(200,self.tick)

    def refresh(self):
        try:
            self.devices = paired_devices()
            labels = [d['name']+'  ·  '+d['address'] for d in self.devices]
            self.choice.configure(values=labels)
            if labels:
                address = self.cfg.get('phone_address','')
                self.choice.current(next((i for i,d in enumerate(self.devices) if d['address']==address),0))
            else:
                self.choice.set('No paired devices — pair your Android phone first')
        except Exception as exc:
            self.app.phone._status(str(exc))

    def available(self):
        return not (self.app.recording or self.app.pending or getattr(self.app,'_capture_starting',False) or getattr(self.app,'_preparing',None) or getattr(self.app,'chord_arming',None))

    def connect(self):
        if not self.available():
            self.app.phone._status('Finish the current dictation before changing microphone.')
            return
        index = self.choice.current()
        if not 0 <= index < len(self.devices) or self.connecting:
            return
        address = self.devices[index]['address']
        self.connecting = True
        self.connection_generation += 1
        generation = self.connection_generation
        def work():
            try:
                self.app.phone.connect(address)
                if generation == self.connection_generation:
                    self.result = (True,address)
            except Exception as exc:
                if generation == self.connection_generation:
                    self.result = (False,str(exc))
        threading.Thread(target=work,daemon=True).start()

    def use_pc(self):
        if not self.app.ctl.acquire(blocking=False):
            self.app.phone._status('Finish the current dictation before changing microphone.')
            return
        try:
            if not self.available():
                self.app.phone._status('Finish the current dictation before changing microphone.')
                return
            import sys
            module = sys.modules[type(self.app).__module__]
            self.connection_generation += 1
            self.connecting = False
            self.result = None
            self.app.phone.close()
            self.app.recorder = module.Recorder(self.cfg.get('mic'))
            self.cfg['phone_enabled'] = False
            self.on_save(self.cfg)
            self.app.phone._status('PC microphone selected')
        finally:
            self.app.ctl.release()

    def tick(self):
        if not self.window.winfo_exists():
            return
        if self.result is not None:
            okay,value = self.result
            self.result = None
            self.connecting = False
            import sys
            module = sys.modules[type(self.app).__module__]
            already_phone = (self.cfg.get('phone_enabled') and
                isinstance(self.app.recorder,module.PhoneRecorder) and
                self.app.recorder.companion is self.app.phone)
            if okay and not self.app.phone.connected:
                okay,value = False,self.app.phone.status
            if okay and already_phone:
                # Reconnection can race the phone's first Record press. There is
                # no source change to make, so keep that live recording intact.
                self.cfg['phone_address'] = value
                self.on_save(self.cfg)
            elif okay:
                acquired = self.app.ctl.acquire(blocking=False)
                try:
                    if acquired and self.available():
                        self.app.recorder = module.PhoneRecorder(self.app.phone)
                        self.cfg['phone_enabled'] = True
                        self.cfg['phone_address'] = value
                        self.on_save(self.cfg)
                    else:
                        self.app.phone.close()
                        self.app.phone._status('Finish the current dictation, then connect again')
                finally:
                    if acquired:
                        self.app.ctl.release()
            else:
                self.app.phone._status(value)
        self.state.set(self.app.phone.status)
        self.connect_button.configure(state='normal' if self.devices and not self.connecting and not self.app.phone.connected else 'disabled')
        self.disconnect_button.configure(state='normal' if self.cfg.get('phone_enabled') or self.connecting or self.app.phone.connected else 'disabled')
        self.window.after(200,self.tick)
