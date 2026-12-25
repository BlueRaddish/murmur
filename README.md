<p align="center"><img src="assets/lockup.svg" alt="murmur" height="56"></p>

<p align="center">Hold <b>Ctrl+Win</b>, talk, let go.<br>What you said gets typed into whatever window has focus.</p>

<p align="center"><img src="docs/overlay.png" alt="the murmur bar at rest, listening, and transcribing" width="200"></p>

**Local dictation by default.** [faster-whisper](https://github.com/SYSTRAN/faster-whisper) runs
on your own CPU; dictation audio stays on the machine. And **no language model "cleans up"
your words** - `rebase`, `tmux`, `GDScript` come out as you said them. A `vocab.txt` of
your own terms is handed to Whisper as a prompt so it prefers those spellings.

## Shared Promptify engine

[Prompting](https://github.com/BlueRaddish/prompting) owns the rubric, provider
adapters, login flows, context lookup, and their tests. Source builds require
access to that private repository. Keep both checkouts on `main` in sibling
folders named `murmur` and `prompting`. The editable dependency picks up changes
on restart. To adopt a reviewed upstream update, run
`git -C ../prompting pull --ff-only`, then `python tests/test_prompting_integration.py`.
Run the three package tests and the desktop UI checks in test.sh before
rebuilding the Windows app with build.ps1. The packaged app embeds the code
and rubric at build time. It runs without access to the private repo.

## External connections

The Android **Murmur Mic** companion sends its built-in microphone audio to
Murmur over paired, encrypted Bluetooth. Transcription still runs on the PC.
Pair the devices, choose the PC in the phone app and enable its link, then open
**Devices** (Ctrl+5) on the PC. In **External connections → Companion app**,
click the paired phone to connect. The tray’s **External connections** shortcut
opens this same view. Find browser Wi-Fi, Lab and pairing under **More options**.
Connect additional phones in the same list. Record on any connected device,
one take at a time. **Use mic** selects a phone for Ctrl+Win gestures.
**Disconnect** removes one link. **Use PC microphone** closes all links.

Turn on **Auto-reconnect** for each Bluetooth Mic phone you want back after
a dropped link or desktop restart. Each retries independently. Automatic
connections keep history private. Lab and browser sessions connect manually.

Tap the return arrow to send Enter to the focused PC app between takes.
For ordinary recordings, **Stop & transcribe** fills the entire control row.
For longer sessions, turn on [Continuous input](docs/phone-microphone.md#continuous-input)
above Record. Pause for about 1.5 seconds to paste a passage and keep listening.
Enter stays beside Stop. The active phone supplies its listening settings
even when you double-tap Ctrl+Win to start on Windows. Use the sliders
on the phone to enable **Voice Enter** or change the phrase. Pause, say
**green radish** on its own, then pause again. **Settings → Listening**
shows which phone is in control. Your PC settings return when you disconnect.

Enable **Share transcription history** before connecting
to browse previous takes. Tap once to paste or double-tap to read.

The optional [Murmur Lab](docs/phone-microphone.md#trying-murmur-lab) APK
adds saved drafts and a shortcut to Promptify. Try the offline sample
before choosing whether to share history over Bluetooth.

See [Phone microphone](docs/phone-microphone.md) for builds and verification.
For iPhone, iPad and other browsers, choose **iPhone, iPad or other browser
over Wi-Fi** in the same panel. Follow the [HTTPS setup](docs/phone-microphone.md#browser-setup)
before scanning a one-time QR code. Keep the page open while recording.
The Android Bluetooth path was exercised on a Galaxy S10 5G. The browser path
has Chromium audio checks. Physical Apple-device acceptance is pending.

## Why not the others

| | murmur | Win+H voice typing | cloud AI dictation (Wispr Flow etc.) | raw Whisper (CLI / whisper.cpp) |
|---|---|---|---|---|
| Where your audio goes | this machine, then discarded | Microsoft's speech service | their servers | this machine |
| Rewrites your words | never | punctuation only | an LLM restyles them - that's the product | never |
| Your own terms | `vocab.txt`, per-spelling | no | varies, cloud-side | roll your own prompt |
| Types into the focused app | yes, streaming while you talk | yes | yes | no - file in, text out |
| Transcript history | 7 days, a local file you own | no | their account | no |
| Price | free | free | subscription | free |

Whisper itself is the right engine - murmur is the missing desktop half: the global hotkey,
the streaming that commits text while you are still talking, the vocab wiring, the typing into
whatever has focus, and a history file for the paste that went missing. If you want your
sentences reworded on the way through, murmur is the wrong tool on purpose.

The trade: Windows only, CPU-sized models (a sentence in ~1-2 s on a laptop), and English-tuned
models by default (multilingual ones are a Settings switch away).

## Local dictation and optional cloud features

Version 1.0.1 reduces numeric-library allocations and bounds unused UI images.
The model stays ready; model, accuracy and streaming settings are unchanged.
See [memory diagnostics](docs/memory.md) and the
[resource measurements and checks](docs/resources.md). For an offline,
content-free memory breakdown, run
`murmur.exe --diagnose-memory C:\temp\murmur-memory.json`; this opens no microphone
or UI and does not claim the running app's instance. Figures are committed memory,
which is different from the current physical working set.

Cloud dictation tools stream your microphone to a server and hand the transcript to an LLM
before it reaches you. Ordinary murmur dictation runs without a server:

- **Audio** is recorded into memory, transcribed by Whisper on this computer, and discarded.
  No account, no API key, no telemetry.
- **Network** is used exactly once: the first run downloads the model (~150 MB) from Hugging
  Face. After that ordinary dictation checks the local copy first and needs no network - it works
  with Wi-Fi off.
- **Text** goes to your clipboard and, if you keep history on, to
  `%APPDATA%\murmur\history.jsonl` - a plain file you can read, prune (Settings > retention,
  0 keeps nothing) or delete. The log next to it (`murmur.log`) records timings and word
  counts, never the words.
- **Nothing rewrites you.** What Whisper hears is what gets typed, technical terms included.
- **Promptify, opt-in:** the Promptify button (below) sends *that one dictation* to an LLM
  you choose, on your own login, and only when you press it. The transcript itself is never
  changed. **Update prompt** sends the follow-up described below.
- **RaddishHub input, optional plugin:** murmur can send assistant commands to the Hub running
  on this computer without typing or changing your clipboard. Hub owns the assistant, voice
  replies, model settings and command receipts. Its local mode uses murmur's Whisper input;
  its optional realtime mode streams audio to OpenAI with a separate billed API key.

## Install

Grab `murmur-setup.exe` from the [Releases](https://github.com/BlueRaddish/murmur/releases)
page. Per-user install, no admin; tick "Start murmur when I sign in". It lives in the tray.

Or from source:

```
git clone https://github.com/BlueRaddish/prompting.git ../prompting  # once, private access required
python -m pip install -r requirements.txt
python murmur.py
```

### The first five minutes

1. Start murmur - a tiny glass stick appears at the bottom of the screen and pulses while the
   model downloads (English only · Balanced, ~150 MB, first run only).
2. Click into any text field, hold **Ctrl+Win**, wait for the brief orange glow to change
   to the recording colour, say a sentence, let go. It types.
3. Thinking out loud? **Double-tap Ctrl+Win** and it keeps recording until you press again.
4. **Triple-tap Ctrl+Win** to open the murmur window when Hub input is disabled: everything
   you dictated in the last 7 days, ready to copy back. With Hub input enabled, triple-tap
   starts or stops Hub voice; the tray's Open murmur action always opens the window.
5. Whisper mangles a project term? Tray icon > **Edit vocab.txt**, add the spelling, restart.
6. Optional: in the window's **Promptify** section, connect an engine and turn any rambling
   take into a clean prompt for Claude.

## Use

| Action | What happens |
|---|---|
| Hold Ctrl+Win, speak, release | text is typed where the cursor is |
| Double-tap Ctrl+Win | **persistent mode**: keeps recording until you press Ctrl+Win again |
| Triple-tap Ctrl+Win | opens the window; with Hub input enabled, starts/stops Hub voice |
| Trigger key (opt-in) | one key: double-tap to start or stop a recording; triple-tap follows the same window/Hub action as Ctrl+Win |
| Tray icon right-click | start/stop, edit vocab, open log, quit |

(Ctrl+Cmd on a Mac keyboard.) The glass stick glows orange for 300 ms before opening
the mic. Release early or add another shortcut key, such as Arrow, to cancel.
See [Bluetooth playback and recording](docs/bluetooth.md) for the delay, gestures
and simultaneous earbud input/output limits.

The glass stick is near-invisible at rest. While you talk it
turns red and becomes a live spectrum of your voice, in one of three glass styles (Settings >
Appearance > Waveform): a ribbon whose thickness and line follow the voice, an equaliser of
separate glass pills that grow out of the stick, or liquid glass that merges and throws off
droplets. It auto-scales to your mic and settles back into the stick when you stop. Colours, opacity and haze are yours:
Settings has an accent colour (recording) and a transcribing colour with preset swatches, an
opacity slider and a haze toggle; every change applies as you make it. An orange-to-yellow
pulse runs along it while transcribing. If the bar stays flat while you talk, it is
listening to the wrong input: pick the microphone in Settings.

**Latency.** Transcription runs while you are still talking: every 6 s or so of new speech
is decoded in the background and everything up to the last segment boundary Whisper itself
found is committed; that last segment is decoded again with the next window. Cuts happen only
where Whisper ends a segment with the continuation in view - the same boundaries a whole-take
transcription produces - never at a silence detector's idea of a pause (that was tried and
turned a dictation into fragments).
On release only the window in flight and the tail are left, so a two-minute dictation lands
in seconds instead of half a minute. Each Whisper call costs about the same (~1 s on an idle
CPU, 4-5 s on a busy one) whether it gets 3 s or 15 s of audio, which is why windows are
medium-sized and never word-sized. While it works murmur raises its own process priority a
notch, which on a busy machine halves the time. `beam_size` in `config.json` is 5 (Whisper's
classic); 1 is greedy and 1.6x faster. Decoding is one deterministic pass: Whisper's retry
ladder (re-decoding at rising temperatures whenever confidence dips) is off, because on an
ordinary sentence it cost 20 s and kept a random sample. `"streaming": false` in
`config.json` transcribes each take whole at release instead.
If Murmur often misses technical terms, try **English only · Most accurate**
under **Settings → Listening → Transcription model**. It takes longer than
the default **English only · Balanced**. Restart Murmur after switching.

## RaddishHub input plugin

Install or start [RaddishHub](../raddishhub/README.md), then open murmur from the tray and choose
**Plugins** (Ctrl+4). Turn on **Enable input** and use **Connect**. Connect can start the
installed Hub in the background. **Open Hub settings** takes you to the assistant's voice mode,
models, reasoning, voice and credentials; these settings are owned by Hub.

**Start Hub voice**, the tray action, or triple-tap Ctrl+Win/your bound recording key toggles
the selected Hub voice mode:

- **Local:** hold the recording key or double-tap for a longer command. Whisper transcribes
  on this computer and sends the command to Hub. It never reaches your clipboard, focused app
  or murmur's dictation history. Hub speaks the result and keeps its command receipt.
- **Realtime:** Hub owns the microphone and audio conversation. Murmur's recording controls
  wait until realtime voice stops. Use headphones when interrupting replies.

**Record command** is also available for a local command without starting continuous voice;
press **Send command** when finished. When Hub voice is off, the usual recording hotkeys keep
their dictation behavior. **Start when murmur opens** is optional and starts Hub's selected mode.

**Stop Hub voice** or disabling this input ends Hub voice. Closing or quitting murmur
disconnects the input and leaves Hub running independently; use Hub itself to stop it later.
Normal dictation and Hub realtime capture share a microphone lease, including when Hub starts
from its own dashboard. An enabled chord stop waits through the 0.4-second tap window so a
triple-tap can switch modes without pasting the old recording.

Connection failures remain visible. Unsent commands are encrypted for your Windows account
under `%APPDATA%\murmur\plugins\raddishhub\pending.dpapi`; **Retry commands** reuses the same
command IDs so a lost reply cannot execute an action twice. Failed delivery never falls back
to typing. No audio recording is written to disk by this adapter.

Murmur no longer installs or runs a realtime provider. Hub handles the optional voice dependency
and API key. On migration, Hub imports supported old murmur voice choices and the encrypted
credential once, preserving the originals for rollback and retaining existing Hub settings.
Existing ChatGPT/Codex sign-in does not supply Realtime API access. Hub's realtime usage is
billed separately; ordinary murmur dictation remains local and needs no API key.

## The window

Triple-tap the chord when Hub input is disabled, or use Open murmur from the tray.

**History** - everything transcribed in the last 7 days: copy it back if a paste went missing
or you overwrote the clipboard, **edit** it when Whisper misheard a word (the fix is what
Promptify then works from), delete one (undo offered) or clear all. The retention window is
adjustable in Settings (0 keeps nothing). Stored in `%APPDATA%\murmur\history.jsonl`, local
only.

<picture>
<source media="(prefers-color-scheme: dark)" srcset="docs/history-dark.png">
<img src="docs/history-light.png" alt="History: the dictation list with copy, Promptify and delete">
</picture>

**Promptify** - open the Promptify section (or press Promptify / Ctrl+D on a History entry)
to turn a rambling take into a prompt for Claude: the goal first, in your words, your terms
and decisions kept verbatim, musings kept as open points, and at most three questions about
the things only you can answer (scope, which repo, how many, what "done" looks like). Select
**Record reply**, answer the questions in one take in any order, then select **Stop recording**.
Murmur transcribes locally into a single editable field. You can type there, too. Esc
discards the current recording. **Update prompt** sends the original dictation, previous
draft, questions, reviewed reply and any attached context to the selected engine.
Unanswered details stay open. **Copy prompt** copies the result for Claude Code or claude.ai
(the toggle changes how references to "the repo" are handled). The draft stays on the entry. One take is one
prompt; if you'd rather have unrelated asks in a single take come out as separate prompts,
turn on Split into prompts in Promptify > Engines.

<picture>
<source media="(prefers-color-scheme: dark)" srcset="docs/promptify-dark.png">
<img src="docs/promptify-light.png" alt="Promptify: a dictation on the left, the drafted prompt on the right">
</picture>

The engine that writes the prompt signs in on its own, in your browser - Promptify >
Engines > Connect: Claude Code (your claude.ai subscription), Codex (your ChatGPT plan),
Gemini CLI (your Google account) or OpenRouter (one sign-in that reaches Claude, GPT and
Gemini models, free ones included). murmur keeps no keys: the three CLIs hold their own
logins and murmur only runs the binary you signed into; the OpenRouter key its connect flow
hands back is the one thing stored, in `%APPDATA%\murmur`. Nothing runs until you press the
button, and the first press says where the words go.

**Promptify + your Obsidian vault.** Turn the vault on in Promptify > Engines and murmur
looks a dictation's referents up in your own notes before drafting: say "like how we set up
second-brain" and the engine gets a short excerpt from that note instead of asking you where
it lives. Matching is by note names against your spoken words, all local, from a small cached
index of names, tags and first lines (the vault itself is never read while you wait); the
excerpts travel only with that one dictation, only to the engine you chose, and
the draft lists which notes were used (click one to open it in Obsidian). Private-looking
folders (journal, diary, private, people) are never indexed, and you can exclude more. Off
by default.

**Settings** - Appearance (light or dark or follow Windows, and the waveform: a glass ribbon,
a glass equaliser or liquid glass), model, microphone, colours, retention, the trigger key;
changes apply as you make them.

<picture>
<source media="(prefers-color-scheme: dark)" srcset="docs/settings-dark.png">
<img src="docs/settings-light.png" alt="Settings: appearance, colours, trigger key, microphone">
</picture>

**Extra trigger key.** Settings > Trigger key > Change... binds any single key - a wired
headset's inline button, a media key, F13 on a macro pad. Double-tap it to start a recording
and again to stop; triple-tap opens the window or toggles enabled Hub voice. Outside realtime
voice, a single tap is sent back out as the key itself
(0.4 s late, while murmur waits to see if a second tap follows), so a headset's Play/Pause keeps
playing and pausing; during a recording a single tap stops it. A key that can really be held
(a keyboard key) also records while held - a headset button can't, Windows reports it as an
instant press however long you hold it. Double- and
triple-taps never reach other apps, and the key is never turned into a Ctrl+Win
keystroke, so nothing extra reaches the app you're typing into. Different headsets send
different codes; the capture records whatever yours sends (the log shows the code).

## Options

Settings in the app window (changes apply at once; model, microphone and language after a
restart), or `%APPDATA%\murmur\config.json`; command-line flags override for one run.

```
--model tiny.en|base.en|small.en|tiny|base|small     default base.en
--device cpu|cuda                                     cuda needs an NVIDIA GPU + CUDA libs
--language en|ko|...                                  default: en for *.en models, else auto
--mic 2  or  --mic "Headset"                          pick an input; see --list-devices
--trigger-vk 0xB3                                     key code bound as the trigger key (0xB3 = Play/Pause)
--console                                             no tray/pill, log to the terminal
```

Use **English only** if you dictate in English. Choose **Multilingual** for other
languages and leave Language blank for automatic detection. The command line
and config file use the IDs below.

| Settings choice | Good for | English only | Multilingual |
| --- | --- | --- | --- |
| Fastest | Quick drafts when you can correct mistakes | `tiny.en` | `tiny` |
| Balanced | Everyday dictation at a moderate speed | `base.en` (default) | `base` |
| Most accurate | Names and technical terms when you can wait longer | `small.en` | `small` |

The largest model is about 480 MB. Results vary with your voice and hardware.

## vocab.txt

`%APPDATA%\murmur\vocab.txt` (tray menu > Edit vocab.txt). One term or comma-separated
group per line, `#` for comments. Add whatever Whisper keeps mangling. Too long a list
dilutes itself; a few dozen terms is the sweet spot. Restart murmur after editing.

## Build

```
pip install -r requirements.txt pyinstaller
winget install JRSoftware.InnoSetup      # optional, for the installer
.\build.ps1                              # dist\murmur\murmur.exe and dist\murmur-setup.exe
```

## How it works

`pynput` listens for the chord globally. While held, `sounddevice` records the mic at
16 kHz and a background thread keeps transcribing with faster-whisper (int8 on CPU): once 6 s
of new audio have piled up a window (up to 30 s) is decoded, every segment but the last is
committed and the pointer moves to where that last segment starts. On release the remaining
tail is transcribed, the committed text is joined in front, the whole thing is placed on the
clipboard and Ctrl+V is sent; the text stays on the clipboard afterwards. An assistant take
instead uses its captured transcript sink to send to authenticated loopback Hub, with no paste.
The model is loaded
from the local cache without asking Hugging Face first, and CTranslate2's OpenMP threads are
told not to spin-wait (`KMP_BLOCKTIME=0`), which matters on a busy CPU. `overlay.py` renders
the stick with PIL into a per-pixel-alpha layered window (crisp at any DPI, click-through);
`window.py` is the tkinter history/settings window; the tray icon is pystray.

## Test

```
python tests/test_murmur.py
python tests/test_plugins.py
python tests/test_plugins_ui.py
python tests/test_hub_integration.py
```

Drives the hold/double-tap/triple-tap/trigger-key state machine with fake key events, then
synthesizes a sentence with Windows TTS and checks Whisper gets the technical words back.
`tests/test_window.py` drives the window, `tests/test_brand.py` pins the mark to Chrome's
raster of the SVG, and `tests/test_promptify.py` runs the engine layer against fake CLIs
(envelopes, JSONL, auth errors, timeout, cancel) - no login or external network needed.
The plugin checks cover authenticated loopback, transcript-only delivery, encrypted retry,
cross-process capture ownership and real Tk recovery. The integration check uses the adjacent
RaddishHub source tree, an isolated Hub store, fake capture and silent speech; an alternate Hub
source path may be passed as its argument. `./test.sh` runs them all. Actual user speech and
live cloud voice need separate checks.

---

<p align="center"><img src="assets/icon.svg" alt="" height="28"><br><sub>murmur is one
person's tool, made public. If it types for you, a star is how the next person finds it.</sub></p>
