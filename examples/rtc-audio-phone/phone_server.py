# /// script
# requires-python = ">=3.11"
# dependencies = ["websockets>=15", "edge-tts"]
# ///
"""kat 전화(Stream WebSocket) <-> Claude Code 또는 rtc-audio 중계 서버. 사용법은 README.md."""
import asyncio, base64, fcntl, hmac, io, json, logging, os, re, shutil, sys, time, urllib.parse, urllib.request, uuid, wave
from array import array
from pathlib import Path

import edge_tts
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve

import auth

HERE = Path(__file__).parent
MODE = os.environ.get("RTC_AUDIO_PHONE_MODE", "bridge")          # bridge | claude
PORT = int(os.environ.get("RTC_AUDIO_PHONE_PORT", "8792"))       # 8790·8791 은 rtc-audio 페이지가 쓴다
# 전화가 이어지면 이 tmux 창의 Claude 음성 입력을 켠다 (rtc-audio-term 과 같은 claude-voice-tap). 끄기: VOICE_TAP=0
TARGET = os.environ.get("RTC_AUDIO_PHONE_TARGET", "")
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import voice_tap     # / 와 /term 도 같이 쓰는 파일
VOICE_TAP = voice_tap.find("RTC_AUDIO_PHONE_VOICE_TAP")
BRIDGE_SOURCE = os.environ.get("RTC_AUDIO_PHONE_BRIDGE_SOURCE", "rtc_speaker.monitor")   # 이 소리를 전화로 보낸다
BRIDGE_SINK = os.environ.get("RTC_AUDIO_PHONE_BRIDGE_SINK", "rtc_mic_sink")              # 전화 소리를 여기에 튼다 → RTC-Mic
KAT_IP = "34.64.147.48"          # docs: 네트워크 (IP 허용목록) Stream 출발지
# 다른 컴퓨터의 nginx 가 붙을 수 있게 모든 주소에 연다. 시험 모드는 IP 확인이 느슨해서 이 컴퓨터에만 연다
BIND = os.environ.get("RTC_AUDIO_PHONE_BIND") or ("127.0.0.1" if os.environ.get("RTC_AUDIO_PHONE_LOCAL_TEST") == "1" else "0.0.0.0")
PROXY = set((os.environ.get("RTC_AUDIO_PHONE_PROXY") or auth.dotenv().get("RTC_AUDIO_PHONE_PROXY", "")).replace(",", " ").split())   # nginx 의 IP. 주면 거기서 온 접속만 받는다
IP_HEADER = "X-Real-IP"          # nginx 가 $remote_addr 로 덮어써야 한다. 그냥 넘기면 위조될 수 있다
LOCAL_TEST = os.environ.get("RTC_AUDIO_PHONE_LOCAL_TEST") == "1"
MODEL = os.environ.get("RTC_AUDIO_PHONE_MODEL", "sonnet")
VOICE = os.environ.get("RTC_AUDIO_PHONE_VOICE", "ko-KR-SunHiNeural")
STT_MODEL = os.environ.get("RTC_AUDIO_PHONE_STT_MODEL", "gpt-4o-mini-transcribe")
WORKDIR = os.environ.get("RTC_AUDIO_PHONE_WORKDIR", str(Path.home()))
MAX_CALL_SEC = 1800
RECORD = os.environ.get("RTC_AUDIO_PHONE_RECORD") or str(Path.home() / ".local/share/rtc-audio-phone/recordings")      # 통화 녹음을 둘 폴더. 0 이면 안 한다
TOOLS = "Read,Glob,Grep,WebSearch"
HOME = str(Path.home())
# 홈의 숨김 파일(키·토큰·셸 기록)과 흔한 비밀 파일은 읽지 못하게 한다.
DENY = [f"Read(/{HOME}/.*)", f"Read(/{HOME}/.*/**)", "Read(**/.env*)", "Read(**/*.pem)",
        "Read(**/*.key)", "Read(**/*secret*)", "Read(**/*credential*)", "Read(**/*token*)",
        "Read(**/.git/**)"]

log = logging.getLogger("rtc-audio-phone")

# ── 오디오 ──────────────────────────────────────────────
def _ulaw(b):
    b = ~b & 0xFF
    v = (((b & 0x0F) << 3) + 0x84 << ((b >> 4) & 7)) - 0x84
    return -v if b & 0x80 else v
ULAW = [_ulaw(i) for i in range(256)]

def rms(frame):
    return (sum(ULAW[b] ** 2 for b in frame) / max(1, len(frame))) ** 0.5

def to_wav(ulaw):
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000)
        w.writeframes(array("h", (ULAW[b] for b in ulaw)).tobytes())
    return out.getvalue()

class Vad:
    """20ms 프레임 에너지로 말의 시작과 끝을 찾는다."""
    START, END, PRE = 10, 35, 15     # 200ms 말하면 시작, 700ms 조용하면 끝, 앞 300ms 포함
    MAX = 1500                       # 30초

    def __init__(self):
        self.noise, self.run, self.quiet = 120.0, 0, 0
        self.pre, self.buf, self.talking = [], [], False

    def feed(self, frame):
        level = rms(frame)
        loud = level > max(350.0, self.noise * 3)
        if not self.talking:
            if not loud:
                self.noise = self.noise * 0.97 + level * 0.03
            self.run = self.run + 1 if loud else max(0, self.run - 1)
            self.pre = (self.pre + [frame])[-(self.PRE + self.START):]
            if self.run >= self.START:
                self.talking, self.buf, self.pre, self.quiet = True, self.pre, [], 0
                return "start", None
            return None, None
        self.buf.append(frame)
        self.quiet = 0 if loud else self.quiet + 1
        if self.quiet >= self.END or len(self.buf) >= self.MAX:
            data, self.buf, self.talking, self.run = b"".join(self.buf), [], False, 0
            return "end", data
        return None, None

def _stt(ulaw):
    b = uuid.uuid4().hex
    parts = b""
    for k, v in (("model", STT_MODEL), ("language", "ko"), ("response_format", "json")):
        parts += f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
    parts += (f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="a.wav"\r\n'
              "Content-Type: audio/wav\r\n\r\n").encode() + to_wav(ulaw) + f"\r\n--{b}--\r\n".encode()
    req = urllib.request.Request("https://api.openai.com/v1/audio/transcriptions", parts, {
        "Authorization": "Bearer " + os.environ["OPENAI_API_KEY"],
        "Content-Type": f"multipart/form-data; boundary={b}"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r).get("text", "").strip()

async def tts(text):
    """글을 8kHz μ-law 조각으로 흘린다."""
    p = await asyncio.create_subprocess_exec(
        "ffmpeg", "-loglevel", "error", "-f", "mp3", "-i", "pipe:0", "-ar", "8000", "-ac", "1",
        "-f", "mulaw", "pipe:1", stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
    async def feed():
        try:
            async for c in edge_tts.Communicate(text, VOICE).stream():
                if c["type"] == "audio":
                    p.stdin.write(c["data"]); await p.stdin.drain()
        finally:
            p.stdin.close()
    t = asyncio.create_task(feed())
    try:
        while chunk := await p.stdout.read(1600):
            yield chunk
        await t
    finally:
        t.cancel()
        if p.returncode is None:
            try: p.kill()
            except ProcessLookupError: pass
        await p.wait()

# ── Claude ──────────────────────────────────────────────
class Claude:
    """통화 동안 살아 있는 claude -p 프로세스 하나. 세션은 다음 통화로 이어진다."""
    SID = auth.DIR / "session_id"

    def __init__(self):
        self.p, self.q, self.busy = None, None, False

    def prompt(self):
        skill = Path.home() / ".claude/skills/pickle/SKILL.md"
        return (HERE / "phone.md").read_text() + "\n\n# pickle\n\n" + skill.read_text()

    async def start(self):
        sid = self.SID.read_text().strip() if self.SID.exists() else None
        args = ["claude", "-p", "--input-format", "stream-json", "--output-format", "stream-json",
                "--verbose", "--include-partial-messages", "--restricted", "--strict-mcp-config",
                "--tools", TOOLS, "--allowedTools", TOOLS, "--permission-mode", "dontAsk",
                "--settings", json.dumps({"permissions": {"deny": DENY}}),
                "--disable-slash-commands", "--no-chrome", "--model", MODEL,
                "--system-prompt-snapshot", "off", "--append-system-prompt", self.prompt()]
        if sid:
            args += ["--resume", sid]
        env = {k: os.environ[k] for k in ("HOME", "PATH", "USER", "LANG", "TZ", "XDG_RUNTIME_DIR")
               if k in os.environ}
        env["CLAUDE_TTS_CHILD"] = "1"      # 컴퓨터 스피커로 읽는 훅을 막는다
        self.p = await asyncio.create_subprocess_exec(
            *args, cwd=WORKDIR, env=env, limit=16 * 2**20, stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        self.q, self.busy = asyncio.Queue(), False
        self.reader = asyncio.create_task(self._read(self.p, self.q))

    async def _read(self, p, q):
        async for line in p.stdout:
            try: e = json.loads(line)
            except ValueError: continue
            if e.get("type") == "system" and e.get("subtype") == "init":
                log.info("claude tools=%s mcp=%d", e.get("tools"), len(e.get("mcp_servers", [])))
            await q.put(e)
        await q.put(None)

    async def _send(self, obj):
        self.p.stdin.write((json.dumps(obj) + "\n").encode()); await self.p.stdin.drain()

    async def _abort(self):
        try:
            await self._send({"type": "control_request", "request_id": uuid.uuid4().hex,
                              "request": {"subtype": "interrupt"}})
            async with asyncio.timeout(8):
                while (e := await self.q.get()) is not None:
                    if e.get("type") == "result":
                        self.busy = False
                        return
        except (TimeoutError, OSError):
            pass
        await self.stop(); await self.start()

    async def ask(self, text):
        if self.p is None or self.p.returncode is not None:
            await self.start()
        if self.busy:
            await self._abort()
        self.busy = True
        await self._send({"type": "user", "message": {"role": "user", "content": text}})
        while (e := await self.q.get()) is not None:
            t = e.get("type")
            if t == "stream_event":
                ev = e["event"]
                if ev.get("type") == "content_block_delta" and ev["delta"].get("type") == "text_delta":
                    yield ev["delta"]["text"]
                elif ev.get("type") == "content_block_stop":
                    yield "\n"
            elif t == "result":
                self.busy = False
                if e.get("is_error"):
                    raise RuntimeError("claude result error: " + str(e.get("subtype")))
                auth.write(self.SID, e["session_id"])
                return
        self.busy = False
        raise RuntimeError("claude 프로세스가 끝났다")

    async def stop(self):
        if self.p and self.p.returncode is None:
            self.p.kill(); await self.p.wait()

def speakable(s):
    s = re.sub(r"https?://\S+", "링크", s)
    s = re.sub(r"[*_`#>|]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()

async def sentences(chunks):
    buf = ""
    async for c in chunks:
        buf += c
        while m := re.search(r"(?<=[.!?。])\s+|\n+", buf):
            s, buf = speakable(buf[:m.end()]), buf[m.end():]
            if s: yield s
    if s := speakable(buf): yield s

# ── 브리지 (rtc-audio) ───────────────────────────────────
class Bridge:
    """전화 소리를 BRIDGE_SINK 에 틀고, BRIDGE_SOURCE 의 소리를 20ms μ-law 조각으로 낸다."""
    FRAME = 160
    # 장치가 사라져도 다른 장치(진짜 마이크 등)로 옮겨 붙지 않게 한다
    ARGS = ["--format=ulaw", "--rate=8000", "--channels=1", "--raw", "--client-name=rtc-audio-phone",
            "--property=node.dont-reconnect=true", "--property=node.dont-fallback=true"]

    def __init__(self):
        self.play = self.rec = self.pipe = None

    async def start(self):
        for kind, name in (("sinks", BRIDGE_SINK), ("sources", BRIDGE_SOURCE)):
            # 없는 장치를 주면 기본 장치로 붙을 수 있어서 먼저 확인한다
            p = await asyncio.create_subprocess_exec("pactl", "list", "short", kind, stdout=asyncio.subprocess.PIPE)
            out, _ = await p.communicate()
            if name not in [l.split("\t")[1] for l in out.decode().splitlines() if "\t" in l]:
                raise RuntimeError("오디오 장치가 없다: " + name)
        # 작은 파이프(0.5초)에 쓰고 넘치면 버린다. 그래야 밀린 소리가 지연으로 쌓이지 않는다
        r, self.pipe = os.pipe()
        try:
            fcntl.fcntl(self.pipe, fcntl.F_SETPIPE_SZ, 4096)
            os.set_blocking(self.pipe, False)
            self.play = await asyncio.create_subprocess_exec(
                "pacat", "--playback", "-d", BRIDGE_SINK, *self.ARGS, "--latency-msec=40", stdin=r)
        finally:
            os.close(r)

    def feed(self, ulaw):
        if self.pipe is None:
            return
        try:
            os.write(self.pipe, ulaw)
        except BlockingIOError:
            pass
        except BrokenPipeError:
            log.error("전화 → 마이크 재생이 멈췄다")
            os.close(self.pipe); self.pipe = None

    async def frames(self):
        self.rec = await asyncio.create_subprocess_exec(
            "parec", "-d", BRIDGE_SOURCE, *self.ARGS, "--latency-msec=20", stdout=asyncio.subprocess.PIPE)
        q = asyncio.Queue(10)            # 보내기가 200ms 넘게 밀리면 오래된 소리부터 버린다
        async def read():
            while True:
                # 조용해도 프레임은 계속 온다. 안 오면 장치가 사라진 것이다 (parec 는 안 끝나고 멈춰 있기도 한다)
                try: frame = await asyncio.wait_for(self.rec.stdout.readexactly(self.FRAME), 3)
                except (asyncio.IncompleteReadError, TimeoutError): frame = None
                if q.full(): q.get_nowait()
                q.put_nowait(frame)
                if frame is None: return
        t = asyncio.create_task(read())
        try:
            while (frame := await q.get()) is not None:
                yield frame
        finally:
            t.cancel()

    async def stop(self):
        if self.pipe is not None:
            os.close(self.pipe); self.pipe = None
        for p in (self.play, self.rec):
            if p and p.returncode is None:
                try: p.kill()
                except ProcessLookupError: pass
                await p.wait()

# ── 녹음 ────────────────────────────────────────────────
class Recorder:
    """통화를 wav 로 남긴다: 왼쪽은 전화한 사람, 오른쪽은 그 사람이 들은 소리. 8kHz 16비트, 한 시간에 약 115MB.
    받은 20ms 조각이 시계다. 보낸 소리는 kat 이 하듯 차례로 줄을 세워 두었다가 한 조각씩 꺼내 나란히 적는다."""
    LO, HI = bytes(v & 255 for v in ULAW), bytes(v >> 8 & 255 for v in ULAW)

    def __init__(self, frm, to):
        self.out, self.buf, self.wav = bytearray(), bytearray(), None
        if RECORD == "0": return
        try:
            d = Path(RECORD); d.mkdir(mode=0o700, parents=True, exist_ok=True)
            self.path = d / f"{time.strftime('%Y%m%d-%H%M%S')}_{auth.norm(frm) or 'unknown'}-to-{auth.norm(to) or 'unknown'}.wav"
            self.file = os.fdopen(os.open(self.path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600), "w+b")
            self.wav = wave.open(self.file, "wb")
            self.wav.setnchannels(2); self.wav.setsampwidth(2); self.wav.setframerate(8000)
        except OSError as e: self.fail(e)

    def fail(self, e):      # 녹음이 안 돼도 통화는 계속한다
        log.error("녹음 실패: %s", type(e).__name__); self.wav = None

    def sent(self, ulaw):
        if self.wav: self.out += ulaw
    def clear(self): self.out.clear()

    def got(self, ulaw):
        if not self.wav: return
        n = len(ulaw); ours = bytes(self.out[:n]).ljust(n, b"\xff"); del self.out[:n]
        x = bytearray(4 * n); x[0::4], x[1::4] = ulaw.translate(self.LO), ulaw.translate(self.HI); x[2::4], x[3::4] = ours.translate(self.LO), ours.translate(self.HI)
        self.buf += x
        if len(self.buf) >= 32000: self.write()      # 1초마다 적는다. 서버가 갑자기 꺼져도 거기까지는 남는다

    def write(self):
        try: self.wav.writeframes(bytes(self.buf)); self.buf.clear()
        except OSError as e: self.fail(e)

    def close(self):
        if not self.wav: return
        self.write()
        if self.wav:
            sec = self.wav.getnframes() // 8000
            self.wav.close(); self.file.close(); self.wav = None
            self.path.rename(self.path.with_name(f"{self.path.stem}_{sec // 60}m{sec % 60:02d}s.wav"))      # 끝나야 길이를 안다
            log.info("녹음 저장 (%d초)", sec)

# ── 통화 ────────────────────────────────────────────────
class Call:
    active = None

    def __init__(self, ws):
        self.ws, self.vad, self.claude = ws, Vad(), Claude()
        self.turn, self.marks, self.n = None, set(), 0
        self.bridge = Bridge() if MODE == "bridge" else None
        self.rec = None

    async def send(self, **m):
        if self.rec and m["event"] == "media": self.rec.sent(base64.b64decode(m["media"]["payload"]))
        elif self.rec and m["event"] == "clear": self.rec.clear()
        await self.ws.send(json.dumps(m))

    async def say(self, text):
        async for chunk in tts(text):
            await self.send(event="media", media={"payload": base64.b64encode(chunk).decode()})
        self.n += 1
        name = f"m{self.n}"
        self.marks.add(name)
        await self.send(event="mark", mark={"name": name})

    async def hush(self):
        if self.turn and not self.turn.done():
            self.turn.cancel()
            await asyncio.gather(self.turn, return_exceptions=True)
        await self.send(event="clear")
        self.marks.clear()

    def begin(self, coro):
        self.turn = asyncio.create_task(self._guard(coro))

    async def _guard(self, coro):
        try:
            await coro
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.error("턴 실패: %s", type(e).__name__)
            await self.say("처리하다가 오류가 났어요. 다시 말씀해 주세요.")

    async def answer(self, audio):
        t0 = time.monotonic()
        text = await asyncio.to_thread(_stt, audio)
        t1 = time.monotonic()
        if not re.search(r"\w", text):
            return
        spoke = asyncio.Event()
        async def filler():
            await asyncio.sleep(4)
            if not spoke.is_set():
                await self.say("잠시만요, 보고 있어요.")
        f = asyncio.create_task(filler())
        try:
            async for s in sentences(self.claude.ask(text)):
                if not spoke.is_set():
                    spoke.set()
                    log.info("턴: stt %.1fs, claude 첫 문장 %.1fs", t1 - t0, time.monotonic() - t1)
                    if f.done() is False: f.cancel()
                await self.say(s)
        finally:
            f.cancel()

    async def run_bridge(self):
        try:
            await self.bridge.start()
            await self.say("소리를 연결할게요.")
            # 안내가 끝난 뒤에 이어야 안내 길이만큼의 지연이 남지 않는다
            try:
                async with asyncio.timeout(8):
                    while self.marks: await asyncio.sleep(0.05)
            except TimeoutError:
                log.warning("안내 재생 끝 신호(mark)가 안 왔다")
            await self.send(event="clear")
            log.info("브리지 연결: %s → 전화 → %s", BRIDGE_SOURCE, BRIDGE_SINK)
            self.tap = asyncio.create_task(voice_tap.voice_tap(VOICE_TAP, TARGET, log))
            async for frame in self.bridge.frames():
                await self.send(event="media", media={"payload": base64.b64encode(frame).decode()})
            raise RuntimeError("스피커 소리 읽기가 끝났다")
        except (RuntimeError, OSError) as e:
            log.error("브리지 실패: %s", e)
            await self.goodbye("컴퓨터 소리 장치에 연결하지 못해서 전화를 끊을게요.")

    async def goodbye(self, text):
        await self.say(text)
        await asyncio.sleep(6)
        await self.ws.close()

    async def deadline(self):
        await asyncio.sleep(MAX_CALL_SEC)
        log.info("최대 통화 시간"); await self.ws.close()

    async def run(self):
        timer = asyncio.create_task(self.deadline())
        started = False
        try:
            async for raw in self.ws:
                m = json.loads(raw); ev = m.get("event")
                if ev == "start" and not started:
                    p = m["start"].get("customParameters", {})
                    if getattr(self.ws, "outgoing", False):      # 토큰 없이 온 연결: 우리가 방금 건 전화여야 한다
                        if not auth.is_outgoing(p.get("once", "")): log.warning("건 적이 없는 전화: 끊음"); return
                        p = {"From": auth.kat()["number"], "To": auth.outgoing_info("to")}
                        auth.end_outgoing(); log.info("건 전화를 상대가 받음")
                    elif auth.any_caller(): log.warning("아무 번호나 받는 중 (끄기: auth.py any off)")
                    elif p.get("CallerIdRestricted") == "true" or not auth.is_owner(p.get("From", "")):
                        log.warning("허용되지 않은 발신 번호: 끊음"); return
                    started = True
                    self.rec = Recorder(p.get("From", ""), p.get("To") or auth.kat()["number"])
                    log.info("통화 시작")
                    if not self.bridge: await self.claude.start()
                    self.begin(self.run_bridge() if self.bridge else self.say("안녕하세요. 말씀하세요."))
                elif not started:
                    continue
                elif ev == "mark":
                    self.marks.discard(m["mark"]["name"])
                elif ev == "media":
                    frame = base64.b64decode(m["media"]["payload"]); self.rec.got(frame)
                    if self.bridge: self.bridge.feed(frame); continue
                    what, audio = self.vad.feed(frame)
                    if what == "start" and (self.marks or (self.turn and not self.turn.done())):
                        await self.hush()
                    elif what == "end":
                        await self.hush()
                        self.begin(self.answer(audio))
                elif ev == "stop":
                    return
        finally:
            timer.cancel()
            if self.turn: self.turn.cancel()
            if getattr(self, "tap", None): self.tap.cancel()      # 끊긴 뒤에 녹음을 켜지 않는다
            await self.claude.stop()
            if self.bridge: await self.bridge.stop()
            if self.rec: self.rec.close()
            log.info("통화 끝")

async def relay(ws, url):
    """건 전화를 다른 프로그램에 그대로 넘긴다. 가상 장치도 Claude 도 거치지 않으므로, 받은 사람은 이 컴퓨터에 아무것도 시킬 수 없다."""
    async for raw in ws:
        m = json.loads(raw)
        if m.get("event") == "start": break
    else: return
    if not auth.is_outgoing(m["start"].get("customParameters", {}).get("once", "")):
        log.warning("건 적이 없는 전화: 끊음"); return
    auth.end_outgoing(); log.info("건 전화를 상대가 받음: 넘긴다")
    async def pipe(a, b):
        async for x in a: await b.send(x)
    async with connect(url, max_size=2**20) as to:
        m["start"]["customParameters"].pop("once"); await to.send(json.dumps(m))
        ts = [asyncio.create_task(pipe(ws, to)), asyncio.create_task(pipe(to, ws))]
        await asyncio.wait(ts, return_when=asyncio.FIRST_COMPLETED, timeout=MAX_CALL_SEC)
        for t in ts: t.cancel()
        await asyncio.gather(*ts, return_exceptions=True)
    log.info("넘긴 통화 끝")

async def handler(ws):
    if getattr(ws, "relay", ""): return await relay(ws, ws.relay)      # 다른 통화 중이어도 된다
    if Call.active:
        log.warning("이미 통화 중: 거절"); return
    Call.active = call = Call(ws)
    try: await call.run()
    finally: Call.active = None

def gate(conn, req):
    """WebSocket 을 열기 전에 출발지 IP 와 토큰을 확인한다."""
    peer = conn.remote_address[0]
    if PROXY and peer not in PROXY:
        log.warning("접속 거절: nginx 가 아닌 곳 (%s)", peer)
        return conn.respond(403, "forbidden\n")
    ip = req.headers.get(IP_HEADER)
    ok_ip = ip == KAT_IP or (LOCAL_TEST and ip is None)
    got = req.headers.get("Authorization", "").encode()
    path, _, query = req.path.partition("?")
    once = urllib.parse.parse_qs(query).get("call", [""])[0]
    if path == "/stream" and once:      # 건 전화를 상대가 받았다 (call.py): kat 이 할 일을 물으러 왔다
        if not ok_ip or not auth.is_outgoing(once): return conn.respond(404, "not found\n")
        r = conn.respond(200, f'<Response><Connect><Stream url="{auth.url()}"><Parameter name="once" value="{once}"/></Stream></Connect></Response>')
        del r.headers["Content-Type"]; r.headers["Content-Type"] = "text/xml; charset=utf-8"
        return r
    if path != "/stream":      # 401 과 구분해야 phone.sh 가 nginx 의 경로 실수를 알아챈다
        log.warning("접속 거절: 경로가 /stream 이 아님 (%r, 접속한 곳=%s)", path[:60], peer)
        return conn.respond(404, "not found\n")
    if ok_ip and not got and auth.outgoing():      # VoiceML 로 이은 연결에는 토큰이 없다. start 의 일회용 값으로 확인한다
        conn.outgoing, conn.relay = True, auth.outgoing_info("relay"); return
    if not ok_ip or not hmac.compare_digest(got, b"Bearer " + auth.token().encode()):
        log.warning("접속 거절 (kat IP=%s, %s=%r, 접속한 곳=%s)", ok_ip, IP_HEADER, (ip or "")[:60], peer)
        return conn.respond(401, "unauthorized\n")

async def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("websockets").setLevel(logging.WARNING)
    if MODE not in ("claude", "bridge"):
        raise SystemExit("RTC_AUDIO_PHONE_MODE 는 claude 또는 bridge 여야 한다")
    if MODE == "claude" and not os.environ.get("OPENAI_API_KEY"):
        raise SystemExit("OPENAI_API_KEY 가 없다")
    async with serve(handler, BIND, PORT, process_request=gate, max_size=2**20):
        log.info("%s:%d 대기 (mode=%s local_test=%s)", BIND, PORT, MODE, LOCAL_TEST)
        await asyncio.get_running_loop().create_future()

if __name__ == "__main__":
    asyncio.run(main())
