# rtc-audio-term

Talk to Claude Code from a browser (for example a phone) as if in a conversation.
The rtc-audio page plays Linux sound and sends the browser's microphone to Linux; this example adds a
**tmux terminal** (the Claude Code pane) under the button, so you can hear, speak and watch in one page.

```
phone / browser  ──mic──▶  RTC-Mic      ──▶  Claude Code voice (tap) ──▶ claude-voice-tap auto-sends
     ▲   page: button + terminal (xterm.js /tty/)                                │
     └──speaker──  RTC-Speaker  ◀── mpv ◀── Stop hook (tts-on-stop.sh) reads the answer ◀┘
                                                 └─▶ then starts recording again (loop)
```

It imports rtc-audio's `server.py` (`make_app`, `run`, `PAGE`), adds a terminal panel to the page,
and serves its own terminal at `/tty/`: [xterm.js](https://github.com/xtermjs/xterm.js) in the page, and a
WebSocket (`/tty/ws`) that runs `tmux attach -t <target>` in a pty for each browser.

## Requirements

- Linux with PipeWire/PulseAudio, `tmux`, `uv`, `jq`, `mpv`
- Internet once: the first start downloads pinned xterm.js files from the npm registry into `vendor/`
- rtc-audio itself (`rtc-audio` on PATH)
- Claude Code, run **inside tmux**
- A Nerd Font on the Linux machine (for the status line icons, see below)

The voice loop uses the small scripts in [`claude/`](claude/):

| File | Role |
|---|---|
| `claude/claude-voice-tap` | Sends Space to the Claude pane to start/stop voice input; auto-sends after a quiet pause |
| `claude/tts-on-stop.sh` | Stop hook: speaks a short version of the answer, then starts recording again |
| `claude/edge_speak.py` | Text → speech (edge-tts, streamed mp3), run with `uv run --script` |
| `claude/statusline.sh` | Status line: the auto-send countdown circle and the model name |

## Setup

### 1. https for the microphone (one time)

Browsers allow the microphone only on https.

```bash
rtc-audio cert
```

On the phone, open `http://<ip>:8790/ca.crt`, install the profile and trust it
(iOS: Settings → General → VPN & Device Management, then General → About → Certificate Trust Settings).
Then use `https://<ip>:8791`. If the IP changes, run `rtc-audio cert -f` and install the new CA again.

### 2. Start the page with the terminal

Run this **in the tmux pane you want to see** (usually the Claude Code pane):

```bash
./rtc-audio-term start
```

Open `https://<ip>:8791` on the phone and tap the circle once.

### 3. Route Linux sound and mic through the browser

```bash
rtc-audio all     # default output → RTC-Speaker, default input → RTC-Mic
rtc-audio local   # undo
```

Claude Code's voice input records from the default input, and the TTS player (`mpv`) plays to the default output.
If `mpv` still plays elsewhere, see "Things that go wrong" in rtc-audio's `SKILL.md`.

### 4. Claude Code settings (`~/.claude/settings.json`)

Replace `/path/to/rtc-audio` with where you cloned this repository.

```json
{
  "voice": { "enabled": true, "mode": "tap" },
  "statusLine": { "type": "command", "command": "/path/to/rtc-audio/examples/rtc-audio-term/claude/statusline.sh", "refreshInterval": 1 },
  "hooks": {
    "Stop": [
      { "hooks": [ { "type": "command", "command": "/path/to/rtc-audio/examples/rtc-audio-term/claude/tts-on-stop.sh" } ] }
    ],
    "UserPromptSubmit": [
      { "hooks": [ { "type": "command", "command": "/path/to/rtc-audio/examples/rtc-audio-term/claude/claude-voice-tap done" } ] }
    ]
  }
}
```

| Piece | What it does |
|---|---|
| `voice` tap mode | Space on an empty input starts recording; Space again stops and sends. |
| Stop hook `tts-on-stop.sh` | Rewrites the last answer as 2–3 spoken sentences with `claude -p --model haiku`, plays them with `mpv`, then runs `claude-voice-tap on $TMUX_PANE` so recording starts again. A newer answer cuts off the one being read. |
| UserPromptSubmit `claude-voice-tap done` | Stops the auto-send watcher once a prompt is sent. |
| `statusline.sh` | Shows the auto-send countdown: a circle that fills while the dictated text stays unchanged. |

Switches for the Stop hook:

```bash
touch ~/.claude/tts-off           # don't speak
touch ~/.claude/tts-no-autotap    # speak, but don't start recording again
EDGE_VOICE=ko-KR-SunHiNeural      # edge-tts voice (set it in the environment Claude Code runs in)
```

Each answer costs one short `claude -p --model haiku` call. Log: `~/.cache/claude-tts-simple.log` (private to you).

Privacy: the answer text goes to Anthropic for the summary (`claude -p`), and the summary goes to Microsoft's
online speech service (edge-tts) to be spoken. Don't use the hook if your answers must not leave the machine.

## claude-voice-tap

Sends Space to a Claude pane, regardless of focus. It reads the screen: Claude Code shows `● REC`
two lines above the input line (`❯`) while recording.

```bash
claude/claude-voice-tap %0       # Space in pane %0: start recording, or stop and send. Saves %0
claude/claude-voice-tap          # the same in the saved pane
claude/claude-voice-tap on %0    # make sure it is recording: Space only if it is not (never stops or sends)
claude/claude-voice-tap status   # recording / idle
claude/claude-voice-tap done     # stop the auto-send watcher
```

- After it starts recording, a watcher follows the input box. When the dictated text has not changed for
  3 s it presses Space (stop and send). Change with `CLAUDE_VOICE_AUTOSEND_MS=<ms>`; `0` turns it off.
- The countdown goes to `~/.cache/claude-voice-autosend` (`<pane> <ms of last change> <auto-send ms> <chars>`);
  `statusline.sh` reads it. The saved pane is in `~/.cache/claude-voice-pane`.
- If Claude Code's screen changes, fix the `UI_` patterns at the top of the script.
- It only ever sends Space, so use it with an empty input box (text you typed yourself is not sent by it).

## rtc-audio-term commands

```bash
./rtc-audio-term start                # attach the pane you run it in ($TMUX_PANE); the browser can type
./rtc-audio-term start 3              # attach tmux target 3 instead (session, window or pane)
./rtc-audio-term start --read-only    # view only
./rtc-audio-term status
./rtc-audio-term stop                 # back to the plain rtc-audio server (no terminal)
```

Reload the page after `start` or `stop`; both restart the server and drop the audio connection.
The terminal reconnects by itself after a restart.

When you tap the circle and the microphone connects, the server turns on Claude's voice input in the target pane
(`voice_tap.py` in the repo root, shared with the plain page and rtc-audio-phone). It checks `claude-voice-tap --dry-run` first:
not recording → Space, then it checks that recording really started and tries again (3 times at most); already recording → no key,
only the start chime; typed text in the input box (tapping would send it) → waits up to 30 s for it to clear.
The simple `claude/claude-voice-tap` here has no `--dry-run`, so this needs a script that prints `할 일: start|stop|send`.
Off: `RTC_AUDIO_TERM_VOICE_TAP=0`; another script: `RTC_AUDIO_TERM_VOICE_TAP=<path>`.

## Files, pictures and videos in the terminal

```bash
./imgcat photo.jpg                     # floating tmux pane, top right. Returns at once; the picture stays
./imgcat report.pdf --page 3           # one page, most of the window high. Run it again for another page
./imgcat plan.hwp                      # HWP, Word, Excel, PowerPoint, ODF: converted to PDF first, then like a PDF
./imgcat notes.md                      # text, code, archives, audio info: as text in a pager (mouse scrolls, q closes)
./imgcat photo.jpg 40 --left           # 40 lines high, top left. --time 10: for 10 seconds
./imgcat --close                       # or close the pane
./vidcat clip.mp4                      # a video (imgcat hands videos and animated GIFs to vidcat). Ctrl-C or close the pane to stop
./vidcat https://youtu.be/... --rows 24 --start 60
./webcat                               # the page that bsk (browser-skill) is on, live. --scope NAME, --every SEC, --left; stop: ./webcat --close
```

Text opens in an ordinary floating pane, so any terminal shows it. Pictures and videos go to
**every terminal attached to tmux that can draw them**: rtc-audio-term browsers (xterm.js), kitty and ghostty, also
over ssh. tmux tells them apart by `#{client_termtype}`. Terminals without a key press for an hour are left out (`--all` includes them,
`--browser` only browsers, `--to /dev/pts/N` picks one). With none attached they exit 3. They cannot tell which terminal the person is
looking at. The pane needs tmux 3.7 or later; it takes no keys, so Claude Code below it stays usable. `--split` makes a normal pane.

tmux only provides the empty pane. The picture goes straight to each terminal's tty with the Kitty graphics protocol (`termpic.py`):
PNG, or JPEG for browsers, which decode it by content. It is drawn in a pane of its own because pictures are tied to the text lines:
over a scrolling pane they scroll away. When a terminal switches to another tmux window the picture is removed there and drawn again
when it comes back. `imgcat --inline FILE` is the old way, in the text through tmux passthrough (`set -g allow-passthrough on`).

Converted PDFs stay in `~/.cache/rtc-audio-term` (readable only by you) for 30 days, named by the content of the file: the next page opens
at once, and a changed file is converted again. LibreOffice does office files, `rhwp` does HWP/HWPX.

vidcat: mpv plays the sound on this machine (RTC-Speaker after `rtc-audio all`; it does not travel over ssh) and is the clock.
Browsers get 12 JPEG frames a second (0.2-0.45 MB/s each), kitty and ghostty 8 PNG frames (about 1-3 MB/s each); a slow terminal
skips frames. On a slow ssh link this also slows down typing: leave that terminal out or lower `--fps`. mpv's own `--vo=kitty` sends
raw RGB, too much for a browser or ssh.

webcat: one screenshot a second, sent only when the page has changed. Pages whose address looks like login or payment are not captured;
the pane turns grey. Names and addresses on other pages do show. Browser commands take about twice as long meanwhile (0.2 to 0.4 s).

What does not work here (checked with tmux 3.8 and xterm.js 6.1.0-beta.340, addon-image 0.10.0-beta.335):

- **`kitten icat` from inside tmux**: in tmux it uses Unicode placeholders, which the xterm.js image addon does
  not support yet; the placeholders show as garbage. Use `imgcat`.
- **Sixel from inside tmux**: only if tmux was built with sixel (`tmux display -p '#{sixel_support}'` prints 1).

## The page

- **Mic level in the button**: the lighter fill is the RMS level (−60…0 dBFS, 50 ms attack / 300 ms release);
  the line above it is the sample peak, held 1.5 s then falling 20 dB/s, red above −1 dBFS.
  It measures what the browser sends (after echo cancellation, noise suppression and auto gain).
- **Terminal size**: the browser client is attached without `ignore-size`. With tmux `window-size latest` the window
  takes the browser's size while you use the browser, and the original terminal's size once you type there.
- **Nerd Font icons**: the server cuts the icon range out of a Nerd Font on this machine (`fc-match`, or
  `RTC_AUDIO_TERM_FONT=<file>`) and embeds it in the page with `unicode-range`, so only icons use it and the
  status line icons show on any device. The first start builds `nf-icons.woff2` (a few seconds).
- **xterm.js**: version-pinned in `rtc_audio_term.py` (`XTERM`). The beta builds are used for the image addon's
  Kitty support. Delete `vendor/` to download again after changing the versions.
- **One tmux client per browser**: closing the page closes its client. `--read-only` is enforced by the server
  (input from the page is dropped), not by tmux, so other programs can still send keys to the session.

## Korean input on iPhone / iPad (known issue, workaround)

On iOS and iPadOS, Korean typed into the terminal comes out as separate jamo (ㅎㅏㄴ instead of 한).
This is an xterm.js bug, not tmux or this server: the iOS Korean keyboard composes a syllable by replacing
the text it just typed (`insertReplacementText`), and xterm.js drops those replacements, so only the first
jamo reaches the terminal. See xterm.js issues [#6284](https://github.com/xtermjs/xterm.js/issues/6284)
and [#3836](https://github.com/xtermjs/xterm.js/issues/3836) (both open as of 2026-12-11).
Every browser on iOS/iPadOS uses WebKit, so switching browsers does not help.

Workaround for now: an **input line under the terminal**. At first only a keyboard button floats over the
terminal (bottom right); tap it to open the input line at the bottom, type Korean there (the phone's keyboard composes it normally), and press Enter:
the finished text goes into the terminal at once. The line stays open; tap the button again to close it.
Enter on an empty input line sends Enter to the terminal, so Enter twice submits. Remove the input line
once xterm.js fixes the bug.

## Security

Anyone on the network who opens the page sees the terminal, and without `--read-only` can type into it —
that is a shell on this machine. Use it on a trusted network, and `./rtc-audio-term stop` when done.
