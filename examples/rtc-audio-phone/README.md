# rtc-audio-phone

Talk to Claude Code with an ordinary **phone call**, and watch its terminal in the browser.
It is [rtc-audio-term](../rtc-audio-term) with the WebRTC microphone/speaker button replaced by a link that calls a
Korean 070 number from [kat (한국AI통신)](https://koreaaitel.com).

```
phone call ──▶ kat ──▶ nginx (wss) ──▶ phone_server.py ──▶ rtc_mic_sink ──▶ RTC-Mic ──▶ Claude Code voice
     ▲                                             │
     └─────────────────────────────────────────────┴──────◀── RTC-Speaker ◀── TTS and other Linux sound

browser (same network) ──▶ page: call link (tel:070…) + tmux terminal (/tty/, same code as rtc-audio-term)
```

## Requirements

- Everything rtc-audio and [rtc-audio-term](../rtc-audio-term/README.md) need, including `rtc-audio cert` and the Claude Code voice setup
- A public nginx server with a domain and TLS certificate (see [nginx](#nginx))
- `ffmpeg`, `python3`, `curl`
- A kat account with a 070 number, and an API key from its console ("개발자 › API 키"; phone-number write permission for that number is enough)

## Use

```bash
./rtc-audio-phone setup     # once: public nginx address, your mobile number, kat account ID / API key / 070 number
rtc-audio all               # Claude Code's voice input and TTS use RTC-Mic / RTC-Speaker (undo: rtc-audio local)
./rtc-audio-phone start     # run it in the Claude Code tmux pane; or pass a tmux target
./rtc-audio-phone call 01012345678   # call out from the 070 number (allowed numbers only)
./rtc-audio-phone status
./rtc-audio-phone stop      # stop answering, back to the plain rtc-audio page
```

1. Open `http://<linux-ip>:8790` on the phone. The circle is green when calls are answered; tap it to call.
2. After "소리를 연결할게요" the call is RTC-Mic and RTC-Speaker. `claude-voice-tap` then starts Claude's voice input in
   the pane, under the same condition as rtc-audio-term (only if it would *start* recording).

`start` replaces the page that rtc-audio or rtc-audio-term was serving on :8790/:8791, and points the 070 number at your nginx address.
Options: `--read-only` (terminal is view only, no voice tap), `--no-register` (don't touch the number; for testing),
`--claude` (a separate, read-only Claude answers instead of the virtual devices; needs `OPENAI_API_KEY` and the `pickle` skill).

### Calling out

`call` rings one of the allowed numbers (`python3 auth.py owners`) from the 070 number; when it is answered, the call is the same as an
incoming one: RTC-Mic, RTC-Speaker and the voice tap. It needs a running `start`, gives up after 30 s of ringing, and costs kat's
outgoing rate. The API key needs permission to make calls.

The person who answers talks to this machine, not to whoever is at the browser, so only allowed numbers can be called.
kat fetches what to do from `/stream?call=<one-time value>` when the call is answered, so the nginx setup below is enough.

### Recordings

Every call through the virtual devices is saved to `~/.local/share/rtc-audio-phone/recordings/` while it passes through the relay:
`20260102-030405_01012345678-to-07012345678_3m20s.wav` (start, caller, called number, length). The other person is on the left channel, what they heard on
the right, about 115 MB an hour. The files are readable only by you and are never deleted automatically. `RTC_AUDIO_PHONE_RECORD` sets another
folder, `0` turns it off. Callers are not told that they are recorded: tell them if other people use the number.

## nginx

kat connects from the internet (`34.64.147.48`) to `wss://` on port 443. An nginx server with a public name and a valid
certificate passes `/stream` to the relay on this machine.

```nginx
server {
    listen 443 ssl;
    server_name phone.example.com;
    ssl_certificate     /etc/letsencrypt/live/phone.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/phone.example.com/privkey.pem;

    location = /stream {
        proxy_pass http://127.0.0.1:8792;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;   # required: the relay checks kat's IP with it
        proxy_read_timeout 1h;
        proxy_buffering off;
    }
}
```

The relay listens on all addresses (`0.0.0.0:8792`, plain `ws`). If nginx runs on another machine that can reach this one
(same network or VPN), use this machine's address in `proxy_pass`, for example `http://192.168.0.10:8792`, and let only
that nginx in:

```bash
RTC_AUDIO_PHONE_PROXY=<nginx-ip> ./rtc-audio-phone start   # or put the line RTC_AUDIO_PHONE_PROXY=<nginx-ip> in .env
```

Without `PROXY`, anyone who can reach the port can fake `X-Real-IP`, so only the stream token protects the relay.
If nginx cannot reach this machine, use SSH and keep the port private with `RTC_AUDIO_PHONE_BIND=127.0.0.1`:

```bash
ssh -N -o ServerAliveInterval=15 -o ExitOnForwardFailure=yes -R 127.0.0.1:8792:127.0.0.1:8792 <nginx-server>
```

`start` opens the public address once and stops with the HTTP code if it does not reach the relay (502: nginx cannot reach the relay; 404: the path is not `/stream`,
usually because `proxy_pass` ends with `/`).

Proxy only `/stream`. Never proxy :8790/:8791: that page is a terminal on this machine.

## Settings

Environment variables, all starting with `RTC_AUDIO_PHONE_`:

| Name | Default | |
|---|---|---|
| `PORT` / `BIND` | `8792` / `0.0.0.0` | relay port and address |
| `PROXY` | (any) | nginx IPs allowed to connect to the relay |
| `URL` | from setup | public `wss://…/stream` address |
| `BRIDGE_SOURCE` / `BRIDGE_SINK` | `rtc_speaker.monitor` / `rtc_mic_sink` | devices connected to the call |
| `VOICE_TAP` | `claude-voice-tap` on PATH | another script, or `0` for off |
| `VOICE` | `ko-KR-SunHiNeural` | edge-tts voice of the announcements |
| `MODEL`, `WORKDIR` | `sonnet`, home | `--claude` mode only |
| `DIR` | `~/.config/rtc-audio-phone` | secrets (0600) |

`setup` does not ask for the kat account ID, API key or 070 number if a `.env` file in this folder has them (`chmod 600 .env`; git ignores it).
They win over saved answers and are not copied anywhere.

```
KAT_API_ACCOUNT_ID=AC...
KAT_API_KEY=sk_...
KAT_PHONE_NUMBER=070...
```

Change one answer of the setup: `python3 auth.py url|owner|kat`. Log: `phone.log`.

More numbers that may call (landline or 070 too): `python3 auth.py owner-add 0212345678`, remove with `owner-del`, list with `owners`.
They are kept in `~/.config/rtc-audio-phone/registered_phone_numbers` and apply from the next call, without a restart. `owner` replaces the whole list with one number.

For a short test, `python3 auth.py any on` accepts **every** caller, hidden numbers too: anyone who calls the 070 number can then
talk to Claude on this machine and hear its sound. Turn it off with `any off` (applies from the next call).

## Security

- **Call**: only kat's fixed IP with the right token reaches the relay, and only your
  mobile number and the numbers added with `owner-add` are accepted (hidden numbers are refused). Each added number has the same access as yours.
- **Outgoing call**: its connection has no stream token. It is accepted only from kat's IP, only while `call` is ringing, and only with
  a random value that works once.
- **The caller ID is the only check on who is calling.** There is no code to enter, and caller IDs can be forged: someone
  who knows both numbers may get through. Keep the 070 number private and run `stop` when you don't need it.
- **The caller can do whatever the app listening to RTC-Mic can do.** If that is Claude Code with broad
  permissions, so is the call. The read-only limits apply only to `--claude`.
- **Everything played on RTC-Speaker goes to the call** and through kat, including notifications and music.
- **Page**: anyone on the network who opens it sees the number and the terminal, and can type into it without
  `--read-only`. nginx must pass only `/stream`, never the page or the terminal.
- The announcements' text goes to Microsoft (edge-tts). With `--claude`, call audio goes to OpenAI and the
  conversation to Anthropic.

## Test

No phone call and no kat account needed:

```bash
uv run --script test_bridge.py    # both directions with test tones, on temporary virtual devices
```

`--claude` mode, with a simulated caller (uses OpenAI and Claude):

```bash
export RTC_AUDIO_PHONE_DIR=/tmp/phone-test RTC_AUDIO_PHONE_LOCAL_TEST=1 RTC_AUDIO_PHONE_MODE=claude
python3 auth.py setup; echo 01000000000 > $RTC_AUDIO_PHONE_DIR/registered_phone_numbers
uv run --script phone_server.py &
uv run --script test_call.py "지금 무슨 일을 할 수 있어요?"
```
