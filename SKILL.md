---
name: rtc-audio
description: Use a phone or any browser as a Linux speaker and microphone over WebRTC with the `rtc-audio` command (PipeWire virtual devices RTC-Speaker / RTC-Mic). Use when the user wants to hear Linux audio on their phone, use the phone as a Linux microphone, route Linux sound to/from a browser, or asks about "rtc-audio", "RTC-Speaker", "RTC-Mic", "폰으로 소리", "폰 마이크", "휴대폰 스피커".
---

# rtc-audio

`rtc-audio` turns a browser on the same network into a speaker and microphone for Linux.
Linux sees an output device **RTC-Speaker** (`rtc_speaker`) and an input device **RTC-Mic** (`rtc_mic`).
The browser page plays RTC-Speaker and sends its microphone to RTC-Mic over WebRTC. No app on the phone.

## Commands

```bash
rtc-audio status   # virtual devices, server, default output/input
rtc-audio start    # create RTC-Speaker / RTC-Mic and start the server (:8790 http, :8791 https)
rtc-audio all      # make RTC-Speaker / RTC-Mic the default output and input (previous ones are saved)
rtc-audio local    # restore the saved default output and input
rtc-audio test     # 2 s test tone on RTC-Speaker
rtc-audio stop     # stop the server, remove the virtual devices, restore defaults
rtc-audio cert     # one-time https certificate for the microphone page (see below)
```

`start` prints the URLs. The server runs with `uv run --script server.py`; dependencies are declared inline, no venv.

## Typical flow

1. `rtc-audio status`. If the server is off, `rtc-audio start`.
2. Tell the user the URL: `http://<ip>:8790` to listen only, `https://<ip>:8791` for listening + microphone.
3. The user opens it on the phone and **taps the circle once**. iOS only allows audio and the mic right after a tap, so this step cannot be automated.
4. If the user wants all Linux sound and mic to go through the phone: `rtc-audio all`. To undo: `rtc-audio local`.
   - `all` saves the original output/input in `prev-default-sink` / `prev-default-source` (running it twice keeps the originals); `local` restores them and deletes the files.
   - Default changes are applied asynchronously by WirePlumber; the script waits until they are visible. If you check with `pactl get-default-*` yourself, give it a moment instead of assuming the change failed.
   - Already-playing streams don't move to the new default; only new streams do.
5. To check the speaker path, ask the user to connect, then run `rtc-audio test` and ask whether they heard a beep.

## Checking that it works (without the phone)

- Server log: `server.log` next to the script. `client <ip>: connected` = the page connected; `mic from <ip>: start` = the mic stream arrived.
- Mic level: `timeout 3 parec -d rtc_mic --file-format=wav --rate=16000 --channels=1 /tmp/m.wav` then `ffmpeg -i /tmp/m.wav -af volumedetect -f null -`. About -91 dB means silence; real sound is far higher.
- The user's ears are the only check for actual playback on the phone. Don't claim it plays until they confirm.

## Things that go wrong

| Symptom | Cause / fix |
|---|---|
| Connected but no sound | The page was opened before a server restart, or the tap didn't start playback. Reload the page and tap again. |
| Linux sound disappears | Defaults point to RTC (`rtc-audio all`) but no browser is connected. Reconnect the page or run `rtc-audio local`. |
| Mic button does nothing / "Mic needs https" | The page was opened over http. Use `https://<ip>:8791`. |
| https page shows a certificate error | The CA is not installed or not trusted on the phone (see below), or the IP changed after `cert` was made. |
| Every restart drops the phone | Expected. Restarting the server closes WebRTC sessions. |
| Echo from phone speaker into phone mic | Use headphones on the phone. The page enables browser echo cancellation, but it is not guaranteed. |
| One app (e.g. `mpv`, TTS) still plays elsewhere (HDMI, old speaker) after `all` | WirePlumber remembers each app's last output and ignores the default for it (`~/.local/state/wireplumber/stream-properties`, e.g. `application.id:mpv`). Check with `pactl list sink-inputs` (look at `Sink:` and `application.name`). Fix: while that app is playing, `pactl move-sink-input <id> rtc_speaker`; WirePlumber then remembers RTC-Speaker for it. After `rtc-audio local` the app keeps going to RTC-Speaker until you move it back the same way. |

## Microphone certificate (one time)

Browsers allow the microphone only on https. `rtc-audio cert` creates `certs/` with a local CA that is
**name-constrained to this host's name and IP**, signs the server certificate, then **deletes the CA key**.

On the phone:
1. Open `http://<ip>:8790/ca.crt` and allow the profile download.
2. iOS: Settings → General → VPN & Device Management → install. Then Settings → General → About → Certificate Trust Settings → turn it on.
3. Open `https://<ip>:8791`.

If the IP or hostname changes, run `rtc-audio cert -f` and install the new CA on the phone again.

## Rules for the agent

- Never print, copy, or commit `certs/server.key`. `certs/` is git-ignored; keep it that way.
- Changing the default output/input (`all`, `local`, `stop`) changes what the user hears and which mic every app uses. Say so before doing it, and say how to undo it.
- `rtc-audio stop` and server restarts disconnect the phone. Tell the user to reload and tap again.
- Don't kill the server with `pkill -f <pattern>`: the pattern can match your own shell. Use `rtc-audio stop` or the PID in `server.pid`.
- Phones cannot be AirPlay or Bluetooth audio receivers; that is why this uses WebRTC in the browser.
- Linux only (PipeWire/PulseAudio `pactl`, `parec`, `pacat`). It does not run on macOS as is.
