# Bluetooth playback during dictation

Ctrl+Win first lights the indicator **orange for 300 ms**. The microphone is off
during that interval. Keep holding until the recording colour appears, then speak.
Releasing early cancels capture. Adding Arrow, Shift or another shortcut key
before capture starts cancels the request until all Ctrl/Win keys are released.
The shortcut itself continues to reach Windows normally.

Quick double-taps still start persistent dictation after the 400 ms third-tap
window. Triple-taps open Murmur, or toggle the configured Hub voice mode, without
opening a throwaway microphone stream. The pending indicator is steady orange;
it does not animate a microphone waveform or use the custom transcription colour.
The optional single trigger key keeps its existing gestures.

The shortcut guard tracks non-modifier keys by virtual-key identity. A letter's
translated character can change between press and release when Shift/Ctrl/Alt
is released first or the keyboard layout changes. Those changes must not leave
a phantom held key that blocks every later Ctrl+Win gesture.

The indicator blends between state colours over 240 ms, starting from its
current displayed shade if interrupted. Cancelling freezes that shade while
the glow fades out. The moving transcription gradient follows the same shade,
so it does not jump ahead of the glass. This visual transition adds no capture
delay. It respects Windows' client-area animation preference.

The delay prevents accidental input requests during ordinary desktop switching.
If an extra key arrives after the delay and capture has already started, the
Bluetooth profile may already have changed. Intentional recording can also change
playback quality on Bluetooth Classic devices.

## Why capture can change playback quality

The product goal is comfortable input and output through the user's existing
earbuds, without requiring another connected or purchased device.

On Windows, Bluetooth Classic normally uses A2DP for music and HFP when the
earbud microphone opens. HFP supports simultaneous input and output, with lower
fidelity mono audio. Changing an application's sample rate, audio processing,
virtual cable or volume-ducking preference does not give that link a new codec.
See [Microsoft's Bluetooth Classic documentation](https://learn.microsoft.com/en-us/windows-hardware/drivers/bluetooth/bluetooth-classic-audio).

Supported Bluetooth LE Audio combinations can preserve stereo playback while
recording. This requires compatible earbuds, PC audio hardware and manufacturer
drivers. Windows version or a Bluetooth version number alone is insufficient.
The relevant Windows output setting is **Format when microphone is active**.
See [Microsoft's compatibility and format guide](https://support.microsoft.com/en-us/windows/hardware/bluetooth/configuring-bluetooth-le-audio-quality-settings-on-windows-11).

JLab's published JBuds ANC 3 specifications list SBC/AAC and
HSP/HFP/A2DP/AVRCP, without advertising LE Audio/TMAP. No documented firmware
upgrade adding that mode was found in the November 11, 2026 investigation.
This is a published-support limitation, not proof about every possible future
firmware. See [JLab's model specifications](https://help.jlab.com/pages/jbuds-anc-3-product-support).

## Verify the change

Run `python tests/test_chord_delay.py` for real gesture methods with controlled
capture and clocks, plus the production overlay renderer. It checks shortcut
key orders and repeats, modifier-release cancellation, stale and competing
timers, recovery, tap gestures, delayed Hub admission and sample-free orange
feedback. A pre-fix build fails the no-capture shortcut assertion.
The same suite checks character changes across key edges, failed translations,
independent keys with identical characters and repeated holds after recovery.
On Windows it also runs pynput's real translator with changing modifier states,
without installing a hook or injecting desktop input. The 1.2.4 code fails the
new stale-held-key assertion.

Run `python tests/test_overlay_color.py` for continuous rendered colour changes,
mid-transition reversal/cancellation, custom palettes, equal elapsed times at
different frame rates, and the native no-animation path. An optional baseline
overlay source path checks that the old state snap fails the continuity assertion.

Run `python tests/test_murmur.py`, `python tests/test_plugins.py` and
`python tests/test_hub_integration.py` for the existing recording, transcription,
renderer, authenticated Hub admission and microphone lease contracts. These
tests isolate their data and clipboard; their controlled capture does not prove
physical headset behaviour.

For physical acceptance, play music through the earbuds, switch desktops with
Ctrl+Win+Arrow in both directions, and check that no recording starts. Then hold
Ctrl+Win, wait for orange to change to the recording colour, speak and release.
Confirm transcription, persistent mode and triple-tap. Observe intentional
recording quality separately from the accidental-capture fix.
