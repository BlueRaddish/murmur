"""Companion session and the Devices view inside Murmur's desktop window."""
import os
import queue
import re
import threading
import tkinter as tk

from phone_input import Companion
from phone_bluetooth import companion_devices, paired_devices
from window import _Btn, _Row, H_CTL, PAD_TOP, SP, ellipsize


def session_for(root, app, cfg, on_save):
    # Keep the transport independent of any visible pane or theme rebuild.
    if not hasattr(app, 'phone_session'):
        app.phone_session = PhoneSession(root, app, cfg, on_save)
    return app.phone_session


class DeviceLink:
    """One transport, one handshake, and one retry clock per companion."""

    def __init__(self, key, address, phone, browser=None, lab=False):
        self.key, self.address, self.phone = key, address, phone
        self.browser, self.lab = browser, lab
        self.cancelled = threading.Event()
        self.result = self.retry_job = None
        self.connecting = self.admitted = self.automatic = False
        self.retry_delay = 5
        self.error = ''

    @property
    def live(self):
        return self.admitted and self.phone.connected


def device_name(device, devices):
    text = device.get('name') or 'Android phone'
    if sum(d.get('name') == device.get('name') for d in devices) > 1:
        text += ' · ' + device['address'][-5:]
    return text


class PhoneSession:
    """The Tk thread publishes a snapshot of admitted phones to capture control."""

    def __init__(self, root, app, cfg, on_save):
        self.root, self.app, self.cfg, self.on_save = root, app, cfg, on_save
        self.links = {}
        self.browser_count = 0
        self.error = ''
        self.closed = False
        self.job = None
        self.app.phones = ()
        addresses = list(cfg.get('phone_reconnect_devices') or [])
        legacy = cfg.get('phone_reconnect')
        if legacy and legacy == cfg.get('phone_address'):
            addresses.append(legacy)
        self.targets = {a.upper() for a in addresses if isinstance(a, str) and
                        re.fullmatch(r'(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}', a)} if cfg.get('phone_enabled') else set()

    @property
    def connecting(self):
        return any(link.connecting for link in self.links.values())

    @property
    def auto_enabled(self):
        return bool(self.targets)

    def save(self):
        self.cfg['phone_reconnect_devices'] = sorted(self.targets)
        self.cfg['phone_reconnect'] = ''
        self.on_save(self.cfg)

    def available(self):
        a = self.app
        return not (a.recording or a.pending or getattr(a, '_capture_starting', False)
                    or getattr(a, '_remote_finishing', False) or getattr(a, '_preparing', None)
                    or getattr(a, 'chord_arming', None))

    def link_for(self, address, browser=None, lab=False):
        key = address
        if browser:
            self.browser_count += 1
            key = f'Browser {self.browser_count}'
        if key in self.links:
            return self.links[key]
        phone = self.app.phone
        if phone.connected or any(link.phone is phone for link in self.links.values()):
            phone = Companion()
            self.app._configure_phone(phone)
        link = self.links[key] = DeviceLink(key, address, phone, browser, lab)
        return link

    def set_auto(self, link, enabled):
        if enabled:
            if link.browser or link.lab or not link.live:
                return
            self.targets.add(link.key)
        else:
            self.targets.discard(link.key)
            self.stop_retry(link)
            if not link.live and not link.connecting:
                self.links.pop(link.key, None)
        self.save()
        self.watch()

    def stop_retry(self, link):
        if link.retry_job is not None:
            self.root.after_cancel(link.retry_job)
            link.retry_job = None

    def schedule_retry(self, delay=2, *, link=None):
        # Called at startup, after loss, or for a single failed attempt.
        for item in ([link] if link else [self.link_for(a) for a in sorted(self.targets)]):
            self.stop_retry(item)
            if item.key in self.targets and not item.connecting and not item.live and not self.closed:
                item.retry_job = self.root.after(delay * 1000, self.retry, item)

    def retry(self, link):
        link.retry_job = None
        if self.closed or link.key not in self.targets or link.connecting or link.live:
            return
        if not self.available():
            self.schedule_retry(link=link)
            return
        self.start_connection(link.address, automatic=True)

    def start_connection(self, address, browser=None, lab=False, share=False, automatic=False, name=None):
        if self.closed:
            return
        if not self.available():
            self.error = 'Finish the current dictation before connecting.'
            return
        link = self.link_for(address, browser, lab)
        if link.connecting or link.live:
            return
        self.stop_retry(link)
        if lab and address in self.targets:
            self.set_auto(link, False)
        link.lab = lab
        link.automatic = automatic
        link.connecting = True
        link.error = self.error = ''
        link.result = None
        cancel = link.cancelled = threading.Event()

        def work():
            try:
                display = name
                if automatic:
                    devices = paired_devices()
                    paired = next((d for d in devices if d['address'] == address), None)
                    if paired is None:
                        raise OSError('Check Bluetooth and make sure this phone is still paired.')
                    display = device_name(paired, devices)
                if cancel.is_set():
                    return
                link.phone.device_name = display or link.key
                link.phone.connect(address, (lambda: browser) if browser else None,
                                   cancelled=cancel.is_set, lab=lab, share_history=share)
                result = (True, '')
            except Exception as exc:
                result = (False, str(exc))
            if not cancel.is_set():
                link.result = result

        threading.Thread(target=work, daemon=True).start()
        if self.job is not None:
            self.root.after_cancel(self.job)
            self.job = None
        self.watch()
        return link

    def watch(self):
        if self.job is None and not self.closed:
            self.job = self.root.after(60 if self.connecting else 500, self.tick)

    def publish(self):
        # Called with capture control held. Never move an active take to a new input.
        app = self.app
        app.phones = tuple(link.phone for link in self.links.values() if link.live)
        if app.phones and (app.phone not in app.phones or not self.cfg.get('phone_enabled')):
            if self.available():
                app._select_phone(app.phones[0])

    def tick(self):
        self.job = None
        if self.closed:
            return
        app = self.app
        if not app.ctl.acquire(blocking=False):
            self.watch()
            return
        dirty = False
        try:
            for link in list(self.links.values()):
                if link.connecting and link.result is not None:
                    ok, error = link.result
                    link.result = None
                    link.connecting = False
                    if ok and link.phone.connected and (app.phones or self.available()
                            or (self.cfg.get('phone_enabled') and app.phone is link.phone)):
                        link.admitted = True
                        link.retry_delay = 5
                        self.error = ''
                        if not self.cfg.get('phone_enabled'):
                            app._select_phone(link.phone)
                            self.cfg['phone_enabled'] = True
                            dirty = True
                        if not link.browser and not link.lab and not link.automatic:
                            self.cfg['phone_address'] = link.address
                            dirty = True
                    else:
                        if link.phone.connected:
                            link.phone.close()
                        link.error = error or 'Finish dictation, then connect again.'
                        if link.key in self.targets:
                            self.schedule_retry(link.retry_delay, link=link)
                            link.retry_delay = min(60, link.retry_delay * 2)
                        else:
                            self.error = link.error
                            self.links.pop(link.key)
                elif link.admitted and not link.phone.connected:
                    link.admitted = False
                    if link.key in self.targets:
                        self.schedule_retry(link=link)
                    else:
                        self.links.pop(link.key)
                        self.error = 'Device disconnected. Reconnect when it is available.'
            self.publish()
        finally:
            app.ctl.release()
        if dirty:
            self.save()
        if self.links:
            self.watch()

    def select(self, link):
        app = self.app
        if not app.ctl.acquire(blocking=False):
            self.error = 'Finish the current dictation before changing microphone.'
            return
        try:
            if not self.available():
                self.error = 'Finish the current dictation before changing microphone.'
            elif link.live and link.phone in app.phones:
                app._select_phone(link.phone)
                self.error = ''
        finally:
            app.ctl.release()

    def close_link(self, link):
        self.stop_retry(link)
        self.targets.discard(link.key)
        link.cancelled.set()
        link.connecting = link.admitted = False
        self.links.pop(link.key, None)
        link.phone.close()

    def disconnect(self, link=None):
        """None is the explicit switch back to the local microphone."""
        app = self.app
        if link is not None and self.links.get(link.key) is not link:
            return
        if not app.ctl.acquire(blocking=False):
            self.error = 'Finish the current dictation before changing microphone.'
            return
        try:
            if not self.available() and (link is None or link.phone is app.phone):
                self.error = 'Finish the current dictation before changing microphone.'
                return
            if link is None:
                for item in list(self.links.values()):
                    self.close_link(item)
                self.targets.clear()
            else:
                self.close_link(link)
            self.publish()
            if not self.links and self.cfg.get('phone_enabled'):
                import sys
                module = sys.modules[type(app).__module__]
                app.recorder = module.Recorder(self.cfg.get('mic'))
                self.cfg['phone_enabled'] = False
            self.error = ''
        finally:
            app.ctl.release()
        self.save()

    def use_pc(self):
        self.disconnect()

    def shutdown(self):
        # Called from the tray thread. Tk owns the timers until root destruction.
        self.closed = True
        for link in self.links.copy().values():
            link.cancelled.set()
            link.phone.close()


class ConnectionPane:
    """Scan only when requested or first shown. Keep connection work off Tk."""

    def __init__(self, ui, frame):
        self.ui = ui
        self.session = self.request = None
        self.toggle_keys = set()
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
        self.cancel_setup()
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
            if self.snapshot is None:
                self.scan()
            if self.request and not self.request.connecting:
                if self.request.live:
                    self.page = 'devices'
                    self.more = False
                    self.canvas.yview_moveto(0)
                self.request = None
            if self.signature() != self.snapshot:
                self.render()
            if self.page == 'wifi' and self.request and self.request.browser.url and not self.qr_image:
                self.show_qr(self.request.browser.url)
        self.ui.jobs['connections'] = self.ui.win.after(200, self.poll)

    def signature(self):
        s = self.session
        # A late Bluetooth inquiry must not replace an open Wi-Fi form or QR.
        if self.page == 'wifi':
            return (self.page, self.request, s.error)
        states = tuple((link.key, link.live, link.connecting, link.phone is s.app.phone,
                        link.phone.share_history, link.key in s.targets, link.error)
                       for link in s.links.values())
        return (self.page, self.more, self.devices, self.scanning, self.scan_error,
                states, s.error, s.cfg.get('phone_enabled'))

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

    def cancel_setup(self):
        if self.request and self.request.connecting:
            self.session.disconnect(self.request)
        self.request = None

    def back(self):
        if self.page == 'devices':
            if self.more:
                self.more = False
                self.render()
                return True
            return False
        self.cancel_setup()
        self.change('devices')
        return True

    def start(self, address, browser=None):
        name = next((device_name(d, self.devices) for d in self.devices if d['address'] == address), None)
        link = self.session.start_connection(address, browser, lab=self.page == 'lab', share=self.share, name=name)
        if link:
            self.share = False
            if self.page != 'devices':
                self.request = link
        self.render()

    def render(self):
        ui, s = self.ui, self.session
        self.snapshot = self.signature()
        focus = ui.win.focus_get()
        focused_toggle = next((key for key in self.toggle_keys if focus is ui.ctl.get(key)), None)
        for key in self.toggle_keys:
            ui.ctl.pop(key, None)
        self.toggle_keys = set()
        old = next((k for k, b in getattr(self, 'actions', {}).items() if b.f is focus), None)
        for child in self.body.winfo_children():
            child.destroy()
        self.actions = {}
        self.qr_image = None
        self.refresh.f.pack_forget()
        if self.page == 'wifi':
            self.wifi()
        else:
            self.refresh.f.pack(side='right')
            self.refresh.text('Scanning…' if self.scanning else 'Refresh')
            self.refresh.enable(not self.scanning)
            self.bluetooth()
        if old in self.actions:
            self.actions[old].f.focus_set()
        elif focused_toggle in self.toggle_keys:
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

    def active_row(self, group, link, name):
        ui, s = self.ui, self.session
        state = 'Browser over Wi-Fi' if link.browser else 'Murmur Lab' if link.lab else 'Bluetooth'
        if link.live:
            state += ' · ' + ('Desktop mic' if link.phone is s.app.phone else 'Ready')
            state += ' · ' + ('History shared' if link.phone.share_history else 'Private')
        elif link.connecting:
            state = 'Reconnecting…' if link.automatic else 'Connecting…'
        else:
            state = 'Waiting to retry · Open Murmur Mic on your phone'
        row = self.device_row(group, name, state)
        actions = tk.Frame(row.right, bg=row.right['bg'])
        actions.pack(anchor='e')
        if link.live:
            self.action(actions, 'Disconnect', lambda: s.disconnect(link), ('disconnect', link.key))
            if link.phone is not s.app.phone:
                pick = self.action(actions, 'Use mic', lambda: s.select(link), ('select', link.key), 'text')
                pick.f.pack_configure(padx=(0, ui.px(6)))
        elif link.connecting:
            self.action(actions, 'Stop retrying' if link.automatic else 'Cancel',
                        lambda: s.disconnect(link), ('cancel', link.key))
        else:
            self.action(actions, 'Reconnect', lambda: self.start(link.address), link.key)
        if not link.browser and not link.lab and not link.connecting:
            options = tk.Frame(row.right, bg=row.right['bg'])
            options.pack(anchor='e', pady=(ui.px(6), 0))
            key = ('auto', link.key)
            self.toggle_keys.add(key)
            ui._toggle(options, link.key in s.targets, key=key, persist=False,
                       on_change=lambda: s.set_auto(link, link.key not in s.targets))
            tk.Label(options, text='Auto-reconnect', bg=options['bg'], fg=ui.pal['muted'],
                     font=ui.F['meta'], bd=0, padx=0, pady=0).pack(side='right', padx=(0, ui.px(8)))

    def bluetooth(self):
        ui, s = self.ui, self.session
        lab = self.page == 'lab'
        if lab:
            self.back_button()
        known = {d['address']:d for d in self.devices}
        shown = [link for link in s.links.values() if not lab or link is self.request]
        if shown:
            group = ui._voice_group(self.body, 'Companion app' if not lab else 'Murmur Lab', first=True)
            for link in shown:
                title = device_name(known[link.key], self.devices) if link.key in known else link.key
                self.active_row(group, link, title)
        devices = [d for d in self.devices if d['address'] not in s.links and (d['paired'] or not lab)]
        if devices or not shown:
            heading = 'Murmur Lab' if lab else 'Available devices' if shown else 'Companion app'
            group = ui._voice_group(self.body, heading, first=not shown)
        if not devices and not shown:
            if self.scanning:
                _Row(ui, group, 'Looking for phones…', 'Make sure Bluetooth is on.')
            elif lab and s.links:
                _Row(ui, group, 'No other paired phones', 'Disconnect a phone before using Lab on that device.')
            else:
                row = _Row(ui, group, 'No phones found', 'Pair your Android phone, then refresh.')
                self.action(row.right, 'Pair in Windows', self.pair)
        for device in devices:
            address = device['address']
            desc = 'Bluetooth · ' + ('Nearby' if device['nearby'] else 'Paired')
            if not device['paired']:
                desc = 'Pair this phone in Windows first'
            row = self.device_row(group, device_name(device, self.devices), desc)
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
        elif not shown or any(d['paired'] for d in devices) or any(not l.live and not l.connecting for l in shown):
            self.history_option(group)
        if s.error:
            self.note(s.error, True)
        elif devices and not lab:
            self.note('Tap Connect in Murmur Mic first. Your phone can send Enter to the active PC app.')
        elif len(shown) > 1 and not lab:
            self.note('Record on any device. The most recently used microphone handles desktop shortcuts.')
        elif not shown and s.cfg.get('phone_enabled') and not lab:
            self.note('Phone disconnected. Reconnect or switch to the PC microphone.')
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
            if devices or shown:
                row = _Row(ui, other, 'Pair a new phone')
                self.action(row.right, 'Pair in Windows', self.pair)

    def history_option(self, group):
        self.toggle_keys.add('share_history')
        row = _Row(self.ui, group, 'Share transcription history', 'Allow only the next device you connect to read and paste transcripts')
        def toggle():
            self.share = not self.share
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
        if self.request and self.request.connecting:
            self.message = self.note('Preparing a private link…')
            self.qr = tk.Label(self.body, bg=self.body['bg'], bd=0)
            self.qr.pack(pady=ui.px(12))
            self.action(self.bar(), 'Cancel', self.cancel_setup)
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
        error = s.error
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
