# rtc-audio-live

An experiment: **talk naturally, let Claude Code do the work.** [Gemini Live](https://ai.google.dev/gemini-api/docs/live) is in front and
holds the conversation; it listens while it speaks, and you can interrupt it. When something needs the computer, it hands the job to
Claude Code in a tmux pane, keeps talking with you meanwhile, and tells you the result.

```
browser (WebRTC) or phone call ──▶ RTC-Mic ──▶ live.py ◀──▶ Gemini Live
             ▲                                  │   │ ask_claude · read_terminal · press_key · call_phone
             └───────── RTC-Speaker ◀───────────┘   ▼
                                                 tmux pane: Claude Code
```

The audio path is the same as in [rtc-audio-term](../rtc-audio-term) (WebRTC) and [rtc-audio-phone](../rtc-audio-phone); only the listener changes.

## Use

Needs what rtc-audio-term needs, plus `GEMINI_API_KEY`, looked up in this order: `.env` in this folder, `.env` at the top of the repository, the environment
(`chmod 600 .env`; git ignores it).

```bash
rtc-audio live            # in the Claude Code pane (or: rtc-audio live start <tmux target>); prints the address
rtc-audio live status
rtc-audio live log        # follow the conversation as text
rtc-audio live stop       # back to Claude Code's own voice input
```

Open `/live` over https, tap the circle, and talk. It is the `/term` page with another hint, which also says when live is off.
`rtc-audio live` also turns on rtc-audio-phone if it is set up, so a call to that number reaches Gemini too.
  `/live/phone` has the call link and a field to register a number (Korean numbers, five at most; anyone who can open the page can use it). `live stop` leaves the phone on.

- Connections come back by themselves: the page redials when the network or the server was gone, the terminal and Gemini too. Back within two
  minutes, the conversation goes on; later it starts anew. A dropped phone call has to be called again.
- Gemini is connected only while a browser microphone or a call is connected.
- While live is on, Claude Code's own recording is not started and its answers are not read aloud (`~/.claude/tts-off` and
  `tts-no-autotap`, used by the hook in `rtc-audio-term/claude`, are created and removed again), so nothing is heard or said twice.
- Jobs are typed into the pane as `[통화 12:34:56] …`. The answer is read from Claude Code's session files in `~/.claude`, which are not a
  documented interface; without them, the visible screen is used.
- A result is told when neither side is speaking, and again if it got lost because you interrupted.

How Gemini talks and what it hands over is written in [`prompt.md`](prompt.md). It is read again for every new conversation: edit it, then reconnect.
The tools and the limits on phone calls are in `live.py`.

Settings (`RTC_AUDIO_LIVE_…`): `MODEL` (`latest`: the newest `gemini-<version>-live` your key can use, or a model name;
if a new one fails, the tested one in `live_model.py` is used), `VOICE` (`Kore`), `PROMPT` (another prompt file), `MIC_SINK`, `SPEAKER`.

## Privacy and safety

- Your voice, Claude's answers and the terminal screen (when asked about) go to Google. **On the free tier Google may use them to improve its
  products**; use a paid key for anything private.
- Whoever can open the page or call the number can give Claude Code work, with the permissions that pane has. There is no login.
- Gemini is told to ask back before deleting, sending, paying or publishing. That is an instruction to a model, not a lock.
- `call_phone` rings a number allowed in rtc-audio-phone ("call me on 1234"). The limits are in code, not only in the prompt: allowed numbers
  only, not before Gemini asked and you spoke after that, 60 s between calls, 5 an hour. Gemini gets the last four digits, never the whole number.
  Whoever answers joins the conversation and can give Claude Code work too.
- The conversation is saved as text in `live.log` (readable only by you, not in git).

## Test

Talks to the real Gemini and to a Claude Code pane you give it, on temporary virtual devices (about 2 minutes):

```bash
uv run --script test_live.py <tmux pane with Claude Code>
uv run --script test_call_phone.py [gemini]   # the call rules; never places a call
```
