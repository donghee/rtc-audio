"""070 번호로 전화를 건다: call.py 전화번호.  허용한 번호(auth.py owners)로만 건다. 통화료가 나온다.

상대가 받으면 kat 이 우리 주소(/stream?call=일회용 값)에서 VoiceML 을 가져가고, 그대로 phone_server.py 의 /stream 에 이어진다.
"""
import json, sys, time, urllib.error, urllib.request
from pathlib import Path
import auth

RING = 30      # 초. 이만큼 안 받으면 그만둔다
ENDED = {"completed": "통화가 끝났어요", "no-answer": "받지 않았어요", "busy": "상대가 통화 중이에요", "rejected": "상대가 거절했어요",
         "canceled": "취소됐어요", "failed": "걸지 못했어요"}

def api(method, path, body=None):
    c = auth.kat()
    req = urllib.request.Request(f"https://api.koreaaitel.com/v1/accounts/{c['account']}/calls{path}", method=method,
        data=json.dumps(body).encode() if body else None,
        headers={"Authorization": "Bearer " + c["key"], "Content-Type": "application/json", "User-Agent": "rtc-audio-phone"})
    with urllib.request.urlopen(req, timeout=20) as r: d = json.load(r)
    return d.get("data", d)

def on_call():
    port = ":%04X" % auth.port()
    with open("/proc/net/tcp") as f:
        return any(x[1].endswith(port) and x[3] == "01" for x in map(str.split, f))      # 01: ESTABLISHED

def main(to):
    to = auth.norm(to)
    if not auth.is_owner(to): sys.exit("허용한 번호로만 걸 수 있어요. 더하려면: python3 auth.py owner-add 번호 (그 번호로 걸려 오는 전화도 받게 돼요)")
    if not (Path(__file__).parent / "phone.ready").exists(): sys.exit("전화 서비스가 꺼져 있어요. 먼저 rtc-audio phone")
    if on_call(): sys.exit("이미 통화 중이에요")
    if auth.outgoing(): sys.exit("방금 건 전화가 아직 울리고 있어요")
    once = auth.new_outgoing(RING + 30, to=to)
    try:
        d = api("POST", "", {"To": to, "From": auth.kat()["number"], "Timeout": RING, "Method": "GET",
                             "Url": "https://" + auth.url().removeprefix("wss://") + "?call=" + once})
    except urllib.error.HTTPError as e:
        auth.end_outgoing(); sys.exit(f"걸지 못했어요: HTTP {e.code} {e.read(300).decode(errors='replace')}")
    except OSError as e:      # 요청이 갔는지 모른다. 다시 걸면 두 번 걸릴 수 있다
        sys.exit(f"응답을 못 받았어요. 전화가 울릴 수도 있어요: {e}")
    print("거는 중…", flush=True)
    end, status = time.monotonic() + RING + 30, ""
    while time.monotonic() < end:
        time.sleep(1.5)
        try: status = api("GET", "/" + d["callId"]).get("status", "")
        except OSError: continue
        if status == "in-progress": print("✓ 상대가 받았어요"); return
        if status in ENDED:
            auth.end_outgoing(); print(ENDED[status]); sys.exit(0 if status == "completed" else 1)
    auth.end_outgoing(); sys.exit(f"결과를 확인하지 못했어요 (마지막 상태: {status or '모름'})")

if __name__ == "__main__":
    if len(sys.argv) != 2: sys.exit("사용법: rtc-audio-phone call 전화번호")
    main(sys.argv[1])
