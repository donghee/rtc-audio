"""앞에서 대화할 Live 모델에 접속할 준비를 한다. rtc-audio-live 와 auto-call-assistant 가 같이 쓴다.
모델 이름은 API 의 전체 이름 그대로다: gemini-4-live, qwen-audio-3.1-live, qwen-audio-3.1-realtime-plus (Qwen 은 qwen_live.py)."""
import os, re, sys
from pathlib import Path

DEFAULT = "gemini-4-live"


def key(folder, name):
    """API 키. 찾는 순서: 그 예제 폴더의 .env, 저장소 맨 위 .env, 환경 변수. 없으면 빈 글."""
    for f in (Path(folder) / ".env", Path(__file__).resolve().parent.parent / ".env"):
        try: lines = f.read_text().splitlines()
        except OSError: continue
        for l in lines:
            if m := re.fullmatch(r"\s*(?:export\s+)?" + name + r"\s*=\s*[\"']?([^\"'#\s]+)[\"']?\s*(?:#.*)?", l): return m[1]
    return os.environ.get(name, "")


def missing(folder, model):
    """이 모델을 쓰는 데 없는 키의 이름들."""
    return [n for n in (("DASHSCOPE_API_KEY", "WORKSPACE_ID") if model.startswith("qwen") else ("GEMINI_API_KEY",)) if not key(folder, n)]

def client(folder, model):
    if model.startswith("qwen"):
        import qwen_live
        return qwen_live.Client(key(folder, "DASHSCOPE_API_KEY"), key(folder, "WORKSPACE_ID"))
    from google import genai
    return genai.Client(api_key=key(folder, "GEMINI_API_KEY"), http_options={"api_version": "v1beta"})


if __name__ == "__main__":       # live_model.py <폴더> [모델]: 없는 키의 이름을 알려 준다
    if m := missing(sys.argv[1], (sys.argv[2:] or [DEFAULT])[0]): print(" ".join(m)); raise SystemExit(1)
