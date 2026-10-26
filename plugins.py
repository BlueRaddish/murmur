"""Optional RaddishHub input adapter. No provider, model or microphone is loaded here."""
import ctypes
import json
import os
from pathlib import Path
import queue
import re
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from urllib.parse import urlparse
import uuid
import webbrowser

# Preserve legacy choices in config.json for Hub's one-time, reversible migration.
DEFAULTS = {
    "hub_input_schema": 1,
    "voice_enabled": False, "voice_autostart": False,
    "voice_model": "gpt-realtime-2.1-mini", "voice_reasoning": "low", "voice_voice": "marin",
    "voice_instructions": "You are a helpful voice assistant. Be concise and conversational. "
                          "Reply in the language the user speaks. You cannot access their computer or apps.",
    "voice_interrupt": True,
}


class CaptureLease:
    """Both apps lock byte zero of the per-user audio.lock for their capture lifetime.

    A file descriptor lease is independent of the stopping thread and released by
    Windows when a process crashes. One mic owner is deliberate; finer device leases
    are only needed if concurrent capture on separate devices becomes a requirement.
    """
    def __init__(self, path=None):
        self.path = Path(path) if path else Path(os.environ.get("APPDATA", Path.home())) / "raddishhub" / "audio.lock"
        self.file = None

    def acquire(self):
        import msvcrt
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = self.path.open("a+b")
        try:
            if handle.seek(0, 2) == 0:
                handle.write(b"\0")
                handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            handle.close()
            raise OSError("Microphone is in use by RaddishHub or another Murmur recording.") from None
        self.file = handle
        return self

    def release(self):
        if self.file is not None:
            self.file.close()
            self.file = None


def _protect(data, decrypt=False):
    """Encrypt recoverable unsent command drafts for the current Windows account."""
    class Blob(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.c_void_p)]
    buf = ctypes.create_string_buffer(data)
    source, target = Blob(len(data), ctypes.cast(buf, ctypes.c_void_p)), Blob()
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    fn = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    fn.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p,
                   ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(Blob)]
    fn.restype = ctypes.c_int
    if not fn(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)):
        raise OSError("Windows could not protect the pending assistant command.")
    try:
        return ctypes.string_at(target.data, target.size)
    finally:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.LocalFree.argtypes = [ctypes.c_void_p]
        kernel.LocalFree(target.data)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class _HubRejected(ValueError):
    pass


class PluginManager:
    def __init__(self, cfg, appdir, get_app=lambda: None, on_status=lambda: None):
        self.cfg, self.path = cfg, Path(appdir) / "plugins" / "raddishhub"
        self.connection = Path(os.environ.get("APPDATA", Path.home())) / "raddishhub" / "connection.json"
        self.get_app, self.on_status = get_app, on_status
        self._lock = threading.RLock()
        self._requests, self._worker = queue.Queue(), None
        self._closed = threading.Event()
        self._status = dict(state="off", message="Enable RaddishHub input to connect.", active=False,
                            available=False, connected=False, credential=False, installing=False,
                            mode="realtime", generation=0, pending_command=False)
        self._pending = []
        self._restore_error = False
        try:
            saved = self.path / "pending.dpapi"
            if saved.is_file():
                if saved.stat().st_size > 200000:
                    raise ValueError("Pending command file exceeded its limit")
                self._pending = json.loads(_protect(saved.read_bytes(), decrypt=True))
                if not isinstance(self._pending, list) or len(self._pending) > 10:
                    raise ValueError("Invalid pending commands")
                for item in self._pending:
                    if (not isinstance(item, dict) or not isinstance(item.get("id"), str)
                            or not re.fullmatch(r"[A-Za-z0-9_-]{8,100}", item["id"])
                            or not isinstance(item.get("command"), str) or not 1 <= len(item["command"]) <= 8000
                            or item.get("source") != "murmur"):
                        raise ValueError("Invalid pending command")
                    if "target_bound" in item:
                        self._target(item)
                self._status.update(pending_command=bool(self._pending))
        except (OSError, ValueError):
            self._pending, self._restore_error = [], True
            self._status.update(state="error", operation_error="Pending commands could not be restored. Keep pending.dpapi for recovery.")
        if cfg.get("voice_enabled"):
            self._ensure_worker()

    @property
    def active(self):
        return self._status["active"]

    @property
    def local_input(self):
        state = self._status
        return not self._restore_error and state["active"] and state["connected"] and state["mode"] == "local" and state["state"] not in {"stopping", "error"}

    @property
    def status(self):
        with self._lock:
            state = dict(self._status)
            state["capture_available"] = not self._restore_error and len(self._pending) < 10
            app = self.get_app()
            state["command_recording"] = bool(app and app.recording and getattr(app.take, "delivery", None))
            state["command_recording"] |= bool(app and getattr(app, "_preparing", None))
            return state

    def _post(self, **values):
        with self._lock:
            self._status = dict(self._status, **values)
        self.on_status()

    def _descriptor(self):
        if self.connection.stat().st_size > 16384:
            raise ValueError("RaddishHub connection descriptor is too large.")
        data = json.loads(self.connection.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("RaddishHub connection is invalid.")
        url, token = data.get("url", ""), data.get("token", "")
        parsed = urlparse(url)
        if (data.get("schema") != 1 or parsed.scheme != "http" or parsed.hostname != "127.0.0.1"
                or parsed.username or parsed.password or parsed.path not in {"", "/"}
                or parsed.query or parsed.fragment or not parsed.port
                or not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{32,256}", token)):
            raise ValueError("RaddishHub connection is invalid. Open Hub to reconnect.")
        return url.rstrip("/"), token

    def _http(self, route, payload=None):
        url, token = self._descriptor()
        request = urllib.request.Request(url + route,
                  data=json.dumps(payload).encode() if payload is not None else None,
                  headers={"X-RaddishHub-Token": token, "Content-Type": "application/json"})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
        try:
            with opener.open(request, timeout=2) as response:
                raw = response.read(262145)
        except urllib.error.HTTPError as error:
            try:
                body = json.loads(error.read(4096))
                message = body.get("message") if isinstance(body, dict) else None
            except ValueError:
                message = None
            raise _HubRejected(message[:500] if isinstance(message, str) else
                               "RaddishHub could not accept this operation. Open Hub and retry.") from None
        if len(raw) > 262144:
            raise ValueError("RaddishHub response exceeded its limit.")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("RaddishHub returned an invalid response.")
        return data

    def _handoff(self):
        app = self.get_app()
        if app is None:
            raise ValueError("Murmur is still loading. Try again when it is ready.")
        with app.ctl:
            app.voice_epoch = getattr(app, "voice_epoch", 0) + 1
            app._cancel_preparing_locked()
            if app.recording:
                app._discard_locked()

    def _apply(self, snapshot):
        if self._closed.is_set():
            return
        voice = snapshot.get("voice", snapshot)
        if not isinstance(voice, dict) or not isinstance(voice.get("active"), bool) or voice.get("mode") not in {"local", "realtime"}:
            raise ValueError("RaddishHub returned invalid voice state.")
        if (not isinstance(voice.get("state"), str) or len(voice["state"]) > 40
                or not isinstance(voice.get("message", ""), str) or len(voice.get("message", "")) > 2000):
            raise ValueError("RaddishHub returned invalid voice status.")
        if voice["active"] and not self.active:
            self._post(active=True)
            self._handoff()
        self._post(**{key: voice[key] for key in ("state", "message", "active", "mode", "generation", "available", "credential") if key in voice}, connected=True)

    def _ensure_worker(self):
        with self._lock:
            if not self._closed.is_set() and self._worker is None:
                self._worker = threading.Thread(target=self._run, daemon=True, name="raddishhub-input")
                self._worker.start()

    def _launch(self):
        launcher = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Programs" / "raddishhub" / "launch.py"
        if not launcher.is_file():
            raise OSError("RaddishHub is not installed. Install or open Hub first.")
        executable = launcher.parent / "runtime" / "pythonw.exe"
        if not executable.is_file():
            executable = Path(sys.executable).with_name("pythonw.exe") if not getattr(sys, "frozen", False) else Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Python" / "Python313" / "pythonw.exe"
        if not executable.is_file():
            import shutil
            executable = shutil.which("pythonw")
        if not executable:
            raise OSError("Could not locate Python to start RaddishHub.")
        subprocess.Popen([str(executable), str(launcher), "--no-browser"], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=subprocess.CREATE_NO_WINDOW)

    def _connect(self, launch=False, update=True):
        try:
            state = self._http("/api/input/state")
            if update:
                self._apply(state)
            return
        except (OSError, ValueError):
            if not launch:
                raise
        self._launch()
        for _ in range(20):
            if self._closed.is_set():
                return
            threading.Event().wait(.15)
            try:
                state = self._http("/api/input/state")
                if update:
                    self._apply(state)
                return
            except (OSError, ValueError):
                pass
        raise OSError("RaddishHub did not become ready. Open Hub and retry.")

    def connect(self):
        self._ensure_worker()
        self._requests.put(("connect", None))
        self._post(state="connecting", message="Connecting to RaddishHub…", operation_error="")

    def toggle(self):
        if not self.cfg.get("voice_enabled"):
            self._post(state="error", message="Enable RaddishHub input first.")
            return
        self._voice(not self.active)

    def _voice(self, active):
        if self._closed.is_set():
            return
        self._post(active=True, state="connecting" if active else "stopping",
                   message="Starting RaddishHub voice…" if active else "Stopping RaddishHub voice…", operation_error="")
        try:
            self._handoff()
        except ValueError as error:
            self._post(active=False, state="error", message=str(error))
            return
        self._ensure_worker()
        self._requests.put(("voice", {"id": str(uuid.uuid4()), "active": active, "mic": self.cfg.get("mic")}))

    def stop(self):
        if self.active:
            self._voice(False)

    def close(self):
        """Disconnect this input; the independently owned Hub conversation survives."""
        if self._closed.is_set():
            return
        self._closed.set()
        try:
            self._handoff()
        except (ValueError, OSError):
            pass
        self._requests.put(("close", None))
        if self._worker is not None and self._worker is not threading.current_thread():
            self._worker.join(timeout=2)
        try:
            self._http("/api/input/murmur", {"state": "disconnected", "enabled": bool(self.cfg.get("voice_enabled")),
                       "pid": os.getpid(), "recording": False})
        except (OSError, ValueError):
            pass
        self._post(active=False, connected=False, state="off", message="Murmur input disconnected. Hub continues independently.")

    def sync_config(self):
        if not self.cfg.get("voice_enabled"):
            self.stop()
        else:
            self._ensure_worker()

    def samples(self):
        app = self.get_app()
        return app.recorder.samples() if self.local_input and app is not None else None

    def open_settings(self):
        self._ensure_worker()
        self._requests.put(("open", None))

    def start_command(self):
        app = self.get_app()
        if self._restore_error or len(self._pending) >= 10:
            self._post(operation_error="Recover or retry pending commands before recording more.")
            return
        if app is None or not self.cfg.get("voice_enabled"):
            self._post(state="error", message="Enable input and wait for Murmur to finish loading.")
            return
        if getattr(app, "_preparing", None) or app.recording and getattr(app.take, "delivery", None):
            app.stop()
            return
        if self.active and not self.local_input:
            self._post(message="Stop realtime voice before recording a local command.")
            return
        if not self._status["connected"]:
            self.connect()
            self._post(message="Connecting to Hub. Press Record command when connected.")
            return
        self._handoff()
        app.start(persistent=True, delivery_factory=self.prepare_command)
        self.on_status()

    @staticmethod
    def _target(snapshot):
        """The Hub admission snapshot is authoritative; absent is not bound-to-none."""
        if "command_target" in snapshot:
            target = snapshot["command_target"]
            if target is None:
                return None
            if not isinstance(target, dict) or set(target) != {"id", "revision"}:
                raise ValueError("RaddishHub returned an invalid command target.")
            identity, revision = target["id"], target["revision"]
        elif snapshot.get("target_bound") is True:
            identity, revision = snapshot.get("target_alert_id"), snapshot.get("target_revision")
            if identity is None and revision is None:
                return None
        else:
            raise ValueError("Update RaddishHub before recording commands; a fresh command target is required.")
        if (not isinstance(identity, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,160}", identity)
                or type(revision) is not int or not 1 <= revision < 2 ** 53):
            raise ValueError("RaddishHub returned an invalid command target.")
        return {"id": identity, "revision": revision}

    def prepare_command(self, ready, cancelled):
        if self._closed.is_set():
            raise ValueError("Murmur input is disconnected.")
        if self._restore_error or len(self._pending) >= 10:
            message = "Recover or retry pending commands before recording more."
            self._post(operation_error=message)
            raise ValueError(message)
        self._ensure_worker()
        self._post(message="Preparing command. Stop recording to cancel.", operation_error="")
        self._requests.put(("prepare", (ready, cancelled)))

    def _prepare_command(self, ready, cancelled):
        if cancelled.is_set() or self._closed.is_set():
            return
        try:
            # Admission is the freeze boundary, before mic capture. An alert changing
            # immediately afterwards can invalidate this pair, but can never rebind it.
            snapshot = self._http("/api/input/state")
            target = self._target(snapshot)
            self._apply(snapshot)
            if cancelled.is_set() or self._closed.is_set():
                return
            ready(lambda text: self.send_command(text, target=target))
        except (OSError, ValueError) as error:
            if cancelled.is_set() or self._closed.is_set():
                return
            self._post(operation_error=str(error)[:500], message="Could not prepare a command. Reconnect and try again.")
            ready(None, str(error))

    def _save_pending(self):
        self.path.mkdir(parents=True, exist_ok=True)
        saved = self.path / "pending.dpapi"
        if not self._pending:
            saved.unlink(missing_ok=True)
        else:
            tmp = saved.with_suffix(".new")
            tmp.write_bytes(_protect(json.dumps(self._pending).encode()))
            os.replace(tmp, saved)
        self._post(pending_command=bool(self._pending))

    def send_command(self, text, *, target=None):
        if not isinstance(text, str) or not text.strip() or len(text) > 8000:
            raise ValueError("Assistant commands must contain 1–8,000 characters.")
        with self._lock:
            if self._restore_error:
                raise ValueError("Recover pending.dpapi before sending more assistant commands.")
            if len(self._pending) >= 10:
                raise ValueError("Retry pending commands before recording more.")
            target = self._target({"command_target": target})
            command = {"id": str(uuid.uuid4()), "command": text, "target_alert_id": target["id"] if target else None,
                       "target_revision": target["revision"] if target else None, "target_bound": True, "source": "murmur"}
            self._pending.append(command)
            self._save_pending()
        self._ensure_worker()
        self._requests.put(("command", command))
        self._post(message="Assistant command saved. Sending to RaddishHub…")

    def retry_command(self):
        self._ensure_worker()
        with self._lock:
            for command in self._pending:
                self._requests.put(("command", dict(command)))

    def _run(self):
        while not self._closed.is_set():
            try:
                kind, payload = self._requests.get(timeout=1)
            except queue.Empty:
                if not self.cfg.get("voice_enabled") or not self.connection.is_file():
                    continue
                kind, payload = "poll", None
            try:
                if kind == "close":
                    return
                if kind in {"connect", "open", "voice", "command"}:
                    self._connect(launch=True, update=kind != "voice")
                if self._closed.is_set():
                    return
                if kind == "prepare":
                    self._prepare_command(*payload)
                elif kind == "voice":
                    snapshot = self._http("/api/input/voice", payload)
                    self._apply(snapshot)
                    receipt = snapshot.get("voice_request", {})
                    if receipt.get("state") in {"failed", "uncertain"}:
                        self._post(operation_error=str(receipt.get("message", "Review the current voice state before retrying."))[:500])
                elif kind == "command":
                    receipt = self._http("/api/command", payload)
                    if receipt.get("id") != payload["id"] or receipt.get("state") not in {"accepted", "completed", "acknowledged", "failed", "needs_input", "unsupported", "running", "queued", "uncertain"}:
                        raise ValueError("RaddishHub did not acknowledge this command.")
                    with self._lock:
                        self._pending = [item for item in self._pending if item["id"] != payload["id"]]
                        self._save_pending()
                    self._post(message=str(receipt.get("message", "Command received by RaddishHub."))[:500],
                               last_command={"state": receipt["state"], "message": str(receipt.get("message", ""))[:500]}, operation_error="")
                elif kind == "open":
                    url, _ = self._descriptor()
                    webbrowser.open(url + "/#settings")
                elif kind == "poll":
                    self._connect()
                app = self.get_app()
                if self._closed.is_set():
                    return
                try:
                    self._http("/api/input/murmur", {"state": "connected", "enabled": bool(self.cfg.get("voice_enabled")),
                               "pid": os.getpid(), "recording": bool(app and app.recording)})
                except (OSError, ValueError):
                    pass                    # optional heartbeat cannot turn a successful command into a retry
            except _HubRejected as error:
                if self._closed.is_set():
                    return
                try:
                    self._connect()
                except (OSError, ValueError):
                    pass
                self._post(operation_error=str(error))
            except (OSError, ValueError, urllib.error.HTTPError):
                if self._closed.is_set():
                    return
                if self.active:
                    try:
                        self._handoff()
                    except ValueError:
                        pass
                self._post(state="error", connected=False,
                           message="Could not reach RaddishHub. Open Hub or reconnect. Unsent commands are saved; Retry sends the same command once.",
                           operation_error="Could not reach RaddishHub. Open Hub or reconnect.")
