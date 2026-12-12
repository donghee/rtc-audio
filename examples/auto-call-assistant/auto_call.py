# /// script
# requires-python = ">=3.11"
# dependencies = ["google-genai>=1.50", "websockets>=15", "soxr", "numpy"]
# ///
"""auto-call-assistant: 등록된 번호로 전화를 걸어 부탁받은 것을 묻고, 녹음·대화·요약을 남긴다. 사용법은 README.md.

  kat 전화 ↔ phone_server.py(넘겨주기) ↔ 이 프로그램 ↔ Gemini Live

가상 장치와 Claude 를 거치지 않고 도구도 "끊기" 하나뿐이라, 받은 사람은 이 컴퓨터에 아무것도 시킬 수 없다.
"""
import argparse, asyncio, base64, json, logging, os, re, sys, time, urllib.error, wave
from datetime import datetime
from pathlib import Path
import numpy as np, soxr
from google import genai
from google.genai import types
from websockets.asyncio.server import serve

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "rtc-audio-phone")); sys.dont_write_bytecode = True
import auth, call as phone
sys.path.insert(0, str(HERE.parent))
import live_model

MODEL = os.environ.get("AUTO_CALL_MODEL", "latest")      # latest: 가장 새로운 Gemini Live
VOICE = os.environ.get("AUTO_CALL_VOICE", "Kore")
OUT = Path(os.environ.get("AUTO_CALL_DIR", Path.home() / ".local/share/auto-call-assistant"))
RING, MAX_SEC, SILENT_SEC = 30, 300, 15       # 울리는 시간, 통화 한도, 둘 다 조용하면 끊는 시간
logging.getLogger("google_genai").setLevel(logging.ERROR)

# ── 소리: 전화는 μ-law 8kHz, Gemini 는 16kHz 를 듣고 24kHz 로 말한다 ──
def _dec(b):
    b = ~b & 0xFF; v = (((b & 15) << 3) + 132 << (b >> 4 & 7)) - 132
    return -v if b & 128 else v
DEC = np.array([_dec(i) for i in range(256)], np.int16)

def enc(pcm):
    x = pcm.astype(np.int32); s = np.where(x < 0, 128, 0); x = np.minimum(np.abs(x), 32635) + 132
    e = np.floor(np.log2(x)).astype(np.int32) - 7
    return (~(s | e << 4 | (x >> (e + 3)) & 15) & 0xFF).astype(np.uint8).tobytes()

END = [{"function_declarations": [{"name": "end_call", "behavior": "NON_BLOCKING",
    "description": "물을 것을 다 물었거나, 상대가 원하지 않거나, 잘못 걸렸거나, 자동응답일 때 작별 인사를 한 뒤 부른다. 전화를 끊는다.",
    "parameters": {"type": "OBJECT", "properties": {
        "done": {"type": "BOOLEAN", "description": "부탁받은 것을 알아냈으면 true"},
        "summary": {"type": "STRING", "description": "부탁한 사람에게 전할 결과. 상대가 실제로 한 말만, 한국어 두세 문장"}}, "required": ["done", "summary"]}}]}]


class Talk:
    def __init__(self, name, task, sender):
        who = f"{sender} 님의 부탁으로" if sender else "부탁을 받고"
        self.prompt = (HERE / "prompt.md").read_text().format(name=name or "상대", who=who, task=task)
        self.ws = self.t0 = None
        self.lines, self.now_said = [], {"상대": "", "AI": ""}      # 대화 글
        self.them, self.ours, self.play_end = bytearray(), bytearray(), 0      # 녹음(8kHz 16비트): 상대, AI. play_end: AI 말이 끝나는 자리(샘플)
        self.result, self.reason, self.last = None, "상대가 끊음", time.monotonic()
        self.over, self.job, self.heard, self.spoke = asyncio.Event(), None, 0.0, 0.0

    def pos(self): return int((time.monotonic() - self.t0) * 8000)

    def flush(self, *who):
        for w in who or self.now_said:
            if t := self.now_said[w].strip(): self.lines.append((time.monotonic() - self.t0, w, t)); print(f"  {w}: {t}", flush=True)
            self.now_said[w] = ""

    async def speak(self, pcm8):
        """전화로 보내고, 실제로 들리는 자리에 녹음한다."""
        at = max(self.pos(), self.play_end); need = at * 2 - len(self.ours)
        if need > 0: self.ours += bytes(need)
        self.ours[at * 2:at * 2 + len(pcm8) * 2] = pcm8.tobytes(); self.play_end = at + len(pcm8)
        u = enc(pcm8)
        for i in range(0, len(u), 1600): await self.ws.send(json.dumps({"event": "media", "media": {"payload": base64.b64encode(u[i:i + 1600]).decode()}}))

    async def phone_to_gemini(self, s):
        up, buf = soxr.ResampleStream(8000, 16000, 1, dtype="int16", quality="MQ"), b""
        async for raw in self.ws:
            m = json.loads(raw)
            if m.get("event") == "stop": return
            if m.get("event") != "media": continue
            x = DEC[np.frombuffer(base64.b64decode(m["media"]["payload"]), np.uint8)]; self.them += x.tobytes(); buf += x.tobytes()
            if np.abs(x.astype(np.int32)).max() > 2000: self.last = self.heard = time.monotonic()      # 글로 나오기 전에 말소리부터 안다
            if len(buf) >= 640:       # 40ms
                y = up.resample_chunk(np.frombuffer(buf, np.int16)); buf = b""
                if len(y): await s.send_realtime_input(audio=types.Blob(data=y.tobytes(), mime_type="audio/pcm;rate=16000"))

    async def gemini_to_phone(self, s):
        down = soxr.ResampleStream(24000, 8000, 1, dtype="int16", quality="MQ")
        while True:
            async for m in s.receive():
                if m.tool_call:
                    for fc in m.tool_call.function_calls:
                        if fc.name == "end_call":       # 다시 부르면 요약만 새것으로 바꾼다
                            self.result, self.reason = dict(fc.args or {}), "통화를 마침"
                            self.job = self.job or asyncio.create_task(self.hang_up())
                if not (c := m.server_content): continue
                if c.interrupted:
                    await self.ws.send(json.dumps({"event": "clear"})); self.flush("AI")
                    cut = self.pos(); del self.ours[cut * 2:]; self.play_end = min(self.play_end, cut)
                if c.input_transcription and c.input_transcription.text: self.flush("AI"); self.now_said["상대"] += c.input_transcription.text; self.last = self.heard = time.monotonic()
                if c.output_transcription and c.output_transcription.text: self.flush("상대"); self.now_said["AI"] += c.output_transcription.text; self.last = self.spoke = time.monotonic()
                for part in (c.model_turn.parts or []) if c.model_turn else []:
                    if part.inline_data and len(x := down.resample_chunk(np.frombuffer(part.inline_data.data, np.int16))): await self.speak(x)
                if c.turn_complete: self.flush()

    async def hang_up(self):
        """바로 끊지 않는다: 작별 인사가 다 들리고 둘 다 조용해질 때까지. 그사이 상대가 말을 이으면 AI 가 답하게 두고 더 기다린다."""
        start = time.monotonic()
        while (now := time.monotonic()) - start < 60:
            await asyncio.sleep(.1)
            answered = self.heard < self.spoke                  # 마지막에 말한 쪽이 AI 인가
            if now - start > 3 and self.pos() > self.play_end + 12000 and now - self.last > (2.5 if answered else 6): break
        self.over.set()

    async def watch(self):
        while True:
            await asyncio.sleep(1)
            if time.monotonic() - self.t0 > MAX_SEC: self.reason = "통화 한도가 지남"; return
            if time.monotonic() - self.last > SILENT_SEC and self.pos() > self.play_end: self.reason = "아무 말이 없어 끊음"; return

    def config(self):
        return types.LiveConnectConfig(response_modalities=["AUDIO"], system_instruction=self.prompt, tools=END, input_audio_transcription={}, output_audio_transcription={},
            realtime_input_config={"automatic_activity_detection": {"silence_duration_ms": 900}},      # 문장 사이에 쉬어도 끝까지 듣는다
            speech_config={"voice_config": {"prebuilt_voice_config": {"voice_name": VOICE}}, "language_code": "ko-KR"})

    async def run(self, ws):
        self.ws, self.t0, self.last = ws, time.monotonic(), time.monotonic()
        try:
            async with self.client.aio.live.connect(model=self.model, config=self.config()) as s:
                await s.send_realtime_input(text="(상대가 전화를 받았다. 인사하고 시작해라)")
                ts = [asyncio.create_task(c) for c in (self.phone_to_gemini(s), self.gemini_to_phone(s), self.watch(), self.over.wait())]
                done, _ = await asyncio.wait(ts, return_when=asyncio.FIRST_COMPLETED)
                for t in ts: t.cancel()
                await asyncio.gather(*ts, return_exceptions=True)
                for t in done:
                    if not t.cancelled() and t.exception(): raise t.exception()
        except Exception as e:
            if self.result is None: self.reason = f"오류: {type(e).__name__}"
        finally:
            self.flush(); await ws.close()

    def save(self, d, name, task):
        n = max(len(self.them), len(self.ours)) // 2
        st = np.zeros((n, 2), np.int16)
        for i, b in enumerate((self.them, self.ours)): x = np.frombuffer(bytes(b), np.int16); st[:len(x), i] = x
        with wave.open(str(d / "call.wav"), "wb") as w: w.setnchannels(2); w.setsampwidth(2); w.setframerate(8000); w.writeframes(st.tobytes())
        r = self.result or {}
        (d / "report.md").write_text("\n".join([f"# {name or '통화'} · {datetime.now():%Y-%m-%d %H:%M}", "", f"- 부탁: {task}", f"- 길이: {n // 8000}초 ({self.reason})",
            f"- 결과: {'알아냄' if r.get('done') else '못 알아냄'}", "", "## 요약", "", r.get("summary") or "(요약 전에 통화가 끝남. 아래 대화를 볼 것)", "", "## 대화", "",
            *[f"- `{int(t) // 60}:{int(t) % 60:02d}` **{w}**: {x}" for t, w, x in self.lines], ""]))


async def main():
    ap = argparse.ArgumentParser(prog="auto-call-assistant", description="등록된 번호로 전화해 부탁받은 것을 묻고 정리한다. 통화료가 나온다.")
    ap.add_argument("number", help="등록된 번호, 또는 끝 네 자리"); ap.add_argument("task", help="무엇을 묻거나 전할지")
    ap.add_argument("--name", default="", help="받는 사람 이름"); ap.add_argument("--from", dest="sender", default="", help="부탁한 사람 이름")
    a = ap.parse_args(); n = re.sub(r"\D", "", a.number)
    if len(n) != 4: n = auth.norm(n)      # 끝 네 자리가 82 로 시작하면 norm 이 국가번호로 안다
    hit = [o for o in auth.owners() if o == n or (len(n) == 4 and o.endswith(n))]
    if len(hit) != 1: sys.exit("등록된 번호가 아니에요" if not hit else "끝자리가 같은 번호가 여럿이에요. 전체 번호로 해 주세요")
    if not live_model.key(HERE): sys.exit("GEMINI_API_KEY 가 없어요")
    if not (HERE.parent / "rtc-audio-phone/phone.ready").exists(): sys.exit("전화 서비스가 꺼져 있어요. 먼저 rtc-audio phone")
    if auth.outgoing(): sys.exit("다른 전화를 걸고 있어요")
    talk, came, ended = Talk(a.name, a.task, a.sender), asyncio.Event(), asyncio.Event()
    talk.client = genai.Client(api_key=live_model.key(HERE), http_options={"api_version": "v1beta"})
    talk.model = await live_model.pick(talk.client, MODEL)
    if MODEL == "latest": talk.model = await live_model.usable(talk.client, talk.model, talk.config())      # 걸기 전에 골라 둔다: 받은 뒤에 기다리게 하지 않는다

    async def accept(ws):
        if came.is_set(): return
        came.set()
        async for raw in ws:
            if json.loads(raw).get("event") == "start": print("✓ 받았어요", flush=True); await talk.run(ws); break
        ended.set()

    async with serve(accept, "127.0.0.1", 0, max_size=2**20) as srv:
        once = auth.new_outgoing(RING + 30, f"ws://127.0.0.1:{srv.sockets[0].getsockname()[1]}")
        try:
            d = await asyncio.to_thread(phone.api, "POST", "", {"To": hit[0], "From": auth.kat()["number"], "Timeout": RING, "Method": "GET",
                                        "Url": "https://" + auth.url().removeprefix("wss://") + "?call=" + once})
        except urllib.error.HTTPError as e: auth.end_outgoing(); sys.exit(f"걸지 못했어요: HTTP {e.code} {e.read(400).decode(errors='replace')}")
        except OSError as e: sys.exit(f"응답을 못 받았어요. 전화가 울릴 수도 있어요: {type(e).__name__}")
        print("거는 중…", flush=True); end = time.monotonic() + RING + 30
        while not came.is_set():
            await asyncio.sleep(1.5); st = ""
            try: st = (await asyncio.to_thread(phone.api, "GET", "/" + d["callId"])).get("status", "")
            except OSError: pass
            if not came.is_set() and (st in phone.ENDED or time.monotonic() > end): auth.end_outgoing(); sys.exit(phone.ENDED.get(st, "결과를 확인하지 못했어요"))
        await ended.wait()
    if talk.t0 is None: sys.exit("통화가 이어지지 않았어요")
    os.umask(0o077); out = OUT / f"{datetime.now():%Y%m%d-%H%M%S}"; out.mkdir(parents=True)
    talk.save(out, a.name, a.task); print(f"\n{(out / 'report.md').read_text()}\n저장: {out}")

if __name__ == "__main__": asyncio.run(main())
