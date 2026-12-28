"""Deterministic 16 kHz timeline checks. No real keystrokes, devices or clipboard."""
from pathlib import Path
import sys
import threading
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import murmur
from continuous_input import Passages, enter_phrase
import numpy as np

RATE = murmur.SAMPLE_RATE


def spans(audio):
    edges = np.diff(np.r_[False, audio > 0, False].astype(int))
    return [dict(start=int(start),end=int(end))
            for start,end in zip(np.where(edges == 1)[0],np.where(edges == -1)[0])]


class Output:
    window = 10
    allowed = True

    def __init__(self):
        self.sent = []

    def target(self):
        return self.window

    def modifiers_down(self):
        return False

    def foreground_is_ours(self):
        return False

    def phone_key(self, text=None, expected=None):
        if expected != self.window or not self.allowed:
            return False
        self.sent.append(text or '<Enter>')
        return True


def fixture(**settings):
    app = murmur.Murmur.__new__(murmur.Murmur)
    app.cfg = dict(murmur.DEFAULTS, phone_enabled=True, streaming=False)
    app.cfg.update(settings)
    app.recorder = murmur.Recorder()
    app.phone = type('Client', (), dict(connected=True))()
    app.typist = Output()
    app.ctl, app.lock = threading.RLock(), threading.Lock()
    app.state = 'persistent'
    app.recording = app.persistent = True
    app.pending = app.voice_epoch = 0
    app.take = murmur.Take()
    app.take.flow = Passages(RATE, enter_phrase(app.cfg))
    app._preparing = app.chord_arming = app.plugins = None
    app.history = []
    app.on_text = app.history.append
    app.transcribe = lambda audio, prev: ''.join(str(int(v)) for v in np.unique(audio) if v)
    return app


def feed(app, value, seconds):
    app.recorder._cb(np.full((int(seconds*RATE),1),value,dtype=np.float32))


def drain(app):
    for _ in range(100):
        if not app._continuous_pass(app.take):
            return
    raise AssertionError("continuous pass did not yield")


with patch('continuous_input.voice_spans', spans):
    def utter(app, text, silence=2):
        app.transcribe = lambda audio, prev: text
        feed(app,1,.8)
        feed(app,0,silence)
        drain(app)

    assert not murmur.DEFAULTS['voice_enter_enabled']
    for phrase in (None, 2, "", "   ", "?!", "x"*81):
        assert not enter_phrase(dict(voice_enter_enabled=True, voice_enter_phrase=phrase))
    app = fixture()
    utter(app, "green radish")
    assert app.history == app.typist.sent == ["green radish"]

    app = fixture(voice_enter_enabled=True)
    for words in ("add a green radish to the list", "Green, RADISH!", "Continue",
                  "green radish. Green radish.", "green radishes", "green radish please"):
        utter(app, words)
    assert app.typist.sent == ["add a green radish to the list", "<Enter>", "Continue",
                               "<Enter>", "green radishes", " green radish please"]
    assert app.recording and app.history == ["add a green radish to the list", "Continue",
                                             "green radishes", "green radish please"]
    app = fixture(voice_enter_enabled=True, voice_enter_phrase="  Done  ")
    utter(app, "green radish")
    utter(app, "done.")
    assert app.typist.sent == ["green radish", "<Enter>"]
    print("Voice Enter opt-in, custom phrase, punctuation, repetition, history and spacing passed")

    for failure in ("focus", "blocked", "expired", "disabled", "missed", "different", "stop"):
        app = fixture(voice_enter_enabled=True)
        if failure in ("missed", "different"):
            app.typist.allowed = failure != "missed"
            utter(app, "previous")
            app.typist.allowed = True
            app.typist.window += 1
        feed(app,1,.8)
        drain(app)
        if failure == "focus":
            app.typist.window += 1
        elif failure == "blocked":
            app.typist.allowed = False
        elif failure == "disabled":
            app.cfg["voice_enter_enabled"] = False
        if failure == "stop":
            app._paste_passage(app.take, "green radish", final=True)
        else:
            app.transcribe = lambda audio, prev: "green radish"
            feed(app,0,19 if failure == "expired" else 2)
            drain(app)
        assert "<Enter>" not in app.typist.sent and "green radish" not in app.history, failure

    app = fixture(voice_enter_enabled=True)
    feed(app,1,.8)
    result = app._phone_enter()
    app.transcribe = lambda audio, prev: "green radish"
    drain(app)
    assert result.result(.1) and app.typist.sent == ["<Enter>"] and not app.history
    print("Voice Enter suppression and simultaneous manual key passed")

    app = fixture()
    feed(app,1,.6)
    feed(app,0,.7)
    feed(app,2,.5)
    feed(app,0,1.3)
    drain(app)
    assert not app.history
    # Simulate the buffer filling while Whisper is working.
    feed(app,0,.5)
    feed(app,3,.5)
    feed(app,0,2)
    drain(app)
    assert app.history == ['12','3'] and app.typist.sent == ['12',' 3']
    assert app.recording and not app.pending
    for _ in range(620):
        feed(app,0,3)
        drain(app)
        assert app.recorder.total-app.recorder.dropped < 6*RATE
    assert len(app.history) == 2 and len(app.typist.sent) == 2
    feed(app,4,.7)
    result = app._phone_enter()
    assert app.take.wake.is_set()
    assert app._phone_enter() is False
    feed(app,5,.7)
    drain(app)
    assert result.result(.1) and app.typist.sent[-2:] == [' 4','<Enter>']
    feed(app,0,2)
    drain(app)
    assert app.typist.sent[-1]=='5' and app.recording
    print('Short gap, multiple queued pauses, 31 minutes of silence, manual Enter boundary and spacing passed')

    for failure in ('expired','focus','paste','discard'):
        app = fixture()
        feed(app,1,1)
        drain(app)
        result = app._phone_enter()
        if failure == 'expired':
            app.take.flow.enter.expires = 0
        elif failure == 'focus':
            app.typist.window += 1
        elif failure == 'paste':
            app.typist.allowed = False
        else:
            app.recorder.stop = lambda: (app.recorder.snapshot(),0)
            app.on_state = lambda _:None
            app.cfg['phone_enabled'] = False
            app.discard()
        if app.recording:
            drain(app)
        assert not result.result(.1) and '<Enter>' not in app.typist.sent
        if failure in ('focus','paste'):
            assert app.history == ['1'] and not app.typist.sent
    print('Expired Enter, focus change, failed paste and cancellation passed')

    for failure in ('paste', 'empty', 'empty_at_tap'):
        app = fixture(voice_enter_enabled=True)
        if failure == 'empty_at_tap':
            feed(app,1,.8)
            app.transcribe = lambda audio, prev: ''
        else:
            app.typist.allowed = failure != 'paste'
            utter(app, 'previous' if failure == 'paste' else '')
            app.typist.allowed = True
            assert app.take.flow.missed
            utter(app, 'green radish')
            assert not app.typist.sent
        result = app._phone_enter()
        drain(app)
        assert result.result(.1) and app.typist.sent == ['<Enter>'], failure
        assert app.recording and app.take.flow.enter is None
        utter(app, 'next')
        assert app.typist.sent == ['<Enter>', 'next']
    print('A manual Enter works after a skipped paste or empty recognition')

    for continuous in (False, True):
        for action in ("stop", "discard"):
            app = fixture()
            app.cfg["phone_enabled"] = False
            app.on_state = lambda _: None
            app.recorder.stop = lambda: (app.recorder.snapshot(), 0)
            take = app.take
            if not continuous:
                take.flow = None
            waiting = threading.Event()

            class WaitProbe(threading.Event):
                def wait(self, timeout=None):
                    waiting.set()
                    return super().wait(10)

            take.wake = WaitProbe()
            worker = threading.Thread(target=app._stream_loop, args=(take,), daemon=True)
            worker.start()
            try:
                assert waiting.wait(2)
                getattr(app, action)()
                assert take.done.wait(2) and not take.active
            finally:
                take.active = False
                take.wake.set()
                worker.join(2)
    print("Stop and discard wake both streaming workers without waiting for a poll")

    class Stream:
        def __init__(self, fault=None):
            self.fault = fault
            self.closed = False

        def stop(self):
            if self.fault == "stop":
                raise OSError("lost stream")

        def close(self):
            self.closed = True
            if self.fault == "close":
                raise OSError("failed close")

    for fault in ("stop", "close"):
        for action in ("stop", "discard"):
            app = fixture()
            app.cfg["phone_enabled"] = False
            app.on_state = lambda _: None
            take = app.take
            app.recorder._stream = stream = Stream(fault)
            feed(app, 1, .1)
            worker = threading.Thread(target=app._stream_loop, args=(take,), daemon=True)
            worker.start()
            getattr(app, action)()
            worker.join(2)
            assert take.done.is_set() and not take.active and app.take is None
            assert stream.closed and app.recorder._stream is None
            assert not app.recording and not app.pending and app.state == "idle"
            assert not app.recorder._chunks and not app.recorder.samples().any()
            assert not app.history and not app.typist.sent
            app.recorder.start = lambda: None
            app.recorder._stream = Stream()
            app.start(False)
            assert app.recording
            app.discard()
            assert not app.recording and app.state == "idle"
    print("Stream shutdown failures retire the take and allow a fresh start")

    app = fixture()
    feed(app,6,1)
    feed(app,0,2)
    began,release = threading.Event(),threading.Event()
    def slow(audio, prev):
        began.set()
        assert release.wait(4)
        return 'final'
    app.transcribe = slow
    worker = threading.Thread(target=app._continuous_loop,args=(app.take,))
    worker.start()
    assert began.wait(2)
    app.recorder.stop = lambda: (app.recorder.snapshot(),0)
    app.on_state = lambda _:None
    app.cfg['phone_enabled'] = False
    app.stop()
    release.set()
    worker.join(3)
    for _ in range(200):
        if not app.pending:
            break
        threading.Event().wait(.01)
    assert not app.pending and app.history==app.typist.sent==['final']
    print('Stop racing a slow pass delivers the final passage once')

    app = fixture()
    app.recording = app.persistent = False
    app.cfg.update(continuous_input=True, phone_enabled=False)
    app.recorder.start = lambda:None
    app.on_state = lambda _:None
    with patch.object(threading.Thread,'start'):
        for persistent,delivery,enabled in [(False,None,False),(True,print,False),(True,None,True)]:
            app._record_locked(persistent,delivery)
            assert bool(app.take.flow) == enabled
            app.recording = app.persistent = False
    assert murmur.DEFAULTS['continuous_input'] is False
    print('Persistent takes opt in. Hold and assistant deliveries remain single take.')

phone = murmur.PhoneRecorder(None)
phone.total = phone.dropped = RATE * 1800
try:
    phone._phone_pcm(bytes(640))
except ValueError:
    pass
else:
    raise AssertionError('Ordinary take limit missing')
phone.continuous = True
phone._phone_pcm(bytes(640))
assert phone.total > 1800 * RATE
print('Continuous phone recording can cross 30 minutes with released audio')
