# rtc-audio-term

Talk to Claude Code from a browser (for example a phone) as if in a conversation.
The rtc-audio page plays Linux sound and sends the browser's microphone to Linux; this example adds a
**tmux terminal** (the Claude Code pane) under the button, so you can hear, speak and watch in one page.

```
phone / browser  ──mic──▶  RTC-Mic      ──▶  Claude Code voice (tap) ──▶ claude-voice-tap auto-sends
     ▲   page: button + terminal (ttyd /tty/)                                    │
     └──speaker──  RTC-Speaker  ◀── mpv ◀── Stop hook (tts-on-stop.sh) reads the answer ◀┘
                                                 └─▶ then starts recording again (loop)
```

It imports rtc-audio's `server.py` (`make_app`, `run`, `PAGE`), adds a terminal panel to the page,
and relays [ttyd](https://github.com/tsl0922/ttyd) at `/tty/` on the same port.

## Requirements

- Linux with PipeWire/PulseAudio, `tmux`, `ttyd`, `uv`, `jq`, `mpv`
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
| Stop hook `tts-on-stop.sh` | Rewrites the last answer as 2–3 spoken sentences with `claude -p --model haiku`, plays them with `mpv`, then runs `claude-voice-tap $TMUX_PANE` so recording starts again. A newer answer cuts off the one being read. |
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

## The page

- **Mic level in the button**: the lighter fill is the RMS level (−60…0 dBFS, 50 ms attack / 300 ms release);
  the line above it is the sample peak, held 1.5 s then falling 20 dB/s, red above −1 dBFS.
  It measures what the browser sends (after echo cancellation, noise suppression and auto gain).
- **Terminal size**: the browser client is attached without `ignore-size`. With tmux `window-size latest` the window
  takes the browser's size while you use the browser, and the original terminal's size once you type there.
- **Nerd Font icons**: the server cuts the icon range out of a Nerd Font on this machine (`fc-match`, or
  `RTC_AUDIO_TERM_FONT=<file>`) and embeds it in the page with `unicode-range`, so only icons use it and the
  status line icons show on any device. The first start builds `nf-icons.woff2` (a few seconds).
  The font list is passed to ttyd as a JSON string; unquoted, ttyd keeps only the first family and letters get wide.
- ttyd listens on 127.0.0.1 only; the page relays it. `--read-only` is enforced by ttyd (`-R`), not by tmux,
  so other programs can still send keys to the session.

## Security

Anyone on the network who opens the page sees the terminal, and without `--read-only` can type into it —
that is a shell on this machine. Use it on a trusted network, and `./rtc-audio-term stop` when done.
