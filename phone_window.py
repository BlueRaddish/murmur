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
        w.geometry('660x600')
        w.minsize(620,580)
        self.result = None
        self.connecting = False
        self.connection_generation = 0
        self.devices = []
        self.web_dialog = None
        self.browser = None
        body = ttk.Frame(w,padding=24)
        body.pack(fill='both',expand=True)
        ttk.Label(body,text='Phone microphone',font=('Segoe UI',20,'bold')).pack(anchor='w')
        ttk.Label(body,text='Use Android over Bluetooth or a browser on the same Wi-Fi.',font=('Segoe UI',11),wraplength=540).pack(anchor='w',pady=(8,16))
        self.state = tk.StringVar(value=app.phone.status)
        ttk.Label(body,textvariable=self.state,wraplength=535).pack(anchor='w',fill='x',pady=(0,14))
        self.choice = ttk.Combobox(body,state='readonly')
        self.choice.pack(fill='x')
        self.share_history = tk.BooleanVar(value=False)
        self.share_check = ttk.Checkbutton(body,text='Share transcription history for this connection',
                                           variable=self.share_history)
        self.share_check.pack(anchor='w',pady=(8,0))
        buttons = ttk.Frame(body)
        buttons.pack(fill='x',pady=12)
        self.connect_button = ttk.Button(buttons,text='Connect & use phone',command=self.connect)
        self.connect_button.pack(side='left')
        self.disconnect_button = ttk.Button(buttons,text='Use PC microphone',command=self.use_pc)
        self.disconnect_button.pack(side='left',padx=8)
        ttk.Button(buttons,text='Refresh',command=self.refresh).pack(side='right')
        ttk.Button(body,text='Windows Bluetooth settings',command=lambda:os.startfile('ms-settings:bluetooth')).pack(anchor='w')
        ttk.Label(body,text='1. Pair the phone and PC in Bluetooth settings.\n2. In Murmur Mic, choose this PC and tap Connect.\n3. Connect here. The phone can press Enter in the focused app.\nWith sharing on, it can read and paste saved transcripts.',wraplength=535,justify='left').pack(anchor='w',pady=(15,0))
        self.web_button = ttk.Button(body,text='iPhone, iPad or other browser over Wi-Fi…',command=self.browser_setup)
        self.web_button.pack(anchor='w',pady=(14,0))
        self.lab_button = ttk.Button(body,text='Connect Lab + share history',command=lambda:self.connect(lab=True))
        self.lab_button.pack(anchor='w',pady=(12,0))
        ttk.Label(body,text='Murmur Lab can read retained transcripts and saved prompts on this PC until you disconnect. Only use it on your own paired phone.',wraplength=545).pack(anchor='w',pady=(4,0))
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

    def connect(self,lab=False):
        if not self.available():
            self.app.phone._status('Finish the current dictation before changing microphone.')
            return
        index = self.choice.current()
        if not 0 <= index < len(self.devices) or self.connecting:
            return
        address = self.devices[index]['address']
        self.start_connection(address,lab=lab)

    def start_connection(self,address,browser=None,lab=False):
        if self.connecting or self.app.phone.connected or not self.available():
            self.app.phone._status('Finish dictation and disconnect the other phone first.')
            return
        self.browser = browser
        self.connecting = True
        self.connection_generation += 1
        generation = self.connection_generation
        share = self.share_history.get()
        self.share_history.set(False)
        def work():
            try:
                self.app.phone.connect(address,(lambda:browser) if browser else None,
                                       cancelled=lambda:generation != self.connection_generation,lab=lab,share_history=share)
                if generation == self.connection_generation:
                    self.result = (True,'' if browser else address)
            except Exception as exc:
                if generation == self.connection_generation:
                    self.result = (False,str(exc))
        threading.Thread(target=work,daemon=True).start()

    def browser_setup(self):
        if self.web_dialog and self.web_dialog.winfo_exists():
            self.web_dialog.lift()
            return
        from phone_web import BrowserStream,local_addresses,tls_identity
        from tkinter import filedialog
        import shutil
        import qrcode
        from PIL import ImageTk
        dialog = self.web_dialog = tk.Toplevel(self.window)
        dialog.title('Murmur · Browser microphone')
        dialog.transient(self.window)
        panel = ttk.Frame(dialog,padding=20)
        panel.pack(fill='both',expand=True)
        ttk.Label(panel,text='Connect over Wi-Fi',font=('Segoe UI',17,'bold')).pack(anchor='w')
        def hint(text):
            label = ttk.Label(panel,text=text,wraplength=485,justify='left')
            label.pack(anchor='w',pady=(8,6))
            return label
        hint('Choose this PC’s address on a trusted network shared with your device.')
        hosts = local_addresses()
        choice = ttk.Combobox(panel,values=hosts,state='readonly')
        choice.pack(fill='x')
        if hosts:
            choice.current(0)
        hint('First use on this address: save the public certificate and transfer it privately. On iPhone or iPad, install the profile, then enable only this certificate in Settings → General → About → Certificate Trust Settings. Remove it when no longer needed.')
        buttons = ttk.Frame(panel)
        buttons.pack(anchor='w')
        message = hint('Scan the private QR code in your camera and open it in Safari. Keep the page visible while recording.' if hosts else 'Connect this PC to a local network and reopen this panel.')
        qr = ttk.Label(panel)
        qr.pack()
        def export():
            path = filedialog.asksaveasfilename(parent=dialog,initialfile='Murmur Mic.cer',defaultextension='.cer',filetypes=[('Public certificate','*.cer')])
            if not path:
                return
            try:
                import hashlib
                _,public = tls_identity(choice.get(),BrowserStream().folder)
                shutil.copyfile(public,path)
                message.configure(text='Public certificate saved. Verify SHA-256 before trusting it.\n'+hashlib.sha256(public.read_bytes()).hexdigest())
            except Exception as exc:
                message.configure(text=str(exc))
        def begin():
            if not self.available() or self.connecting or self.app.phone.connected:
                message.configure(text='Finish dictation and disconnect the other phone first.')
                return
            browser = BrowserStream()
            self.start_connection(choice.get(),browser)
            choice.configure(state='disabled')
            start.configure(state='disabled')
            save.configure(state='disabled')
            message.configure(text='Preparing a private link…')
            def check():
                if not dialog.winfo_exists():
                    return
                if not self.connecting:
                    if self.app.phone.connected:
                        dialog.destroy()
                        return
                    message.configure(text=self.app.phone.status)
                    qr.configure(image='')
                    start.configure(state='normal')
                    save.configure(state='normal')
                    choice.configure(state='readonly')
                    return
                url = browser.url
                if url and not getattr(qr,'image',None):
                    code = qrcode.QRCode(box_size=5,border=4)
                    code.add_data(url)
                    qr.image = ImageTk.PhotoImage(code.make_image().get_image(),master=dialog)
                    qr.configure(image=qr.image)
                    message.configure(text='Scan to connect within 5 minutes. Keep this code private and the browser page visible while recording.')
                dialog.after(150,check)
            qr.image = None
            check()
        save = ttk.Button(buttons,text='Save public certificate…',command=export)
        save.pack(side='left')
        start = ttk.Button(buttons,text='Create one-time QR code',command=begin)
        start.pack(side='left',padx=8)
        if not hosts:
            save.configure(state='disabled')
            start.configure(state='disabled')
        def dismiss():
            if self.connecting and self.browser is not None:
                self.connection_generation += 1
                self.connecting = False
                self.result = None
                self.app.phone.close()
                self.app.phone._status('Browser link cancelled')
            dialog.destroy()
        dialog.protocol('WM_DELETE_WINDOW',dismiss)
        ttk.Button(panel,text='Close',command=dismiss).pack(pady=(6,0))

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
        self.share_check.configure(state='disabled' if self.connecting or self.app.phone.connected else 'normal')
        prefix = 'Lab · History shared  /  ' if self.app.phone.lab else 'History shared  /  ' if self.app.phone.share_history else ''
        self.state.set(prefix+self.app.phone.status)
        self.lab_button.configure(state='normal' if self.devices and not self.connecting and not self.app.phone.connected else 'disabled')
        self.web_button.configure(state='disabled' if self.connecting or self.app.phone.connected else 'normal')
        self.connect_button.configure(state='normal' if self.devices and not self.connecting and not self.app.phone.connected else 'disabled')
        self.disconnect_button.configure(state='normal' if self.cfg.get('phone_enabled') or self.connecting or self.app.phone.connected else 'disabled')
        self.window.after(200,self.tick)
