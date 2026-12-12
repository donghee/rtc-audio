"""가장 새로운 Gemini Live 모델의 이름. rtc-audio-live 와 auto-call-assistant 가 같이 쓴다.
Google 에는 Live 모델의 "latest" 이름이 없어서, 쓸 수 있는 모델 목록에서 gemini-<버전>-live 중 버전이 가장 높은 것을 고른다.
통역용·미리 보기·깊이 생각하는 모델(-translate, -preview, -extended-thinking)은 쓰임이 달라서 뺀다."""
import asyncio, os, re, sys
from pathlib import Path

KNOWN = "gemini-4-live"      # 이 코드로 시험해 본 모델. 목록을 못 받거나 새 모델이 안 맞으면 이것을 쓴다


def key(folder):
    """Gemini API 키. 찾는 순서: 그 예제 폴더의 .env, 저장소 맨 위 .env, 환경 변수 GEMINI_API_KEY. 없으면 빈 글."""
    for f in (Path(folder) / ".env", Path(__file__).resolve().parent.parent / ".env"):
        try: lines = f.read_text().splitlines()
        except OSError: continue
        for l in lines:
            if m := re.fullmatch(r"\s*(?:export\s+)?GEMINI_API_KEY\s*=\s*[\"']?([^\"'#\s]+)[\"']?\s*(?:#.*)?", l): return m[1]
    return os.environ.get("GEMINI_API_KEY", "")


def newest(names):
    found = [(tuple(map(int, m[1].split("."))), m[0]) for n in names if (m := re.fullmatch(r"gemini-(\d+(?:\.\d+)*)-live", n.removeprefix("models/")))]
    return max(found)[1] if found else KNOWN


async def pick(client, wanted="latest"):
    """wanted 가 latest 면 가장 새로운 것, 아니면 그대로."""
    if wanted != "latest": return wanted
    async def names(): return [m.name async for m in await client.aio.models.list(config={"page_size": 1000})]
    try: return newest(await asyncio.wait_for(names(), 4))
    except Exception: return KNOWN


async def usable(client, model, config):
    """model 에 이 설정으로 접속되면 그 이름, 안 되면 시험해 본 모델. 새 모델일 때만 실제로 접속해 본다."""
    if model == KNOWN: return model
    try:
        async with asyncio.timeout(8):
            async with client.aio.live.connect(model=model, config=config): return model
    except Exception: return KNOWN


if __name__ == "__main__": raise SystemExit(0 if key(sys.argv[1]) else 1)      # live_model.py <폴더>: 키가 있는지만 알려 준다
