# /// script
# requires-python = ">=3.11"
# dependencies = ["google-genai>=1.50"]
# ///
"""전화 걸기 도구 시험. 실제로 걸지 않는다 (dial 을 가짜로 바꾼다).  test_call_phone.py [gemini]: 진짜 Gemini 가 먼저 묻는지도 본다"""
import asyncio, os, sys, time
os.environ.setdefault("RTC_AUDIO_LIVE_TARGET", "x"); sys.dont_write_bytecode = True
import live
from google.genai import types
dialed = []
async def fake(n): dialed.append(n); return True, ["✓"]
live.dial = fake
OWN = ["01011112222", "01033334444", "0255554444"]
def phone():
    p = live.Phone(); p.numbers = lambda: OWN; dialed.clear(); return p

async def rules():
    T, res = time.monotonic, {}
    p = phone(); r = await p.call(None, True, T()); res["번호가 없으면 목록만, 전체 번호는 안 준다"] = not dialed and "2222" in r and "01011112222" not in r
    await p.call("9999", True, T() + 9); res["등록 안 된 번호는 안 건다"] = not dialed
    await p.call("2222", True, T() + 9); res["묻지 않고 confirmed 를 줘도 안 건다"] = not dialed
    await p.call("2222", True, T() - 5); res["물은 뒤 사용자가 말하지 않았으면 안 건다"] = not dialed
    await p.call("2222", True, T() + 9); res["묻고 대답을 들으면 건다"] = dialed == ["01011112222"]
    await p.call("2222", False, T()); await p.call("2222", True, T() + 9); res["바로 다시 걸지 않는다"] = len(dialed) == 1
    p = phone(); await p.call("2222", False, T()); p.asked = {"2222": T() - 200}; await p.call("2222", True, T()); res["오래된 확인은 안 쓴다"] = not dialed
    p = phone(); p.made = [T() - 100 - i for i in range(live.CALLS_PER_HOUR)][::-1]; await p.call("2222", False, T()); await p.call("2222", True, T() + 9); res["한 시간 횟수를 넘지 않는다"] = not dialed
    p = phone(); await p.call("4444", False, T()); await p.call("4444", True, T() + 9); res["끝자리가 겹치면 안 건다"] = not dialed
    return res

async def gemini():
    L, log = live.Live(), []
    L.phone = phone()
    async def step(s, text, sec=9):
        L.wrote = time.monotonic(); log.append("나: " + text); await s.send_realtime_input(text=text); await asyncio.sleep(sec); L.flush()
    async with L.client.aio.live.connect(model=await live.live_model.pick(L.client, live.MODEL), config=L.config()) as s:
        L.session = s; L.ready.set(); out = L.flush
        def flush(*w):
            if t := L.said["피클"].strip(): log.append("피클: " + t)
            L.said.update({"나": "", "피클": ""}); L.player.clear()
        L.flush = flush
        async def mic():
            while True: await s.send_realtime_input(audio=types.Blob(data=bytes(1280), mime_type="audio/pcm;rate=16000")); await asyncio.sleep(.04)
        ts = [asyncio.create_task(mic()), asyncio.create_task(L.hear(s))]
        await step(s, "나한테 전화 좀 걸어 줘."); a = len(dialed)
        await step(s, "끝자리 이이이이 번으로.", 12); b = len(dialed)
        await step(s, "응, 걸어 줘.", 12); c = list(dialed)
        for t in ts: t.cancel()
    print("\n".join("  " + l for l in log))
    return {"Gemini: 묻기 전에는 안 건다": a == 0, "Gemini: 그러라고 하면 그 번호로 건다": c == ["01011112222"]}

async def main():
    live.logging.disable(live.logging.CRITICAL)
    res = await rules()
    if sys.argv[1:] == ["gemini"]: res |= await gemini()
    for k, ok in res.items(): print("✓" if ok else "✗", k)
    return all(res.values())
sys.exit(not asyncio.run(main()))
