"""Run: python tests/test_chord_delay.py. Real gesture/renderer code, no audio capture."""
import os
from pathlib import Path
import sys
import tempfile
import threading
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
profile = tempfile.TemporaryDirectory(prefix="murmur-chord-check-")
os.environ["APPDATA"] = profile.name
import numpy as np
import murmur
import overlay
from pynput.keyboard import Key, KeyCode


def fresh():
    app = murmur.Murmur.__new__(murmur.Murmur)
    app.cfg = dict(murmur.DEFAULTS, streaming=False)
    app.held = set()
    app.recording = app.persistent = app.chord_was_down = app.trigger_down = False
    app.chord_arming = app.chord_stop_take = app._preparing = app.take = None
    app.chord_arm_gen = app.chord_gen = app.voice_epoch = app.taps = app.pending = 0
    app.chord_blocked = False
    app.last_chord_release = app.chord_started = 0.0
    app.plugins = app.listener = None
    app.ctl, app.lock = threading.RLock(), threading.Lock()
    app.state, app.states, app.calls, app.timers, app.opened = "idle", [], [], [], []
    app.on_state = app.states.append
    app.recorder = SimpleNamespace(start=lambda: app.calls.append("start"),
        stop=lambda: (app.calls.append("stop") or np.zeros(0, dtype=np.float32), 0))
    app.later = lambda delay, fn, *args: app.timers.append((delay, fn, args))
    app.on_open = lambda: app.opened.append(True)
    app.handle = lambda *args: None
    return app


def edge(app, key, down=True, stamp=100.0):
    with patch.object(murmur.time, "monotonic", return_value=stamp):
        (app.on_press if down else app.on_release)(key)


def chord(app, down=True, stamp=100.0):
    for key in (Key.ctrl_l, Key.cmd):
        edge(app, key, down, stamp)


def fire(app, delay):
    due = [t for t in app.timers if t[0] == delay]
    app.timers = [t for t in app.timers if t[0] != delay]
    for _, fn, args in due:
        fn(*args)


# A key's character can change before key-up: Shift/Ctrl lifted first, a
# keyboard-layout change, or a dead-key translation. Track the physical key,
# otherwise the shortcut guard treats the old character as permanently held.
for pressed, released in (("A", "a"), ("!", "1"), ("\x03", "c"), ("a", "q")):
    app = fresh()
    edge(app, Key.shift)
    edge(app, KeyCode.from_char(pressed, vk=65))
    edge(app, Key.shift, False)
    edge(app, KeyCode.from_char(released, vk=65), False)
    assert app.held == set(), ("stale translated key", pressed, released, app.held)
    for n in range(3):
        chord(app, stamp=102 + n * 2)
        fire(app, murmur.HOLD_S)
        assert app.recording, (pressed, released, n)
        chord(app, False, stamp=103 + n * 2)
    assert app.calls == ["start", "stop"] * 3

# Failed translations must not leave an unknown key held forever, and two
# different physical keys with the same character must remain independent.
app = fresh()
edge(app, None)
assert app.held == set()
first, second = KeyCode.from_char("a", vk=65), KeyCode.from_char("a", vk=66)
edge(app, first); edge(app, second); edge(app, first, False)
chord(app); fire(app, murmur.HOLD_S)
assert app.calls == []                 # the second real key still blocks capture
edge(app, second, False); chord(app, False)
chord(app, stamp=104); fire(app, murmur.HOLD_S)
assert app.calls == ["start"]
chord(app, False, stamp=105)

if sys.platform == "win32":
    # Exercise installed pynput's actual translator without installing a hook
    # or injecting keys into the user's desktop.
    native = murmur.keyboard.Listener()
    for modifiers in ((True, False, False), (False, True, False)):
        app = fresh()
        with patch.object(native._translator, "_modifier_state", return_value=modifiers):
            pressed = native._event_to_key(0x100, 65)
        with patch.object(native._translator, "_modifier_state", return_value=(False, False, False)):
            released = native._event_to_key(0x101, 65)
        assert pressed.vk == released.vk == 65
        edge(app, pressed); edge(app, released, False)
        assert app.held == set(), (pressed, released, app.held)
        chord(app); fire(app, murmur.HOLD_S)
        assert app.recording
        chord(app, False, stamp=101)
print("translated key release, unknown keys and distinct physical keys recover correctly")


# Real keyboard order: a window shortcut must make zero capture requests, even
# if Arrow comes first, auto-repeats, or lifts while the modifiers stay held.
for arrow in (Key.left, Key.right, Key.up, Key.down):
    for first in (False, True):
        app = fresh()
        if first:
            edge(app, arrow)
        chord(app)
        if not first:
            assert app.state == "arming" and app.calls == []
        edge(app, arrow)
        edge(app, arrow)
        edge(app, arrow, False)
        fire(app, murmur.HOLD_S)
        assert app.calls == [] and app.chord_arming is None
        edge(app, Key.cmd, False)
        edge(app, Key.cmd)                 # holding Ctrl cannot re-arm the same shortcut
        fire(app, murmur.HOLD_S)
        assert app.calls == []
        chord(app, False)
        chord(app, stamp=102)
        fire(app, murmur.HOLD_S)
        assert app.calls == ["start"] and app.recording
        chord(app, False, stamp=103)
        assert app.calls == ["start", "stop"]
print("8 shortcut orders, repeat/release/cancellation and recovery ok")

# Shifted shortcuts, a quick release, tray cancellation and quit also invalidate
# the timer; a stale callback can never open the microphone afterward.
for cancel in ("shift", "release", "tray", "quit", "epoch"):
    app = fresh()
    chord(app)
    if cancel == "shift":
        edge(app, Key.shift)
    elif cancel == "release":
        chord(app, False, 100.05)
    elif cancel == "tray":
        app.toggle()
    elif cancel == "quit":
        app.quit()
    else:
        app.voice_epoch += 1
    fire(app, murmur.HOLD_S)
    assert app.calls == [] and app.chord_arming is None and app.state == "idle", cancel

# Old callbacks from earlier presses cannot shorten a new hold's delay.
app = fresh()
chord(app); chord(app, False, 100.05)
stale = app.timers.pop()
chord(app, stamp=102)
stale[1](*stale[2])
assert app.state == "arming" and app.calls == []
fire(app, murmur.HOLD_S)
assert app.calls == ["start"]

# Double-tap becomes persistent after the tap window; triple-tap opens the app
# with zero microphone access and never leaves orange stuck on screen.
for taps in (1, 2, 3):
    app = fresh()
    for n in range(taps):
        chord(app, stamp=100 + n * .15)
        chord(app, False, 100.05 + n * .15)
    fire(app, murmur.HOLD_S)
    fire(app, murmur.DOUBLE_TAP_S)
    if taps == 2:
        assert app.recording and app.persistent and app.calls == ["start"]
    else:
        assert app.calls == [] and app.state == "idle"
        assert bool(app.opened) == (taps == 3)

# A completed older decode must not overwrite the truthful pending indicator.
app = fresh(); chord(app)
app._set("idle")
assert app.state == "arming"
app.discard(); fire(app, murmur.HOLD_S)
assert app.state == "idle" and app.calls == []

# A timer already waiting for the control lock must see a shortcut cancellation
# before it can validate and start. This exercises the real thread boundary.
for _ in range(30):
    app = fresh(); chord(app)
    _, callback, args = app.timers.pop()
    waiting = threading.Event()
    def resolve():
        waiting.set()
        callback(*args)
    with app.ctl:
        worker = threading.Thread(target=resolve)
        worker.start()
        assert waiting.wait(1)
        edge(app, Key.left)
    worker.join(2)
    assert not worker.is_alive() and app.calls == []

# Admission is also delayed, not just InputStream: cancelled shortcuts do not
# create a Hub request. A real hold admits once; release cancels late completion.
app = fresh(); requests = []
app.plugins = SimpleNamespace(active=True, local_input=True,
    prepare_command=lambda ready, cancelled: requests.append((ready, cancelled)))
chord(app)
assert requests == []
edge(app, Key.left); fire(app, murmur.HOLD_S)
assert requests == [] and app.calls == []
edge(app, Key.left, False); chord(app, False)
chord(app, stamp=102); fire(app, murmur.HOLD_S)
assert len(requests) == 1 and app.state == "busy" and app.calls == []
chord(app, False, 103)
requests[0][0](lambda text: None)
assert requests[0][1].is_set() and app.calls == []

# Orange is independent of recording/busy colour preferences and never reads
# samples or displays residual speech/pulse. Cancelling fades orange, not red.
def no_samples():
    raise AssertionError("Arming read microphone samples")

ov = overlay.Overlay(no_samples, 2.0, window=False)
ov.configure({"color": "#00ff00", "color_busy": "#ff00ff"})
clock = [0.0]; ov.clock = lambda: clock[0]
ov.bands[:] = 1; ov.busymix = 1; ov.split = 1
ov.post("arming")
for stamp in (0, .08, .16, .24):
    clock[0] = stamp; ov.tick()
assert ov.level == 1 and ov._live_color("arming") == (255, 170, 50)
assert ov.bands.max() == ov.split == ov.busymix == 0
assert murmur.tray_color("arming", {"color_busy": "#ff00ff"}) == (255, 170, 50)
ov.post("idle"); clock[0] += .04; ov.tick()
assert ov._live_color("idle") == (255, 170, 50)
for _ in range(20):
    clock[0] += .04; ov.tick()
assert ov.level == 0
ov.close()
print("arming, tap grammar, stale timers, Hub admission and orange renderer ok")
