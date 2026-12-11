# rtc-audio-term

An example built on rtc-audio: the rtc-audio page with a **read-only tmux terminal** under the button.
Speak through the page's microphone and watch the terminal (for example Claude Code) in the same page.

It imports rtc-audio's `server.py` (`make_app`, `run`, `PAGE`), adds a terminal panel to the page,
and relays [ttyd](https://github.com/tsl0922/ttyd) at `/tty/` on the same port.

## Requirements

- rtc-audio set up (`rtc-audio cert` done for the https page)
- `ttyd` and `tmux`

## Usage

```bash
./rtc-audio-term start 3   # show tmux session 3 (default: the current session)
./rtc-audio-term status
./rtc-audio-term stop      # back to the plain rtc-audio server
```

Reload the page after `start` or `stop`.

- `start` runs ttyd on 127.0.0.1 only, then restarts the rtc-audio server with `RTC_AUDIO_SERVER=rtc_audio_term.py`.
- Read-only: the browser cannot type, and the original terminal keeps its size (`tmux attach -f read-only,ignore-size`).
- Anyone on the network who opens the page sees the terminal.
