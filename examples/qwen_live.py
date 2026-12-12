"""Qwen 의 실시간 음성 모델(알리바바 Model Studio)을 google-genai 의 Live 처럼 쓰게 해 준다. live.py 와 auto_call.py 는 모델 이름만 바꾸면 된다.

  client.aio.live.connect(model, config) → send_realtime_input(audio= / text=), send_tool_response(), receive()

모델은 두 가지고, 주소와 이벤트가 서로 다르다:
  qwen-audio-3.1-live            들으면서 말한다(duplex). Session
  qwen-audio-3.1-realtime-plus   말이 끝나면 답한다. 언어를 정할 수 있고 사용자의 말도 글로 온다. Turns

qwen-audio-3.1-live 가 Gemini 와 다른 점:
  - 말이 없을 때도 빈 소리가 실제 속도로 계속 온다. 빈 소리는 버리고, 말이 그치면 turn_complete 를 만들어 준다.
  - 끼어들면 서버가 스스로 말을 멈춘다(알리는 이벤트는 없다). 받아 둔 소리가 거의 없어서 버릴 것도 없다.
  - 사용자가 한국어로 한 말의 글(input transcription)이 비어서 온다(2026-12 에 확인). 알아듣기는 한다.
  - 이어 하기(session resumption)가 없다. 끊기면 새 대화다.
  - 모델이 도구 대신 "위임"으로 일을 넘길 때가 있다. ask_claude 가 있으면 그것으로 바꾸고, 없으면 못 한다고 답한다.
문서: https://www.alibabacloud.com/help/en/model-studio/qwen-audio-live
      https://www.alibabacloud.com/help/en/model-studio/qwen-audio-realtime-user-guides
"""
import asyncio, base64, json, logging, os, time, uuid
from array import array
from contextlib import asynccontextmanager
from types import SimpleNamespace as NS
from websockets.asyncio.client import connect

log = logging.getLogger("live")
LANGUAGE = os.environ.get("QWEN_LIVE_LANGUAGE", "ko")                             # realtime 모델이 듣고 말하는 언어
FRONT = os.environ.get("QWEN_LIVE_FRONT", "qwen-audio-4.0-realtime-preview")      # 서비스 안에서 말하는 모델. 들으면서 말하기(duplex)는 문서에 이것만 나온다
REGION = os.environ.get("QWEN_LIVE_REGION", "cn-beijing")                         # 키를 만든 지역. 싱가포르는 ap-southeast-1
VOICES = {"zhixia", "yunshu", "xiaoman", "wanfeng", "qingyou", "poxiao", "maiya", "wulong", "xuesong"}
RULES = """

## 꼭 지킬 것

- 한국어로만 말한다. 중국어나 영어 문장을 섞지 않는다. 상대의 말이 짧거나 잘 안 들려도 한국어로 답한다.
- 위에 적힌 일만 한다. 적혀 있지 않은 것은 묻지 않는다.
- 할 일은 말로만 하지 말고 도구(function)를 실제로 부른다."""      # 이것이 없으면 짧은 대답 뒤에 중국어가 나오고 도구를 빼먹었다
SILENT, TURN_END = 60, 0.8      # 이보다 작은 소리는 빈 소리, 말이 이만큼(초) 그치면 한 차례가 끝난 것으로 본다


def schema(s):
    """google-genai 도구의 parameters → JSON Schema (type 이 소문자)"""
    d = s.model_dump(exclude_none=True, mode="json") if hasattr(s, "model_dump") else s
    if isinstance(d, dict): return {k: v.lower() if k == "type" and isinstance(v, str) else schema(v) for k, v in d.items()}
    return [schema(x) for x in d] if isinstance(d, list) else d

def content(**k):
    return NS(session_resumption_update=None, go_away=None, tool_call=None, server_content=NS(**{
        "interrupted": False, "input_transcription": None, "output_transcription": None, "model_turn": None, "turn_complete": False, **k}))


class Session:
    def __init__(self, ws, tools): self.ws, self.tools, self.calls, self.talking, self.loud = ws, tools, set(), False, 0.0

    async def send(self, type, **k): await self.ws.send(json.dumps({"type": type, "event_id": uuid.uuid4().hex, **k}))

    async def send_realtime_input(self, audio=None, text=None):
        if audio is not None: await self.send("session.input_audio.append", audio=base64.b64encode(audio.data).decode())
        if text: await self.send("session.item.create", item={"type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]})

    async def send_tool_response(self, function_responses):
        for r in function_responses:
            out = str((r.response or {}).get("result", ""))
            if (r.response or {}).get("scheduling") == "SILENT": out += " (이미 말했으니 다시 말하지 마라)"
            if r.id.startswith("delegation:"): await self.send("session.commentary.append", delegation_id=r.id[11:], content=out)
            else: await self.send("session.item.create", item={"type": "function_call_output", "call_id": r.id, "output": json.dumps({"result": out}, ensure_ascii=False)})

    def call(self, id, name, args):
        self.calls.add(id)      # 같은 부름이 added, done 으로 두 번 온다
        return NS(session_resumption_update=None, go_away=None, server_content=None, tool_call=NS(function_calls=[NS(id=id, name=name, args=args)]))

    async def receive(self):
        async for raw in self.ws:
            m = json.loads(raw); t = m.get("type")
            if t == "session.output_audio.delta":
                pcm = base64.b64decode(m["delta"]); now = time.monotonic()
                if max(map(abs, array("h", pcm)), default=0) > SILENT: self.talking, self.loud = True, now
                if self.talking: yield content(model_turn=NS(parts=[NS(inline_data=NS(data=pcm))]))      # 말 사이의 짧은 쉼은 그대로 둔다
                if self.talking and now - self.loud > TURN_END: self.talking = False; yield content(turn_complete=True)
            elif t == "session.output_transcript.delta": yield content(output_transcription=NS(text=m.get("delta", "")))
            elif t == "session.input_transcript.delta": yield content(input_transcription=NS(text=m.get("delta") or " "))      # 한국어는 글이 비어서 온다. 말했다는 것만 안다
            elif t == "session.event":
                i = (m.get("event") or {}).get("item") or {}
                if i.get("type") == "function_call" and i.get("status") == "completed" and i["call_id"] not in self.calls:
                    try: args = json.loads(i.get("arguments") or "{}")
                    except ValueError: args = {}
                    yield self.call(i["call_id"], i["name"], args if isinstance(args, dict) else {})
            elif t == "session.delegation.created" and (id := "delegation:" + m["delegation_id"]) not in self.calls:
                if "ask_claude" in self.tools: yield self.call(id, "ask_claude", {"task": m.get("summary", "")})
                else: self.calls.add(id); log.warning("Qwen delegation refused: %s", m.get("summary", "")[:100]); await self.send("session.commentary.append", delegation_id=m["delegation_id"], content="할 수 없는 일이다. 대화만 이어 가라")
            elif t == "error": log.warning("Qwen error: %s", str((m.get("error") or {}).get("message"))[:200])      # 못 이어 갈 오류면 서버가 끊는다
            elif t == "session.closed": raise ConnectionError("closed by Qwen: " + str(m.get("reason")))
        raise ConnectionError("Qwen connection ended")


class Turns(Session):
    """qwen-audio-3.x-realtime-*: 서버가 말의 끝을 알아내고(VAD) 답한다. 도구의 결과와 글 뒤에는 response.create 로 답을 시켜야 한다."""
    def __init__(self, ws, tools): super().__init__(ws, tools); self.idle = asyncio.Event(); self.idle.set()

    async def respond(self):
        try: await asyncio.wait_for(self.idle.wait(), 20)      # 말하는 중에 시키면 오류가 난다
        except TimeoutError: pass
        await self.send("response.create")

    async def send_realtime_input(self, audio=None, text=None):
        if audio is not None: await self.send("input_audio_buffer.append", audio=base64.b64encode(audio.data).decode())
        if text: await self.send("conversation.item.create", item={"type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]}); await self.respond()

    async def send_tool_response(self, function_responses):
        for r in function_responses:
            d = r.response or {}
            await self.send("conversation.item.create", item={"type": "function_call_output", "call_id": r.id, "output": json.dumps({"result": str(d.get("result", ""))}, ensure_ascii=False)})
            if d.get("scheduling") != "SILENT": await self.respond()

    async def receive(self):
        async for raw in self.ws:
            m = json.loads(raw); t = m.get("type")
            if t == "response.audio.delta": yield content(model_turn=NS(parts=[NS(inline_data=NS(data=base64.b64decode(m["delta"])))]))
            elif t == "response.audio_transcript.delta": yield content(output_transcription=NS(text=m.get("delta", "")))
            elif t == "conversation.item.input_audio_transcription.completed": yield content(input_transcription=NS(text=m.get("transcript") or " "))
            elif t == "input_audio_buffer.speech_started": yield content(interrupted=True)      # 소리가 실제보다 빨리 와서, 끼어들면 안 튼 것을 버려야 한다
            elif t == "response.created": self.idle.clear()
            elif t == "response.done": self.idle.set(); yield content(turn_complete=True)
            elif t == "response.function_call_arguments.done" and m["call_id"] not in self.calls:
                try: args = json.loads(m.get("arguments") or "{}")
                except ValueError: args = {}
                yield self.call(m["call_id"], m["name"], args if isinstance(args, dict) else {})
            elif t == "error": log.warning("Qwen error: %s", str((m.get("error") or {}).get("message"))[:200])
        raise ConnectionError("Qwen connection ended")


class Client:
    def __init__(self, key, workspace):
        self.key, self.workspace = key, workspace
        self.aio = NS(live=NS(connect=self.connect))

    @asynccontextmanager
    async def connect(self, model, config):
        tools = [f for t in config.tools or [] for f in t.function_declarations or []]
        voice = config.speech_config.voice_config.prebuilt_voice_config.voice_name
        turns = "-realtime" in model
        async with connect(f"wss://{self.workspace}.{REGION}.maas.aliyuncs.com/api-ws/v1/{'realtime' if turns else 'live'}?model={model}", max_size=None, close_timeout=2,
                           additional_headers={"Authorization": "Bearer " + self.key}) as ws:
            s = (Turns if turns else Session)(ws, {f.name for f in tools})
            fs = [{"name": f.name, "description": f.description, "parameters": schema(f.parameters)} for f in tools]
            setup = {"instructions": config.system_instruction + RULES, "modalities": ["text", "audio"]}
            if turns: setup |= {"voice": voice if voice.endswith("_v3.1") else "longanqian_v3.1", "turn_detection": {"type": "smart_turn_v2"}, "input_audio_transcription": {"language": LANGUAGE},
                                "output_audio": {"language": LANGUAGE}, "tools": [{"type": "function", "function": f} for f in fs]}
            else: setup |= {"model": FRONT, "voice": voice if voice in VOICES else "zhixia", "turn_detection": {"type": "duplex"}, "delegation": {"type": "client"}, "tools": [{"type": "function", **f} for f in fs]}
            await s.send("session.update", session=setup)
            async with asyncio.timeout(15):
                while (m := json.loads(await ws.recv())).get("type") != "session.updated":
                    if m.get("type") == "error": raise RuntimeError("Qwen: " + str((m.get("error") or {}).get("message"))[:200])
            log.info("Qwen settings: %s", json.dumps({k: v for k, v in m["session"].items() if k not in ("instructions", "tools", "id", "object")}, ensure_ascii=False))
            try: yield s
            finally:
                if not turns:
                    try: await s.send("session.close")      # 접속해 있는 시간만큼 돈이 나간다: 바로 닫는다
                    except Exception: pass
