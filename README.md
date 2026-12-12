# rtc-audio

Use a web browser as a **speaker and microphone for Linux** over WebRTC.
No app to install: open a page in Safari/Chrome on the same network and tap once.

- Linux sees an output device **RTC-Speaker** and an input device **RTC-Mic** (PipeWire / PulseAudio virtual devices).
- Audio sent to RTC-Speaker plays in the browser; the browser's microphone comes out of RTC-Mic.
- Low latency on a local network (WebRTC/Opus), one tap to connect both directions.

## Requirements

- Linux with PipeWire (or PulseAudio) and `pactl`, `parec`, `pacat`, `ffmpeg`, `openssl`
- [uv](https://docs.astral.sh/uv/) — dependencies (`aiortc`, `aiohttp`) are declared inline in `server.py` and installed automatically

## Usage

```bash
./rtc-audio start    # create RTC-Speaker / RTC-Mic and start the server (:8790 http, :8791 https)
./rtc-audio all      # make RTC-Speaker / RTC-Mic the default output / input
./rtc-audio local    # switch defaults back to the original devices
./rtc-audio term     # /term: the page with a tmux terminal; / stays the plain page (stop: ./rtc-audio term stop)
./rtc-audio phone    # answer a 070 number and serve /phone (stop: ./rtc-audio phone stop)
./rtc-audio test     # play a 2 s test tone on RTC-Speaker
./rtc-audio status
./rtc-audio stop     # stop the server and remove the virtual devices
```

Open `http://<linux-ip>:8790` in a browser and tap the circle to listen.

### Default devices: `all` and `local`

- `rtc-audio all` makes **RTC-Speaker** the default output and **RTC-Mic** the default input, so every app (and new audio streams) uses the browser.
  The previous defaults are saved in `prev-default-sink` / `prev-default-source` next to the script. Running `all` again keeps the original devices; it never saves RTC itself.
- `rtc-audio local` restores the saved output and input and deletes the saved files. `rtc-audio stop` does the same before removing the virtual devices.
- PipeWire (WirePlumber) applies a default-device change a moment later, so the script waits (up to 2 s) until the new default is actually visible before reporting.
- Streams that are already playing stay on their current device; only new streams follow the default.
- If no browser is connected while `all` is active, Linux audio goes nowhere. Reconnect the page or run `rtc-audio local`.

### Virtual devices

`rtc-audio start` creates three PipeWire/PulseAudio devices with `pactl load-module`:

| Name | Kind | Shown as | Role |
|---|---|---|---|
| `rtc_speaker` | null sink | RTC-Speaker | Output. Its monitor is streamed to the browser. |
| `rtc_mic_sink` | null sink | RTC-Mic-Sink | The browser's microphone is played into it. |
| `rtc_mic` | remap source of `rtc_mic_sink.monitor` | RTC-Mic | Input that apps record from. |

- They are not persistent: after a reboot or a PipeWire restart, run `rtc-audio start` again (and `rtc-audio all` if you want them as defaults).
- `rtc-audio stop` restores the saved defaults and unloads the three modules.
- To remove them by hand:

  ```bash
  pactl list modules short | grep -E 'rtc_speaker|rtc_mic'   # module ids
  pactl unload-module <id>                                     # repeat for each
  ```

### Microphone (needs https)

Browsers only allow the microphone on https. Create a local certificate once:

```bash
./rtc-audio cert     # local CA limited (name constraints) to this host's name/IP; the CA key is deleted right after signing
```

Then on the browser's device (iPhone example):

1. Open `http://<linux-ip>:8790/ca.crt` and install the profile.
2. iOS: Settings → General → VPN & Device Management → install; then Settings → General → About → Certificate Trust Settings → enable it.
3. Open `https://<linux-ip>:8791` and tap the circle — listening and mic start together.

## Using it from another program

`server.py` can be imported: `make_app(page)` returns the aiohttp app with the audio routes, `run(app)` serves it on the http/https ports.
`RTC_AUDIO_SERVER=<file> rtc-audio start` runs that file instead of `server.py`.

Example: [`examples/rtc-audio-term`](examples/rtc-audio-term) adds a read-only tmux terminal to the page.

Example: [`examples/rtc-audio-phone`](examples/rtc-audio-phone) uses a phone call to an 070 number instead of the browser's
microphone and speaker; the page has a call link and the same terminal.

`rtc-audio term` and `rtc-audio phone` serve `/`, `/term` and `/phone` from one server without a login: anyone who can reach the port can
type into the terminal. Put a password in front of it before you expose it through a reverse proxy.

## Notes

- Tap the circle once to start audio and the microphone.
- Restarting the server disconnects the page; reload and tap again.

## License

MIT — see [LICENSE](LICENSE).
