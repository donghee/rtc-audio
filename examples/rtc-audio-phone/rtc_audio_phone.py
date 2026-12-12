# /// script
# requires-python = ">=3.12,<3.14"
# dependencies = ["aiortc>=1.17", "aiohttp>=3.9", "fonttools>=4.40", "brotli"]
# ///
"""rtc-audio-phone: WebRTC 마이크·스피커 버튼 대신 070 전화 링크를 두고, 아래에 tmux 터미널을 붙인 페이지.

터미널(/tty/)은 rtc-audio-term 의 코드를 그대로 import 해서 쓴다. 전화를 받는 쪽은 phone.sh / phone_server.py 다.
이 페이지는 같은 네트워크에만 열고 바깥으로 내보내지 않는다(nginx 는 phone_server.py 의 /stream 만 잇는다).
실행은 같은 폴더의 rtc-audio-phone start 로 한다.
"""
import os, sys
from urllib.parse import urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
TARGET, READONLY = os.environ.get("RTC_AUDIO_PHONE_TARGET", ""), os.environ.get("RTC_AUDIO_PHONE_READONLY", "0")
os.environ.update(RTC_AUDIO_TERM_TARGET=TARGET, RTC_AUDIO_TERM_READONLY=READONLY)
sys.path.insert(0, os.path.join(HERE, "..", "rtc-audio-term"))
import rtc_audio_term as term   # 터미널 페이지·웹소켓, rtc-audio 본체(term.rtc)
sys.path.append(HERE)
import auth
from aiohttp import web

PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,user-scalable=no">
<meta name="apple-mobile-web-app-capable" content="yes"><meta name="theme-color" content="#111">
<meta name="format-detection" content="telephone=no">
<title>RTC Audio Phone</title>
<style>
html,body{margin:0;height:100%;background:#111;color:#eee;font-family:-apple-system,sans-serif}
body{display:flex;flex-direction:column}
#t{display:flex;flex-direction:column;align-items:center;padding:1rem 0 .6rem;color:inherit;text-decoration:none;
   -webkit-tap-highlight-color:transparent;-webkit-user-select:none;user-select:none}
#c{width:4.5rem;height:4.5rem;border-radius:50%;display:flex;align-items:center;justify-content:center;background:#2a2a2a;
   color:#777;transition:background .3s,box-shadow .3s}
.on #c{background:#248a3d;color:#fff;box-shadow:0 0 0 .4rem rgba(48,209,88,.22)}.on:active #c{background:#1b6b2f}
#t:focus-visible{outline:2px solid #8ab4f8;outline-offset:-4px}
#s{margin-top:.6rem;font-size:1rem;color:#999;min-height:1.3em;font-variant-numeric:tabular-nums}.on #s{color:#eee}
#r{display:flex;align-items:center;justify-content:center;gap:1.2rem;padding:0 1rem}#t{flex:none}
#n{margin:0;max-width:21rem;font-size:.95rem;line-height:1.5;color:#bbb;}#n b{color:#fff}
.busy #c{background:#b26a00;color:#fff;box-shadow:0 0 0 .4rem rgba(255,159,10,.22)}.busy #s{color:#ffb340}
#f{border:0;width:100%;flex:1;min-height:0;background:#000}
</style></head>
<body><div id="r"><a id="t"><div id="c"><svg width="34" height="34" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path
 d="M6.6 10.8a15 15 0 0 0 6.6 6.6l2.2-2.2a1 1 0 0 1 1-.25 11.4 11.4 0 0 0 3.6.57 1 1 0 0 1 1 1V20a1 1 0 0 1-1 1A17 17 0 0 1 3 4a1 1 0 0 1 1-1h3.5a1 1 0 0 1 1 1c0 1.25.2 2.45.57 3.57a1 1 0 0 1-.25 1z"/></svg></div>
<div id="s" role="status">Checking…</div></a>
<p id="n"><b>Speak after the rising chime.</b> It is not always listening.</p></div>
<iframe id="f" title="terminal" src="/tty/"></iframe>
<script>
// 전화를 받을 준비가 됐을 때만 원을 tel: 링크로 만든다. 준비가 안 됐을 때 걸면 아무도 받지 않기 때문
const t=document.getElementById('t'),s=document.getElementById('s');
function show(on,text,number,busy){t.className=on?'on':busy?'busy':'';s.textContent=text;
  if(on)t.href='tel:'+number;else t.removeAttribute('href');}
async function check(){
  try{const r=await fetch('/phone',{cache:'no-store'});if(!r.ok)throw 0;const p=await r.json();
    if(!p.number)show(false,'No phone number yet · run rtc-audio-phone setup');
    else if(!p.ready)show(false,p.display+' · not answering');
    else if(p.busy)show(false,'On a call · '+p.display,null,true);   // 한 번에 한 통화만 받는다
    else show(true,'Call '+p.display,p.number);
  }catch(e){show(false,'Server not reachable');}
}
check();setInterval(check,5000);
document.addEventListener('visibilitychange',()=>{if(!document.hidden)check();});
</script></body></html>"""


def ready():
    """phone.sh 가 번호 등록까지 끝내고 살아 있는가."""
    try:
        with open(os.path.join(HERE, "phone.ready")) as f:
            os.kill(int(f.read()), 0)
        return True
    except (OSError, ValueError):
        return False


def busy():
    """지금 통화 중인가: 중계 서버(phone_server.py)의 포트에 이어진 연결이 있는지 본다."""
    port = ":%04X" % int(os.environ.get("RTC_AUDIO_PHONE_PORT") or 8792)
    try:
        with open("/proc/net/tcp") as f:
            return any(x[1].endswith(port) and x[3] == "01" for x in map(str.split, f))      # 01: ESTABLISHED
    except OSError:
        return False


async def index(request):
    return web.Response(text=PAGE, content_type="text/html")


async def phone(request):
    n = auth.kat()["number"]
    display = "%s-%s-%s" % (n[:3], n[3:-4], n[-4:]) if len(n) >= 10 else n
    return web.json_response({"number": n, "display": display, "ready": ready(), "busy": busy()})


@web.middleware
async def same_origin(request, handler):
    """다른 웹사이트가 이 브라우저를 통해 터미널 웹소켓에 붙어 입력하는 것을 막는다."""
    if request.path == "/tty/ws" and urlsplit(request.headers.get("Origin", "")).netloc != request.host:
        raise web.HTTPForbidden()
    return await handler(request)


def make_app():
    app = web.Application(middlewares=[same_origin])
    app.router.add_get("/", index)
    app.router.add_get("/phone", phone)
    app.router.add_get("/ca.crt", term.rtc.ca)
    app.router.add_get("/tty/", term.term_page)
    app.router.add_get("/tty/ws", term.term_ws)
    app.router.add_get("/tty/v/{name}", term.term_file)
    return app


if __name__ == "__main__":
    term.rtc.run(make_app())
