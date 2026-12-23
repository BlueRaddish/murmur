"""Companion session and the Devices view inside Murmur's desktop window."""
import os
import queue
import threading
import tkinter as tk

from phone_bluetooth import companion_devices, paired_devices
from window import _Btn, _Row, H_CTL, PAD_TOP, SP, ellipsize


def session_for(root, app, cfg, on_save):
    # Keep the transport independent of any visible pane or theme rebuild.
    if not hasattr(app, 'phone_session'):
        app.phone_session = PhoneSession(root, app, cfg, on_save)
    return app.phone_session


class PhoneSession:
    def __init__(self, root, app, cfg, on_save):
        self.root, self.app, self.cfg, self.on_save = root, app, cfg, on_save
        self.result = None
        self.connecting = False
        self.connection_generation = 0
        self.browser = None
        self.address = cfg.get('phone_address', '')
        self.error = ''
        self.retry_job = None
        self.automatic = False
        self.choosing = False
        self.retry_delay = 5

    @property
    def auto_enabled(self):
        target = self.cfg.get('phone_reconnect')
        return bool(target and self.cfg.get('phone_enabled') and target == self.cfg.get('phone_address'))

    def set_auto(self, enabled):
        if enabled and (not self.app.phone.connected or self.browser or self.app.phone.lab):
            return
        self.cfg['phone_reconnect'] = self.address if enabled else ''
        self.on_save(self.cfg)
        self.schedule_retry()

    def stop_retry(self):
        if self.retry_job is not None:
            self.root.after_cancel(self.retry_job)
            self.retry_job = None

    def schedule_retry(self, delay=2):
        self.stop_retry()
        if self.auto_enabled and not self.connecting:
            self.retry_job = self.root.after(delay * 1000, self.retry)

    def retry(self):
        self.retry_job = None
        if not self.auto_enabled or self.connecting:
            return
        if self.app.phone.connected or self.choosing or not self.available():
            self.schedule_retry()
            return
        # Never replay history consent, a Lab handshake or a browser invitation.
        self.start_connection(self.cfg['phone_reconnect'], automatic=True)

    def available(self):
        return not (self.app.recording or self.app.pending or getattr(self.app,'_capture_starting',False) or getattr(self.app,'_preparing',None) or getattr(self.app,'chord_arming',None))

    def start_connection(self,address,browser=None,lab=False,share=False,automatic=False):
        if self.connecting or self.app.phone.connected or not self.available():
            self.app.phone._status('Finish dictation and disconnect the other phone first.')
            return
        self.stop_retry()
        self.automatic = automatic
        if not automatic and self.auto_enabled and (lab or browser or self.cfg['phone_reconnect'] != address):
            # An explicit switch supersedes the previous retry, even if it fails.
            self.set_auto(False)
        self.browser = browser
        self.connecting = True
        self.connection_generation += 1
        generation = self.connection_generation
        self.address = address
        self.error = ''
        def work():
            try:
                if automatic and not any(d['address'] == address for d in paired_devices()):
                    raise OSError('Check Bluetooth and make sure this phone is still paired.')
                self.app.phone.connect(address,(lambda:browser) if browser else None,
                                       cancelled=lambda:generation != self.connection_generation,lab=lab,share_history=share)
                if generation == self.connection_generation:
                    self.result = (True,'' if browser else address)
            except Exception as exc:
                if generation == self.connection_generation:
                    self.result = (False,str(exc))
        threading.Thread(target=work,daemon=True).start()
        self.root.after(100, self.tick)
        return True

    def cancel(self):
        if not self.connecting:
            return
        if self.app.phone.connected and not self.available():
            self.app.phone._status('Finish dictation before disconnecting.')
            return
        self.connection_generation += 1
        self.connecting = False
        self.result = None
        self.app.phone.close()
        if self.auto_enabled:
            self.set_auto(False)
        self.app.phone._status('Connection cancelled')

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
            self.stop_retry()
            self.cfg['phone_reconnect'] = ''
            self.cfg['phone_enabled'] = False
            self.on_save(self.cfg)
            self.error = ''
            self.app.phone._status('PC microphone selected')
        finally:
            self.app.ctl.release()

    def tick(self):
        if self.connecting and self.result is None:
            self.root.after(100, self.tick)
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
            if okay:
                self.retry_delay = 5
                # A different phone or transport must never inherit this preference.
                if self.app.phone.lab or self.cfg.get('phone_reconnect') != value:
                    self.cfg['phone_reconnect'] = ''
            if okay and already_phone:
                # Reconnection can race the phone's first Record press. There is
                # no source change to make, so keep that live recording intact.
                if not self.automatic or self.cfg.get('phone_address') != value:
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
                self.error = value
                self.app.phone._status(value)
            if okay:
                self.schedule_retry()
            elif self.auto_enabled:
                self.schedule_retry(self.retry_delay)
                self.retry_delay = min(60, self.retry_delay * 2)


class ConnectionPane:
    """Scan only when requested or first shown. Keep connection work off Tk."""

    def __init__(self, ui, frame):
        self.ui = ui
        self.session = None
        self.active = self.more = self.share = self.scanning = False
        self.page = 'devices'
        self.devices = []
        self.scan_error = ''
        self.scans = queue.SimpleQueue()
        self.snapshot = None
        self.host = tk.StringVar(master=frame)
        self.hosts = []
        p, px = ui.pal, ui.px
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_rowconfigure(2, weight=1)
        head = tk.Frame(frame, bg=p['layer'], height=px(H_CTL))
        head.grid(row=0, column=0, sticky='ew', padx=px(SP[3]), pady=(px(PAD_TOP), px(SP[1])))
        head.pack_propagate(False)
        tk.Label(head, text='External connections', font=ui.F['title'], fg=p['ink'],
                 bg=p['layer'], bd=0, padx=0, pady=0).pack(side='left')
        self.refresh = _Btn(ui, head, 'Refresh', self.scan)
        self.refresh.f.pack(side='right')
        rule = ui.hairline(frame, color=p['layer'])
        rule.grid(row=1, column=0, sticky='ew')
        box = tk.Frame(frame, bg=p['layer'])
        box.grid(row=2, column=0, sticky='nsew')
        self.canvas, _, inner = ui._scroller(box, rule)
        self.body = tk.Frame(inner, bg=p['layer'])
        self.body.pack(fill='x', padx=px(SP[0]))

    def open(self):
        if self.active:
            return
        self.active = True
        self.poll()

    def leave(self):
        if not self.active:
            return
        self.active = False
        self.ui._cancel('connections')
        if self.session:
            self.session.choosing = False
        if self.session and self.session.browser and self.session.connecting:
            self.session.cancel()
        self.page = 'devices'
        self.share = self.more = False
        self.snapshot = None
        self.qr_image = None
        for child in self.body.winfo_children():
            child.destroy()

    def scan(self, *, cached_only=False):
        if self.scanning or not self.session:
            return
        self.scanning = True
        self.scan_error = ''
        def work():
            try:
                self.scans.put((companion_devices(), cached_only, ''))
                if not cached_only:
                    self.scans.put((companion_devices(inquiry=True), True, ''))
            except Exception as exc:
                self.scans.put((None, True, str(exc)))
        threading.Thread(target=work, daemon=True).start()
        self.refresh.enable(False)
        self.refresh.text('Scanning…')

    def poll(self):
        if not self.active:
            return
        app = self.ui.get_app()
        if not self.session and app is not None:
            self.session = session_for(self.ui.root, app, self.ui.cfg, self.ui.on_save)
        if self.session:
            while not self.scans.empty():
                devices, done, self.scan_error = self.scans.get_nowait()
                if devices is not None:
                    self.devices = sorted(devices, key=lambda d: (
                        d['address'] != self.ui.cfg.get('phone_address'), not d['paired'],
                        not d['nearby'], d['name'].casefold()))
                self.scanning = not done
            s = self.session
            phone = app.phone
            if self.snapshot is None or (self.was_linked and not phone.connected):
                self.scan(cached_only=s.connecting or phone.connected)
            self.was_linked = phone.connected
            if phone.connected and not s.connecting:
                self.page = 'devices'
                self.share = self.more = False
            if self.signature() != self.snapshot:
                self.render()
            if self.page == 'wifi' and s.connecting and s.browser and s.browser.url and not self.qr_image:
                self.show_qr(s.browser.url)
        self.ui.jobs['connections'] = self.ui.win.after(200, self.poll)

    def signature(self):
        s = self.session
        phone = s.app.phone
        # A late Bluetooth inquiry must not replace an open Wi-Fi form or QR.
        scan = (self.devices, self.scanning, self.scan_error) if self.page != 'wifi' else None
        return (self.page, self.more, scan, s.connecting, phone.connected, phone.status,
                s.error, s.cfg.get('phone_enabled'), s.auto_enabled)

    def change(self, page):
        self.share = False
        self.session.error = ''
        if page == 'wifi':
            from phone_web import local_addresses
            try:
                self.hosts = local_addresses()
            except OSError:
                self.hosts = []
            self.host.set(self.hosts[0] if self.hosts else '')
        self.page = page
        self.canvas.yview_moveto(0)
        self.render()

    def back(self):
        if self.page == 'devices':
            if self.more:
                self.more = False
                self.render()
                return True
            return False
        if self.session.connecting:
            self.session.cancel()
        self.change('devices')
        return True

    def start(self, address, browser=None):
        if self.session.start_connection(address, browser, lab=self.page == 'lab', share=self.share):
            self.share = False
        self.render()

    def render(self):
        ui, s = self.ui, self.session
        phone = s.app.phone
        s.choosing = self.page != 'devices' or self.more or self.share
        self.snapshot = self.signature()
        focus = ui.win.focus_get()
        focused_toggle = next((key for key in ('share_history', 'phone_reconnect')
                               if focus is not None and focus is ui.ctl.get(key)), None)
        old = next((k for k, b in getattr(self, 'actions', {}).items() if b.f is focus), None)
        for child in self.body.winfo_children():
            child.destroy()
        self.actions = {}
        self.qr_image = None
        self.refresh.f.pack_forget()
        if self.page == 'wifi':
            self.wifi()
        elif s.connecting or phone.connected:
            name = next((d['name'] for d in self.devices if d['address'] == s.address), None)
            if not name:
                name = 'Browser over Wi-Fi' if s.browser else s.address or 'Companion app'
            group = ui._voice_group(self.body, 'Companion app', first=True)
            status = 'Connected'
            if s.connecting:
                status = 'Reconnecting…' if s.automatic else 'Connecting…'
            if phone.lab:
                status += ' · Murmur Lab'
            row = self.device_row(group, name, status)
            if s.connecting:
                self.action(row.right, 'Stop retrying' if s.automatic else 'Cancel', s.cancel)
            else:
                self.action(row.right, 'Use PC microphone', s.use_pc)
                if not s.browser and not phone.lab:
                    self.auto_option(group)
                _Row(ui, group, 'Transcription history', 'Shared for this connection' if phone.share_history
                     else 'Private · reconnect to share')
            if 'Finish' in phone.status or 'Retrying' in phone.status:
                self.note(phone.status)
        else:
            self.refresh.f.pack(side='right')
            self.refresh.text('Scanning…' if self.scanning else 'Refresh')
            self.refresh.enable(not self.scanning)
            self.bluetooth()
        if old in self.actions:
            self.actions[old].f.focus_set()
        elif focused_toggle and ui.ctl[focused_toggle].winfo_exists():
            ui.ctl[focused_toggle].focus_set()

    def action(self, parent, text, command, key=None, kind='secondary'):
        button = _Btn(self.ui, parent, text, command, kind=kind)
        button.f.pack(side='right')
        self.actions[key or text] = button
        return button

    def note(self, text, error=False):
        ui = self.ui
        label = ui._line(self.body, text, 'meta', pady=(ui.px(10), 0),
                         fg=ui.pal['danger_text'] if error else None)
        label.pack_configure(padx=ui.cpad)
        return label

    def device_row(self, group, name, desc):
        ui = self.ui
        row = _Row(ui, group, name, desc)
        row.left.bind('<Configure>', lambda e: row.label.configure(
            text=ellipsize(ui.mf['body'], name, e.width)), add='+')
        return row

    def bluetooth(self):
        ui, s = self.ui, self.session
        lab = self.page == 'lab'
        if lab:
            self.back_button()
        group = ui._voice_group(self.body, 'Murmur Lab' if lab else 'Companion app', first=True)
        devices = [d for d in self.devices if d['paired'] or not lab]
        if not devices:
            if self.scanning:
                _Row(ui, group, 'Looking for phones…', 'Make sure Bluetooth is on.')
            else:
                row = _Row(ui, group, 'No phones found', 'Pair your Android phone, then refresh.')
                self.action(row.right, 'Pair in Windows', self.pair)
        for device in devices:
            address, name = device['address'], device['name'] or 'Android phone'
            desc = 'Bluetooth · ' + ('Nearby' if device['nearby'] else 'Paired')
            if not device['paired']:
                desc = 'Pair this phone in Windows first'
            if any(other != device and other['name'] == device['name'] for other in devices):
                desc += ' · ' + address
            row = self.device_row(group, name, desc)
            cmd = (lambda a=address: self.start(a)) if device['paired'] else self.pair
            label = ('Connect and share' if lab else 'Connect') if device['paired'] else 'Pair in Windows'
            if not lab and device['paired'] and address == s.cfg.get('phone_address'):
                label = 'Reconnect'
            button = self.action(row.right, label, cmd, address)
            for w in (row.label, row.desc, row.left, row.head, row.frame, row.right.master):
                w.configure(cursor='hand2')
                w.bind('<Button-1>', lambda e, b=button: b.cmd() if b.on else None)
        if lab:
            self.note('Connecting Lab shares saved transcripts and prompts until you disconnect.')
        else:
            if s.auto_enabled:
                self.auto_option(group)
            self.history_option(group)
        if s.auto_enabled and not lab and not s.choosing:
            self.note('Retrying automatically. Make sure Bluetooth is on and Murmur Mic is listening.')
        elif s.error or 'Finish' in s.app.phone.status:
            self.note(s.error or s.app.phone.status, True)
        elif s.cfg.get('phone_enabled') and not lab:
            self.note('Phone disconnected. Reconnect or switch to the PC microphone.')
        elif devices:
            self.note('Tap Connect in Murmur Mic first. Your phone can send Enter to the active PC app.' if not lab else
                      'Tap Connect in Murmur Lab on your phone first.')
        if self.scan_error:
            self.note(self.scan_error, True)
        bar = self.bar()
        if s.cfg.get('phone_enabled'):
            self.action(bar, 'Use PC microphone', s.use_pc)
        if lab:
            return
        def expand():
            self.more = not self.more
            self.render()
        toggle = self.action(bar, 'Fewer options' if self.more else 'More options', expand, 'more', 'text')
        toggle.f.pack_configure(side='left')
        if self.more:
            other = ui._voice_group(self.body, 'Other connections')
            row = _Row(ui, other, 'Browser over Wi-Fi', 'iPhone, iPad or another device on this network')
            self.action(row.right, 'Set up Wi-Fi', lambda: self.change('wifi'))
            row = _Row(ui, other, 'Murmur Lab', 'Test the companion with saved prompts')
            self.action(row.right, 'Open Lab', lambda: self.change('lab'))
            if devices:
                row = _Row(ui, other, 'Pair a new phone')
                self.action(row.right, 'Pair in Windows', self.pair)

    def auto_option(self, group):
        s = self.session
        row = _Row(self.ui, group, 'Auto-reconnect',
                   'Retry this phone after a drop or restart. Automatic links keep history private.')
        self.ui._toggle(row.right, s.auto_enabled, key='phone_reconnect',
                        on_change=lambda: s.set_auto(not s.auto_enabled), persist=False)

    def history_option(self, group):
        row = _Row(self.ui, group, 'Share transcription history', 'Read and paste saved transcripts for this connection only')
        def toggle():
            self.share = not self.share
            self.session.choosing = self.page != 'devices' or self.more or self.share
        self.ui._toggle(row.right, self.share, key='share_history', on_change=toggle, persist=False)

    def pair(self):
        try:
            os.startfile('ms-settings:bluetooth')
        except OSError as exc:
            self.note(str(exc), True)

    def bar(self):
        bar = tk.Frame(self.body, bg=self.body['bg'])
        bar.pack(fill='x', padx=self.ui.px(12), pady=self.ui.px(8))
        return bar

    def back_button(self):
        button = self.action(self.bar(), '‹ Back', self.back, kind='text')
        button.f.pack_configure(side='left')

    def wifi(self):
        from phone_web import BrowserStream
        ui, s = self.ui, self.session
        self.back_button()
        group = ui._voice_group(self.body, 'Browser over Wi-Fi', first=True)
        if s.connecting:
            self.message = self.note('Preparing a private link…')
            self.qr = tk.Label(self.body, bg=self.body['bg'], bd=0)
            self.qr.pack(pady=ui.px(12))
            self.action(self.bar(), 'Cancel', s.cancel)
            return
        if not self.hosts:
            _Row(ui, group, 'No network address', 'Join the same Wi-Fi network as your phone.')
            self.action(self.bar(), 'Retry', lambda: self.change('wifi'))
            return
        row = _Row(ui, group, 'PC address', 'Use a trusted network shared with your phone')
        ui._combo(row, self.host, self.hosts, lambda: None, restart=False)
        row = _Row(ui, group, 'First connection', 'Transfer this certificate privately and verify its fingerprint. '
                   'On iPhone, install the profile, then enable it in Settings → General → About → Certificate Trust Settings.')
        self.action(row.right, 'Save certificate…', self.export)
        self.history_option(group)
        self.action(self.bar(), 'Create one-time QR code', lambda: self.start(self.host.get(), BrowserStream()))
        error = s.error or (s.app.phone.status if 'Finish' in s.app.phone.status else '')
        self.message = self.note(error, bool(error))

    def show_qr(self, url):
        import qrcode
        from PIL import ImageTk
        code = qrcode.QRCode(box_size=4, border=4)
        code.add_data(url)
        self.qr_image = ImageTk.PhotoImage(code.make_image().get_image(), master=self.ui.win)
        self.qr.configure(image=self.qr_image)
        self.message.configure(text='Scan within 5 minutes. Keep the code private and the browser visible while recording.')

    def export(self):
        from tkinter import filedialog
        from phone_web import BrowserStream, tls_identity
        import hashlib
        import shutil
        path = filedialog.asksaveasfilename(parent=self.ui.win, initialfile='Murmur Mic.cer',
                                             defaultextension='.cer', filetypes=[('Public certificate', '*.cer')])
        if path:
            try:
                _, public = tls_identity(self.host.get(), BrowserStream().folder)
                shutil.copyfile(public, path)
                result = 'Public certificate saved. Verify SHA-256 before trusting it.\n' + hashlib.sha256(public.read_bytes()).hexdigest()
            except Exception as exc:
                result = str(exc)
            if self.message.winfo_exists():
                self.message.configure(text=result)
