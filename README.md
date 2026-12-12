# talk-to-genie

**An experiment in using audio as the interface to [Claude Code](https://claude.com/claude-code).**
Claude Code runs in a tmux pane on a Linux machine; you talk to it and hear its answers from somewhere else: a browser on your phone,
an ordinary phone call, or a live voice model that talks with you while Claude works.

The project was called `rtc-audio` before. The examples keep that name, and `./rtc-audio` is a link to `./talk-to-genie`, so the old command still works.

All of these share one base, `talk-to-genie` itself: it turns a web browser into a **speaker and microphone for Linux** over WebRTC.
No app to install: open a page in Safari/Chrome on the same network and tap once. It works without Claude Code too, for any Linux program.

- Linux sees an output device **RTC-Speaker** and an input device **RTC-Mic** (PipeWire / PulseAudio virtual devices).
- Audio sent to RTC-Speaker plays in the browser; the browser's microphone comes out of RTC-Mic.
- Low latency on a local network (WebRTC/Opus), one tap to connect both directions.

## Examples

Each one tries a different way of talking to Claude Code:

- [`rtc-audio-term`](examples/rtc-audio-term): puts the tmux terminal under the audio button, so one browser page is enough to talk to Claude Code and watch it work.
- [`rtc-audio-phone`](examples/rtc-audio-phone): replaces the browser's audio with an ordinary phone call through a Korean 070 number, in both directions.
- [`rtc-audio-live`](examples/rtc-audio-live): puts Gemini Live in front for a natural conversation you can interrupt, and hands the real work to Claude Code in tmux.
- [`auto-call-assistant`](examples/auto-call-assistant): phones someone for you, asks what you wanted to know, and leaves a report, the conversation as text and a recording.
- [`parallel-assistant`](examples/parallel-assistant): hands several lookups to several Claudes at once, as background sessions you can watch in `claude agents`, and collects the answers.

## Requirements

- Linux with PipeWire (or PulseAudio) and `pactl`, `parec`, `pacat`, `ffmpeg`, `openssl`
- [uv](https://docs.astral.sh/uv/) — dependencies (`aiortc`, `aiohttp`) are declared inline in `server.py` and installed automatically

## Usage

```bash
./talk-to-genie start    # create RTC-Speaker / RTC-Mic and start the server (:8790 http, :8791 https)
./talk-to-genie all      # make RTC-Speaker / RTC-Mic the default output / input
./talk-to-genie local    # switch defaults back to the original devices
./talk-to-genie term     # /term: the page with a tmux terminal; / stays the plain page (stop: ./talk-to-genie term stop)
./talk-to-genie phone    # answer a 070 number and serve /phone (stop: ./talk-to-genie phone stop)
./talk-to-genie phone call <number>   # call an allowed number from the 070 number
./talk-to-genie live     # /live: talk with Gemini Live, Claude Code does the work (stop: ./talk-to-genie live stop)
./talk-to-genie test     # play a 2 s test tone on RTC-Speaker
./talk-to-genie status
./talk-to-genie stop     # stop the server and remove the virtual devices
```

Open `http://<linux-ip>:8790` in a browser and tap the circle to listen.

### Default devices: `all` and `local`

- `talk-to-genie all` makes **RTC-Speaker** the default output and **RTC-Mic** the default input, so every app (and new audio streams) uses the browser.
  The previous defaults are saved in `prev-default-sink` / `prev-default-source` next to the script. Running `all` again keeps the original devices; it never saves RTC itself.
- `talk-to-genie local` restores the saved output and input and deletes the saved files. `talk-to-genie stop` does the same before removing the virtual devices.
- PipeWire (WirePlumber) applies a default-device change a moment later, so the script waits (up to 2 s) until the new default is actually visible before reporting.
- Streams that are already playing stay on their current device; only new streams follow the default.
- If no browser is connected while `all` is active, Linux audio goes nowhere. Reconnect the page or run `talk-to-genie local`.

### Virtual devices

`talk-to-genie start` creates three PipeWire/PulseAudio devices with `pactl load-module`:

| Name | Kind | Shown as | Role |
|---|---|---|---|
| `rtc_speaker` | null sink | RTC-Speaker | Output. Its monitor is streamed to the browser. |
| `rtc_mic_sink` | null sink | RTC-Mic-Sink | The browser's microphone is played into it. |
| `rtc_mic` | remap source of `rtc_mic_sink.monitor` | RTC-Mic | Input that apps record from. |

- They are not persistent: after a reboot or a PipeWire restart, run `talk-to-genie start` again (and `talk-to-genie all` if you want them as defaults).
- `talk-to-genie stop` restores the saved defaults and unloads the three modules.
- To remove them by hand:

  ```bash
  pactl list modules short | grep -E 'rtc_speaker|rtc_mic'   # module ids
  pactl unload-module <id>                                     # repeat for each
  ```

### Microphone (needs https)

Browsers only allow the microphone on https. Create a local certificate once:

```bash
./talk-to-genie cert     # local CA limited (name constraints) to this host's name/IP; the CA key is deleted right after signing
```

Then on the browser's device (iPhone example):

1. Open `http://<linux-ip>:8790/ca.crt` and install the profile.
2. iOS: Settings → General → VPN & Device Management → install; then Settings → General → About → Certificate Trust Settings → enable it.
3. Open `https://<linux-ip>:8791` and tap the circle — listening and mic start together.

## Using it from another program

`server.py` can be imported: `make_app(page)` returns the aiohttp app with the audio routes, `run(app)` serves it on the http/https ports.
`RTC_AUDIO_SERVER=<file> talk-to-genie start` runs that file instead of `server.py`.

The pages in [`examples`](#examples) are built this way.

`talk-to-genie term` and `talk-to-genie phone` serve `/`, `/term`, `/phone` and `/live` from one server without a login: anyone who can reach the port can
type into the terminal. Put a password in front of it before you expose it through a reverse proxy.

## Notes

- Tap the circle once to start audio and the microphone.
- Restarting the server disconnects the page; reload and tap again.

## License

MIT — see [LICENSE](LICENSE).
