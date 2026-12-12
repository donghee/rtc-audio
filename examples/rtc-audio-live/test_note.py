# /// script
# requires-python = ">=3.11"
# dependencies = ["google-genai>=1.50"]
# ///
"""터미널의 Claude 에게 주는 말(NOTE)을 대화마다 첫 일에 한 번만 붙이는지 본다. 터미널에 입력하지 않고, 라이브 모델에도 접속하지 않는다 (가짜로 바꾼다)."""
import asyncio, os, sys, time
os.environ.setdefault("RTC_AUDIO_LIVE_TARGET", "x"); sys.dont_write_bytecode = True
import live
typed, sid, on = [], "a", set()      # on: 이어져 있는 전화
async def calls(): return on
async def run(*c): typed.append(c[-1]) if "-l" in c else None; return ""
async def yes(): return True
async def no(): return False
async def session(): return {"sessionId": sid}
live.run, live.is_claude, live.working, live.someone, live.calls, live.session, live.answer = run, yes, no, no, calls, session, lambda s, mark: mark

async def main():
    global sid, on
    L, res = live.Live(), {}; c = L.claude; L.client = None      # 접속하지 않는다
    async def job():
        await c.ask("일"); return typed[-1].partition(" 일")[2]
    async def call(): await asyncio.wait_for(L.talk(), 20)      # 이어졌다가 바로 끊긴다 (someone 이 늘 아니라고 한다)
    n = await job(); res["첫 일에 붙는다"] = n.startswith(" (Live call:") and f"Agents: {live.parallel.SHOW} unless" in n and "\n" not in n and "{" not in n
    res["다음 일에는 안 붙는다"] = not await job() and not await job()
    sid = "b"; res["창의 Claude 가 새 대화면 다시 한 번"] = bool(await job()) and not await job()
    L.handle, L.ended = "h", time.monotonic(); await call(); res["금방 다시 이어지면 안 붙는다"] = not await job()
    L.handle, L.ended = "h", time.monotonic() - live.RESUME_SEC - 1; await call(); res["새 통화면 다시 한 번"] = bool(await job()) and not await job()
    on = {7}; L.handle, L.ended = "h", time.monotonic(); await call(); res["전화가 새로 이어지면 금방이어도 다시 한 번"] = bool(await job()) and not await job()
    await L.gone(); res["같은 전화가 이어지는 동안은 안 붙는다"] = not await job()
    on = {8}; await L.gone(); res["브라우저로 말하는 중에 온 전화에도 다시 한 번"] = bool(await job()) and not await job()
    for k, v in res.items(): print("✓" if v else "✗", k)
    print(n); sys.exit(not all(res.values()))

asyncio.run(main())
