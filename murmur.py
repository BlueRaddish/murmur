"""murmur - hold Ctrl+Win, talk, release. Local Whisper types what you said.

Completely local: audio is transcribed on this machine and discarded; the only network
access is the one-time model download. No LLM rewriting. Technical terms are protected by
vocab.txt, which is fed to Whisper as a prompt so it prefers those spellings.

Modes
  hold        hold Ctrl+Win, speak, release -> typed.
  persistent  double-tap Ctrl+Win -> keeps recording until Ctrl+Win is pressed again.
  triple-tap  opens the window, or toggles the optional voice assistant when enabled.
  trigger key (opt-in) any single key - a wired headset's button, a media key, F13 - bound
              in Settings by pressing it. A single tap still does the key's own job (a
              headset's Play/Pause keeps playing and pausing); double-tap starts or stops a
              recording, triple-tap opens the window, a real hold records while held. It is
              its own trigger,
              never translated into Ctrl+Win, so no stray modifier keystrokes reach apps.

A glassy disc at the bottom of the screen shows the mode and live mic level, so you can
see it is actually hearing you. The tray's "Open murmur" window keeps a history of
everything transcribed (default 7 days, adjustable) in case a paste goes missing.
"""
import ctypes
import time


def process_age() -> float:
    """Seconds since this process was created (Windows), so the startup timeline also counts
    the PyInstaller bootloader and its runtime hooks, which run before this file. 0 elsewhere."""
    try:
        k32 = ctypes.windll.kernel32
        k32.GetCurrentProcess.restype = ctypes.c_void_p
        k32.GetProcessTimes.argtypes = [ctypes.c_void_p] * 5
        ft = (ctypes.c_uint64 * 4)()     # creation, exit, kernel, user as FILETIME (100 ns units)
        k32.GetProcessTimes(k32.GetCurrentProcess(), *(ctypes.byref(ft, 8 * i) for i in range(4)))
        now = ctypes.c_uint64()
        k32.GetSystemTimeAsFileTime(ctypes.byref(now))
        return max(0.0, (now.value - ft[0]) / 1e7)
    except Exception:
        return 0.0


T0 = time.monotonic() - process_age()   # the startup timeline in the log counts from launch

import argparse
import contextlib
import json
import os
import sys
import threading
import zlib
from continuous_input import DEFAULT_PHRASE, Enter, Passages, enter_phrase
from pathlib import Path

# CTranslate2 ships Intel OpenMP, whose worker threads spin for 200 ms after every parallel
# region. On a CPU that other apps keep busy that spinning is pure loss: measured 15.6 s -> 9.9 s
# for the same 6 s of audio with the spin off. Must be set before the DLL loads.
os.environ.setdefault("KMP_BLOCKTIME", "0")
# NumPy's OpenBLAS pool committed ~350 MiB just on import on this Windows machine.
# Murmur uses small FFTs/array operations; Whisper has its own four-thread CPU pool.
# MKL weight packing added ~900 MiB for base.en despite int8. Keep the same model,
# quantization and decoder, but use ordinary GEMM instead of retaining packed copies.
# Both are per-process defaults, set before NumPy/CTranslate2 load; explicit user
# environment choices still win. See docs/memory.md for measured tradeoffs.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("CT2_PACKED_GEMM", "0")

import numpy as np
import pyperclip
from pynput import keyboard
from pynput.keyboard import Controller, Key

sd = None   # sounddevice: 0.20 s of the 0.46 s this module costs to import, all of it PortAudio's
            # DLL, and nothing needs it until a recording starts. `audio()` below loads it on the
            # loader thread instead, so the tray icon and the overlay do not wait for it.


def audio():
    """The sounddevice module, imported on first use."""
    global sd
    if sd is None:
        import sounddevice
        sd = sounddevice
    return sd


FROZEN = getattr(sys, "frozen", False)
HERE = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parent
RES = Path(getattr(sys, "_MEIPASS", HERE))  # PyInstaller puts --add-data files here (_internal/)
APPDIR = Path(os.environ.get("APPDATA", HERE)) / "murmur"
SAMPLE_RATE = 16000
DOUBLE_TAP_S = 0.4          # press within this window of the last release continues a tap run:
                            # two taps = persistent mode, three = open the window
HOLD_S = 0.3                # a trigger key still down after this long is a hold (records while
                            # held). A headset's inline button never gets here: Windows reports it
                            # as an instant down/up pair however long it is held (murmur.log: every
                            # "hold" ended in 0.1-0.3 s), so on that button only taps exist.
PASS_MARK = 0x6D726D72      # dwExtraInfo on the key murmur re-sends, so its own filter lets it by
LOOP_CR = 2.4               # text whose zlib compression ratio passes this is a repetition loop -
                            # Whisper's own hallucination threshold. The user's "uh + long pause"
                            # takes logged 26.24 three windows running (2026-09-15)
VK_MEDIA_PLAY_PAUSE = 0xB3  # what a wired headset's inline button sends on Windows
FRAME_MS = 33               # the overlay's timer: 30 fps. A frame costs 2-7 ms since the render
                            # moved to device pixels (2026-09-15); at 25 fps the motion still read
                            # as steppy on the user's machine.

# Hold both of these to record. Key.cmd is the Win key on Windows, Cmd on macOS.
CTRL_KEYS = {Key.ctrl, Key.ctrl_l, Key.ctrl_r}
CMD_KEYS = {Key.cmd, Key.cmd_l, Key.cmd_r}

DEFAULTS = {"model": "base.en", "device": "cpu", "language": None, "mic": None, "trigger_vk": None,
            "beam_size": 5, "streaming": True, "continuous_input": False,
            "voice_enter_enabled": False, "voice_enter_phrase": DEFAULT_PHRASE,
            "retention_days": 7, "color": "#e63c3c",
            "color_busy": "#ffaa32", "opacity": 0.9, "haze": False, "theme": "system", "wave": "ribbon",
            # Promptify: which engine writes the prompt, its model (blank = the engine's default),
            # the target the prompt is written for, whether one dictation may split into several
            # prompts, and whether the "this leaves the machine" line has been acknowledged
            "prompt_engine": "claude", "prompt_models": {}, "prompt_target": "code",
            "prompt_split": False, "prompt_ack": False,
            # the Obsidian bridge: a vault path (None = off), folders kept out of its index, and
            # whether the with-vault disclosure has been acknowledged
            "vault_path": None, "vault_exclude": [], "vault_ack": False}
from plugins import DEFAULTS as PLUGIN_DEFAULTS
DEFAULTS.update(PLUGIN_DEFAULTS)
DEFAULTS.update({"phone_enabled": False, "phone_address": "", "phone_reconnect": "",
                 "phone_reconnect_devices": []})


def since_launch() -> str:
    return f"[+{time.monotonic() - T0:.1f}s]"


def log(msg: str) -> None:
    line = f"{time.strftime('%H:%M:%S')} {msg}"
    print(line, flush=True)
    if FROZEN:  # no console; keep a small log for diagnosis
        try:
            APPDIR.mkdir(parents=True, exist_ok=True)
            with open(APPDIR / "murmur.log", "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass


def install_crash_log(root=None) -> None:
    """Send every unhandled exception to murmur.log.

    The shipped build is --noconsole, so it has no stderr: without these three hooks a crash in
    a Tk callback (the likeliest kind - every button and timer runs there), or in one of the
    worker threads, is printed to nowhere. The window simply stops responding and the log shows
    the run ending normally. The tray's "Open config/log folder" is how a user gets the trace."""
    import traceback

    def crash(where, exc_type, exc, tb):
        if issubclass(exc_type, KeyboardInterrupt):
            return
        log(f"{where}:\n" + "".join(traceback.format_exception(exc_type, exc, tb)).rstrip())

    sys.excepthook = lambda t, e, tb: crash("crash", t, e, tb)
    threading.excepthook = lambda a: crash(f"crash in thread {a.thread.name}",
                                           a.exc_type, a.exc_value, a.exc_traceback)
    if root is not None:
        root.report_callback_exception = lambda t, e, tb: crash("crash in a UI callback", t, e, tb)


NULLABLE = {"language": str, "mic": (int, str), "trigger_vk": int, "vault_path": str}


def fits(key: str, value) -> bool:
    """Is `value` the shape this key is used as? The tray offers "Open config/log folder", so
    config.json is a hand-edited file, and a key filter alone lets "retention_days": "seven"
    through - it then raises a TypeError after every dictation, far from here and, in a windowed
    build, silently. Keys whose default is None carry their type in NULLABLE."""
    want = DEFAULTS[key]
    if value is None:
        return True                             # None means "unset" for every key that allows it
    if want is None:
        return isinstance(value, NULLABLE.get(key, object))
    if isinstance(want, bool):                  # bool before int: in Python a bool IS an int
        return isinstance(value, bool)
    if isinstance(want, (int, float)):
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return isinstance(value, type(want))


MUTEX_NAME = "Local\\murmur-running"       # "Local\\" = per login session, so two users each get one
OPEN_EVENT = "Local\\murmur-open-window"
_instance_lock = None                      # held for the life of the process; never garbage-collected


def claim_instance(name: str = MUTEX_NAME, event: str = OPEN_EVENT) -> bool:
    """True if this process is the only murmur. False means one is already running - and it has
    been asked to show its window, which is what clicking the shortcut is for.

    `name`/`event` are arguments only so the tests can claim a pair of their own: claiming the
    real ones would fail the suite whenever murmur itself is running, which is most of the time.

    Without this, launching murmur again (easy: the app is invisible apart from a tray icon, so
    the Start menu entry looks like it did nothing) leaves two keyboard hooks and two overlays
    running, and every dictation gets pasted twice."""
    global _instance_lock
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateMutexW.restype = ctypes.c_void_p
        k32.OpenEventW.restype = ctypes.c_void_p
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        h = k32.CreateMutexW(None, False, name)
        if h and ctypes.get_last_error() == 183:        # ERROR_ALREADY_EXISTS
            ev = k32.OpenEventW(0x0002, False, event)        # EVENT_MODIFY_STATE
            if ev:
                k32.SetEvent(ctypes.c_void_p(ev))
                k32.CloseHandle(ctypes.c_void_p(ev))
            k32.CloseHandle(ctypes.c_void_p(h))
            return False
        _instance_lock = h
    except Exception as e:      # not Windows, or the call failed: never block the app over this
        log(f"single-instance check skipped: {e}")
    return True


def watch_open_requests(on_open, event: str = OPEN_EVENT) -> None:
    """A later launch sets this event instead of starting a second murmur; show the window."""
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateEventW.restype = ctypes.c_void_p
        k32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        ev = k32.CreateEventW(None, False, False, event)        # auto-reset
        if not ev:
            return

        def wait():
            while k32.WaitForSingleObject(ctypes.c_void_p(ev), 0xFFFFFFFF) == 0:
                on_open()
        threading.Thread(target=wait, daemon=True, name="open-watch").start()
    except Exception as e:
        log(f"open-request watch skipped: {e}")


def load_config(path: Path) -> dict:
    cfg = dict(DEFAULTS)
    if path.exists():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if raw.get("headset_button") and raw.get("trigger_vk") is None:   # pre-0.5 option
                raw["trigger_vk"] = VK_MEDIA_PLAY_PAUSE
            for k, v in raw.items():
                if k not in DEFAULTS:
                    continue
                if fits(k, v):
                    cfg[k] = v
                else:
                    log(f"config: {k}={v!r} is not a {type(DEFAULTS[k]).__name__ if DEFAULTS[k] is not None else 'valid value'}"
                        f", using {cfg[k]!r}")
        except (OSError, ValueError) as e:
            log(f"config ignored: {e}")
    from window import MODELS            # the picker's list is the one allowed set
    if cfg.get("model") not in MODELS:   # a medium/large left over from before the size cap
        log(f"config: model {cfg.get('model')!r} is not offered any more, using {DEFAULTS['model']}")
        cfg["model"] = DEFAULTS["model"]
    return cfg


def save_config(path: Path, cfg: dict) -> None:
    """Written beside the target and renamed over it: os.replace is atomic, so a crash or a power
    cut during the write leaves the previous settings intact rather than a truncated file that
    loads as defaults."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.new")
    tmp.write_text(json.dumps({k: cfg[k] for k in DEFAULTS}, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def find_vocab() -> Path:
    """User copy in %APPDATA%\\murmur wins; the one shipped next to the program is the seed."""
    user, shipped = APPDIR / "vocab.txt", RES / "vocab.txt"
    if not user.exists() and shipped.exists():
        try:
            APPDIR.mkdir(parents=True, exist_ok=True)
            user.write_bytes(shipped.read_bytes())
        except OSError:
            return shipped
    return user


def load_vocab(path: Path) -> str:
    """vocab.txt: one term per line, '#' comments. Joined into a Whisper prompt."""
    if not path.exists():
        return ""
    terms = [l.strip() for l in path.read_text(encoding="utf-8").splitlines()]
    terms = [t for t in terms if t and not t.startswith("#")]
    return ", ".join(terms)


def compression_ratio(text: str) -> float:
    b = text.encode("utf-8")
    return len(b) / max(1, len(zlib.compress(b)))


def clean(text: str) -> str:
    """Whitespace only. Deliberately no rewriting - that is the point of this tool."""
    return " ".join(text.split())


PRIORITY_CLASSES = {"normal": 0x20, "above": 0x8000, "high": 0x80}


@contextlib.contextmanager
def boosted(cls: str = "above"):
    """Raise this process's priority class for the duration of a transcription burst.
    murmur idles at normal priority; while it is working the user is waiting on it, and on a
    busy machine the class decides everything: measured 15.9 s (normal) vs 8.2 s (above normal)
    vs 8.1 s (high) for the same 6 s of audio - so above-normal takes the whole win without
    starving the rest of the machine. Restored afterwards, no-op off Windows."""
    k32 = getattr(getattr(ctypes, "windll", None), "kernel32", None)
    if k32 is None or cls not in PRIORITY_CLASSES:
        yield
        return
    k32.GetCurrentProcess.restype = ctypes.c_void_p
    k32.GetPriorityClass.argtypes = [ctypes.c_void_p]
    k32.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    me = k32.GetCurrentProcess()
    before = k32.GetPriorityClass(me)
    k32.SetPriorityClass(me, PRIORITY_CLASSES[cls])
    try:
        yield
    finally:
        k32.SetPriorityClass(me, before or PRIORITY_CLASSES["normal"])


def resample(audio: np.ndarray, src: int, dst: int) -> np.ndarray:
    """Linear interpolation, no anti-alias filter. Fine for speech at 44.1/48k -> 16k;
    upgrade path is scipy.signal.resample_poly if a device ever needs more."""
    if src == dst or len(audio) == 0:
        return audio
    idx = np.arange(0, len(audio), src / dst)
    return np.interp(idx, np.arange(len(audio)), audio).astype(np.float32)


def resolve_device(device):
    """Config `mic` -> what sounddevice opens: None = the default input, an index as is, a name
    substring -> the first MME input whose name contains it (host API 0, one entry per mic - the
    list Settings shows). Looked up at every start, because indices shift whenever Windows
    re-enumerates audio devices: on 2026-08-27 the headset moved from 2 to 1 and a config that
    said 2 recorded the internal mic's hiss for hours. An unknown name falls back to the default."""
    if device is None or isinstance(device, int):
        return device
    q = str(device).strip().lower()
    for i, d in enumerate(audio().query_devices()):
        if d["max_input_channels"] > 0 and d["hostapi"] == 0 and q in d["name"].lower():
            return i
    log(f"mic {device!r} not found, using the default input")
    return None


class Recorder:
    """Chunks are stored already at 16 kHz so snapshot() during recording is a concatenate."""

    def __init__(self, device=None):
        self.device = device
        self._opened = "?"   # last device actually opened, so the log names the mic when it changes
        self._chunks: list = []
        self._lock = threading.Lock()
        self._stream = None
        self._rate = SAMPLE_RATE
        self.level = 0.0  # RMS of the latest chunk, 0..1
        self.total = 0    # samples recorded so far (at 16 kHz)
        self.dropped = 0  # samples released after being transcribed; snapshots start here at the earliest
        self.recent = np.zeros(2048, dtype=np.float32)  # last 128 ms at 16 kHz, for the visualizer

    def _cb(self, data, *_):
        mono = resample(data[:, 0].copy(), self._rate, SAMPLE_RATE)
        with self._lock:
            self._chunks.append(mono)
            self.total += len(mono)
        self.level = float(np.sqrt((data ** 2).mean()))
        n = min(len(mono), len(self.recent))
        self.recent = np.concatenate([self.recent[n:], mono[-n:]])

    def samples(self) -> np.ndarray:
        return self.recent

    @staticmethod
    def _join(chunks: list, need: int) -> np.ndarray:
        """The last `need` samples of `chunks`, copying only the chunks that carry them."""
        if need <= 0:
            return np.zeros(0, dtype=np.float32)
        out, n = [], 0
        for c in reversed(chunks):
            out.append(c)
            n += len(c)
            if n >= need:
                break
        audio = np.concatenate(out[::-1])
        return audio[len(audio) - need:]

    def snapshot(self, start: int = 0, end: int | None = None) -> np.ndarray:
        """Copy the retained samples in [start, end), using absolute sample indices."""
        with self._lock:
            chunks, total, offset = self._chunks.copy(), self.total, self.dropped
        start = max(start, offset)
        if end is None or end >= total:
            return self._join(chunks, total - start)
        if end <= start:
            return np.empty(0, dtype=np.float32)
        window = []
        for chunk in chunks:
            following = offset + len(chunk)
            if following > start:
                window.append(chunk[max(0, start - offset):end - offset])
            if following >= end:
                break
            offset = following
        return np.concatenate(window)

    def release(self, upto: int) -> None:
        """Drop audio that has been transcribed and committed: nothing ever reads below the
        take's committed pointer again. Without this a take holds all of itself for its whole
        life - a 30 min take measured 126 MB held, plus 115 MB more for the copy stop() makes,
        a 244 MB peak for audio finished with minutes earlier. Whole chunks only, so the
        sample indices the caller holds stay meaningful."""
        with self._lock:
            n, k = self.dropped, 0
            while k < len(self._chunks) and n + len(self._chunks[k]) <= upto:
                n += len(self._chunks[k])
                k += 1
            if k:
                del self._chunks[:k]     # one shift per pass, not one per chunk
                self.dropped = n

    def start(self) -> None:
        from plugins import CaptureLease
        self._lease = CaptureLease().acquire()
        try:
            self._start_stream()
        except Exception:
            self._lease.release()
            self._lease = None
            raise

    def _start_stream(self) -> None:
        with self._lock:
            self._chunks = []
            self.total = self.dropped = 0
        self.level = 0.0
        dev = resolve_device(self.device)
        if dev != self._opened:
            try:
                log(f"mic: {audio().query_devices(dev, 'input')['name']}")
            except Exception as e:
                log(f"mic: {dev!r} ({e})")
            self._opened = dev
        a = audio()
        try:   # the rate that worked last time (16 k to begin with), so a take starts on the first open
            self._stream = a.InputStream(samplerate=self._rate, channels=1, dtype="float32",
                                         device=dev, callback=self._cb)
        except a.PortAudioError:  # device refuses it (WASAPI refuses 16k): native rate, resample later
            self._rate = int(a.query_devices(dev, "input")["default_samplerate"])
            self._stream = a.InputStream(samplerate=self._rate, channels=1, dtype="float32",
                                         device=dev, callback=self._cb)
        try:
            self._stream.start()
        except Exception:
            self._stream.close()   # otherwise the half-open stream holds the mic until restart
            self._stream = None
            raise

    def stop(self) -> tuple:
        """The take's remaining audio and the sample index it starts at. Both are read under one
        lock: a streaming pass still in flight may release more audio immediately afterwards, and
        a base taken separately from the audio would slice the tail at the wrong place."""
        try:
            try:
                self._stream.stop()
            finally:
                self._stream.close()
        finally:
            self._stream = None
            chunks, total, base = self._finish_capture()
        return self._join(chunks, total - base), base

    def _finish_capture(self):
        lease = getattr(self, "_lease", None)
        if lease is not None:
            lease.release()
            self._lease = None
        self.level = 0.0
        self.recent = np.zeros_like(self.recent)
        with self._lock:
            chunks, base = self._chunks, self.dropped
            self._chunks = []
            self.dropped = self.total
            return chunks, self.total, base


class PhoneRecorder(Recorder):
    """Keeps Recorder's streaming/sample lifecycle while the phone owns capture."""
    async_stop = True

    def __init__(self, companion):
        super().__init__(None)
        self.companion = companion
        self.continuous = False

    def _start_stream(self):
        with self._lock:
            self._chunks = []
            self.total = self.dropped = 0
        self.level = 0.0
        self.recent = np.zeros_like(self.recent)
        self.companion.begin(self._phone_pcm, continuous=self.continuous)

    def _phone_pcm(self, data):
        if (self.total - (self.dropped if self.continuous else 0) + len(data)//2 > SAMPLE_RATE*1800):
            raise ValueError("Phone take exceeded 30 minutes")
        mono = np.frombuffer(data, dtype="<i2").astype(np.float32)/32768.0
        self._cb(mono[:, None])

    def stop(self):
        try:
            self.companion.finish()
        finally:
            chunks, total, base = self._finish_capture()
        return self._join(chunks, total - base), base


class Typist:
    """Puts the text on the clipboard and pastes it into the focused window (reliable for
    unicode, instant for long text). The text stays on the clipboard afterwards, so it can
    be pasted again by hand if the target app missed it."""

    VK_CONTROL, VK_LWIN, VK_RWIN, VK_MENU, VK_SHIFT = 0x11, 0x5B, 0x5C, 0x12, 0x10

    def __init__(self):
        self.kb = Controller()

    @staticmethod
    def foreground_is_ours() -> bool:
        """True when the focused window belongs to this process (the settings window)."""
        try:
            import ctypes
            hwnd = ctypes.windll.user32.GetForegroundWindow()
            pid = ctypes.c_ulong()
            ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            return pid.value == os.getpid()
        except Exception:
            return False

    @staticmethod
    def modifiers_down() -> bool:
        try:
            import ctypes
            gk = ctypes.windll.user32.GetAsyncKeyState
            return any(gk(vk) & 0x8000 for vk in (Typist.VK_CONTROL, Typist.VK_LWIN, Typist.VK_RWIN,
                                                   Typist.VK_MENU, Typist.VK_SHIFT))
        except Exception:
            return False

    @staticmethod
    def target():
        return ctypes.windll.user32.GetForegroundWindow()

    def phone_key(self, text=None, *, expected=None) -> bool:
        target = self.target()
        if (not target or (expected is not None and target != expected)
                or self.foreground_is_ours() or self.modifiers_down()):
            return False
        if text is None:
            self.kb.tap(Key.enter)
        else:
            try:
                pyperclip.copy(text)
            except pyperclip.PyperclipException:
                return False
            if target != ctypes.windll.user32.GetForegroundWindow() or self.modifiers_down():
                return False
            with self.kb.pressed(Key.ctrl):
                self.kb.tap("v")
        return True

    def type(self, text: str) -> None:
        # the clipboard can be briefly locked by another app: retry rather than lose the text
        for attempt in range(8):
            try:
                pyperclip.copy(text)
                break
            except Exception as e:
                if attempt == 7:
                    log(f"  clipboard: {e}")
                    return
                time.sleep(0.05)
        if self.foreground_is_ours():
            log("  (murmur's own window is focused; copied to clipboard, not pasted)")
            return
        # if Ctrl/Win are still physically held (short tail after a fast release, or persistent
        # mode's stop chord), Ctrl+V would become Ctrl+Win+V - wait for them to come up first
        t0 = time.monotonic()
        while self.modifiers_down() and time.monotonic() - t0 < 1.5:
            time.sleep(0.02)
        with self.kb.pressed(Key.ctrl):
            self.kb.press("v")
            self.kb.release("v")


class Take:
    """One recording's streaming state: text committed so far and how many samples it covers."""

    def __init__(self):
        self.active = True
        self.voice_epoch = 0
        self.delivery = None             # a transcript-only assistant sink is captured per take
        self.flow = None
        self.parts: list = []
        self.committed = 0
        self.base = 0                     # first sample the audio handed to handle() carries
        self.stalled = 0                  # pending size at the last pass that could commit nothing
        self.done = threading.Event()
        self.wake = threading.Event()

    def deactivate(self):
        self.active = False
        self.wake.set()


class Murmur:
    """States: idle, recording (hold), persistent, busy (transcribing).
    Every transition goes through start()/stop() so UI and log stay in step."""

    def __init__(self, cfg: dict, vocab: str, on_state=None, on_text=None, on_memory=None):
        self._on_memory = on_memory
        self._memory_checkpoint("before_backend_import")
        log(f"importing faster_whisper  {since_launch()}")
        from faster_whisper import WhisperModel
        self._memory_checkpoint("backend_imported")
        log(f"loading {cfg['model']} on {cfg['device']}...  {since_launch()}")
        compute = "int8" if cfg["device"] == "cpu" else "float16"
        self.model = self.load_model(WhisperModel, cfg["model"], cfg["device"], compute)
        self._memory_checkpoint("model_loaded")
        self.cfg = cfg
        self.vocab = vocab
        self.language = cfg["language"] or ("en" if cfg["model"].endswith(".en") else None)
        self.warm_up()
        log(f"model ready  {since_launch()}")
        from phone_input import Companion
        self.phone = Companion()
        self.phones = ()  # admitted links, published together by the Tk session manager
        self._configure_phone(self.phone)
        self.recorder = PhoneRecorder(self.phone) if cfg.get("phone_enabled") else Recorder(cfg["mic"])
        self.typist = Typist()
        self.on_state = on_state or (lambda s: None)
        self.on_text = on_text or (lambda t: None)   # history hook
        self.on_open = lambda: None       # triple-tap: run_app points this at the window
        self.plugins = None
        self.voice_epoch = 0             # pending dictations cannot land after entering voice mode
        self.state = "idle"
        self.held: set = set()
        self.recording = False
        self.persistent = False
        self.chord_was_down = False
        self.trigger_down = False
        self.trig_taps = 0                # taps in the trigger key's current run
        self.trig_gen = 0                 # bumped on every trigger edge: stale timers see it and stand down
        self.trig_held = False            # the current press became a hold (a take is recording)
        self.later = lambda s, fn, *a: threading.Timer(s, fn, args=a).start()   # tests swap this
        self.last_chord_release = 0.0
        self.chord_started = 0.0
        self.chord_gen = 0
        self.chord_stop_take = None       # enabled persistent stop waits for a possible third tap
        self.chord_arming = None          # no microphone or Hub admission until this request resolves
        self.chord_arm_gen = 0
        self.chord_blocked = False        # an extended shortcut stays blocked until all modifiers lift
        self.taps = 0                     # length of the current fast-tap run
        self.lock = threading.Lock()      # one transcription at a time
        self.ctl = threading.RLock()      # timer validation and nested start/stop share one atomic boundary
        self.pending = 0                  # transcriptions queued or running
        self.listener = None
        self.take = None                  # the Take being recorded (streaming state)
        self._preparing = None            # async Hub admission; no microphone until its target is frozen
        self.capture = None               # callback(vk): the next key pressed is reported here, once

    def _memory_checkpoint(self, stage: str) -> None:
        """Opt-in profiler only: ordinary dictation does no allocation tracing or sampling."""
        callback = getattr(self, "_on_memory", None)
        if callback is not None:
            callback(stage)

    def _set(self, state: str) -> None:
        if state in ("idle", "busy") and getattr(self, "chord_arming", None):
            state = "arming"              # an older decode must not hide the pending capture indicator
        self.state = state
        self.on_state(state)
        phone = getattr(self, "phone", None)
        if phone is not None and self.cfg.get("phone_enabled"):
            phone.notify("state", state=state)

    @staticmethod
    def load_model(WhisperModel, name: str, device: str, compute: str):
        """The cached copy first. Without local_files_only faster-whisper asks huggingface.co
        whether the model changed on every start - ~8 s here, and the only network access
        murmur would ever make. Falls back to the download when the model is not cached."""
        with boosted():   # the user is waiting for this too: 9.6 s -> 6 s on a busy CPU
            try:
                return WhisperModel(name, device=device, compute_type=compute, local_files_only=True)
            except FileNotFoundError:   # huggingface_hub's LocalEntryNotFoundError; anything else is a real error
                log(f"  {name} is not cached; downloading...")
                return WhisperModel(name, device=device, compute_type=compute)

    def warm_up(self) -> None:
        """Create the VAD session now (~0.6 s) rather than inside the first dictation. The model
        itself gets no warm-up run: measured cold-vs-warm difference is ~0.6 s, not worth
        delaying "ready" by a full 30 s-window pass (1 s idle, 6-12 s on a busy CPU)."""
        audio()   # PortAudio's DLL (0.20 s) on this thread, not the UI thread and not the first take
        self._memory_checkpoint("audio_backend_ready")
        try:
            from faster_whisper.vad import get_vad_model
            get_vad_model()
            self._memory_checkpoint("vad_ready")
        except Exception as e:
            log(f"  vad warm-up skipped: {e}")

    # --- recording control --------------------------------------------------
    def _voice_active(self) -> bool:
        plugins = getattr(self, "plugins", None)
        return plugins is not None and plugins.active

    def _cancel_chord_stop_locked(self) -> None:
        self.chord_gen = getattr(self, "chord_gen", 0) + 1
        self.chord_stop_take = None

    def start(self, persistent: bool, delivery=None, delivery_factory=None, *, continuous=None) -> None:
        with self.ctl:
            self._cancel_chord_arm_locked(restore=False)
            plugins = getattr(self, "plugins", None)
            local_input = plugins is not None and getattr(plugins, "local_input", False)
            if self._voice_active() and not local_input:
                return
            if self.recording:
                if persistent and not self.persistent:  # double-tap while holding: upgrade in place
                    self.persistent = True
                    log("[persistent]")
                    self._set("persistent")
                return
            preparing = getattr(self, "_preparing", None)
            if preparing is not None:
                preparing["persistent"] |= persistent
                self.persistent = preparing["persistent"]
                return
            self._cancel_chord_stop_locked()
            factory = delivery_factory or (getattr(plugins, "prepare_command", None) if local_input and delivery is None else None)
            if factory is not None:
                request = {"persistent": persistent, "epoch": getattr(self, "voice_epoch", 0), "cancelled": threading.Event()}
                self._preparing = request
                self.persistent = persistent
                self._set("busy")
                # The factory only queues work. No network operation runs on a hotkey/UI thread.
                try:
                    factory(lambda sink, error=None: self._prepared_start(request, sink, error), request["cancelled"])
                except Exception as e:
                    self._cancel_preparing_locked()
                    log(f"command preparation error: {e}")
                return
            self._record_locked(persistent, delivery or (plugins.send_command if local_input else None), continuous)

    def _prepared_start(self, request, delivery, error=None) -> None:
        with self.ctl:
            if (getattr(self, "_preparing", None) is not request or request["cancelled"].is_set()
                    or request["epoch"] != getattr(self, "voice_epoch", 0)):
                return
            self._preparing = None
            if error or not callable(delivery) or self._voice_active() and not getattr(self.plugins, "local_input", False):
                self.persistent = False
                self._set("busy" if self.pending else "idle")
                return
            self._record_locked(request["persistent"], delivery)

    def _cancel_preparing_locked(self) -> None:
        self._cancel_chord_arm_locked()
        request, self._preparing = getattr(self, "_preparing", None), None
        if request is not None:
            request["cancelled"].set()
            self.persistent = False
            self._set("busy" if self.pending else "idle")

    def _record_locked(self, persistent, delivery, continuous=None) -> None:
        if getattr(self, "_remote_finishing", False):
            log("phone: waiting for the previous recording to finish")
            return
        phone = self.recorder.companion if isinstance(self.recorder, PhoneRecorder) else None
        self._capture_starting = True
        try:
            # Freeze one profile through begin() so a concurrent edit cannot split a take.
            with phone.lock if phone else contextlib.nullcontext():
                settings = self._listening_settings()
                if continuous is None or settings is not self.cfg:
                    continuous = settings.get("continuous_input", False)
                continuous = persistent and delivery is None and continuous is True
                if phone:
                    self.recorder.continuous = continuous
                self.recorder.start()
        except Exception as e:  # mic unplugged, device busy: stay idle, keep the listener alive
            self._capture_starting = False
            self.persistent = False
            self._set("busy" if self.pending else "idle")
            log(f"mic error: {e}")
            phone = getattr(self, "phone", None)
            if phone is not None and self.cfg.get("phone_enabled"):
                phone.notify("state", state="error", message=str(e)[:300])
            return
        self.recording = True
        self._capture_starting = False
        self.persistent = persistent
        self.take = Take()
        self.take.voice_epoch = getattr(self, "voice_epoch", 0)
        self.take.delivery = delivery
        try:
            if continuous:
                self.take.flow = Passages(SAMPLE_RATE, enter_phrase(settings))
            elif not self.cfg.get("streaming", True):
                raise RuntimeError("streaming off")   # whole take at release, like v0.5
            threading.Thread(target=self._stream_loop, args=(self.take,), daemon=True).start()
        except RuntimeError:
            self.take.done.set()   # no streaming for this take; handle() must not wait forever
        log("[persistent]" if persistent else "[rec]")
        phone_waiting = (getattr(self.recorder, "async_stop", False) and
                         not self.phone.started.is_set())
        self._set("arming" if phone_waiting else "persistent" if persistent else "recording")

    def stop(self, chord_stop=None) -> None:
        with self.ctl:
            if chord_stop is None:
                self._cancel_preparing_locked()
            if chord_stop is not None:
                gen, take = chord_stop
                if (gen != getattr(self, "chord_gen", 0) or self.take is not take
                        or getattr(self, "chord_stop_take", None) is not take):
                    return
            if not self.recording:
                return
            self._cancel_chord_stop_locked()
            if self.take.flow:
                self.take.flow.cancel_enter()
            if getattr(self.recorder, "async_stop", False):
                self._detach_remote_locked(discard=False)
                return
            stopped = self._stop_local_locked()
            if stopped is None:
                return
            audio, take = stopped
            self.pending += 1
            self._set("busy")
        threading.Thread(target=self.handle, args=(audio, take), daemon=True).start()

    def _stop_local_locked(self):
        self.recording = self.persistent = False
        take, self.take = self.take, None
        take.deactivate()
        try:
            audio, take.base = self.recorder.stop()
        except Exception as exc:
            log(f"recording cancelled: {exc}")
            self._set("busy" if self.pending else "idle")
            return None
        return audio, take

    def start_reply(self, deliver):
        """Reserve an idle recorder. Never upgrade or reroute someone else's take."""
        with self.ctl:
            if (self.recording or self.pending or getattr(self, "_preparing", None)
                    or self._voice_active() or getattr(self, "_remote_finishing", False)):
                return None
            self.start(persistent=True, delivery=deliver)
            return self.take if self.recording else None

    def reply_status(self, take, action=None):
        """Only the owner can end this recording. Decoding can finish after navigation."""
        with self.ctl:
            if self.take is take and self.recording:
                if action == "discard":
                    self.discard()
                elif action == "stop":
                    self.stop()
                else:
                    return "recording"
            return "decoding" if self.pending else "done"

    def toggle(self) -> None:
        """Tray menu: one click starts persistent, the next stops."""
        if self.recording or getattr(self, "_preparing", None) or getattr(self, "chord_arming", None):
            self.stop()
        else:
            self.start(persistent=True)

    def discard(self) -> None:
        """Stop without transcribing - the fraction-of-a-second take a triple-tap's second
        press started."""
        with self.ctl:
            self._cancel_preparing_locked()
            if not self.recording:
                return
            self._discard_locked()

    def _discard_locked(self) -> None:
        """Caller owns ctl; shared by gesture cancellation and plugin mic handoff."""
        self._cancel_chord_stop_locked()
        if self.take.flow:
            self.take.flow.cancel_enter()
        if getattr(self.recorder, "async_stop", False):
            self._detach_remote_locked(discard=True)
            return
        if self._stop_local_locked() is None:
            return
        log("[discard]")
        self._set("idle")

    def _detach_remote_locked(self, discard):
        self.recording = self.persistent = False
        take, self.take = self.take, None
        take.deactivate()
        self._remote_finishing = True
        self.pending += 1
        self._set("busy")
        threading.Thread(target=self._finish_remote_take, args=(take, discard), daemon=True).start()

    def _finish_remote_take(self, take, discard):
        delivered = False
        try:
            audio, base = self.recorder.stop()
            take.base = base
            take.done.wait()  # an old streaming pass must not trim the next phone take
            with self.ctl:
                self._remote_finishing = False
            if not discard:
                delivered = True
                self.handle(audio, take)
        except Exception as exc:
            log(f"phone take cancelled: {exc}")
        finally:
            if not delivered:
                take.done.wait()
                with self.ctl:
                    self._remote_finishing = False
                    self.pending -= 1
                    self._set("busy" if self.pending else "idle")

    def phone_listening(self):
        """The selected source only. Other connected phones retain independent settings."""
        phone = getattr(self, "phone", None)
        if (phone is not None and self.cfg.get("phone_enabled")
                and getattr(self.recorder, "companion", None) is phone and phone.connected):
            settings = getattr(phone, "listening", None)
            if settings is not None:
                return phone.device_name, settings
        return None

    def _listening_settings(self):
        active = self.phone_listening()
        return active[1] if active else self.cfg

    def _configure_phone(self, phone):
        """Bind callbacks to the initiating link, never whichever phone is selected later."""
        phone.listening_defaults = lambda: self.cfg
        phone.set_palette(*phone_palette(self.cfg))
        phone.on_enter = lambda: self._phone_enter(phone)
        phone.on_request = lambda action, gen, token, live=False: self._phone_action(action, phone, gen, token, live)
        phone.on_lost = lambda: self._phone_lost(phone)
        phone.on_ready = lambda token: self._phone_ready(token, phone)

    def _select_phone(self, phone):
        """Caller holds ctl and has checked that no take owns the recorder."""
        if phone is not self.phone or getattr(self.recorder, "companion", None) is not phone:
            self.recorder = PhoneRecorder(phone)
            self.phone = phone

    def _phone_admitted(self, phone):
        return (self.cfg.get("phone_enabled") and phone.connected
                and (phone is self.phone or phone in getattr(self, "phones", ())))

    def _phone_enter(self, source=None):
        # The reader holds the connection lock. Never wait for capture control
        # or replay a key after a stop, a modifier release or a source switch.
        if not self.ctl.acquire(blocking=False):
            return False
        try:
            phone = source or self.phone
            if (not self._phone_admitted(phone) or self.pending or self._voice_active()
                    or (phone is not self.phone and self.recording)
                    or self._preparing or self.chord_arming
                    or self.state not in ("idle", "persistent", "recording")):
                return False
            if self.recording and self.take.flow:
                flow = self.take.flow
                target = self.typist.target()
                if (flow.enter or not target or self.typist.modifiers_down()
                        or self.typist.foreground_is_ours() or self.take.done.is_set()):
                    return False
                flow.enter = Enter(self.recorder.total, target)
                self.take.wake.set()
                return flow.enter.result
            return self.typist.phone_key()
        finally:
            self.ctl.release()

    def _phone_action(self, action, source=None, generation=None, token=None, continuous=False):
        phone = source or self.phone
        with self.ctl:
            if generation is not None and generation != phone.generation:
                return
            if not self._phone_admitted(phone):
                phone.notify("state", state="select_phone")
                return
            if action == "request_stop":
                # A delayed Stop cannot end another device's take or a later
                # recording on the same socket, even if its callback was queued.
                if phone is self.phone and (generation is None or token == phone.session):
                    self.stop()
                return
            if action == "request_start":
                if (self.recording or self.pending or self._preparing or self.chord_arming
                        or getattr(self, "_capture_starting", False)
                        or getattr(self, "_remote_finishing", False)
                        or (self._voice_active() and not self.plugins.local_input)):
                    if phone is not self.phone or not self.recording:
                        phone.notify("state", state="error", message="Finish the current take first.")
                    return
                self._select_phone(phone)
                self.start(persistent=True, continuous=continuous)

    def _phone_lost(self, source=None):
        with self.ctl:
            if source is not None and source is not self.phone:
                return
            if self.phone.error and self.recording and getattr(self.recorder, "async_stop", False):
                self._discard_locked()

    def _phone_ready(self, token, source=None):
        with self.ctl:
            if source is not None and source is not self.phone:
                return
            if (self.recording and getattr(self.recorder, "async_stop", False)
                    and self.phone.session is not None and str(self.phone.session) == token):
                self._set("persistent" if self.persistent else "recording")

    def _phone_paste(self, text):
        # Called under a companion lock, so never wait for capture control.
        if not self.ctl.acquire(blocking=False):
            return False
        try:
            if self.recording or self.pending or self.state != "idle" or self._voice_active():
                return False
            return self.typist.phone_key(text)
        finally:
            self.ctl.release()

    def _serve_phone_history(self, history, open_prompt):
        """Tk owns History. Consent, Lab access and replies belong to each socket."""
        from phone_library import reply
        for phone in self.phones:
            if not phone.share_history or phone.library.empty():
                continue

            def handle(request, source=phone):
                if (self.recording or self.pending or self._preparing or self.chord_arming
                        or not self._phone_admitted(source)):
                    return dict(request=request.get("request"), action=request.get("action"),
                                error="Finish recording and connecting first.")
                # Paste and Enter (even on different links) must not race the clipboard.
                return reply(history, request, open_prompt if source.lab else None, self._phone_paste)

            phone.serve_library(handle)

    def triple_tap(self) -> None:
        plugins = getattr(self, "plugins", None)
        if plugins is not None and self.cfg.get("voice_enabled", False):
            plugins.toggle()
        else:
            self.discard()
            self.on_open()

    # --- hotkey -------------------------------------------------------------
    def _chord_down(self) -> bool:
        return bool(self.held & CTRL_KEYS) and bool(self.held & CMD_KEYS)

    def _cancel_chord_arm_locked(self, restore=True) -> None:
        if getattr(self, "chord_arming", None) is None:
            return
        self.chord_arm_gen += 1
        self.chord_arming = None
        if restore and self.state == "arming":
            self._set("persistent" if self.recording and self.persistent else
                      "recording" if self.recording else
                      "busy" if self.pending or getattr(self, "_preparing", None) else "idle")

    def _arm_chord(self, persistent, released=False, delay=HOLD_S) -> None:
        self.chord_arm_gen = getattr(self, "chord_arm_gen", 0) + 1
        gen = self.chord_arm_gen
        self.chord_arming = (gen, persistent, released, getattr(self, "voice_epoch", 0))
        self._set("arming")
        self.later(delay, self._chord_arm_ready, gen)

    def _chord_arm_ready(self, gen) -> None:
        # Hold the same lock through validation and start: release/Arrow cannot invalidate
        # the request in the gap between a successful check and opening the microphone.
        with self.ctl:
            request = getattr(self, "chord_arming", None)
            if request is None or request[0] != gen:
                return
            _, persistent, released, epoch = request
            if (getattr(self, "chord_blocked", False) or self.held - CTRL_KEYS - CMD_KEYS
                    or epoch != getattr(self, "voice_epoch", 0) or not released and not self._chord_down()):
                self._cancel_chord_arm_locked()
                return
            self._cancel_chord_arm_locked(restore=False)
            self.taps = 0                 # a genuine hold/completed double-tap is not a new tap run
            self.start(persistent=persistent)
            if not self.recording and not getattr(self, "_preparing", None):
                self._set("busy" if self.pending else "idle")

    def chord_pressed(self, now: float) -> None:
        self._cancel_chord_arm_locked()
        self.chord_started = now
        run = self.taps > 0 and now - self.last_chord_release < DOUBLE_TAP_S
        if self.cfg.get("voice_enabled", False):
            run = run and self.taps > 0
            with self.ctl:
                self.chord_gen = getattr(self, "chord_gen", 0) + 1
        self.taps = self.taps + 1 if run else 1
        if self.taps == 3:
            self.taps = 0
            with self.ctl:
                self._cancel_chord_stop_locked()
            self.triple_tap()
            return
        if self.persistent:                 # press while persistent = stop
            if getattr(self, "_preparing", None):
                self.stop()
                return
            if self.cfg.get("voice_enabled", False):
                with self.ctl:
                    if self.recording and self.persistent:
                        self.chord_stop_take = self.take
                return
            self.stop()
            return
        if self._voice_active() and not getattr(self.plugins, "local_input", False):
            return
        self._arm_chord(persistent=run)

    def chord_released(self, now: float) -> None:
        if getattr(self, "chord_blocked", False):
            return
        self.last_chord_release = now
        if getattr(self, "chord_arming", None):
            self._cancel_chord_arm_locked(restore=False)
            if self.taps == 2:
                # Let a third quick tap open the window/Hub without briefly opening a mic.
                self._arm_chord(persistent=True, released=True, delay=DOUBLE_TAP_S)
            else:
                self._set("busy" if self.pending else "idle")
            return
        if self.cfg.get("voice_enabled", False):
            if now - self.chord_started >= HOLD_S:
                self.taps = 0             # a real dictation hold is not a tap in a triple run
            elif not self.persistent:
                self.discard()            # a quick first tap must not queue a Whisper paste
                return
        with self.ctl:
            take = getattr(self, "chord_stop_take", None)
            gen = getattr(self, "chord_gen", 0)
        if take is not None:
            # Waiting through the tap window keeps a persistent take from pasting
            # before a third tap can hand its microphone to the voice assistant.
            self.later(DOUBLE_TAP_S, self._chord_stop_resolve, gen, take)
            return
        if not self.persistent:
            self.stop()

    def _chord_stop_resolve(self, gen, take) -> None:
        self.stop(chord_stop=(gen, take))

    @staticmethod
    def _held_key(key):
        # pynput translates each edge using the modifiers/layout at that moment.
        # Shift-up before A-up produces 'A' down and 'a' up for the same VK.
        # Characters therefore cannot identify keys held across those edges.
        if isinstance(key, keyboard.KeyCode) and key.vk is not None:
            return keyboard.KeyCode.from_vk(key.vk)
        return key

    def on_press(self, key) -> None:
        key = self._held_key(key)
        if key is None:                   # a failed translation has no key to track
            return
        with self.ctl:
            self.held.add(key)
            down = self._chord_down()
            extra = self.held - CTRL_KEYS - CMD_KEYS
            if extra and not self.recording and (self.held & (CTRL_KEYS | CMD_KEYS)
                                                  or getattr(self, "chord_arming", None)):
                self.chord_blocked = True
                self.taps = 0
                self._cancel_preparing_locked()
            if down and not self.chord_was_down and not getattr(self, "chord_blocked", False):
                self.chord_pressed(time.monotonic())
            self.chord_was_down = down

    def on_release(self, key) -> None:
        key = self._held_key(key)
        if key is None:
            return
        with self.ctl:
            self.held.discard(key)
            down = self._chord_down()
            if self.chord_was_down and not down:
                self.chord_released(time.monotonic())
            self.chord_was_down = down
            if not self.held & (CTRL_KEYS | CMD_KEYS):
                self.chord_blocked = False

    def win32_event_filter(self, msg, data) -> bool:
        """Runs for every key, before pynput's own handling. Two jobs: report the next key to a
        waiting capture callback (binding the trigger key), and act on the bound trigger key.
        The trigger's edges are swallowed and counted (`_trig_down` / `_trig_up`); a run of one
        tap is sent back out as the key itself, so Play/Pause still plays and pauses. Everything
        else - and murmur's own re-sent key - passes through untouched."""
        vk = data.vkCode
        if getattr(data, "dwExtraInfo", 0) == PASS_MARK:
            return True
        down = msg in (0x100, 0x104)  # WM_KEYDOWN, WM_SYSKEYDOWN
        if self.capture is not None:
            if down:
                cb, self.capture = self.capture, None
                log(f"  captured key vk=0x{vk:02X}")
                cb(vk)
            self.listener.suppress_event()
            return True
        trig = self.cfg.get("trigger_vk")
        if trig is not None and vk == trig:
            if down and not self.trigger_down:   # holding a key auto-repeats WM_KEYDOWN
                self.trigger_down = True
                self._trig_down()
            elif not down and self.trigger_down:
                self.trigger_down = False
                self._trig_up(vk)
            self.listener.suppress_event()
        return True

    def _trig_down(self) -> None:
        self.trig_gen += 1
        self.trig_held = False
        self.later(HOLD_S, self._trig_hold, self.trig_gen)

    def _trig_hold(self, gen) -> None:
        """Still down after HOLD_S: a real hold - record while held (a keyboard key, not a headset)."""
        if gen != self.trig_gen or not self.trigger_down:
            return
        self.trig_held, self.trig_taps = True, 0
        if not self.recording:
            self.start(persistent=False)

    def _trig_up(self, vk) -> None:
        self.trig_gen += 1
        if self.trig_held:
            self.trig_held = False
            if not self.persistent:
                self.stop()
            return
        self.trig_taps += 1
        self.later(DOUBLE_TAP_S, self._trig_resolve, self.trig_gen, vk)

    def _trig_resolve(self, gen, vk) -> None:
        """No further tap within DOUBLE_TAP_S: act on the run. The wait is the price of letting
        a single tap stay the key's own - it reaches the media player 0.4 s late."""
        if gen != self.trig_gen:
            return
        n, self.trig_taps = self.trig_taps, 0
        if n >= 3:
            self.triple_tap()
        elif self._voice_active() and not getattr(self.plugins, "local_input", False):
            return
        elif n == 2:
            self.stop() if self.recording or getattr(self, "_preparing", None) else self.start(persistent=True)
        elif self.recording or getattr(self, "_preparing", None):
            self.stop()                          # a tap while a take runs ends it
        else:
            self.send_key(vk)

    @staticmethod
    def send_key(vk) -> None:
        """Re-send the trigger key (down + up) marked with PASS_MARK so our filter lets it by."""
        try:
            u = ctypes.windll.user32
            u.keybd_event(vk, 0, 0x1, PASS_MARK)          # KEYEVENTF_EXTENDEDKEY
            u.keybd_event(vk, 0, 0x1 | 0x2, PASS_MARK)    # ... | KEYEVENTF_KEYUP
        except Exception as e:
            log(f"  trigger pass-through failed: {e}")

    # --- transcription ------------------------------------------------------
    def _segments(self, audio: np.ndarray, prev: str = "") -> list:
        # Whisper copies the prompt's punctuation style: a comma list with no full stop made every
        # window come out unpunctuated and lower-case, so the vocab list is closed with a period.
        # The context is passed exactly as committed: Whisper ends every sentence it finishes
        # with punctuation, so a bare word at the end means mid-sentence, and closing it made the
        # next window start a new sentence ("Docker runs The Kubernetes tests").
        # A committed tail that is itself a loop ("uh, uh, uh, ...") is never fed back: as the next
        # window's prompt it pulled that window into the same loop (measured: a looping tail gave
        # "uh, uh, uh, uh" where a clean one gave none) - the cascade the user's log showed.
        tail = prev[-200:].strip()
        if tail and compression_ratio(tail) > LOOP_CR:
            tail = ""
        vocab_prompt = (self.vocab + ".") if self.vocab else None
        prompt = " ".join(p for p in (vocab_prompt, tail) if p) or None
        # beam 5 (Whisper's classic). beam_size 1 in config is 1.6x faster and scored the same on
        # TTS'd technical text, but real speech is noisier and the user rates accuracy first.
        # temperature=0: no retry ladder. Whisper's default re-decodes a piece at up to five
        # temperatures x five samples when its log-prob dips under -1.0, and keeps the *sampled*
        # result: an ordinary sentence cost 20.7 s instead of 3 s and came back as "py installer",
        # "inno setup". One deterministic decode is both faster and truer to what was said.
        with boosted():
            segs = self._decode(audio, prompt)
            worst = max((s.compression_ratio for s in segs), default=0.0)
            if worst > LOOP_CR:
                # a repetition loop (a filler then a long pause does it): decode the same audio once
                # more without the committed context and with 3-grams unable to repeat, and keep
                # whichever came back less repetitive. Decode-side only - no text is ever edited.
                again = self._decode(audio, vocab_prompt, no_repeat_ngram_size=3)
                better = max((s.compression_ratio for s in again), default=0.0)
                log(f"  repetition loop: compression {worst:.2f}, re-decoded {better:.2f}")
                if better < worst:
                    segs = again
        low = [s for s in segs if s.avg_logprob < -1.0 or s.compression_ratio > LOOP_CR]
        if low:   # diagnostics only, never acted on: the text is whatever Whisper heard
            log(f"  low confidence: logprob {min(s.avg_logprob for s in low):.2f}, "
                f"compression {max(s.compression_ratio for s in low):.2f}")
        return segs

    def _decode(self, audio: np.ndarray, prompt, **extra) -> list:
        segs, _ = self.model.transcribe(
            audio, language=self.language, beam_size=self.cfg.get("beam_size") or 5,
            initial_prompt=prompt, vad_filter=True, condition_on_previous_text=False,
            temperature=0.0, **extra,
        )
        return list(segs)

    def transcribe(self, audio: np.ndarray, prev: str = "") -> str:
        if len(audio) < SAMPLE_RATE * 0.3:  # under 300ms: a tap, not speech
            return ""
        return clean(" ".join(s.text for s in self._segments(audio, prev)))

    STREAM_MIN = 6.0     # seconds of uncommitted audio before a pass is worth its fixed cost
    STREAM_CAP = 20.0    # usual window ceiling: bounds the wait for the pass in flight at release
    STREAM_MAX = 30.0    # a window that came back as one segment may grow to Whisper's own window
    STREAM_GROW = 3.0    # after a pass that could commit nothing, this much new audio before retrying
    STREAM_KEEP = 1.5    # kept back after a window with no result: a word Whisper refused may be starting

    def _paste_passage(self, take, text, final=False, deadline=None):
        """Deliver once, even when Stop overlaps an in-flight pass. Caller holds ctl."""
        flow = take.flow
        if flow.is_command(text):
            # Stop never submits. An outstanding manual key owns this boundary.
            if final or flow.enter:
                return
            if (flow.target and flow.last_target in (None, flow.target) and not flow.missed
                    and flow.phrase == enter_phrase(self._listening_settings())
                    and deadline is not None and time.monotonic() < deadline):
                try:
                    if self.typist.phone_key(expected=flow.target):
                        flow.last_target = None
                        return
                except Exception as exc:
                    log(f"  voice Enter failed: {exc}")
            log("  voice Enter skipped")
            return
        target = flow.target if flow.target is not None else self.typist.target()
        prefix = " " if target and target == flow.last_target else ""
        try:
            pasted = bool(target and self.typist.phone_key(prefix + text, expected=target))
        except Exception as exc:
            log(f"  continuous paste failed: {exc}")
            pasted = False
        flow.last_target = target if pasted else None
        flow.missed = not pasted
        if not pasted:
            flow.cancel_enter()
            log("  continuous: paste skipped, check focus or modifiers")
        try:
            if hasattr(self, "on_passage"):
                self.on_passage(text, final)
            else:
                self.on_text(text)
        except Exception as exc:
            log(f"  history: {exc}")

    def _continuous_loop(self, take):
        try:
            while take.active:
                if self.pending or not self._continuous_pass(take):
                    take.wake.wait(.10)
                    take.wake.clear()
        except Exception as exc:
            # Leave uncommitted audio for normal Stop. Never acknowledge a
            # queued key if its preceding text could not be transcribed.
            log(f"  continuous input interrupted: {exc}")
        finally:
            with self.ctl:
                take.flow.cancel_enter()
                take.done.set()

    def _continuous_pass(self, take):
        flow = take.flow
        with self.ctl:
            if not take.active or self.take is not take:
                return False
            recorder = self.recorder
            request = flow.enter
            limit = request.sample if request else recorder.total
        target = self.typist.target()
        cut = flow.scan(recorder, take.committed, limit, flush=request is not None)
        if flow.voice_end is not None and flow.target is None:
            flow.target = target
        if cut is None:
            # For uninterrupted speech, keep using Whisper's own boundaries
            # for background work. Hold the text until a pause or explicit key.
            if flow.scanned - take.committed >= SAMPLE_RATE * self.STREAM_MAX:
                return bool(self._stream_pass(take, limit=flow.scanned))
            return limit - flow.scanned >= SAMPLE_RATE // 5

        end, voiced = cut
        # Count both queued audio and time spent waiting for the decoder.
        deadline = time.monotonic() + 15 - (recorder.total - end) / SAMPLE_RATE
        text = ""
        if voiced or take.parts:
            audio = recorder.snapshot(take.committed, end)
            with self.lock:
                if not take.active:
                    return False
                tail = self.transcribe(audio, " ".join(take.parts))
                text = clean(" ".join(take.parts + [tail]))
        with self.ctl:
            if not take.active or self.take is not take or take.voice_epoch != self.voice_epoch:
                return False
            if isinstance(recorder, PhoneRecorder) and not recorder.companion.connected:
                return False
            if text:
                self._paste_passage(take, text, deadline=deadline)
            elif voiced:
                flow.missed = True
            take.parts.clear()
            take.committed = end
            take.stalled = 0
            flow.consumed(end)
            recorder.release(end)
            if request and end == request.sample and flow.enter is request:
                flow.enter = None
                ok = (time.monotonic() < request.expires
                      and self.typist.phone_key(expected=request.target))
                if ok:
                    flow.last_target = None
                request.result.set_result(bool(ok))
        return True

    def _stream_loop(self, take: "Take") -> None:
        """Runs while a take is recording: passes go back-to-back as soon as STREAM_MIN seconds
        are uncommitted, so at release only the window in flight plus a short tail remain.
        Every Whisper call costs ~1 s idle / 4-5 s on a busy CPU whatever its length (the
        encoder always sees a padded 30 s window; 3 s of audio took 4.5 s, 15 s took 5.6 s),
        so windows are medium-sized and are cut only where Whisper itself ends a segment,
        decided with the continuation in view - the boundaries a whole-take transcription would
        produce. Cutting at the speaker's silences instead (tried as "phrase pieces", v0.6
        pre-release) turned a real dictation into "Go ahead and... Setup. Obsession."
        A model slower than realtime just gets bigger windows; it is never switched off."""
        if take.flow:
            self._continuous_loop(take)
            return
        while take.active:
            try:
                t0 = time.monotonic()
                covered = self._stream_pass(take)
                if covered:
                    log(f"  stream: {covered / SAMPLE_RATE:.1f}s in {time.monotonic() - t0:.1f}s")
                    continue   # straight on to the next piece if one is already waiting
            except Exception as e:
                log(f"  stream: {e}")
                break
            take.wake.wait(0.15)
        take.done.set()

    def _stream_pass(self, take: "Take", limit=None) -> int:
        """Transcribe the next window of uncommitted audio (STREAM_MIN..STREAM_CAP seconds, up to
        STREAM_MAX once a window has come back as a single segment).
        Every segment but the last is committed and the pointer moves to where that last segment
        *starts* - a boundary Whisper chose with the continuation in view, never the window
        edge, which can fall inside a word; the held-back segment is decoded again with the
        next window. A window that could commit nothing (one segment) waits for STREAM_GROW of
        new audio instead of retrying the same audio at once; a window with no speech advances
        almost entirely (STREAM_KEEP held back); a full 30 s window that is one segment is
        committed whole, which is what faster-whisper would do with it at release anyway.
        Background passes yield to a released take's own transcription (self.pending).
        Returns the samples transcribed, 0 if there was nothing to do."""
        n = (self.recorder.total if limit is None else limit) - take.committed
        if self.pending or n < SAMPLE_RATE * self.STREAM_MIN or n < take.stalled + SAMPLE_RATE * self.STREAM_GROW:
            return 0
        cap = self.STREAM_MAX if take.stalled else self.STREAM_CAP
        end = take.committed + min(n, int(SAMPLE_RATE * cap))
        audio = self.recorder.snapshot(take.committed, end)
        n = len(audio)
        with self.lock:
            if not take.active:
                return 0
            segs = self._segments(audio, " ".join(take.parts))
        take.stalled = 0
        full = n >= SAMPLE_RATE * self.STREAM_MAX
        advance = min(int(segs[-1].start * SAMPLE_RATE), n) if len(segs) >= 2 else 0
        if len(segs) >= 2 and advance >= SAMPLE_RATE * self.STREAM_KEEP:
            take.parts.append(clean(" ".join(s.text for s in segs[:-1])))
            take.committed += advance
        elif segs and full:   # 30 s and still no usable boundary: take it whole, as a whole-take call would
            take.parts.append(clean(" ".join(s.text for s in segs)))
            take.committed += n
        elif not segs:
            take.committed += max(0, n - int(SAMPLE_RATE * self.STREAM_KEEP))
        else:
            # one segment, or a first segment a few frames long (a stray token at the window start
            # would otherwise move the pointer 20 ms and re-decode the same audio at once, appending
            # the junk every pass): nothing safe to commit, wait for more audio
            take.stalled = n
        with self.ctl:
            if take.active and take.voice_epoch == getattr(self, "voice_epoch", 0):
                self.recorder.release(take.committed)   # never trim a new dictation after voice handoff
        return n

    def handle(self, audio: np.ndarray, take: "Take" = None) -> None:
        if take is None:
            take = Take()
            take.done.set()
        t0 = time.time()
        take.done.wait()      # an in-flight pass may still be committing
        waited = time.time() - t0
        with self.lock:  # one transcription at a time
            try:
                if take.voice_epoch != getattr(self, "voice_epoch", 0):
                    return
                tail = self.transcribe(audio[take.committed - take.base:], " ".join(take.parts))
                text = clean(" ".join(p for p in take.parts + [tail] if p))
                if not text:
                    rms = float(np.sqrt((audio ** 2).mean())) if len(audio) else 0.0
                    log(f"  (nothing heard: {len(audio) / SAMPLE_RATE:.1f}s, rms {rms:.4f})")
                    return
                shown = f"{len(text.split())} words" if FROZEN else text   # murmur.log keeps counts, not text
                log(f"  {shown}  [{time.time() - t0:.1f}s, of which {waited:.1f}s waiting for the pass in flight]")
                with self.ctl:
                    if take.voice_epoch != getattr(self, "voice_epoch", 0):
                        return
                    delivery = getattr(take, "delivery", None)
                    if take.flow:
                        self._paste_passage(take, text, final=True)
                    elif delivery is not None:
                        delivery(text)       # assistant input never reaches clipboard or window.receive
                    else:
                        self.typist.type(text)
                        try:
                            self.on_text(text)    # bookkeeping: never allowed to cost the paste
                        except Exception as e:
                            log(f"  history: {e}")
            except Exception as e:
                log(f"  error: {e}")
            finally:
                with self.ctl:
                    self.pending -= 1
                    if not self.recording and self.pending == 0 and (not self._voice_active() or
                            getattr(getattr(self, "plugins", None), "local_input", False)):
                        self._set("idle")

    def run(self) -> None:
        log(f"ready: hold Ctrl+Win and talk; double-tap for persistent, triple-tap for the window.  {since_launch()}")
        self._set("idle")
        self.listener = keyboard.Listener(on_press=self.on_press, on_release=self.on_release,
                                          win32_event_filter=self.win32_event_filter)
        self.listener.start()

    def quit(self) -> None:
        phone = getattr(self, "phone", None)
        session = getattr(self, "phone_session", None)
        if session is not None:
            session.shutdown()
        if phone is not None:
            for link in {*getattr(self, "phones", ()), phone}:
                link.close()  # cancel handshakes before waiting for the control lock
        with self.ctl:
            self._cancel_preparing_locked()
            if phone is not None:
                if self.recording and getattr(self.recorder, "async_stop", False):
                    self._discard_locked()
        if self.listener:
            self.listener.stop()


# --- UI: tray icon, overlay, app window -------------------------------------------
COLORS = {"idle": "#8b908b", "arming": "#ffaa32", "recording": "#dc3232", "persistent": "#dc3232", "busy": "#ffaa32",
          "loading": "#ffaa32"}   # tray tints: the fallbacks when config's colours are unusable
LABELS = {"idle": "ready (Ctrl+Win)", "arming": "waiting to record (microphone off)", "recording": "recording", "persistent": "persistent, Ctrl+Win stops",
          "busy": "transcribing...", "loading": "loading model..."}
CFG_COLOR = {"recording": "color", "persistent": "color", "busy": "color_busy", "loading": "color_busy"}


def tray_color(state: str, cfg: dict):
    """Tint for the tray mark: the colours the bar itself shows - the accent while the mic is open
    (recording and persistent alike, as on the bar; the tray title says which), the transcribing
    colour while it types - so tray and overlay never disagree. idle is a neutral that stays
    visible on a light and a dark taskbar."""
    from overlay import hex_rgb
    fallback = hex_rgb(COLORS[state], (139, 144, 139))
    key = CFG_COLOR.get(state)
    return hex_rgb(cfg.get(key) or "", fallback) if key else fallback


def phone_palette(cfg):
    """Only the two overlay colours and haze preference cross the phone link."""
    from overlay import COLORS, hex_rgb
    def tint(state):
        return "#%02x%02x%02x" % hex_rgb(cfg.get(CFG_COLOR[state]), COLORS[state])
    return tint("recording"), tint("busy"), bool(cfg.get("haze", False))


def make_icon(state: str, cfg: dict):
    from brand import mark
    return mark(64, tray_color(state, cfg))


def run_app(factory, cfg: dict, cfg_path: Path, connect_phone=None, share_phone_history=False) -> None:
    """Main thread: Tk root (hidden) drives the overlay timer and owns the app window.
    Background threads: tray icon, model load. The model loads after the UI is up."""
    import tkinter as tk
    import pystray
    from overlay import Overlay, set_dpi_aware
    from window import AppWindow, History
    from prompting import promptify
    from prompting import vault
    from plugins import PluginManager
    promptify.log = log               # engine diagnostics (never its text) into murmur.log
    vault.log = log

    scale = set_dpi_aware()           # before Tk() so tkinter gets real pixels too
    root = tk.Tk()
    root.withdraw()
    install_crash_log(root)           # Tk swallows callback errors into a stderr this build lacks
    root.tk.call("tk", "scaling", scale * 96 / 72)
    holder = {"app": None}
    plugin_changed = threading.Event()
    plugins = PluginManager(cfg, APPDIR, get_app=lambda: holder["app"], on_status=plugin_changed.set)
    history = History(APPDIR / "history.jsonl", cfg["retention_days"])
    overlay = Overlay(lambda: plugins.samples() if plugins.active else
                      (holder["app"].recorder.samples() if holder["app"] else None), scale)
    overlay.configure(cfg)
    # the vault index refreshes itself on a daemon thread, well after startup is done
    root.after(60000, lambda: vault.refresh_if_stale(cfg, APPDIR))

    def on_save(c: dict) -> None:
        save_config(cfg_path, c)
        plugins.sync_config()
        overlay.configure(c)
        if holder["app"]:
            app = holder["app"]
            palette = phone_palette(c)
            for link in {*app.phones, app.phone}:
                link.set_palette(*palette)
        # a colour change in Settings must reach the tray now, not at the next state change
        if plugins.active and not plugins.local_input:
            plugin_changed.set()
        else:
            icon.icon = make_icon(holder["app"].state if holder["app"] else "loading", c)

    win = AppWindow(root, history, cfg, on_save, scale, get_app=lambda: holder["app"],
                    links={"vocab": lambda: os.startfile(find_vocab()), "folder": lambda: os.startfile(APPDIR)},
                    icon=RES / "murmur.ico", plugins=plugins)
    icon = pystray.Icon("murmur", make_icon("loading", cfg), "murmur: " + LABELS["loading"])

    def on_state(state: str) -> None:
        if plugins.active and not plugins.local_input:
            plugin_changed.set()
            return
        icon.icon = make_icon(state, cfg)
        icon.title = "murmur: " + LABELS[state]
        overlay.post(state)

    def on_text(text: str, *, live=False, history_only=False) -> None:
        app = holder["app"]
        if not live and app and cfg.get("phone_enabled"):
            app.phone.notify("complete")
        # marshal to the Tk thread: History is not locked. The window gets the take too: when
        # one of its own fields has focus (an answer in the Promptify panel) the text goes in
        # there - Typist skipped the paste because our window was in front
        def land():
            if cfg["retention_days"] > 0:
                history.append(text)
                win.refresh()
            if not history_only:
                win.receive(text)
        root.after(0, land)

    def quit_all(icon_=None, item=None) -> None:
        if holder["app"]:
            holder["app"].quit()
        plugins.close()
        icon.visible = False   # stop() is a no-op until the tray thread is ready; hide regardless
        icon.stop()
        root.after(0, root.destroy)

    def open_window(icon_=None, item=None) -> None:
        root.after(0, win.show)

    def open_phone(icon_=None, item=None):
        def show():
            win.show()
            win.go("devices")
        root.after(0, show)

    icon.menu = pystray.Menu(
        pystray.MenuItem("Open murmur", open_window, default=True),
        pystray.MenuItem("External connections", open_phone),
        pystray.MenuItem("Start/stop recording", lambda i, it: holder["app"] and holder["app"].toggle()),
        pystray.MenuItem(lambda it: "Stop voice assistant" if plugins.active else "Start voice assistant",
                        lambda i, it: plugins.toggle(), enabled=lambda it: bool(cfg.get("voice_enabled"))),
        pystray.MenuItem("Edit vocab.txt", lambda i, it: os.startfile(find_vocab())),
        pystray.MenuItem("Open config/log folder", lambda i, it: os.startfile(APPDIR)),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Quit", quit_all),
    )

    def load() -> None:
        overlay.post("loading")
        try:
            holder["app"] = factory()
        except Exception as e:
            log(f"failed to start: {e}")
            quit_all()
            return
        holder["app"].on_state = on_state
        holder["app"].on_text = on_text
        holder["app"].on_passage = lambda text, final: on_text(text, live=not final, history_only=True)
        holder["app"].on_open = open_window
        holder["app"].plugins = plugins
        holder["app"].run()
        if connect_phone:
            from phone_bluetooth import paired_devices
            try:
                paired = next((d for d in paired_devices() if d["address"] == connect_phone.upper()), None)
            except OSError as exc:
                log(f"Bluetooth unavailable: {exc}")
                paired = False

            def connect_paired():
                from phone_window import session_for
                app = holder["app"]
                if paired:
                    panel = session_for(root, app, cfg, on_save)
                    link = panel.start_connection(connect_phone.upper(), share=share_phone_history,
                                                  name=paired.get("name"))
                    def report():
                        if link and link.connecting:
                            root.after(250, report)
                        else:
                            log("Phone link ready" if link and link.live else "Phone link failed")
                    report()
                else:
                    log("Phone not paired")
            root.after(0, connect_paired)
        if cfg.get("phone_enabled") and (cfg.get("phone_reconnect_devices") or cfg.get("phone_reconnect")):
            from phone_window import session_for
            root.after(0, lambda: session_for(root, holder["app"], cfg, on_save).schedule_retry(0))
        if cfg.get("voice_enabled") and cfg.get("voice_autostart"):
            plugins.toggle()
        # build the window now, hidden, so the first triple-tap costs a deiconify (measured
        # 1.4 s for the build on this laptop)
        root.after(1500, lambda: (win.prebuild(), log(f"window prebuilt  {since_launch()}")))

    def tick() -> None:
        try:
            if plugin_changed.is_set():
                plugin_changed.clear()
                status = plugins.status
                if status["active"]:
                    display = (holder["app"].state if plugins.local_input and holder["app"] else
                               "persistent" if status["state"] == "listening" else "busy")
                    icon.icon = make_icon(display, cfg)
                    icon.title = "murmur voice: " + status["state"]
                    overlay.post(display)
                else:
                    on_state(holder["app"].state if holder["app"] else "loading")
                    if status["state"] == "error":
                        icon.title = "murmur voice: needs attention in Plugins"
                icon.update_menu()
            overlay.tick()
            app = holder["app"]
            if app and win.win is not None and win.view == "settings":
                win.refresh_listening()
            if app and app.phones:
                app._serve_phone_history(history, win.open_phone_prompt)
        except Exception as e:   # a draw bug must not stop the timer (the overlay would freeze)
            log(f"overlay: {e}")
        root.after(FRAME_MS, tick)

    watch_open_requests(open_window)   # a second launch raises this window instead of starting again
    threading.Thread(target=icon.run, daemon=True).start()
    threading.Thread(target=load, daemon=True).start()
    log(f"ui up  {since_launch()}")
    root.after(FRAME_MS, tick)
    try:
        root.mainloop()
    finally:
        if holder["app"]:
            holder["app"].quit()
        plugins.close()
        overlay.close()


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="murmur", description=__doc__.split("\n")[0])
    from window import MODELS
    p.add_argument("--model", choices=MODELS, help="faster-whisper model (tiny.en, base.en, small.en; or tiny/base/small for other languages)")
    p.add_argument("--device", choices=["cpu", "cuda"])
    p.add_argument("--language", help="force a language code, e.g. en, ko. default: en for *.en models")
    p.add_argument("--mic", help="input device index or name substring (see --list-devices)")
    p.add_argument("--trigger-vk", type=lambda v: int(v, 0), help="virtual-key code bound as the trigger key (e.g. 0xB3 = Play/Pause)")
    p.add_argument("--vocab", type=Path, help="terms file fed to Whisper as a prompt")
    p.add_argument("--config", type=Path, default=APPDIR / "config.json")
    p.add_argument("--console", action="store_true", help="no tray/overlay/window; log to the console")
    p.add_argument("--list-devices", action="store_true", help="print audio devices and exit")
    p.add_argument("--share-phone-history", action="store_true", help="share retained transcripts for this --connect-phone session")
    p.add_argument("--connect-phone", metavar="PAIRED_ADDRESS", help="connect a paired Android phone on this launch")
    p.add_argument("--diagnose-phone", type=Path, metavar="REPORT.json", help="check Bluetooth radio, paired devices and RFCOMM socket without recording")
    p.add_argument("--diagnose-memory", type=Path, metavar="REPORT.json",
                   help="write a headless memory breakdown using cached model and synthetic silence; no mic, hotkeys or clipboard")
    a = p.parse_args(argv)
    if a.diagnose_phone:
        from phone_bluetooth import diagnose
        from prompting import promptify
        import hashlib
        report = diagnose()
        report["prompting_rubric"] = hashlib.sha256(promptify.system_prompt().encode("utf-8")).hexdigest()
        a.diagnose_phone.write_text(json.dumps(report,indent=2),encoding="utf-8")
        return 0
    install_crash_log()
    if a.list_devices:
        print(audio().query_devices())
        return 0
    if not a.diagnose_memory and not claim_instance():
        log("murmur is already running; asked it to open its window")
        return 0

    cfg = load_config(a.config)
    if not a.config.exists() and not a.diagnose_memory:
        save_config(a.config, cfg)  # persistent settings live here; flags below are per-run
    for k in ("model", "device", "language", "mic"):
        if getattr(a, k) is not None:
            cfg[k] = getattr(a, k)
    if __name__ == "__main__" and not FROZEN and cfg["device"] == "cpu":
        # Match the packaged exclusion for CTranslate2's optional PyTorch model converter.
        sys.modules.setdefault("torch", None)
    if a.trigger_vk is not None:
        cfg["trigger_vk"] = a.trigger_vk
    if isinstance(cfg["mic"], str) and cfg["mic"].isdigit():
        cfg["mic"] = int(cfg["mic"])
    vocab = load_vocab(a.vocab or find_vocab())
    if a.diagnose_memory:
        from memory_diagnostics import run_profile
        return run_profile(cfg, vocab, a.diagnose_memory)
    factory = lambda: Murmur(cfg, vocab)

    if a.console:
        try:
            app = factory()
            app.run()
            while app.listener.is_alive():
                time.sleep(0.5)
        except KeyboardInterrupt:
            pass
        return 0
    run_app(factory, cfg, a.config, a.connect_phone, a.share_phone_history)
    return 0


if __name__ == "__main__":
    sys.exit(main())
