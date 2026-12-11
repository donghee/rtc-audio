# rtc-audio-term

An example built on rtc-audio: the rtc-audio page with a **tmux terminal** under the button.
Speak through the page's microphone and watch the terminal (for example Claude Code) in the same page.

It imports rtc-audio's `server.py` (`make_app`, `run`, `PAGE`), adds a terminal panel to the page,
and relays [ttyd](https://github.com/tsl0922/ttyd) at `/tty/` on the same port.

## Requirements

- rtc-audio set up (`rtc-audio cert` done for the https page)
- `ttyd` and `tmux`

## Usage

```bash
./rtc-audio-term start 3              # tmux session 3 (default: the pane you run it in); the browser can type
./rtc-audio-term start --read-only 3  # view only
./rtc-audio-term status
./rtc-audio-term stop      # back to the plain rtc-audio server
```

Reload the page after `start` or `stop`.

- `start` runs ttyd on 127.0.0.1 only, then restarts the rtc-audio server with `RTC_AUDIO_SERVER=rtc_audio_term.py`.
- The browser client is not attached with `ignore-size`: with tmux `window-size latest` the window takes the browser's size while you use the browser, and the original terminal's size again once you type there. `--read-only` is enforced by ttyd (`-R`), not by tmux, so other programs can still send keys to the session.
- Nerd Font icons: the server cuts the icon range out of a Nerd Font on this machine (`fc-match`, or `RTC_AUDIO_TERM_FONT=<file>`) and embeds it in the terminal page, so icons show on any device. The first start builds `nf-icons.woff2` (a few seconds); later starts reuse it.
- Anyone on the network who opens the page sees the terminal, and without `--read-only` can type into it.
