# Phone microphone

Murmur can use the built-in microphone on an Android phone over paired
Bluetooth. An optional browser companion works over local Wi-Fi. Both send
audio directly to the PC for transcription without a cloud service or
virtual audio driver. On Android, Murmur Mic requests the built-in mic and
stops if the audio route changes or becomes unavailable.

The primary loop is pair in OS settings → choose the approved PC in Murmur Mic
and enable its link → click its row under Devices → External connections →
Companion app → tap Record / Stop on the phone, or use the existing PC gestures →
audio is decoded by Murmur and typed into the focused PC app. Confirm focus in
the intended PC app before dictating. Phone recording has the same transcription
and streaming behavior as local capture. The PC reports transcription state to
the phone; a returned completion means transcription completed, not that an
external application accepted a paste.

## External connections

On Windows, open **Devices** (Ctrl+5) or the tray’s **External connections**
shortcut. The same pane shows phone names, Bluetooth status and the action for
each device. Click a paired row or tab to Connect and press Enter. A nearby
phone may still need you to open Murmur Mic and tap Connect on the phone.
Use **Pair in Windows** for first-time pairing, then Refresh. Look under
**More options** for Wi-Fi, Lab and the Windows pairing shortcut.

Connect more devices from the same pane. Cancelling a pending connection
or failing to connect leaves other devices online. Leaving the pane revokes
an unused QR invitation and clears pending sharing consent.

Record on any connected device. Only one device can record at a time.
The phone that starts a take becomes the **Desktop mic** for PC shortcuts.
Choose **Use mic** on another row while idle to change that selection.
If the recording phone drops, Murmur cancels its take. Text already typed
by streaming stays in the focused app. Losing a different phone leaves
the take running.

**Disconnect** ends just that device’s link and its automatic retries.
Murmur falls back to another connected mic or, if none remain, local input.
**Use PC microphone** closes all companion links and turns off all retries.

### Reconnect paired phones

In **Devices** (Ctrl+5), turn on **Auto-reconnect** for each connected
Bluetooth Mic phone you want to reconnect. Every enabled phone can return
after a dropped link or Murmur restart, even with the window closed.
Keep Murmur Mic listening on each phone. If its service stopped, open
the phone app and tap Connect. No new take starts automatically.

Retries run while idle and back off from five seconds to one minute.
Choose **Reconnect** to try immediately. Turn off Auto-reconnect between
attempts or choose **Stop retrying** during a retry. Changing the desktop
mic keeps the other phones’ preferences. Lab and browser sessions require
manual setup. Automatic connections always keep history private.

The phone uses a user-started foreground service with a persistent notification.
Its built-in microphone stays off while waiting. A screen-off connection can
continue after the user enables the service while the activity is visible.
Permission denial, Bluetooth off, missing pairs, route changes and interrupted
connections are shown in the app. Disabling the link or stopping from its
notification closes sockets and stops audio. No reboot autostart is installed.

## Screen and controls

Murmur Mic 0.4.4 starts in dark mode. Tap the sun or moon at the top right
to switch between light and dark, even while recording. Android saves the
preference separately for Mic and Lab. The browser remembers the choice at
the same address when local storage is available. A new pairing port may
start in dark mode. Tap the computer icon immediately to the left to scroll
through paired devices, check the selection or disconnect. The lower button changes from **Connect** to **Record** when the PC
accepts the link. During recording, the timer sits in a soft spotlight
with a gradual rise and fall in brightness. The status stays centered while
**Stop & transcribe** remains near your thumb. Turn off haze on the PC to
hide the spotlight. The glow responds more slowly than the live bars.
The bars stay in place. Each responds to a range of frequencies, with a
quick rise and a slower return to the bottom as speech fades. The haze
responds to loudness. When the mic is off the resting pattern stays still.
The PC continues to control recording state.

Change the recording and transcribing colors or haze in desktop Settings.
Android, Lab and the browser use those two colors as gradient stops while
linked. During transcription the second color blends toward white. Very dark
colors are lightened for contrast. The optional `palette` field in the
handshake, heartbeat, state and start messages carries only those two RGB
colors and a haze flag. Changing the palette also triggers a heartbeat so
devices can update without reconnecting. Older clients ignore the extra field.

On Stop, the last measured bar heights ease back to the resting pattern over
650 ms, independently of microphone release. The PC's processing color blends
in over 240 ms. A `complete` message confirms that Murmur produced a transcript.
It triggers a short mint highlight and a 650 ms return to the saved palette.
Idle on its own never confirms success. Starting again cancels the fade. With
reduced motion enabled, the meter switches directly to the current state.

## Continuous input

Focus the destination field before speaking. Turn on **Continuous input**
above **Record** on the phone or in **Settings → Listening** on Windows.
Tap **Record** or double-tap Ctrl+Win to start. Hold-to-talk, Hub commands
and Promptify replies still finish as a single take.

With Windows 1.11 and Mic or Lab 0.6 or the current browser companion,
the active phone supplies Continuous input, Voice Enter and the phrase,
even when you start from Windows. Open the sliders on your phone, edit
the settings while idle and tap **Save** (or **Apply** in the browser).
Unset preferences start with this PC’s values. Android remembers your choices. A new browser address
can use separate storage, so check the settings after scanning a new QR code.

**Settings → Listening** names the active device and dims those controls.
Starting a recording from another connected phone selects its settings.
Disconnect the last phone to use your saved PC preferences again.
Older companions still choose Continuous input per take and use the PC’s
Voice Enter settings.

Pause for roughly 1.5 seconds. Murmur detects the break in speech on the PC,
transcribes the passage locally and pastes it when ready. Continue speaking
while processing. Each passage gets its own history entry when history is
enabled. A new passage in the same window gets a separating space.
For extended sessions the microphone remains open until you stop or the
connection ends. The phone can pass 30 minutes as it releases processed
audio. A backlog of 30 minutes of unprocessed phone audio cancels the take.

**Enter** stays beside **Stop**. Tapping it finishes pending words before
sending one Enter. Pausing alone never sends a key. Keep the same PC field
focused until the key is confirmed. A window change, held modifier, failed
paste during the tap or a wait over 15 seconds can prevent delivery. A new
tap still presses Enter after an earlier skipped paste or an empty transcription.
Check the destination before retrying. Murmur cannot distinguish fields in
the same window.
When focus moves during recognition, look in History for the skipped text.

Tap **Stop** or press Ctrl+Win to finish the remaining words. Stopping or
disconnecting cancels a waiting Enter. Losing the link discards unfinished
audio. Previously pasted passages stay in place.

### Voice Enter

On the active phone, open the sliders and turn on **Voice Enter**.
When using a local microphone, use **Settings → Listening** on Windows.
Voice Enter defaults off. The phrase starts as **green radish**.
Choose a distinctive phrase of up to 80 characters. The phone's manual
Enter button remains available.

Try it in a blank document first. Dictate a sentence, wait for the paste,
say **green radish** by itself, then leave about 1.5 seconds of silence.
Murmur presses Enter once and keeps listening. In a chat, this may send the
message. Saying “add a green radish to the list” types that sentence instead.
Murmur uses the local transcription, so a misheard phrase can appear as text.

A recognized command stays out of the clipboard and history. Repeating the
phrase twice in one passage still sends one key. A pending manual Enter takes
precedence. Keep the same window focused. Stopping before recognition finishes
cancels the spoken key. Restart the session after changing the phrase.

## Manual Enter and History

With Continuous input off, these controls work in Mic, Lab and the browser. Focus the
intended PC field before using them. The circular return arrow presses **Enter**
once between takes. As recording starts, the arrow fades and its circle
slides into **Stop & transcribe**. The entire row stops recording immediately,
even during the transition. With reduced motion it switches directly. Enter returns when the mic stops and is disabled while the PC
processes speech. Finish as many takes as you need, wait for
the last text to appear, then tap Enter. Nothing sends Enter automatically.
The PC declines Enter while processing, when Murmur itself has focus or when
a modifier is held. Check the focused field if a tap is unconfirmed.

To browse recent transcripts, enable **Share transcription history**
in Devices before connecting or creating a browser QR
code. This applies to the next manual connection. To change access for
a connected device, choose **Disconnect** on its row, set the sharing
option and reconnect. Re-enable Auto-reconnect if desired.
The command-line equivalent for a paired device is
`--connect-phone PAIRED_ADDRESS --share-phone-history`. Sharing ends on disconnect.

While idle, open the paragraph icon beside Devices. Each transcript takes
one line. Longer previews end in an ellipsis. Scroll to load older entries.

- Tap once to paste the complete transcript into the focused PC app. This
  replaces the Windows clipboard, just like ordinary dictation.
- Tap the circular return arrow at the bottom right to press Enter on your
  PC without leaving History. It stays in reach as you scroll or read an
  entry. Android leaves at least 28 dp above the navigation bar.
  If you tap immediately after selecting a transcript, Enter waits
  up to 1.5 seconds for the PC to confirm the paste. Closing History,
  losing focus or a failed paste cancels that pending Enter.
- Double-tap to read the full transcript without pasting. You can also
  long-press on Android or press Right Arrow on a focused browser entry.
  Go back to return to the same place in the list.

A brief wait lets the second tap cancel the paste. The PC resolves each entry ID
against retained history and rejects expired or changed entries. Reading long
entries fetches successive chunks. Pasting always uses the complete PC copy.
A successful command confirms dispatch, not acceptance by the target app.

## Trying Murmur Lab

Install the Lab APK alongside Murmur Mic. Its history icon opens a separate
view. Choose **Preview sample history** while disconnected for an offline tour.
The preview uses examples built into the app.

1. If this phone is connected in Mic, click **Disconnect** on its row.
   Select your PC in Lab and tap **Connect**.
2. On the PC choose **Devices → More options → Open Lab**. Choose **Connect and share** beside the paired phone.
3. Open History on the phone. Double-tap an entry to read it and any saved
   Promptify drafts. Scroll the list to fetch earlier entries. Long entries may
   load in several parts. Very long saved prompts may be shortened and are marked.
4. **Open Promptify on PC** selects the entry on the desktop. Starting a new
   draft still takes a separate action on the PC.
5. To return, disconnect the Lab row, connect in Murmur Mic, then
   click the phone in **Devices** on the PC.

Lab uses a separate Bluetooth service ending in `45f2` and an explicit Lab
handshake. Lab shares history on connection and is the only client with
access to saved prompts and the Open Promptify action. The PC applies retention
before responding. The phone keeps the list in memory and hides real entries
when leaving History.

## Browser setup

Use this optional preview on a trusted local network that allows connections
between the devices. No account or public server is required. On this PC,
open **Devices → More options → Set up Wi-Fi**.
Select the PC address reachable from the phone. Avoid virtual adapter addresses.

1. Choose **Save public certificate**. Transfer only the exported .cer through
   a trusted channel. Compare its SHA-256 fingerprint with the PC before granting
   trust. Never share private.pem or install a certificate from a stranger.
2. On iPhone or iPad, install the downloaded profile in Settings, then follow
   [Apple’s certificate trust steps](https://support.apple.com/102390) for this
   exact Murmur Mic certificate. This grants device-wide trust to that issuer.
   Its signing key is discarded at creation. Remove the profile under General →
   VPN & Device Management when done. The certificate lasts 89 days. A new PC
   address or renewal needs a fresh export. Other browsers also require a trusted
   HTTPS connection and microphone support.
3. Choose **Create one-time QR code**, scan privately and open in Safari or
   another compatible browser. The invitation lasts five minutes and admits
   one device. If Windows prompts, allow only on a trusted private network.
   No firewall or trust settings are changed by Murmur. If the page cannot load,
   check the address, firewall and Wi-Fi client isolation. Never ignore a
   certificate warning.
4. Tap **Connect**. Recording can now be requested from either
   device. Allow mic access when prompted. Keep this tab visible and the device
   awake. The browser chooses its input, so disconnect headsets to prefer the
   integrated mic. Hiding the page during recording cancels that take.
   Create a new QR code for each additional browser or to reconnect.
   **Disconnect** closes one session. **Use PC microphone** ends them all.

The selected interface listens on a random TLS port only on request. A random
token is sent in the URL fragment and presented through the secure WebSocket.
Only matching origin and token are accepted. The listener closes on connection,
expiry or cancellation. The browser sends 16 kHz mono PCM through the same
framing and capture controls as Android. Its Web Audio processing runs in the
foreground. Browser audio is a preview, with no native iOS Bluetooth app.

## Bluetooth transport

The regular app advertises one secure RFCOMM service UUID
`c8a8b041-48ae-45bf-bd8b-7fd5e0e045f1`. The PC connects by service UUID and a
selected paired address. Both sides require OS pairing; the PC additionally
requires authenticated, encrypted RFCOMM and the phone rejects other peers.
The Android app uses no TCP, automatic Wi-Fi fallback or Internet permission.

Frames: four-byte unsigned big-endian length including a one-byte type, then
payload. Maximum length65536; type1 = UTF-8 JSON object with `op`, type2 =
16-byte UUID followed by mono signed little-endian16-bit PCM at16000Hz.
Each recording receives a fresh UUID; stale audio, end markers and callbacks
from previous sessions/connections cannot become the next take. Audio is sent
in320-sample packets with bounded transport buffers. Both peers cap a take
at30minutes. Murmur's existing committed-audio release keeps streaming storage
bounded; nonstreaming takes can retain up to roughly115MiB of float PCM.

The PC pings every3seconds. Socket I/O timeouts and phone watchdog prevent a
silent link from leaving capture running. Desktop stop drains through the
phone's ended marker off the keyboard-hook thread; new capture is blocked until
that drain completes. Discard drains but does not finalize the transcription.
Start sends and readiness waits also run outside capture control, so releasing
Ctrl+Win before the phone answers cannot block the keyboard hook. Initial phone
capture stays orange until its readiness response. Setup changes acquire capture
control without blocking Tk; reconnecting an already-selected phone retains a
take started just before the setup panel refreshes.
No microphone audio is persisted by the companion itself.

`SOCKADDR_BTH` is packed to30bytes as required by Microsoft's `ws2bth.h`.
The Devices pane queries the Windows Bluetooth cache first and then runs a
short inquiry in a worker. Nearby means connected to Bluetooth or seen in the
last 30 seconds. Only authenticated devices offer Connect. Pairing stays under
Windows control. A phone outside discovery mode may appear only after pairing.
The CLI still checks the authenticated list without running an inquiry.

## Build and verification

On an inactive Windows desktop, run `python tests/test_phone_discovery.py`
and `python tests/test_phone_window.py` (optionally pass a PNG path). Check
Ctrl+5, a failed connection followed by a retry, Lab sharing, switch back to
local capture, QR cancellation, and narrowing and reopening the pane. The
window harness uses simulated phones and a real loopback QR listener.
Use `python tests/test_ui_rules.py` and `python tests/test_window.py` for the
shared control outlines, key bindings and settings layout.
The Devices test also checks a cancelled lookup, a removed pairing and
backoff. Run `python tests/test_phone_input.py` to check startup and loss
recovery against two local socket peers using the real protocol and timer.

Check the Android meter with JDK 17 from the `android` folder. This exercises
attack, a stationary tone, a pitch change, silence and unchanged PCM.

```powershell
javac -d build/checks app/src/main/java/io/github/blueraddish/murmurmic/VoiceBands.java checks/VoiceBandsCheck.java
java -cp build/checks io.github.blueraddish.murmurmic.VoiceBandsCheck
javac -d build/checks app/src/main/java/io/github/blueraddish/murmurmic/FinishMotion.java checks/FinishMotionCheck.java
java -cp build/checks io.github.blueraddish.murmurmic.FinishMotionCheck
javac -d build/checks app/src/main/java/io/github/blueraddish/murmurmic/Glow.java checks/GlowCheck.java
java -cp build/checks io.github.blueraddish.murmurmic.GlowCheck
```

For visual acceptance, change both colors and toggle haze on a connected PC.
Check the idle, recording and transcribing states. Speak in short bursts and
pause. Look for distinct peaks rising and falling at fixed positions, then a
quiet baseline. Stop a take, check that processing and completion are distinct,
then start a fresh take during the fade. Verify that the timer is centered
between the header and controls and that the button stays in reach. Check
that disabling haze clears the center glow. Toggle the theme twice during
one take and verify the timer and audio continue without restarting. Check
the picker and Lab history in light mode. Repeat with reduced motion and
on a narrow browser viewport.

Run `python tests/test_phone_library.py` for sharing, Lab isolation, long
transcript paging, full paste and retention checks. Use a scratch PC field
for manual checks. Tap Enter once, then record and verify that Stop fills the
combined width of both buttons. Tap where Enter was. The take should stop
without an extra Enter. Verify that Enter works again after processing.
In History, check that long entries show an ellipsis and more load as
you scroll. Double-tap an entry, scroll the full text, then go back. Check
that the position is preserved and nothing pasted. Tap once for a single
paste of the complete transcript. Verify that the bottom-right arrow sends
one Enter and keeps the list open. Repeat with an immediate tap on Enter
after a preview, then with a rejected paste. Only the successful paste
should be followed by Enter. Disconnect and confirm that an unshared link
keeps history hidden.
Run `python tests/test_phone_input.py` for the audio path. Existing checks in
`python tests/test_murmur.py`, `tests/test_chord_delay.py`,
`tests/test_plugins.py`, `tests/test_hub_integration.py`, `tests/test_window.py`
and `tests/test_ui_rules.py` preserve the consuming behavior. `build.ps1`
builds the frozen application and installer in this worktree only.
`python tests/test_phone_window.py` covers the shared capture-lock boundary and
the reconnect/first-Record race. Run UI checks on an inactive Windows desktop to
preserve foreground focus; `test.sh` includes both new regression routes.

For the browser route install requirements.txt and the Playwright test package,
then run `python -m playwright install chromium webkit` and
`python tests/test_phone_web.py`. The test validates the certificate with a
local TLS client, rejects incorrect credentials, and uses an oscillator as the
browser media source with test-only certificate exceptions. Windows Playwright
WebKit lacks Web Audio and mediaDevices, so its check covers layout and explicit
unsupported feedback only. A physical iPhone test must verify profile trust,
pairing, permission, audio, Stop, disconnect and microphone release.

Android: `android/gradlew.bat --no-daemon --offline assembleDebug assembleLab` with the
existing Android SDK36, Java17 and Gradle8.14.3 / Android Gradle Plugin8.13.0.
The app has no downloaded runtime dependencies. Minimum API29, target35.
APK: `android/app/build/outputs/apk/debug/app-debug.apk`.

`assembleDebugAndroidTest` builds the custom `LinkChecks` instrumentation runner.
On an owned Android emulator with host audio disabled, grant the app permissions
and run `adb -s emulator-SERIAL shell am instrument -w
io.github.blueraddish.murmurmic.test/io.github.blueraddish.murmurmic.LinkChecks`.
The runner rejects physical devices. It exercises the real foreground service,
secure listener creation, an emulated AudioRecord capture through the actual Java
framer, stop/release and late notification/tap cleanup. Its in-process audio
fixture does not establish a Bluetooth radio connection. A successful runner must
return `passed=true`, not merely an ADB exit code of zero.

Automated stream fixtures validate framing, tail draining, stale IDs, rapid
start/stop, disconnect recovery and lease cleanup. Two-device fixtures check
recording ownership, history isolation, startup recovery and independent
retries. They are stream-level
substitutes for Bluetooth. Actual native RFCOMM socket creation and paired-device
enumeration can run on this PC. Android emulator UI checks cannot establish a
real phone's Bluetooth, microphone route or screen-off reliability. Those require
the physical phone, OS pairing and a cooperative spoken sentence.

Physical acceptance: after install, grant requested permissions, pair, choose
the PC and connect. In a scratch PC text field, record one sentence, stop and
confirm exact text. Repeat using Ctrl+Win, then a phone-button take. Turn off
the phone link mid-take: microphone must stop and no final tail may be pasted.
Reconnect, record again and check a screen-off take. Check that local capture
still works after choosing Use PC microphone. Report every unperformed step.

Sources: [Android RFCOMM](https://developer.android.com/develop/connectivity/bluetooth/connect-bluetooth-devices),
[Android foreground service types](https://developer.android.com/develop/background-work/services/fgs/service-types),
[Windows connect by service UUID](https://learn.microsoft.com/en-us/windows/win32/bluetooth/bluetooth-and-connect),
[Windows Bluetooth socket options](https://learn.microsoft.com/en-us/windows/win32/bluetooth/bluetooth-and-socket-options).
