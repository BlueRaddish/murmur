"""Deterministic 16 kHz timeline checks. No real keystrokes, devices or clipboard."""
from pathlib import Path
import sys
import threading
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import murmur
from continuous_input import Passages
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


def fixture():
    app = murmur.Murmur.__new__(murmur.Murmur)
    app.cfg = dict(murmur.DEFAULTS, phone_enabled=True, streaming=False)
    app.recorder = murmur.Recorder()
    app.phone = type('Client', (), dict(connected=True))()
    app.typist = Output()
    app.ctl, app.lock = threading.RLock(), threading.Lock()
    app.state = 'persistent'
    app.recording = app.persistent = True
    app.pending = app.voice_epoch = 0
    app.take = murmur.Take()
    app.take.flow = Passages(RATE)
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
