"""본인 확인(발신 번호)과 설정. 비밀 값은 ~/.config/rtc-audio-phone (0600)."""
import getpass, hmac, json, os, re, secrets, sys, time
from pathlib import Path

DIR = Path(os.environ.get("RTC_AUDIO_PHONE_DIR", Path.home() / ".config/rtc-audio-phone"))

def write(path, text):
    DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f: f.write(text)
    os.replace(tmp, path)

def token(): return (DIR / "stream_token").read_text().strip()

def norm(n):
    n = re.sub(r"\D", "", n)
    return "0" + n[2:] if n.startswith("82") else n

NUMBERS = DIR / "registered_phone_numbers"      # 등록된 번호. 한 줄에 하나씩
if (DIR / "owner").exists() and not NUMBERS.exists(): (DIR / "owner").rename(NUMBERS)      # 예전 이름

def owners():
    """등록된 번호들: 우리에게 걸 수 있고, 우리가 걸 수 있다."""
    f = NUMBERS
    return [o for l in (f.read_text().splitlines() if f.exists() else []) if len(o := norm(l)) >= 9]

def any_caller():
    """아무 번호나 받는가 (시험용). auth.py any on|off"""
    return (DIR / "any_caller").exists()

def is_owner(n):
    n = norm(n)
    return any([hmac.compare_digest(n, o) for o in owners()])

def port(): return int(os.environ.get("RTC_AUDIO_PHONE_PORT") or 8792)

def new_outgoing(sec, relay="", to=""):
    """거는 전화(call.py) 하나에만 쓰는 값. 서버는 이 값을 아는 연결만 우리가 건 전화로 본다.
    relay: 받은 통화를 가상 장치 대신 넘길 이 컴퓨터의 ws:// 주소 (auto-call-assistant). to: 건 번호 (녹음 파일 이름에 쓴다)."""
    once = secrets.token_urlsafe(32)
    write(DIR / "outgoing", json.dumps({"once": once, "until": time.time() + sec, "relay": relay, "to": to}))
    return once

def outgoing():
    """지금 걸고 있는 전화의 일회용 값. 없거나 시간이 지났으면 빈 글."""
    try: d = json.loads((DIR / "outgoing").read_text())
    except (OSError, ValueError): return ""
    return d["once"] if time.time() < d["until"] else ""

def outgoing_info(key):
    try: return json.loads((DIR / "outgoing").read_text()).get(key, "") if outgoing() else ""
    except (OSError, ValueError): return ""

def is_outgoing(once):
    now = outgoing()
    return bool(now) and hmac.compare_digest(once.encode(), now.encode())

def end_outgoing(): (DIR / "outgoing").unlink(missing_ok=True)

def setup():
    if not (DIR / "stream_token").exists(): write(DIR / "stream_token", secrets.token_urlsafe(32))

def ask_owner():
    n = norm(input("전화를 걸 본인 휴대전화 번호: "))
    if not re.fullmatch(r"01\d{8,9}", n): sys.exit("휴대전화 번호 모양이 아니다")
    write(NUMBERS, n)

def add_owner(n):
    """걸 수 있는 번호를 하나 더한다. 집 전화·070 도 된다. 이 번호도 본인 번호와 권한이 같다."""
    n = norm(n)
    if not re.fullmatch(r"0\d{8,10}", n): sys.exit("전화번호 모양이 아니다 (지역번호까지)")
    if n == kat()["number"]: sys.exit("받을 070 번호는 넣을 수 없다")
    if n not in owners(): write(NUMBERS, "\n".join([*owners(), n]) + "\n")
    print("걸 수 있는 번호 %d개" % len(owners()))

def del_owner(n):
    n, own = norm(n), owners()
    if n not in own: sys.exit("목록에 없는 번호다")
    if len(own) == 1: sys.exit("마지막 번호는 지울 수 없다. 바꾸려면: auth.py owner")
    write(NUMBERS, "\n".join(o for o in own if o != n) + "\n")
    print("걸 수 있는 번호 %d개" % len(owners()))

def dotenv():
    """이 폴더의 .env 를 읽는다 (이름=값, 따옴표와 export 는 있어도 된다). 값은 실행하지 않는다."""
    out = {}
    try: lines = (Path(__file__).resolve().parent / ".env").read_text().splitlines()
    except OSError: return out
    for l in lines:
        if m := re.fullmatch(r"\s*(?:export\s+)?(\w+)\s*=\s*(\"[^\"]*\"|'[^']*'|[^#]*?)\s*(?:#.*)?", l):
            v = m[2]
            out[m[1]] = v[1:-1] if v[:1] in ("'", '"') else v
    return out

def kat():
    """kat 계정·키·070 번호. .env 의 KAT_API_ACCOUNT_ID, KAT_API_KEY, KAT_PHONE_NUMBER 가 저장된 값보다 먼저다."""
    try: c = json.loads((DIR / "kat.json").read_text())
    except (OSError, ValueError): c = {}
    e = dotenv()
    return {"account": e.get("KAT_API_ACCOUNT_ID") or c.get("account", ""),
            "key": e.get("KAT_API_KEY") or c.get("key", ""), "number": norm(e.get("KAT_PHONE_NUMBER") or c.get("number", ""))}

def kat_problem():
    """kat 값의 모양에서 바로 알 수 있는 실수. 값은 보여 주지 않는다. 없으면 빈 글."""
    c = kat()
    if not re.fullmatch(r"AC\w+", c["account"]): return "kat 계정 ID 는 AC 로 시작하는 영숫자여야 해요 (KAT_API_ACCOUNT_ID)"
    if not re.fullmatch(r"sk_[\w\-]+", c["key"]): return "kat API 키는 sk_ 로 시작하고 빈칸이나 다른 글자가 없어야 해요 (KAT_API_KEY)"
    if not re.fullmatch(r"0\d{8,11}", c["number"]): return "받을 전화번호 모양이 아니에요 (KAT_PHONE_NUMBER)"
    if is_owner(c["number"]): return "받을 번호가 내 휴대전화 번호와 같아요. kat 의 070 번호를 넣으세요 (KAT_PHONE_NUMBER)"
    return ""

def ask_kat():
    """.env 에 있는 것은 묻지도, 따로 저장하지도 않는다."""
    e, c = dotenv(), {}
    if e.get("KAT_API_ACCOUNT_ID"): print("kat 계정 ID: .env 의 KAT_API_ACCOUNT_ID 사용")
    else: c["account"] = input("kat 계정 ID (AC로 시작): ").strip()
    if e.get("KAT_API_KEY"): print("kat API 키: .env 의 KAT_API_KEY 사용")
    else: c["key"] = getpass.getpass("kat API 키 (화면에 안 보임): ").strip()
    if e.get("KAT_PHONE_NUMBER"): print("070 번호: .env 의 KAT_PHONE_NUMBER 사용")
    else: c["number"] = norm(input("받을 070 번호 (내 휴대전화 번호 아님): "))
    write(DIR / "kat.json", json.dumps(c))

def url():
    """kat 이 접속할 바깥 주소(nginx). 환경 변수가 저장된 값보다 먼저다."""
    f = DIR / "url"
    return os.environ.get("RTC_AUDIO_PHONE_URL") or (f.read_text().strip() if f.exists() else "")

def ask_url():
    u = input("nginx 바깥 주소 (예: wss://phone.example.com/stream): ").strip()
    if not re.fullmatch(r"wss://[^/\s]+/stream", u): sys.exit("wss://이름/stream 모양이어야 한다")
    write(DIR / "url", u)

if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    need = ((bool(url()), ask_url), (NUMBERS.exists(), ask_owner), (all(kat().values()), ask_kat))
    if cmd == "ready":      # 묻지 않고, 다 갖춰졌는지만 알려 준다
        sys.exit(0 if (DIR / "stream_token").exists() and all(ok for ok, _ in need) else 1)
    if cmd == "check-kat": print(p := kat_problem()); sys.exit(1 if p else 0)
    if cmd == "show-url": print(url()); sys.exit()
    if cmd == "owners": print("\n".join(owners())); sys.exit()
    if cmd == "any":
        if sys.argv[2:] == ["on"]: write(DIR / "any_caller", "")
        elif sys.argv[2:] == ["off"]: (DIR / "any_caller").unlink(missing_ok=True)
        print("아무 번호나 받음 (주의: 누구나 이 컴퓨터에 말로 시킬 수 있다)" if any_caller() else "허용한 번호만 받음"); sys.exit()
    if cmd in ("owner-add", "owner-del"):
        if len(sys.argv) != 3: sys.exit(f"사용법: auth.py {cmd} 전화번호")
        {"owner-add": add_owner, "owner-del": del_owner}[cmd](sys.argv[2]); sys.exit()
    setup()
    if cmd == "init":       # 빠진 것만 묻는다
        for ok, ask in need:
            if not ok: ask()
        if p := kat_problem(): sys.exit("✗ " + p)
    elif cmd in ("url", "owner", "kat"): {"url": ask_url, "owner": ask_owner, "kat": ask_kat}[cmd]()
    elif cmd != "setup": sys.exit("사용법: auth.py init|ready|setup|show-url|url|owner|kat|owners|owner-add 번호|owner-del 번호|any on·off")
