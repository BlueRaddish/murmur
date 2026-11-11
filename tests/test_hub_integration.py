"""Offline integration: python tests/test_hub_integration.py [HUB_SOURCE_DIR].

Uses an isolated Hub store, fake Murmur capture and silent TTS. No live agents,
microphones, credentials, clipboard, browser or external services are touched.
"""
import os
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import uuid
from types import SimpleNamespace

import numpy as np

# Module-level configuration paths must resolve inside the fixture too.
isolated_appdata = tempfile.TemporaryDirectory(prefix="murmur-hub-import-")
os.environ["APPDATA"] = isolated_appdata.name
here = Path(__file__).resolve().parents[1]
hub_source = Path(sys.argv[1]) if len(sys.argv) > 1 else here.parent / "raddishhub"
sys.path[:0] = [str(here), str(hub_source)]
import murmur
import plugins
from raddishhub.core import Hub
from raddishhub.server import Server
from raddishhub.capture_lock import CaptureLock as HubLease


def no_desktop(*args, **kwargs):
    raise AssertionError("Integration attempted a desktop/clipboard action")


murmur.Controller = no_desktop
murmur.keyboard.Listener = no_desktop
murmur.pyperclip.copy = murmur.pyperclip.paste = no_desktop
plugins.webbrowser.open = no_desktop


def wait_for(check):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(.01)
    raise AssertionError("Integration state did not arrive")


with tempfile.TemporaryDirectory(prefix="murmur-hub-integration-") as temp:
    folder = Path(temp)
    previous = os.environ.get("APPDATA")
    os.environ["APPDATA"] = str(folder)
    hub = None
    server = None
    try:
        hub = Hub(folder / "raddishhub", monitor=False)
        spoken = []
        def silent_say(text, on_start=None, guard=None):
            if guard is not None and not guard():
                return False
            spoken.append(text)
            if on_start:
                on_start()
            return True
        hub.voice.say = silent_say
        hub.settings.save({"voice_mode": "local", "voice_autostart": False})
        server = Server(hub, folder / "raddishhub", 0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        full_snapshot = hub.snapshot
        hub.snapshot = lambda: dict(full_snapshot(), session_probe="x" * 262144)
        calls = []
        app = murmur.Murmur.__new__(murmur.Murmur)
        app.cfg = dict(murmur.DEFAULTS, voice_enabled=False, streaming=False)
        app.recording = app.persistent = False
        app.take = None
        app.voice_epoch = app.pending = 0
        app.ctl, app.lock = threading.RLock(), threading.Lock()
        app.on_state = lambda state: calls.append(state)
        app.on_text = lambda text: (_ for _ in ()).throw(AssertionError("Assistant reached history/window.receive"))
        app.typist = SimpleNamespace(type=lambda text: (_ for _ in ()).throw(AssertionError("Assistant reached clipboard/paste")))
        app.recorder = SimpleNamespace(start=lambda: calls.append("mic-start"),
                      stop=lambda: (np.zeros(0, dtype=np.float32), 0),
                      samples=lambda: np.zeros(32, dtype=np.float32))
        app.transcribe = lambda *_: "status"
        app.state = "idle"
        manager = plugins.PluginManager(app.cfg, folder / "murmur", get_app=lambda: app)
        manager._launch = no_desktop
        app.plugins = manager
        try:
            manager._http("/api/state")
        except ValueError as error:
            assert "exceeded" in str(error)
        else:
            raise AssertionError("Full Hub response bypassed the client size limit")
        compact = manager._http("/api/input/state")
        assert set(compact) == {"voice", "command_target"} and compact["command_target"] is None
        assert len(json.dumps(compact)) < 4096
        app.cfg["voice_enabled"] = True
        manager.connect()
        wait_for(lambda: manager.status["connected"])
        wait_for(lambda: hub.inputs.get("murmur", {}).get("state") == "connected")
        manager.toggle()
        wait_for(lambda: manager.local_input)
        # Full real delivery path: fake capture -> local Whisper result -> no paste
        # -> authenticated command -> persisted Hub receipt -> spoken result request.
        app.start(persistent=False)
        wait_for(lambda: app.recording)
        take = app.take
        assert callable(take.delivery)
        app.recording = app.persistent = False
        app.take = None
        take.active = False
        app.pending = 1
        murmur.Murmur.handle(app, np.zeros(16000, dtype=np.float32), take)
        wait_for(lambda: bool(manager.status.get("last_command")))
        assert manager.status["last_command"]["state"] == "completed"
        assert spoken and "alerts need attention" in spoken[-1]
        assert not manager.status["pending_command"] and app.pending == 0

        # Admission freezes A through the real HTTP endpoint. B becomes the spoken
        # target before Whisper finishes; the command must still act only on A.
        alerts = []
        for name in ("A", "B"):
            identity = str(uuid.uuid4())
            sid = "codex:" + identity
            hub.store.upsert_session(dict(id=sid, provider="codex", session_id=identity, label="Fixture " + name))
            hub.ingest(dict(event_id=str(uuid.uuid4()), session_id=sid, kind="attention", source="fixture",
                            reason="Fixture needs input", turn_id="turn", at=time.time()))
            alerts.append(next(item for item in hub.store.snapshot()["alerts"] if item["session_id"] == sid))
        first, second = alerts
        def delivered(alert):
            hub.store.meta("delivered_alert", {"id": alert["id"], "revision": alert["revision"]} if alert else {})
            hub.store.meta("delivered_at", time.time())
        sent = []
        real_http = manager._http
        def capture_http(path, payload=None):
            if path == "/api/command":
                sent.append(dict(payload))
            return real_http(path, payload)
        manager._http = capture_http
        def finish(text):
            take = app.take
            app.recording = app.persistent = False
            app.take = None
            take.active = False
            app.pending = 1
            app.transcribe = lambda *_: text
            murmur.Murmur.handle(app, np.zeros(16000, dtype=np.float32), take)
            wait_for(lambda: bool(sent) and hub.store.command(sent[-1]["id"]) is not None and not manager.status["pending_command"])
            return hub.store.command(sent[-1]["id"])
        delivered(first)
        app.start(persistent=False)
        wait_for(lambda: app.recording)
        delivered(second)
        result = finish("snooze five minutes")
        assert result["state"] == "completed"
        assert sent[-1]["target_bound"] is True
        assert (sent[-1]["target_alert_id"], sent[-1]["target_revision"]) == (first["id"], first["revision"])
        assert hub.store.alert(first["id"])["state"] == "snoozed" and hub.store.alert(second["id"])["state"] == "pending"

        # The explicit Record command uses the same admission gate. Bound-to-none
        # remains none even when a real alert becomes current before transcription.
        delivered(None)
        manager.start_command()
        wait_for(lambda: app.recording)
        delivered(second)
        result = finish("dismiss it")
        assert result["state"] == "needs_input"
        assert sent[-1]["target_bound"] is True and sent[-1]["target_alert_id"] is None and sent[-1]["target_revision"] is None
        assert hub.store.alert(second["id"])["state"] == "pending"

        # New evidence for the same spoken request admits its current revision;
        # a later user action still invalidates that exact captured pair.
        delivered(second)
        hub.store.meta("spoken:" + second["id"], {"announce_revision": second["announce_revision"]})
        hub.ingest(dict(event_id=str(uuid.uuid4()), session_id=second["session_id"], kind="attention", source="fixture",
                        reason="Fixture needs input", turn_id="turn", at=time.time()))
        current = hub.store.alert(second["id"])
        assert current["revision"] > second["revision"] and current["announce_revision"] == second["announce_revision"]
        assert manager._http("/api/input/state")["command_target"] == {"id": current["id"], "revision": current["revision"]}
        manager.start_command()
        wait_for(lambda: app.recording)
        hub.store.change_alert(current["id"], current["revision"], "snooze", 300)
        result = finish("dismiss it")
        assert result["state"] == "failed" and "changed" in result["message"]
        assert (sent[-1]["target_alert_id"], sent[-1]["target_revision"]) == (current["id"], current["revision"])
        assert hub.store.alert(current["id"])["state"] == "snoozed"
        print("real HTTP capture freezes A before B, preserves bound-none, admits fresh evidence and rejects later stale revisions passed")
        # The real Hub and Murmur leases reject each other in both directions.
        lease = plugins.CaptureLease().acquire()
        other = HubLease(folder / "raddishhub" / "audio.lock")
        assert not other.acquire()
        lease.release()
        assert other.acquire()
        try:
            plugins.CaptureLease().acquire()
        except OSError:
            pass
        else:
            raise AssertionError("Murmur acquired capture while Hub held it")
        other.release()
        manager.close()
        assert not manager.active and hub.voice.status["active"]
        assert hub.inputs["murmur"]["state"] == "disconnected"
        app.cfg["voice_enabled"] = False
        print("real Hub input, command receipt, silent speech, capture lease and independent quit passed")
    finally:
        if server is not None:
            server.shutdown()
            server.server_close()
        if hub is not None:
            hub.close()
        if previous is None:
            os.environ.pop("APPDATA", None)
        else:
            os.environ["APPDATA"] = previous
