# rtc-audio

Use a phone (or any browser) as a **speaker and microphone for Linux** over WebRTC.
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
./rtc-audio test     # play a 2 s test tone on RTC-Speaker
./rtc-audio status
./rtc-audio stop     # stop the server and remove the virtual devices
```

Open `http://<linux-ip>:8790` on the phone and tap the circle to listen.

### Microphone (needs https)

Browsers only allow the microphone on https. Create a local certificate once:

```bash
./rtc-audio cert     # local CA limited (name constraints) to this host's name/IP; the CA key is deleted right after signing
```

Then on the phone:

1. Open `http://<linux-ip>:8790/ca.crt` and install the profile.
2. iOS: Settings → General → VPN & Device Management → install; then Settings → General → About → Certificate Trust Settings → enable it.
3. Open `https://<linux-ip>:8791` and tap the circle — listening and mic start together.

## Notes

- iOS only allows audio playback and microphone access right after a tap, so one tap is always required.
- Restarting the server disconnects the page; reload and tap again.
- Phones can't act as AirPlay or Bluetooth audio receivers, which is why this uses WebRTC in the browser.

## License

MIT — see [LICENSE](LICENSE).
