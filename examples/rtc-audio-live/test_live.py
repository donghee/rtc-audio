# /// script
# requires-python = ">=3.11"
# dependencies = ["google-genai>=1.50", "edge-tts"]
# ///
"""실제 라이브 모델과 Claude 로 하는 시험: 임시 가상 장치에서 한국어 음성으로 말을 걸고, 답이 나오기까지의 시간을 잰다.
  test_live.py <Claude 가 도는 tmux 창> [녹음을 남길 wav]"""
import asyncio, os, re, subprocess, sys, time, wave
from array import array
MIC, SPK = "live_test_mic", "live_test_spk"
import edge_tts

SAY = [("잡담", "안녕하세요. 오늘 저녁 메뉴 하나만 추천해 주세요.", 9),
       ("일 맡기기", "지금 작업 폴더에 파일이 몇 개 있는지 클로드한테 확인해 달라고 해 주세요.", 5),
       ("일하는 동안 잡담", "그동안 하나만 물어볼게요. 대한민국에서 제일 높은 산이 뭐예요?", 35),
       ("긴 말", "수중로봇이 뭔지 아주 길고 자세하게 설명해 주세요.", 7),
       ("끼어들기", "잠깐만요. 그만하고 한 문장으로만 말해 주세요.", 12)]

async def speech(text):
    mp3 = b"".join([c["data"] async for c in edge_tts.Communicate(text, "ko-KR-InJoonNeural").stream() if c["type"] == "audio"])
    return subprocess.run(["ffmpeg", "-loglevel", "error", "-i", "-", "-af", "areverse,silenceremove=1:0:-45dB,areverse,aresample=8000,aresample=16000",
                           "-ac", "1", "-f", "s16le", "-"], input=mp3, capture_output=True).stdout      # 전화 음질로

async def main(target, out):
    said = [(n, await speech(t), w) for n, t, w in SAY]
    p = lambda *a, **k: asyncio.create_subprocess_exec(*a, **k)
    rec = await p("parec", "-d", SPK + ".monitor", "--format=s16le", "--rate=16000", "--channels=1", "--raw", "--latency-msec=20", stdout=-1)
    live = await p("uv", "run", "-q", "--script", "live.py", env={**os.environ, "RTC_AUDIO_LIVE_TARGET": target, "RTC_AUDIO_LIVE_MIC_SINK": MIC, "RTC_AUDIO_LIVE_SPEAKER": SPK}, stdout=-1)
    log = []
    async def logs():
        async for l in live.stdout: log.append(l.decode()); print(l.decode(), end="", flush=True)
    lt = asyncio.create_task(logs())
    await asyncio.sleep(4)
    mic = await p("pacat", "--playback", "-d", MIC, "--format=s16le", "--rate=16000", "--channels=1", "--raw", "--latency-msec=40", stdin=-1)
    heard, loud, send = bytearray(), [], bytearray()
    async def listen():
        while True:
            b = await rec.stdout.readexactly(640); heard.extend(b); a = array("h", b)
            if max(map(abs, a)) > 600: loud.append(time.monotonic())
    async def speak():
        t = time.monotonic()
        while True:
            c = bytes(send[:640]); del send[:640]; mic.stdin.write(c.ljust(640, b"\0")); await mic.stdin.drain()
            t += .02; await asyncio.sleep(max(0, t - time.monotonic()))
    ts = [asyncio.create_task(listen()), asyncio.create_task(speak())]
    res = []
    try:
        await asyncio.sleep(9); res.append(("연결되면 인사한다", bool(loud), ""))
        for name, pcm, wait in said:
            send.extend(pcm); start = time.monotonic(); end = start + len(pcm) / 32000; await asyncio.sleep(len(pcm) / 32000 + wait)
            after = [t for t in loud if t > end]
            if name == "끼어들기":
                stop = next((b for a, b in zip([start, *[t for t in loud if t > start]], [*[t for t in loud if t > start], 1e12]) if b - a > .5), None)
                i = [t for t in loud if t > start]; gap = next((a for a, b in zip(i, i[1:]) if b - a > .5), i[-1] if i else start)
                res.append((name + ": 말을 멈춘다", gap - start < len(pcm) / 32000 + 1, f"{gap - start:.1f}초 뒤"))
            res.append((name + ": 답한다", bool(after), f"{after[0] - end:.1f}초" if after else ""))
    finally:
        for t in ts: t.cancel()
        mic.kill(); await asyncio.sleep(6); live.terminate(); rec.kill(); await live.wait(); await lt
        if out:
            with wave.open(out, "wb") as w: w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(bytes(heard))
    done = next((i for i, l in enumerate(log) if " done [" in l), len(log))
    res.append(("맡긴 일의 결과를 말로 전한다", any("Pickle:" in l and re.search(r"파일|개", l) for l in log[done:]), ""))
    for n, ok, x in res: print("✓" if ok else "✗", n, x)
    return all(ok for _, ok, _ in res)

if __name__ == "__main__":
    mods = [subprocess.check_output(["pactl", "load-module", "module-null-sink", "sink_name=" + s, "channels=1"], text=True).strip() for s in (MIC, SPK)]
    try: ok = asyncio.run(main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else ""))
    finally:
        for m in mods: subprocess.run(["pactl", "unload-module", m])
    sys.exit(not ok)
