# /// script
# requires-python = ">=3.11"
# dependencies = ["google-genai>=1.50", "websockets>=15", "soxr", "numpy", "edge-tts"]
# ///
"""전화를 걸지 않는 시험: kat 과 받는 사람을 흉내 내 진짜 Gemini 와 통화하고, 녹음과 보고서를 본다.  test_auto_call.py [결과를 남길 폴더]"""
import asyncio, base64, json, os, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path
tmp = tempfile.TemporaryDirectory(); PORT = "18892"
os.environ.update(RTC_AUDIO_PHONE_DIR=tmp.name, RTC_AUDIO_PHONE_LOCAL_TEST="1", RTC_AUDIO_PHONE_MODE="bridge", RTC_AUDIO_PHONE_PORT=PORT,
                  RTC_AUDIO_PHONE_URL="wss://test.example/stream", RTC_AUDIO_PHONE_PROXY="127.0.0.1", RTC_AUDIO_PHONE_VOICE_TAP="0",
                  AUTO_CALL_DIR=sys.argv[1] if len(sys.argv) > 1 else tmp.name + "/out")
import auto_call as A
import edge_tts, numpy as np
from websockets.asyncio.client import connect
SAY = ["네, 괜찮아요.", "오늘은 목이 좀 아프고 기침이 나요. 열은 없어요.", "아니요, 그게 다예요.", "네, 고마워요. 끊을게요."]
jobs = []

async def ulaw(text):
    mp3 = b"".join([c["data"] async for c in edge_tts.Communicate(text, "ko-KR-InJoonNeural").stream() if c["type"] == "audio"])
    pcm = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", "-", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"], input=mp3, capture_output=True).stdout
    return A.enc(np.frombuffer(pcm, np.int16))

async def callee(url):
    say = [await ulaw(t) for t in SAY]
    once = url.split("call=")[1]
    xml = await asyncio.to_thread(lambda: urllib.request.urlopen(f"http://127.0.0.1:{PORT}/stream?call={once}").read().decode()); assert once in xml
    async with connect(f"ws://127.0.0.1:{PORT}/stream") as ws:
        await ws.send(json.dumps({"event": "start", "start": {"customParameters": {"once": once}}}))
        st = {"end": time.monotonic(), "heard": False}
        async def rx():
            async for raw in ws:
                m = json.loads(raw)
                if m["event"] == "media": st["end"] = max(st["end"], time.monotonic()) + len(base64.b64decode(m["media"]["payload"])) / 8000; st["heard"] = True
                elif m["event"] == "clear": st["end"] = time.monotonic()
        r, buf, t = asyncio.create_task(rx()), b"", time.monotonic()
        while not r.done():
            if not buf and st["heard"] and time.monotonic() - st["end"] > 1 and say: buf = say.pop(0); st["heard"] = False
            f, buf = buf[:160].ljust(160, b"\xff"), buf[160:]
            try: await ws.send(json.dumps({"event": "media", "media": {"payload": base64.b64encode(f).decode()}}))
            except Exception: break
            t += .02; await asyncio.sleep(max(0, t - time.monotonic()))

def api(method, path, body=None):
    if method == "POST": jobs.append(asyncio.run_coroutine_threadsafe(callee(body["Url"]), loop)); return {"callId": "CA1"}
    return {"status": "in-progress"}

async def main():
    global loop; loop = asyncio.get_running_loop(); A.phone.api = api
    srv = await asyncio.create_subprocess_exec("uv", "run", "-q", "--script", "phone_server.py", cwd=A.HERE.parent / "rtc-audio-phone", stderr=-3)
    try:
        await asyncio.sleep(4); sys.argv = ["x", "2222", "오늘 몸 상태가 어떤지, 아픈 데가 있는지 물어봐 줘", "--name", "홍길동", "--from", "김철수"]; await A.main()
    finally: srv.terminate(); await srv.wait()

auth = A.auth; auth.setup(); auth.write(auth.DIR / "registered_phone_numbers", "01011112222\n")
auth.kat = lambda: {"account": "AC0", "key": "sk_0", "number": "07000000000"}
asyncio.run(main())
