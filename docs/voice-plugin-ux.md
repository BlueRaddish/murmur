# Optional RaddishHub input

Murmur supplies recording-key gestures and local speech input to the independently running
RaddishHub assistant. Ordinary dictation stays available when Hub voice is off. Hub owns the
assistant's models, reasoning, credentials, audio replies and command receipts. The Plugins
destination retains Ctrl+4; Settings retains Ctrl+3 and microphone selection.

The standard path is Plugins → Enable input → Connect → Open Hub settings → Start Hub voice.
Connect starts the installed Hub in the background if needed. Voice mode and account setup
live in Hub, so this panel has one connection/action surface rather than a second model/key
form. The Start/Stop action stays visible while the content scrolls.

In local mode, Hub arms command input without opening a microphone. Holding or double-tapping
the recording key records through local Whisper and sends a transcript-only command. Record
command provides a discoverable pointer/keyboard path without arming continuous voice; Send
command finishes it. In realtime mode, Hub owns capture and Murmur waits. Both applications
use the same native file lease, including when voice starts from Hub's own dashboard.

An assistant recording captures its delivery route when it starts. It never calls Typist,
changes the clipboard, enters dictation history or reaches window.receive. Failure never
redirects it into the focused application. Ordinary dictation keeps its existing delivery.

| State or interruption | Visible action and recovery |
| --- | --- |
| Disabled | Enable input, Connect and Open Hub settings remain discoverable. |
| Hub unavailable | Connection failure remains visible; Connect or Open Hub settings starts/reopens the installed host. |
| Connected | Start Hub voice and Record command are available; Hub owns voice prerequisites. |
| Connecting or active voice | Stop remains available immediately; status changes do not take focus. |
| Local command recording | Send command finishes the take; local mic/transcription feedback follows actual recording. |
| Delivery interrupted | Windows-encrypted draft remains available through Retry commands and client restart. Retry keeps its command ID. |
| Command handled | Its receipt message stays visible, including a failed or unsupported action. Acceptance does not establish task completion. |
| Stopping | Stop is acknowledged and a duplicate stop is disabled until the checked remote state arrives. |
| Corrupt pending draft | The file remains intact for recovery; new capture is blocked rather than overwriting it. |

Triple-tap follows the same Start/Stop path from other apps. With input disabled it still opens
Murmur. An enabled persistent chord stop waits through the 0.4-second tap window, allowing a
third tap to cancel the take instead of pasting it before voice handoff. A genuine dictation
hold remains separate from a quick tap run.

Closing the panel preserves the conversation. Quitting Murmur stops local capture and
disconnects this input while Hub continues independently. Explicit Stop Hub voice, or disabling
the input, ends Hub voice. Start when murmur opens is an optional startup preference.

The attention order is connection/session state and scoped action, Hub setup, then local
capture/recovery. Existing cards, stacked rows, focus rings and light/dark tokens are reused.
The smaller panel removes the former key/model/instructions form. Status and command receipts
use persistent inline feedback. Pointer and keyboard controls remain available; shortcuts
accelerate them. Logical work does not depend on animation.

`python tests/test_plugins_ui.py` drives actual Tk controls against a controlled host, including
Ctrl+3/Ctrl+4 navigation, enabling, connection, settings, immediate Start/Stop cancellation,
local recording, encrypted-draft Retry, startup preference, closing continuity and disabling.
Both themes, a narrow layout and reduced motion are exercised. Test windows are disabled and
off-screen; actual Tcl bindings are called without injecting desktop keys.

`python tests/test_plugins_ui.py --screenshots DIR` captures ready and narrow recovery states
without changing foreground focus. `python tests/test_plugins.py` checks authenticated
loopback, command sinks, encrypted retries, malformed-draft preservation, tap control and
cross-process capture ownership. `python tests/test_hub_integration.py` checks real Hub APIs
with an isolated store, fake capture and silent speech, including independent client shutdown.
It requires the adjacent RaddishHub source, or its path as an argument. These checks do not
establish live cloud voice, hardware touch/headset behavior or human usability results.
