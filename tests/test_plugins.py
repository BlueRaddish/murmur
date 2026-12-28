"""Run: python tests/test_plugins.py. Fake audio and authenticated loopback only."""
import builtins
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np

isolated_appdata = tempfile.TemporaryDirectory(prefix="murmur-plugin-import-")
os.environ["APPDATA"] = isolated_appdata.name
import murmur
import plugins
from pynput.keyboard import Key


def no_desktop(*args, **kwargs):
    raise AssertionError("Plugin check attempted a desktop/clipboard action")


murmur.Controller = no_desktop
murmur.keyboard.Listener = no_desktop
murmur.pyperclip.copy = murmur.pyperclip.paste = no_desktop
plugins.webbrowser.open = no_desktop


@contextmanager
def replace(obj, name, value):
    old = getattr(obj, name)
    setattr(obj, name, value)
    try:
        yield
    finally:
        setattr(obj, name, old)


def wait_for(check):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(.01)
    raise AssertionError("Timed out waiting for checked state")


class FakeRecorder:
    def __init__(self):
        self.calls, self.total = [], 0

    def start(self):
        self.calls.append("start")
        self.total = 0

    def stop(self):
        self.calls.append("stop")
        return np.zeros(0, dtype=np.float32), 0

    def samples(self):
        return np.zeros(32, dtype=np.float32)

    def snapshot(self, start=0, end=None):
        limit = self.total if end is None else min(self.total, end)
        return np.zeros(max(0, limit - start), dtype=np.float32)

    def release(self, upto):
        self.calls.append(("release", upto))


def fresh():
    app = murmur.Murmur.__new__(murmur.Murmur)
    app.cfg = dict(murmur.DEFAULTS, streaming=False, voice_enabled=True)
    app.plugins, app.voice_epoch = None, 0
    app.state, app.states = "idle", []
    app.on_state = app.states.append
    app.recording = app.persistent = app.chord_was_down = app.trigger_down = False
    app.held, app.take, app.capture, app.listener = set(), None, None, None
    app.trig_taps = app.trig_gen = app.taps = app.chord_gen = 0
    app.trig_held = False
    app.chord_stop_take = None
    app.last_chord_release = app.chord_started = 0.0
    app.lock, app.ctl = threading.Lock(), threading.RLock()
    app.pending, app.recorder = 0, FakeRecorder()
    app.handled, app.typed, app.history, app.opened, app.timers, app.sent = [], [], [], [], [], []
    app.queued = threading.Event()
    app.handle = lambda audio, take=None: (app.handled.append(take), app.queued.set())
    app.typist = SimpleNamespace(type=app.typed.append)
    app.on_text, app.on_open = app.history.append, lambda: app.opened.append(True)
    app.later = lambda delay, fn, *args: app.timers.append((delay, fn, args))
    app.send_key = app.sent.append
    return app


class FakeHub:
    def __init__(self, app, mode="realtime"):
        self.app, self.mode, self.active, self.commands = app, mode, False, []
        app.plugins = self

    @property
    def local_input(self):
        return self.active and self.mode == "local"

    def toggle(self):
        with self.app.ctl:
            self.app.voice_epoch += 1
            self.app._cancel_preparing_locked()
            if self.app.recording:
                self.app._discard_locked()
        self.active = not self.active

    def send_command(self, text):
        self.commands.append(text)


def chord(app, stamp, down=True):
    with replace(murmur.time, "monotonic", lambda: stamp):
        if down:
            app.on_press(Key.ctrl_l)
            app.on_press(Key.cmd)
        else:
            app.on_release(Key.cmd)
            app.on_release(Key.ctrl_l)


def chord_tap(app, stamp):
    chord(app, stamp)
    chord(app, stamp + .05, False)


def fire(app, delay):
    due = [timer for timer in app.timers if timer[0] == delay]
    app.timers = [timer for timer in app.timers if timer[0] != delay]
    for _, callback, args in due:
        callback(*args)


def trigger_tap(app):
    key = SimpleNamespace(vkCode=murmur.VK_MEDIA_PLAY_PAUSE)
    app.win32_event_filter(0x100, key)
    app.win32_event_filter(0x101, key)


# Enabled triple discards both a quick idle take and existing persistent dictation.
for persistent in (False, True):
    app = fresh()
    hub = FakeHub(app)
    if persistent:
        app.start(persistent=True)
        app.take.parts = ["An existing full take must not paste"]
    for stamp in (10.0, 10.15, 10.30):
        chord_tap(app, stamp)
    assert hub.active and not app.recording and app.pending == 0
    assert app.handled == [] and app.typed == [] and app.history == []
    hub.toggle()
    app.start(persistent=True)
    new_take = app.take
    fire(app, murmur.DOUBLE_TAP_S)
    assert app.recording and app.take is new_take
    app.discard()

# Single/held stops resolve after the tap window, repeated without stale timers.
app = fresh()
FakeHub(app)
for stamp, duration in ((20.0, .05), (22.0, .5)):
    app.start(persistent=True)
    take = app.take
    previous = len(app.handled)
    app.queued.clear()
    chord(app, stamp)
    chord(app, stamp + duration, False)
    assert app.recording and len(app.handled) == previous
    fire(app, murmur.DOUBLE_TAP_S)
    assert app.queued.wait(2) and app.handled[-1] is take and not app.recording

# Ordinary hold opens capture after arming; the next fast tap is not persistent.
app = fresh()
FakeHub(app)
chord(app, 30)
assert app.state == "arming" and not app.recording
fire(app, murmur.HOLD_S)
chord(app, 30.5, False)
assert app.queued.wait(2) and len(app.handled) == 1
chord(app, 30.6)
assert not app.persistent
chord(app, 30.65, False)
assert len(app.handled) == 1 and not app.recording

# Realtime suppresses all recording paths; local voice routes holds to Hub.
app = fresh()
hub = FakeHub(app)
hub.toggle()
app.toggle()
chord_tap(app, 40)
assert app.recorder.calls == []
app.cfg["trigger_vk"] = murmur.VK_MEDIA_PLAY_PAUSE
app.listener = SimpleNamespace(suppress_event=lambda: None)
trigger_tap(app)
trigger_tap(app)
fire(app, murmur.DOUBLE_TAP_S)
assert app.recorder.calls == [] and app.sent == []
hub.toggle()
hub.mode = "local"
hub.toggle()
app.start(persistent=False)
take = app.take
assert take.delivery == hub.send_command
app.stop()
assert app.queued.wait(2)
app.transcribe = lambda *_: "snooze five minutes"
app.handle = murmur.Murmur.handle.__get__(app)
app.handle(np.zeros(16000, dtype=np.float32), take)
assert hub.commands == ["snooze five minutes"] and app.typed == [] and app.history == []

# The delivery route remains captured when the current plugin mode changes.
app = fresh()
app.start(persistent=False, delivery=lambda text: app.sent.append(text))
take = app.take
app.stop()
assert app.queued.wait(2)
app.transcribe = lambda *_: "an assistant command"
murmur.Murmur.handle(app, np.zeros(16000, dtype=np.float32), take)
assert app.sent == ["an assistant command"] and app.typed == [] and app.history == []

# An in-flight old dictation cannot paste after voice starts and stops.
app = fresh()
hub = FakeHub(app)
take = murmur.Take()
take.done.set()
app.pending = 1
entered, release_decode = threading.Event(), threading.Event()
def transcribe(*_):
    entered.set()
    assert release_decode.wait(5)
    return "stale dictation"
app.transcribe = transcribe
thread = threading.Thread(target=murmur.Murmur.handle, args=(app, np.zeros(16000), take), daemon=True)
thread.start()
assert entered.wait(2)
hub.toggle()
hub.toggle()
release_decode.set()
thread.join(5)
assert not thread.is_alive() and app.pending == 0 and app.typed == [] and app.history == []

# A streaming result from before Hub handoff must not trim a later dictation.
app = fresh()
hub = FakeHub(app)
app.start(persistent=True)
old_take = app.take
app.recorder.total = 16000 * 7
entered, release_decode = threading.Event(), threading.Event()
errors = []
def segments(*_):
    entered.set()
    assert release_decode.wait(5)
    return [SimpleNamespace(text="old sentence", start=0, end=2),
            SimpleNamespace(text="old tail", start=4, end=7)]
def stream_pass():
    try:
        app._stream_pass(old_take)
    except Exception as error:
        errors.append(error)
app._segments = segments
thread = threading.Thread(target=stream_pass, daemon=True)
thread.start()
assert entered.wait(2)
hub.toggle()
hub.toggle()
app.start(persistent=False)
app.recorder.total = 16000 * 7
release_decode.set()
thread.join(5)
assert not thread.is_alive() and not errors
assert not any(isinstance(call, tuple) and call[0] == "release" for call in app.recorder.calls)
app.discard()
print("chord, trigger, transcript sink and stale dictation checks passed")

# Admission is asynchronous and cancellable before any microphone starts. These
# factories are deliberately held, so release/upgrade/epoch races are deterministic.
def preparing_app():
    app = fresh()
    hub = FakeHub(app, "local")
    hub.active = True
    requests = []
    hub.prepare_command = lambda ready, cancelled: requests.append((ready, cancelled))
    return app, hub, requests

app, hub, requests = preparing_app()
chord(app, 100)
assert requests == [] and app.state == "arming"
fire(app, murmur.HOLD_S)
assert len(requests) == 1 and not app.recording and app.recorder.calls == [] and app.state == "busy"
chord(app, 100.6, False)
assert requests[0][1].is_set() and app._preparing is None
requests[0][0](hub.send_command)
assert not app.recording and app.recorder.calls == []

app, hub, requests = preparing_app()
app.start(persistent=False)
app.start(persistent=True)
assert len(requests) == 1 and app.persistent
requests[0][0](hub.send_command)
assert app.recording and app.persistent and app.take.delivery == hub.send_command
app.discard()

app, hub, requests = preparing_app()
app.toggle()
app.toggle()                             # cancel the preparing persistent take
app.toggle()                             # a newer take has a different token
requests[0][0](hub.send_command)
assert not app.recording
requests[1][0](hub.send_command)
assert app.recording
app.discard()

app, hub, requests = preparing_app()
app.start(persistent=True)
app.triple_tap()
assert requests[0][1].is_set() and app._preparing is None and not hub.active
requests[0][0](hub.send_command)
assert not app.recording and app.recorder.calls == []

app, hub, requests = preparing_app()
app.cfg["trigger_vk"] = murmur.VK_MEDIA_PLAY_PAUSE
app.listener = SimpleNamespace(suppress_event=lambda: None)
key = SimpleNamespace(vkCode=murmur.VK_MEDIA_PLAY_PAUSE)
app.win32_event_filter(0x100, key)
fire(app, murmur.HOLD_S)
assert len(requests) == 1 and not app.recording
app.win32_event_filter(0x101, key)
requests[0][0](hub.send_command)
assert requests[0][1].is_set() and app.recorder.calls == [] and app.sent == []
print("pre-admission hold/trigger release, persistent upgrade, stale token and triple cancellation passed")

with tempfile.TemporaryDirectory(prefix="murmur-hub-test-") as temp:
    folder = Path(temp)
    # Real cross-process byte lease, including process-exit release; no console windows.
    lease_path = folder / "audio.lock"
    lease = plugins.CaptureLease(lease_path).acquire()
    script = ("import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); "
              "from plugins import CaptureLease;\ntry: CaptureLease(sys.argv[2]).acquire(); print('free')\n"
              "except OSError: print('busy')")
    def lease_child():
        result = subprocess.run([sys.executable, "-c", script, str(Path(murmur.__file__).parent), str(lease_path)],
                                capture_output=True, text=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
        assert result.returncode == 0, result.stderr
        return result.stdout.strip()
    assert lease_child() == "busy"
    lease.release()
    assert lease_child() == "free" and lease_child() == "free"

    state = dict(voice=dict(state="off", message="Hub ready", active=False, mode="realtime",
                           generation=0, available=True, credential=True), command_target=None)
    receipts, submitted, rejected = {}, [], [False]
    token = "a" * 64
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass
        def reply(self, body, code=200):
            raw = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        def do_GET(self):
            assert self.headers.get("X-RaddishHub-Token") == token
            assert self.path == "/api/input/state"
            self.reply(state)
        def do_POST(self):
            assert self.headers.get("X-RaddishHub-Token") == token
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.path == "/api/input/voice":
                state["voice"].update(active=body["active"], state="listening" if body["active"] else "off")
                state["voice"]["generation"] += 1
                self.reply(state)
            elif self.path == "/api/command":
                submitted.append(body)
                if rejected[0]:
                    self.reply({"error": "controlled failure"}, 503)
                    return
                receipts.setdefault(body["id"], dict(id=body["id"], state="accepted", message="Command accepted"))
                self.reply(receipts[body["id"]])
            elif self.path == "/api/input/murmur":
                assert body["state"] in {"connected", "disconnected"} and isinstance(body["enabled"], bool)
                self.reply({"ok": True})
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    descriptor = folder / "connection.json"
    descriptor.write_text(json.dumps(dict(schema=1, url=f"http://127.0.0.1:{server.server_port}", token=token)))
    cfg = dict(murmur.DEFAULTS, voice_enabled=False)
    app = fresh()
    manager = plugins.PluginManager(cfg, folder, get_app=lambda: app)
    manager.connection = descriptor
    app.plugins = manager
    # The installed native runtime owns the real APPDATA namespace; prefer it
    # over a Windows Store interpreter, and keep every launch fully hidden.
    launcher = folder / "Programs" / "raddishhub" / "launch.py"
    launcher.parent.mkdir(parents=True)
    launcher.touch()
    native = launcher.parent / "runtime" / "pythonw.exe"
    native.parent.mkdir()
    native.touch()
    launched = []
    with replace(os, "environ", dict(os.environ, LOCALAPPDATA=str(folder))), \
         replace(subprocess, "Popen", lambda args, **kwargs: launched.append((args, kwargs))):
        manager._launch()
    args, options = launched[0]
    assert args == [str(native), str(launcher), "--no-browser"]
    assert options["creationflags"] == subprocess.CREATE_NO_WINDOW
    assert all(options[name] == subprocess.DEVNULL for name in ("stdin", "stdout", "stderr"))
    original_import = builtins.__import__
    def no_provider(name, *args, **kwargs):
        assert name not in {"realtime_voice", "websocket"}, "Murmur imported a provider"
        return original_import(name, *args, **kwargs)
    try:
        with replace(builtins, "__import__", no_provider):
            manager.toggle()
            assert not manager.active
            cfg["voice_enabled"] = True
            manager.connect()
            wait_for(lambda: manager.status["connected"])
            app.start(persistent=True)
            manager.toggle()
            assert not app.recording and manager.active and app.pending == 0
            wait_for(lambda: manager.status["state"] == "listening")
            manager.stop()
            wait_for(lambda: not manager.active)
            # Local arming leaves microphone capture to Murmur; Hub never types.
            state["voice"]["mode"] = "local"
            manager.toggle()
            wait_for(lambda: manager.local_input)
            app.start(persistent=False)
            wait_for(lambda: app.recording)
            assert callable(app.take.delivery)
            app.discard()
            manager.stop()
            wait_for(lambda: not manager.active)
            # Persist before send; failed delivery remains encrypted and never pastes.
            rejected[0] = True
            manager.send_command("explain the current alert")
            wait_for(lambda: len(submitted) == 1 and bool(manager.status.get("operation_error")))
            pending_path = manager.path / "pending.dpapi"
            assert pending_path.is_file() and b"explain the current alert" not in pending_path.read_bytes()
            assert app.typed == [] and app.history == []
            command_id = submitted[0]["id"]
            assert submitted[0]["target_bound"] is True and submitted[0]["target_alert_id"] is None and submitted[0]["target_revision"] is None
            restored = plugins.PluginManager(dict(cfg, voice_enabled=False), folder)
            assert restored.status["pending_command"] and restored._pending[0]["id"] == command_id
            assert restored._pending[0] == submitted[0]
            rejected[0] = False
            manager.retry_command()
            wait_for(lambda: not manager.status["pending_command"])
            assert submitted[-1]["id"] == command_id and len(receipts) == 1 and not pending_path.exists()
            assert app.typed == [] and app.history == []
            # Actual PluginManager + app admission: A is frozen before fake capture.
            # B can be delivered before Whisper finishes without changing that pair.
            state["voice"].update(mode="local", active=True, state="listening")
            manager._apply(state)
            for explicit in (False, True):
                state["command_target"] = {"id": "alert-A", "revision": 3}
                previous_count = len(submitted)
                rejected[0] = explicit
                if explicit:
                    manager.start_command()
                else:
                    chord(app, 200 + previous_count)
                    fire(app, murmur.HOLD_S)
                wait_for(lambda: app.recording)
                take = app.take
                state["command_target"] = {"id": "alert-B", "revision": 8}
                app.stop()
                wait_for(lambda: app.pending == 1)
                app.transcribe = lambda *_: "snooze it five minutes"
                murmur.Murmur.handle(app, np.zeros(16000, dtype=np.float32), take)
                wait_for(lambda: len(submitted) == previous_count + 1)
                assert submitted[-1]["target_bound"] is True
                assert (submitted[-1]["target_alert_id"], submitted[-1]["target_revision"]) == ("alert-A", 3)
                if explicit:
                    wait_for(lambda: bool(manager.status.get("operation_error")))
                    frozen = dict(submitted[-1])
                    restored = plugins.PluginManager(dict(cfg, voice_enabled=False), folder)
                    assert restored._pending == [frozen]
                    rejected[0] = False
                    manager.retry_command()
                    wait_for(lambda: len(submitted) == previous_count + 2 and not manager.status["pending_command"])
                    assert submitted[-1] == frozen
                else:
                    wait_for(lambda: not manager.status["pending_command"])
            # Bound-none stays none even when an alert arrives during recording.
            state["command_target"] = None
            manager.start_command()
            wait_for(lambda: app.recording)
            take = app.take
            state["command_target"] = {"id": "alert-B", "revision": 8}
            previous_count = len(submitted)
            app.stop()
            murmur.Murmur.handle(app, np.zeros(16000, dtype=np.float32), take)
            wait_for(lambda: len(submitted) == previous_count + 1 and not manager.status["pending_command"])
            assert submitted[-1]["target_bound"] is True and submitted[-1]["target_alert_id"] is None and submitted[-1]["target_revision"] is None
            assert app.typed == [] and app.history == []
            # An older/malformed Hub cannot silently turn a fresh admission into
            # an unbound take. Failed preparation never opens the microphone.
            before_capture = app.recorder.calls.count("start")
            for target in ("missing", {"id": "alert-A", "revision": True}):
                if target == "missing":
                    state.pop("command_target")
                else:
                    state["command_target"] = target
                manager.start_command()
                wait_for(lambda: app._preparing is None)
                assert not app.recording and app.recorder.calls.count("start") == before_capture
                assert manager.status.get("operation_error")
            state["command_target"] = None
            cancelled = threading.Event()
            ready_calls = []
            old_error = manager.status.get("operation_error")
            def cancelled_failure(*_):
                cancelled.set()
                raise OSError("Cancelled request failed after a newer user action")
            with replace(manager, "_http", cancelled_failure):
                manager._prepare_command(lambda *args: ready_calls.append(args), cancelled)
            assert not ready_calls and manager.status.get("operation_error") == old_error
            print("authenticated A -> capture admission -> B -> transcript remains bound to A; bound-none retained")
            broken = manager.path / "pending.dpapi"
            broken.write_bytes(plugins._protect(json.dumps({"invalid": "draft shape"}).encode()))
            prior_bytes = broken.read_bytes()
            recovery = plugins.PluginManager(dict(cfg, voice_enabled=False), folder)
            assert not recovery.status["capture_available"]
            try:
                recovery.send_command("new command")
            except ValueError:
                pass
            else:
                raise AssertionError("Unrecoverable drafts were overwritten")
            assert broken.read_bytes() == prior_bytes
            broken.unlink()
        # Only exact loopback descriptors are allowed; no external URL is contacted.
        for bad_url in ("https://127.0.0.1:1234", "http://localhost:1234", "http://example.com:1234",
                        "http://127.0.0.1:1234/other", "http://user@127.0.0.1:1234", "http://127.0.0.1:1234?token=x"):
            descriptor.write_text(json.dumps(dict(schema=1, url=bad_url, token=token)))
            try:
                manager._descriptor()
            except ValueError:
                pass
            else:
                raise AssertionError("Unsafe Hub endpoint accepted")
    finally:
        cfg["voice_enabled"] = False
        manager.close()
        server.shutdown()
        server.server_close()
print("authenticated loopback, encrypted retry and cross-process mic lease checks passed")
