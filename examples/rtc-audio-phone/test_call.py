# /// script
# requires-python = ">=3.11"
# dependencies = ["websockets>=15", "edge-tts"]
# ///
"""kat 흉내 클라이언트. 실제 시간 속도로 음성을 보내고, 받은 답을 다시 받아써서 보여 준다."""
import asyncio, base64, json, os, sys, time
from websockets.asyncio.client import connect
import auth, phone_server as server      # 서버는 RTC_AUDIO_PHONE_MODE=claude 로 띄운다

async def speech(text):
    b = b"".join([c async for c in server.tts(text)])
    return b + b"\xff" * (-len(b) % 160)

async def call(questions, frm):
    out, marks, ev = bytearray(), [], asyncio.Queue()
    async with connect(f"ws://127.0.0.1:{server.PORT}/stream",
                       additional_headers={"Authorization": "Bearer " + auth.token()}) as ws:
        async def rx():
            play_end = time.monotonic()
            async for raw in ws:
                m = json.loads(raw)
                if m["event"] == "media":
                    d = base64.b64decode(m["media"]["payload"]); out.extend(d)
                    play_end = max(play_end, time.monotonic()) + len(d) / 8000
                elif m["event"] == "clear": await ev.put(("clear", time.monotonic())); play_end = time.monotonic()
                elif m["event"] == "mark":
                    async def later(m=m, at=play_end):
                        await asyncio.sleep(max(0, at - time.monotonic())); await ws.send(json.dumps(m))
                    marks.append(asyncio.create_task(later())); await ev.put(("mark", time.monotonic()))
            await ev.put(("closed", 0))
        r = asyncio.create_task(rx())
        await ws.send(json.dumps({"event": "start", "start": {"customParameters": {"From": frm}}}))
        async def play(b):
            for i in range(0, len(b), 160):
                await ws.send(json.dumps({"event": "media", "media": {"payload": base64.b64encode(b[i:i+160]).decode()}}))
                await asyncio.sleep(0.02)
        async def wait_reply(quiet=6, limit=90):
            first, last, t0 = None, time.monotonic(), time.monotonic()
            while time.monotonic() - t0 < limit:
                n = len(out); await play(b"\xff" * 1600)
                if len(out) > n: first = first or time.monotonic(); last = time.monotonic()
                if first and time.monotonic() - last > quiet: break
            return first
        try:
            k, _ = await asyncio.wait_for(ev.get(), 15)
        except TimeoutError: return "무응답"
        if k == "closed": return "끊김"
        await wait_reply(2, 10)
        print("첫 인사:", server._stt(bytes(out))); out.clear()
        for q in questions:
            await play(await speech(q)); t = time.monotonic()
            first = await wait_reply()
            print(f"Q: {q}\nA({(first or 0) - t:.1f}s): {server._stt(bytes(out)) if out else '(없음)'}"); out.clear()
        return "정상"

if __name__ == "__main__":
    own = auth.owners()[0]
    print(asyncio.run(call(sys.argv[1:] or ["안녕하세요. 지금 무슨 일을 할 수 있어요?"], own)))
