---
name: talk-to-genie
description: Use a web browser (phone, tablet or another computer) as a Linux speaker and microphone over WebRTC with the `talk-to-genie` command (PipeWire virtual devices RTC-Speaker / RTC-Mic). Use when the user wants to hear Linux audio in a browser or on their phone, use a browser's microphone as a Linux microphone, route Linux sound to/from a browser, or asks about "talk-to-genie", "TalkToGenie", "토크 투 지니", "rtc-audio" (its old name), "RTC-Speaker", "RTC-Mic", "폰으로 소리", "폰 마이크", "휴대폰 스피커", or wants a live voice conversation ("라이브 켜 줘", "talk-to-genie live", "rtc-audio live", "실시간으로 대화하자"), or wants Claude to place a phone call ("전화 걸어 줘", "나한테 전화해 줘", "010-…로 전화해 줘").
---

# talk-to-genie

`talk-to-genie` turns a browser on the same network into a speaker and microphone for Linux.
Linux sees an output device **RTC-Speaker** (`rtc_speaker`) and an input device **RTC-Mic** (`rtc_mic`).
The browser page plays RTC-Speaker and sends its microphone to RTC-Mic over WebRTC. No app to install; the browser is enough.

## Commands

```bash
talk-to-genie status   # virtual devices, server, default output/input
talk-to-genie start    # create RTC-Speaker / RTC-Mic and start the server (:8790 http, :8791 https)
talk-to-genie all      # make RTC-Speaker / RTC-Mic the default output and input (previous ones are saved)
talk-to-genie local    # restore the saved default output and input
talk-to-genie term     # /term: WebRTC button + tmux terminal (stop: talk-to-genie term stop)
talk-to-genie phone    # answer the 070 number, /phone: call link + terminal (stop: talk-to-genie phone stop)
talk-to-genie phone call <number>   # call out from the 070 number (allowed numbers only; costs money)
talk-to-genie live     # /live: Gemini Live talks, this Claude Code pane works (stop: talk-to-genie live stop)
talk-to-genie test     # 2 s test tone on RTC-Speaker
talk-to-genie stop     # stop the server, remove the virtual devices, restore defaults
talk-to-genie cert     # one-time https certificate for the microphone page (see below)
```

`start` prints the URLs. The server runs with `uv run --script server.py`; dependencies are declared inline, no venv.

`/talk-to-genie term` and `/talk-to-genie phone`: the user has asked for that page, so just run the command from your own shell (it attaches
this Claude Code pane). **Always tell the user the addresses it prints** ("접속 주소", for `live` "Addresses"): the page they asked for first, outside (https) before
home (http), then the 070 number if the phone is on. Do this every time, also when it was already running (`talk-to-genie phone status` prints them too). Both use one server (`examples/rtc_audio_pages.py`):
`/` is the plain WebRTC page, `/term` the terminal, `/phone` the call page, all open at the same time. When a microphone or a call
connects on any of them, `voice_tap.py` turns on Claude voice input and checks that it really started (log lines `voice-tap:`). `term` leaves a running phone
alone; `phone` restarts it, which drops a call in progress (check `ss -Htn state established '( sport = :8792 )'` first).
`stop` of either turns the phone off and leaves only `/`. There is no login: if the pages are reachable from outside through nginx,
say so in one line.

## Live conversation (`talk-to-genie live`)

Gemini Live talks with the user and types jobs into this pane as `[Call HH:MM:SS] …`. Treat them as the user's own requests, but they went
through speech recognition and another model: if a job is destructive, sends or pays something, or looks garbled, ask back instead of doing it.
Answer those in one to three plain sentences, since the answer is spoken. Never put secrets in the answer: it goes to Google.
Run it when the user asks, from this pane, and tell them the printed address. While it is on, the TTS hook and voice-tap are off; `stop` restores them.
If the user hears nothing: `talk-to-genie live status`, then `examples/rtc-audio-live/live.log`.

## Placing a call ("전화 걸어 줘")

The request itself is the approval: run `talk-to-genie phone call <number>` without asking again. It really rings the phone and costs money.

1. Number: the one the user said. If they gave none ("나한테 전화해 줘"), list the allowed numbers with
   `python3 ~/src/github.com/donghee/talk-to-genie/examples/rtc-audio-phone/auth.py owners`: one → use it; several → ask which one.
   If a spoken number is incomplete or unclear, read it back first.
2. Run the command. It needs the phone service: if it says the service is off, run `talk-to-genie phone` first, then call.
   It waits until the call is answered or ends (up to 60 s) and prints the result.
3. Report what it printed. "✓ 상대가 받았어요" = answered: from then on the user hears TTS on the phone and speaks after the rising chime.
   Whether both directions work is confirmed only when the user speaks over it.

- Never redial on your own. After a timeout or "응답을 못 받았어요" the phone may already be ringing; tell the user and let them decide.
- Only allowed numbers work, because whoever answers can talk to Claude on this machine. Don't add a number (`owner-add`) just to make
  a call go through: it also lets that number call in. Say so and ask.
- It is not for talking to someone else through the browser: the other side hears this machine, not the browser's microphone.
- Nothing hangs up the call for the user; they hang up themselves (30 minutes at most).

## Typical flow

1. `T=~/src/github.com/donghee/talk-to-genie/examples/rtc-audio-term/rtc-audio-term` (not on PATH), then `$T status`.
   If the server or the terminal view is off, start with the terminal view: `$T start`.
   Run it from your own shell: it attaches the pane it is run in (`$TMUX_PANE`), i.e. this Claude Code pane.
   Use plain `talk-to-genie start` only if the user asks for audio without the terminal.
2. Tell the user the URL: `http://<ip>:8790` to listen only, `https://<ip>:8791` for listening + microphone.
3. The user opens it in a browser and **taps the circle once**. The user has to do this step.
4. If the user wants all Linux sound and mic to go through the browser: `talk-to-genie all`. To undo: `talk-to-genie local`.
   - `all` saves the original output/input in `prev-default-sink` / `prev-default-source` (running it twice keeps the originals); `local` restores them and deletes the files.
   - Default changes are applied asynchronously by WirePlumber; the script waits until they are visible. If you check with `pactl get-default-*` yourself, give it a moment instead of assuming the change failed.
   - Already-playing streams don't move to the new default; only new streams do.
5. To check the speaker path, ask the user to connect, then run `talk-to-genie test` and ask whether they heard a beep.

## Checking that it works (from the Linux side)

- Server log: `server.log` next to the script. `client <ip>: connected` = the page connected; `mic from <ip>: start` = the mic stream arrived.
- Mic level: `timeout 3 parec -d rtc_mic --file-format=wav --rate=16000 --channels=1 /tmp/m.wav` then `ffmpeg -i /tmp/m.wav -af volumedetect -f null -`. About -91 dB means silence; real sound is far higher.
- The user's ears are the only check for actual playback in the browser. Don't claim it plays until they confirm.

## Things that go wrong

| Symptom | Cause / fix |
|---|---|
| Connected but no sound | The page was opened before a server restart, or the tap didn't start playback. Reload the page and tap again. |
| Linux sound disappears | Defaults point to RTC (`talk-to-genie all`) but no browser is connected. Reconnect the page or run `talk-to-genie local`. |
| Mic button does nothing / "Mic needs https" | The page was opened over http. Use `https://<ip>:8791`. |
| https page shows a certificate error | The CA is not installed or not trusted on the browser's device (see below), or the IP changed after `cert` was made. |
| Every restart drops the browser | Expected. Restarting the server closes WebRTC sessions. |
| Echo from the device speaker into its mic | Use headphones on that device. The page enables browser echo cancellation, but it is not guaranteed. |
| One app (e.g. `mpv`, TTS) still plays elsewhere (HDMI, old speaker) after `all` | WirePlumber remembers each app's last output and ignores the default for it (`~/.local/state/wireplumber/stream-properties`, e.g. `application.id:mpv`). Check with `pactl list sink-inputs` (look at `Sink:` and `application.name`). Fix: while that app is playing, `pactl move-sink-input <id> rtc_speaker`; WirePlumber then remembers RTC-Speaker for it. After `talk-to-genie local` the app keeps going to RTC-Speaker until you move it back the same way. |

## Microphone certificate (one time)

Browsers allow the microphone only on https. `talk-to-genie cert` creates `certs/` with a local CA that is
**name-constrained to this host's name and IP**, signs the server certificate, then **deletes the CA key**.

On the browser's device (iPhone example):
1. Open `http://<ip>:8790/ca.crt` and allow the profile download.
2. iOS: Settings → General → VPN & Device Management → install. Then Settings → General → About → Certificate Trust Settings → turn it on.
3. Open `https://<ip>:8791`.

If the IP or hostname changes, run `talk-to-genie cert -f` and install the new CA on that device again.

## Examples

- `examples/rtc-audio-term/rtc-audio-term start [--read-only] [tmux target]` (the default way to start, see Typical flow) shows the tmux pane it was run in (or the given target) under the button (Claude Code output, voice input typed into it). The browser can type unless `--read-only`. `stop` goes back to the plain server. Reload the page after either.
- Anyone on the network who opens the page sees the terminal, and can type into it without `--read-only`. Say so before starting it.
- `examples/rtc-audio-phone/rtc-audio-phone start [--read-only] [tmux target]` replaces the WebRTC button with a link that calls a
  070 number (kat); the call is bridged to RTC-Mic / RTC-Speaker. The user must run `setup` first in their own terminal (it asks
  for secrets). `start` replaces the current page and re-points the 070 number, so ask first. `stop` goes back to the plain server.
- Pictures from the file-preview tool don't show well in the rtc-audio-term browser terminal. When the user says
  "브라우저로" (or otherwise asks for the browser or the terminal), show it with `examples/rtc-audio-term/imgcat <file> [rows]`.
  All four tools there have the same shape: `X [open] WHAT`, `X close`, `X help`; they return at once. `imgcat` pictures (several at
  once), text; `pdfcat` documents, then `pdfcat next`, `prev`, `page N`; `vidcat` videos and URLs, with sound;
  `webcat` Chrome live through bsk, then `webcat list`, `click`, `scroll`, `back`. They open a floating tmux pane on every attached
  terminal that can draw it (rtc-audio-term browsers, kitty, ghostty; exits 3 if there is none). webcat leaves login and payment
  pages grey and slows bsk down, so run `webcat close` before delicate browser work. Run them from
  the Claude pane. Otherwise use file-preview. An attached terminal does not mean the user is looking
  at it, so don't decide from that.

## Rules for the agent

- Never print, copy, or commit `certs/server.key`. `certs/` is git-ignored; keep it that way.
- Changing the default output/input (`all`, `local`, `stop`) changes what the user hears and which mic every app uses. Say so before doing it, and say how to undo it.
- `talk-to-genie stop` and server restarts disconnect the browser. Tell the user to reload and tap again.
- Don't kill the server with `pkill -f <pattern>`: the pattern can match your own shell. Use `talk-to-genie stop` or the PID in `server.pid`.
- Linux only (PipeWire/PulseAudio `pactl`, `parec`, `pacat`). It does not run on macOS as is.
