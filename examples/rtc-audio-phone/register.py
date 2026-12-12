"""kat 번호가 전화를 이 서버의 wss:// 주소로 보내게 한다. 사용법: register.py wss://.../stream"""
import json, sys, urllib.error, urllib.request
import auth

c = auth.kat()
req = urllib.request.Request(
    f"https://api.koreaaitel.com/v1/accounts/{c['account']}/numbers/{c['number']}", method="PUT",
    data=json.dumps({"routingType": "stream", "streamUrl": sys.argv[1], "streamAuthToken": auth.token()}).encode(),
    headers={"Authorization": "Bearer " + c["key"], "Content-Type": "application/json",
             "User-Agent": "rtc-audio-phone"})
try:
    with urllib.request.urlopen(req, timeout=20) as r: d = json.load(r)
except urllib.error.HTTPError as e:
    sys.exit(f"번호 등록 실패: HTTP {e.code} {e.read(300).decode(errors='replace')}")
except OSError as e:
    sys.exit(f"번호 등록 실패: {e}")
d = d.get("data", d)
if d.get("routingType") != "stream" or d.get("streamUrl") != sys.argv[1]:
    sys.exit("번호 등록 응답이 요청과 다르다. 콘솔에서 확인하세요.")
print(f"번호 {c['number']} 연결됨")
