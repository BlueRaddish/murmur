"""Sample-clock pause detection for a single continuous dictation."""
import time
from concurrent.futures import Future


def voice_spans(audio):
    # Use the same local Silero model as the decoder. Do not cut words on an
    # amplitude threshold, or treat a slow Bluetooth packet as silence.
    from faster_whisper.vad import get_speech_timestamps, VadOptions
    options = VadOptions(min_speech_duration_ms=96, min_silence_duration_ms=200,
                         speech_pad_ms=0)
    return get_speech_timestamps(audio, vad_options=options)


DEFAULT_PHRASE = "green radish"


def enter_phrase(cfg):
    phrase = cfg.get("voice_enter_phrase", DEFAULT_PHRASE)
    if cfg.get("voice_enter_enabled") is not True or not isinstance(phrase, str):
        return ()
    phrase = " ".join(phrase.split())
    if len(phrase) > 80 or not any(c.isalnum() for c in phrase):
        return ()
    return _words(phrase)


def _words(text):
    return tuple(word.strip(".,!?;:…。！？、").casefold() for word in text.split())


class Enter:
    """A single explicit key request, frozen at its audio and window boundary."""

    def __init__(self, sample, target):
        self.sample = sample
        self.target = target
        self.expires = time.monotonic() + 15
        self.result = Future()


class Passages:
    def __init__(self, rate, phrase=()):
        self.phrase = phrase
        self.rate = rate
        self.scanned = 0
        self.voice_end = None
        self.enter = None
        self.target = None
        self.last_target = None
        self.missed = False

    def is_command(self, text):
        if not self.phrase:
            return False
        # A repetition within one utterance still requests only one key.
        return _words(text) in (self.phrase, self.phrase * 2)

    def cancel_enter(self):
        if self.enter:
            self.enter.result.set_result(False)
            self.enter = None

    def scan(self, recorder, committed, limit, flush=False):
        """Return (exclusive cut, voiced) or None. Only scan newly arrived
        audio plus a short overlapping lead-in. Never scan past a manual Enter.
        Work in bounded increments even after a slow transcription.
        """
        if limit <= self.scanned:
            return (limit, self.voice_end is not None) if flush else None
        if not flush and limit - self.scanned < self.rate // 5:
            return None
        start = max(committed, self.scanned - self.rate)
        end = min(limit, self.scanned + 4 * self.rate)
        audio = recorder.snapshot(start)[:end-start]
        pause = int(1.5 * self.rate)
        last = self.voice_end
        for span in voice_spans(audio):
            onset, offset = start + span['start'], start + span['end']
            if last is not None and onset - last >= pause:
                # More speech may already be buffered behind a slow decode.
                break
            last = max(last or 0, offset)
        self.voice_end = last
        self.scanned = end
        if last is not None and end - last >= pause:
            return last + self.rate // 2, True
        if flush and end == limit:
            return end, last is not None
        if last is None and end - committed >= 2 * self.rate:
            # Keep a second of lead-in for a quiet onset. Silence alone
            # must never trigger Whisper or grow the buffer indefinitely.
            return end - self.rate, False
        return None

    def consumed(self, end):
        self.scanned = end
        self.voice_end = None
        self.target = None
