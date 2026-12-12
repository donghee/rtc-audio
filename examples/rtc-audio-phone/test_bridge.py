# /// script
# requires-python = ">=3.11"
# dependencies = ["websockets>=15", "edge-tts"]
# ///
"""브리지 모드 시험: 임시 가상 장치와 임시 설정으로 서버를 띄우고, 양방향 시험음과 장치 제거를 확인한다."""
import asyncio, base64, json, math, os, re, subprocess, sys, tempfile, time
from array import array
from pathlib import Path

SPK, MIC = "rtc_phone_test_spk", "rtc_phone_test_mic"
tmp = tempfile.TemporaryDirectory()
os.environ.update(RTC_AUDIO_PHONE_DIR=tmp.name, RTC_AUDIO_PHONE_LOCAL_TEST="1", RTC_AUDIO_PHONE_MODE="bridge", RTC_AUDIO_PHONE_PORT="18792", RTC_AUDIO_PHONE_RECORD=tmp.name + "/rec",
                  RTC_AUDIO_PHONE_BRIDGE_SOURCE=SPK + ".monitor", RTC_AUDIO_PHONE_BRIDGE_SINK=MIC)
HERE = Path(__file__).parent
OWNER = "01000000000"

def linear2ulaw(x):
    s = 0x80 if x < 0 else 0
    x = min(abs(int(x)), 32635) + 132
    e = x.bit_length() - 8
    return ~(s | e << 4 | (x >> (e + 3)) & 15) & 0xFF

def power(pcm, freq):
    """8kHz 소리에서 freq 성분의 진폭."""
    n = max(1, len(pcm))
    a = sum(v * math.cos(2 * math.pi * freq * i / 8000) for i, v in enumerate(pcm))
    b = sum(v * math.sin(2 * math.pi * freq * i / 8000) for i, v in enumerate(pcm))
    return 2 * math.hypot(a, b) / n

def blocks(pcm, freq):
    """20ms 조각별 진폭의 가운데값과, 소리가 빠진 조각의 비율."""
    b = sorted(power(pcm[i:i + 160], freq) for i in range(0, len(pcm) - 160, 160))
    return (b[len(b) // 2], sum(v < b[-1] / 2 for v in b) / len(b)) if b else (0, 1)

def load(name):
    return subprocess.check_output(["pactl", "load-module", "module-null-sink", f"sink_name={name}",
                                    f"sink_properties=device.description={name}"], text=True).strip()

async def main():
    import auth, phone_server as server
    from websockets.asyncio.client import connect
    async def rejected(**params):
        async with connect(f"ws://127.0.0.1:{server.PORT}/stream",
                           additional_headers={"Authorization": "Bearer " + auth.token()}) as ws:
            await ws.send(json.dumps({"event": "start", "start": {"customParameters": params}}))
            try:
                return [m async for m in ws] == []     # 아무것도 안 보내고 끊어야 한다
            except Exception:
                return False
    refused = all([await asyncio.wait_for(rejected(From="01099999999"), 5), await asyncio.wait_for(rejected(), 5),
                   await asyncio.wait_for(rejected(From=OWNER, CallerIdRestricted="true"), 5)])
    # 거는 전화: 일회용 값을 아는 연결만, 한 번만 받는다
    import urllib.error, urllib.request
    def voiceml(once):
        try: return urllib.request.urlopen(f"http://127.0.0.1:{server.PORT}/stream?call={once}&CallId=CA1", timeout=5).read().decode()
        except urllib.error.HTTPError as e: return e.code
    async def dialed(once):
        """"token": 문 앞에서 거절, False: 끊김, True: 이어짐"""
        try:
            async with connect(f"ws://127.0.0.1:{server.PORT}/stream") as ws:
                await ws.send(json.dumps({"event": "start", "start": {"customParameters": {"once": once, "From": OWNER}}}))
                return "media" in await ws.recv()
        except Exception as e: return "token" if "401" in str(e) else False
    dial = {"걸지 않았으면 토큰 없는 연결을 거절한다": await dialed("x") == "token" and await asyncio.to_thread(voiceml, "x") == 404}
    once = auth.new_outgoing(30)
    dial["다른 값은 거절한다"] = await dialed("x") is False and await asyncio.to_thread(voiceml, "x") == 404
    dial["건 전화에 연결 방법을 알려 준다"] = once in str(await asyncio.to_thread(voiceml, once))
    dial["건 전화를 받으면 이어진다"] = await dialed(once) is True
    dial["같은 값은 두 번 못 쓴다"] = await dialed(once) == "token"
    await asyncio.sleep(1)      # 앞 통화가 정리되기를 기다린다
    msgs, got, pend = [], bytearray(), []
    async with connect(f"ws://127.0.0.1:{server.PORT}/stream",
                       additional_headers={"Authorization": "Bearer " + auth.token()}) as ws:
        tone = bytes(linear2ulaw(8000 * math.sin(2 * math.pi * 500 * i / 8000)) for i in range(8000))
        async def tx():                                # 전화 쪽은 500Hz 를 계속 보낸다
            i, t0 = 0, time.monotonic()
            while True:
                f = tone[i % 8000:i % 8000 + 160]; i += 160
                await ws.send(json.dumps({"event": "media", "media": {"payload": base64.b64encode(f).decode()}}))
                await asyncio.sleep(max(0, t0 + i / 8000 - time.monotonic()))
        async def rx():
            end = time.monotonic()
            async for raw in ws:
                m = json.loads(raw); msgs.append(m["event"])
                if m["event"] == "media":
                    d = base64.b64decode(m["media"]["payload"]); got.extend(d)
                    end = max(end, time.monotonic()) + len(d) / 8000
                elif m["event"] == "clear": end = time.monotonic()
                elif m["event"] == "mark":
                    async def later(m=m, at=end):
                        await asyncio.sleep(max(0, at - time.monotonic())); await ws.send(json.dumps(m))
                    pend.append(asyncio.create_task(later()))
        async def record():
            p = await asyncio.create_subprocess_exec("timeout", "1.5", "parec", "-d", MIC + ".monitor", "--format=s16le",
                    "--rate=8000", "--channels=1", "--raw", stdout=asyncio.subprocess.PIPE)
            out, _ = await p.communicate()
            return array("h", out[:len(out) // 2 * 2])
        r = asyncio.create_task(rx())
        t = asyncio.create_task(tx())
        await asyncio.sleep(1)
        before = power(await record(), 500)            # 통화 시작(start) 전에는 이어지지 않는다
        n = len(msgs)                                  # 안내 뒤 clear 다음부터가 브리지 소리
        await ws.send(json.dumps({"event": "start", "start": {"customParameters": {"From": OWNER}}}))
        async with asyncio.timeout(25):
            while True:
                tail = msgs[n:]
                if "mark" in tail and "clear" in tail[tail.index("mark"):]: break
                await asyncio.sleep(0.05)
        tone_p = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=1000:duration=8",
                                   "-f", "wav", "-"], stdout=subprocess.PIPE)
        play = subprocess.Popen(["paplay", "-d", SPK], stdin=tone_p.stdout)
        await asyncio.sleep(1); got.clear(); t0 = time.monotonic()
        mic = await record()
        await asyncio.sleep(1); secs = time.monotonic() - t0
        out = [server.ULAW[b] for b in got]
        res = {**dial, "다른 번호와 번호 숨김은 끊는다": refused,
               "통화 시작 전에는 마이크로 안 간다": before < 20,
               "전화 → 마이크 (500Hz)": blocks(mic, 500)[0] > 6000,
               "전화 → 마이크가 끊기지 않는다": blocks(mic, 500)[1] < 0.05,
               "스피커 → 전화 (1000Hz)": power(out, 1000) > 500,
               "전화로 실시간 속도": abs(len(out) / 8000 / secs - 1) < 0.15,
               "전화 소리가 전화로 되돌아가지 않는다": power(out, 500) < 100}
        print(f"  시작 전 {before:.0f} · 마이크 {blocks(mic, 500)[0]:.0f} (빠짐 {blocks(mic, 500)[1]:.0%}) · 전화 {power(out, 1000):.0f} · "
              f"되돌림 {power(out, 500):.0f} · 속도 {len(out) / 8000 / secs:.2f}배")
        def short(kind):                               # {번호: 이름 또는 연결된 장치 번호}
            return dict(l.split("\t")[:2] for l in subprocess.check_output(["pactl", "list", "short", kind], text=True).splitlines())
        devs = {"sink-inputs": ("sinks", MIC), "source-outputs": ("sources", SPK + ".monitor")}
        # 시험 장치에는 서버만 붙어 있으므로, 거기 붙은 흐름이 서버의 흐름이다
        ours = {k: {i for i, d in short(k).items() if short(dk).get(d) == name} for k, (dk, name) in devs.items()}
        res["서버의 흐름 두 개를 찾았다"] = all(len(v) == 1 for v in ours.values())
        # 통화 중에 장치가 사라지면 다른 장치로 옮겨 붙지 않고 끊어야 한다
        subprocess.run(["pactl", "unload-module", mods.pop(MIC)], check=True)
        subprocess.run(["pactl", "unload-module", mods.pop(SPK)], check=True)
        moved = False
        for _ in range(20):
            moved |= any(i in ours[k] and d in short(dk) for k, (dk, _n) in devs.items() for i, d in short(k).items())
            await asyncio.sleep(0.05)
        res["다른 장치로 옮겨 붙지 않는다"] = not moved
        play.kill()
        try:
            await asyncio.wait_for(r, 25); res["장치가 사라지면 끊는다"] = True
        except TimeoutError:
            res["장치가 사라지면 끊는다"] = False
        t.cancel(); play.kill(); tone_p.kill()
        await asyncio.gather(t, return_exceptions=True)
    import wave
    await asyncio.sleep(0.5); recs = sorted(Path(tmp.name, "rec").glob("*.wav")); last = recs[-1] if recs else None
    if last:
        with wave.open(str(last)) as w: x = array("h", w.readframes(w.getnframes())); shape = (w.getnchannels(), w.getframerate())
        mid = len(x) // 2 * 2; them, ours = x[0:mid:2], x[1:mid:2]; best = lambda p, f: max(power(p[i:i + 8000], f) for i in range(0, max(1, len(p) - 8000), 4000))
        at = max(range(0, max(1, len(ours) - 8000), 2000), key=lambda i: power(ours[i:i + 8000], 1000))      # 안내 말이 아니라 시험음이 들린 1초
        t, o = them[at:at + 8000], ours[at:at + 8000]; v = [round(power(*a)) for a in ((t, 500), (o, 1000), (t, 1000), (o, 500))]; print("  녹음 왼쪽500·오른쪽1000·왼쪽1000·오른쪽500", v, shape)
        res["통화를 녹음한다 (왼쪽 상대, 오른쪽 우리)"] = shape == (2, 8000) and v[0] > 6000 and v[1] > 500 and v[2] < 100 and v[3] < 100
        res["파일 이름에 시각, 건 번호, 받은 번호, 길이가 있다"] = re.fullmatch(r"\d{8}-\d{6}_" + OWNER + r"-to-(\d+|unknown)_\d+m\d\ds\.wav", last.name) is not None
        res["녹음은 나만 읽을 수 있다"] = last.stat().st_mode & 0o77 == 0 
    else: res["통화를 녹음한다"] = False
    for k, ok in res.items(): print("✓" if ok else "✗", k)
    return all(res.values())

if __name__ == "__main__":
    mods, srv = {}, None
    try:
        for s in (SPK, MIC): mods[s] = load(s)
        subprocess.run([sys.executable, "auth.py", "setup"], cwd=HERE, check=True, stdout=subprocess.DEVNULL)
        (Path(tmp.name) / "registered_phone_numbers").write_text(OWNER)
        srv = subprocess.Popen([sys.executable, "phone_server.py"], cwd=HERE)
        time.sleep(2)
        ok = asyncio.run(main())
    finally:
        if srv: srv.terminate(); srv.wait()
        for m in mods.values(): subprocess.run(["pactl", "unload-module", m])
        tmp.cleanup()
    sys.exit(0 if ok else 1)
