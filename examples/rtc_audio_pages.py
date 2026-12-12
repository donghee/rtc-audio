# /// script
# requires-python = ">=3.12,<3.14"
# dependencies = ["aiortc>=1.17", "aiohttp>=3.9", "fonttools>=4.40", "brotli"]
# ///
"""한 서버에서 주소로 화면을 고른다:  / = WebRTC(rtc-audio),  /term = 터미널(rtc-audio-term),  /phone = 070 전화(rtc-audio-phone),
/live = /term 과 같은 화면인데 Gemini 와 바로 대화한다(rtc-audio-live 가 켜져 있을 때)

rtc-audio term, rtc-audio phone, rtc-audio live 가 이 서버를 띄운다. 로그인은 없다: 이 주소에 닿는 사람은 누구나 터미널을 쓸 수 있다.
"""
import json, os, re, sys
from urllib.parse import urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
for k in ("TARGET", "READONLY"):      # rtc-audio-term 으로 켰을 때의 대상을 전화 페이지 모듈에도 넘긴다
    if os.environ.get("RTC_AUDIO_TERM_" + k): os.environ.setdefault("RTC_AUDIO_PHONE_" + k, os.environ["RTC_AUDIO_TERM_" + k])
sys.path.insert(0, os.path.join(HERE, "rtc-audio-phone"))
import rtc_audio_phone as phone
from aiohttp import web
sys.path.insert(0, os.path.dirname(HERE))
import voice_tap as rtc_voice_tap
term, rtc = phone.term, phone.term.rtc

PHONE_PAGE = phone.PAGE.replace("fetch('/phone',", "fetch('/phone/status',")   # /phone 은 이제 페이지다
assert PHONE_PAGE != phone.PAGE

HINT = "<b>Speak after the rising chime.</b> It is not always listening."
LIVE_HINT = """<span id="lh"><b>Just talk.</b> You can interrupt at any time.</span>
<span id="lw">Tap the circle to talk here, or use a phone:</span>
<span id="lq"><a id="lp" hidden></a> <a href="/live/phone" target="_blank">Phone options</a></span>"""      # 새 탭: 이 탭에서 하던 대화가 끊기지 않게
LIVE_CSS = """#n span{display:block}#lw,#lq{font-size:.82rem;color:#999}#lw{margin:.2rem 0 .4rem}#lq a{color:#8ab4f8}
#n #lp{display:inline-block;margin-right:.6rem;padding:.25rem .75rem;border-radius:1rem;background:#1f6f3a;color:#fff;text-decoration:none;white-space:nowrap}
#n #lp.busy{background:#b26a00}#n #lp[hidden]{display:none}
"""
LIVE_JS = """<script>(()=>{      // 앞 스크립트의 이름과 겹치지 않게 묶는다
const h=document.getElementById('lh'),p=document.getElementById('lp'),on=h.innerHTML;
async function live(){let t='Server not reachable',d={};      // Gemini 가 꺼져 있으면 말해도 아무도 듣지 않으므로 알려 준다
  try{const r=await fetch('/live/status',{cache:'no-store'});if(r.ok){d=await r.json();t=d.on?on:'<b>Live is off.</b> Run rtc-audio live on the computer.'}}catch(e){}
  p.hidden=!(d.number&&d.ready);p.className=d.busy?'busy':'';p.textContent=d.busy?'On a call':'☎ '+d.display;      // 누르면 바로 전화 앱이 걸 준비를 한다
  if(d.busy)p.removeAttribute('href');else p.href='tel:'+d.number;
  if(h.dataset.t!==t){h.dataset.t=t;h.innerHTML=t}}
live();setInterval(live,5000);
})()</script></body>"""
LIVE_PAGE = (term.PAGE.replace("<title>RTC Audio Term</title>", "<title>RTC Audio Live</title>", 1)
             .replace(HINT, LIVE_HINT, 1).replace("</style>", LIVE_CSS + "</style>", 1).replace("</body>", LIVE_JS, 1))
assert all(x in LIVE_PAGE for x in ("Just talk.", "/live/status", "RTC Audio Live", "#lp.busy"))

# /live/phone: 웹 대신 전화로 할 때 쓰는 것을 모은 페이지
LIVE_PHONE_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>RTC Audio Live Phone</title><style>
body{margin:0;background:#111;color:#eee;font:16px/1.5 system-ui,sans-serif}main{max-width:26rem;margin:0 auto;padding:1.5rem 1.2rem}
h1{font-size:1.3rem;margin:0 0 1.2rem}h2{font-size:1rem;margin:1.8rem 0 .3rem}p{margin:.2rem 0 .7rem;color:#aaa;font-size:.92rem}a{color:#8ab4f8}
#p{display:inline-block;padding:.6rem 1.2rem;border-radius:2rem;background:#1f6f3a;color:#fff;text-decoration:none}#p.busy{background:#b26a00}#p.off{background:#333;color:#999}
form{display:flex;gap:.5rem}input{flex:1;min-width:0;padding:.55rem .9rem;border:1px solid #444;border-radius:2rem;background:#000;color:#eee;font-size:16px}
button{padding:.55rem 1.1rem;border:0;border-radius:2rem;background:#2d5fb3;color:#fff;font-size:1rem}#m{min-height:1.5em;color:#ffb340}[hidden]{display:none!important}
</style></head><body><main><h1>Talk by phone</h1>
<h2>Call</h2><p>The same assistant as on the <a href="/live">live page</a>. One call at a time.</p><a id="p" class="off">Checking…</a>
<h2>Be called</h2><p>Say “Call me” on the live page. It confirms the number, then rings you.</p>
<div id="reg" hidden><h2>Register your number</h2><p>Only registered numbers can be called.</p>
<form id="f" autocomplete="off"><input id="i" type="tel" inputmode="tel" maxlength="16" placeholder="010-0000-0000" aria-label="Phone number to register"><button>Add</button></form>
<p id="m" role="status"></p></div></main><script>
const $=x=>document.getElementById(x),p=$('p');
async function check(){let d={};try{const r=await fetch('/live/status',{cache:'no-store'});if(r.ok)d=await r.json()}catch(e){}
  const ok=d.number&&d.ready;$('reg').hidden=!d.can_register;p.className=d.busy?'busy':ok?'':'off';
  p.textContent=d.busy?'On a call':ok?'☎ '+d.display:'Phone is off';if(ok&&!d.busy)p.href='tel:'+d.number;else p.removeAttribute('href')}
check();setInterval(check,5000);
$('f').onsubmit=async e=>{e.preventDefault();$('m').textContent='…';
  try{const r=await fetch('/live/numbers',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({number:$('i').value})}),d=await r.json();
    $('m').textContent=d.message;if(r.ok)$('i').value=''}catch(e){$('m').textContent='Could not register'}};
</script></body></html>"""


async def live_status(request):
    d = json.loads((await phone.phone(request)).text)
    return web.json_response({**d, "on": rtc_voice_tap.live_on(), "can_register": bool(d["number"]) and not term.READONLY})


MAX_NUMBERS = 5

async def register(request):
    """/live/phone 의 입력칸: 전화번호를 등록한다. 등록된 번호로는 전화를 걸 수 있고, 그 번호로 걸려 오는 전화도 받는다.
    로그인이 없으므로 더하기만 되고, 개수를 막고, 목록은 보여 주지 않는다. 지우기는 컴퓨터에서 auth.py owner-del."""
    say = lambda status, text: web.json_response({"message": text}, status=status)
    if term.READONLY: return say(403, "This page is view only")
    try: n = phone.auth.norm(str((await request.json())["number"]))
    except (ValueError, KeyError, TypeError): return say(400, "Enter a phone number")
    if not re.fullmatch(r"010\d{8}|02\d{7,8}|0[3-6][1-5]\d{7,8}|070\d{8}", n): return say(400, "Not a Korean phone number")      # 060 같은 유료 번호는 안 된다
    own = phone.auth.owners()
    if n in own: return say(200, "Already registered")
    if len(own) >= MAX_NUMBERS: return say(409, "Limit reached: remove one on the computer first")
    try: phone.auth.add_owner(n)
    except SystemExit: return say(400, "That number cannot be registered")      # 받을 070 번호 등
    rtc.log.info("번호 등록: 끝자리 %s, %s 에서", n[-4:], request.headers.get("X-Real-IP") or request.remote)
    return say(200, "Registered …" + n[-4:])


def page(text):
    async def h(request): return web.Response(text=text, content_type="text/html", headers={"Cache-Control": "no-store"})
    return h


@web.middleware
async def same_origin(request, handler):
    """다른 웹사이트가 이 브라우저를 통해 소리나 터미널에 붙는 것을 막는다."""
    if request.path in ("/offer", "/tty/ws", "/live/numbers") and urlsplit(request.headers.get("Origin", "")).netloc != request.host:
        raise web.HTTPForbidden()
    return await handler(request)


def make_app():
    app = rtc.make_app()              # /, /offer, /ca.crt
    app.middlewares.extend([same_origin, term.voice_tap_on_connect])
    for path, h in (("/term", page(term.PAGE)), ("/phone", page(PHONE_PAGE)), ("/phone/status", phone.phone),
                    ("/live", page(LIVE_PAGE)), ("/live/status", live_status), ("/live/phone", page(LIVE_PHONE_PAGE)),
                    ("/tty/", term.term_page), ("/tty/ws", term.term_ws), ("/tty/v/{name}", term.term_file)):
        app.router.add_get(path, h)
    app.router.add_post("/live/numbers", register)
    return app


if __name__ == "__main__":
    rtc.run(make_app())
