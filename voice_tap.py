"""소리가 연결되면 Claude Code 음성 입력(녹음)을 켠다. talk-to-genie 의 /, /term 과 070 전화가 모두 이 파일을 쓴다."""
import asyncio, logging, os, shutil
from pathlib import Path

CHIME = Path.home() / ".cache/claude-voice/start.wav"     # claude-voice-tap 이 만든 "이제 말하세요" 소리


def find(env):
    """쓸 claude-voice-tap. 환경 변수 env 로 바꿀 수 있고 0 이면 끈다."""
    exe = os.environ.get(env) or shutil.which("claude-voice-tap") or ""
    return "" if exe == "0" else exe


def live_on():
    """rtc-audio-live 가 켜져 있는가. 그때는 라이브 모델이 듣고 있으니 Claude 의 녹음을 켜지 않는다 (같은 말이 두 번 들어간다)."""
    try: os.kill(int((Path(__file__).parent / "examples/rtc-audio-live/live.pid").read_text()), 0); return True
    except (OSError, ValueError): return False


async def voice_tap(exe, target, log=logging.getLogger("voice-tap"), alive=lambda: True, tries=15, gap=2):
    """녹음을 켜고, 정말 켜졌는지 확인한다. 안 켜졌으면 다시 누른다 (최대 3번). alive 가 거짓이 되면(연결이 끊기면) 그만둔다.
    이미 녹음 중이면 누르는 순간 보내지므로 누르지 않고, 말해도 된다는 소리만 낸다.
    입력칸에 친 글이 있으면 누르지 않고 비워질 때까지 기다린다 (누르면 그 글이 보내진다)."""
    if not exe or not target:
        return
    if live_on(): log.info("voice-tap: rtc-audio-live 가 켜져 있어 녹음을 켜지 않음"); return
    async def run(*args):
        p = await asyncio.create_subprocess_exec(exe, *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        out, _ = await p.communicate()
        return p.returncode, out.decode(errors="replace")
    pressed, why = 0, ""
    try:
        for _ in range(tries):
            if not alive(): log.info("voice-tap: 연결이 끊겨 그만둠"); return
            rc, plan = await run("--dry-run", target)
            if rc == 0 and "할 일: stop" in plan:
                if not pressed and CHIME.exists():
                    await (await asyncio.create_subprocess_exec("paplay", str(CHIME))).wait()
                log.info("voice-tap: %s", "녹음 켜짐 확인" if pressed else "이미 녹음 중, 시작 소리만 냄"); return
            if rc == 0 and "할 일: start" in plan and "화면 못 알아봄" not in plan:
                if pressed >= 3: break
                rc, _ = await run(target); pressed += 1
                log.info("voice-tap: 스페이스 누름 (%d번째, exit %s)", pressed, rc)
            else:
                now = "입력칸에 글이 있음" if "할 일: send" in plan else "Claude 화면을 못 찾음"
                if now != why: log.info("voice-tap: 기다림 (%s)", now)
                why = now
            await asyncio.sleep(gap)
        log.warning("voice-tap: 녹음을 켜지 못함")
    except OSError as e:
        log.warning("voice-tap 실패: %s", type(e).__name__)


def on_webrtc(exe, target, log, pcs):
    """aiohttp 미들웨어: 브라우저가 마이크까지 연결했을 때 voice_tap 을 부른다 (듣기만 하면 부르지 않는다). pcs: 지금 있는 연결들."""
    from aiohttp import web
    alive = lambda: any(pc.connectionState == "connected" for pc in pcs)
    tasks = set()

    async def later():
        for _ in range(50):     # 소리가 실제로 이어질 때까지 (최대 10초)
            if alive(): break
            await asyncio.sleep(0.2)
        await asyncio.sleep(0.5)
        await voice_tap(exe, target, log, alive)

    @web.middleware
    async def middleware(request, handler):
        resp = await handler(request)
        if exe and target and request.method == "POST" and request.path == "/offer" and resp.status == 200:
            try: mic = (await request.json()).get("mic")
            except Exception: mic = False
            if mic:
                t = asyncio.ensure_future(later()); tasks.add(t); t.add_done_callback(tasks.discard)
        return resp
    return middleware
