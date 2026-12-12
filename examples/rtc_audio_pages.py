# /// script
# requires-python = ">=3.12,<3.14"
# dependencies = ["aiortc>=1.17", "aiohttp>=3.9", "fonttools>=4.40", "brotli"]
# ///
"""한 서버에서 주소로 화면을 고른다:  / = WebRTC(rtc-audio),  /term = 터미널(rtc-audio-term),  /phone = 070 전화(rtc-audio-phone)

rtc-audio term 과 rtc-audio phone 이 이 서버를 띄운다. 로그인은 없다: 이 주소에 닿는 사람은 누구나 터미널을 쓸 수 있다.
"""
import os, sys
from urllib.parse import urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
for k in ("TARGET", "READONLY"):      # rtc-audio-term 으로 켰을 때의 대상을 전화 페이지 모듈에도 넘긴다
    if os.environ.get("RTC_AUDIO_TERM_" + k): os.environ.setdefault("RTC_AUDIO_PHONE_" + k, os.environ["RTC_AUDIO_TERM_" + k])
sys.path.insert(0, os.path.join(HERE, "rtc-audio-phone"))
import rtc_audio_phone as phone
from aiohttp import web
term, rtc = phone.term, phone.term.rtc

PHONE_PAGE = phone.PAGE.replace("fetch('/phone',", "fetch('/phone/status',")   # /phone 은 이제 페이지다
assert PHONE_PAGE != phone.PAGE


def page(text):
    async def h(request): return web.Response(text=text, content_type="text/html", headers={"Cache-Control": "no-store"})
    return h


@web.middleware
async def same_origin(request, handler):
    """다른 웹사이트가 이 브라우저를 통해 소리나 터미널에 붙는 것을 막는다."""
    if request.path in ("/offer", "/tty/ws") and urlsplit(request.headers.get("Origin", "")).netloc != request.host:
        raise web.HTTPForbidden()
    return await handler(request)


def make_app():
    app = rtc.make_app()              # /, /offer, /ca.crt
    app.middlewares.extend([same_origin, term.voice_tap_on_connect])
    for path, h in (("/term", page(term.PAGE)), ("/phone", page(PHONE_PAGE)), ("/phone/status", phone.phone),
                    ("/tty/", term.term_page), ("/tty/ws", term.term_ws), ("/tty/v/{name}", term.term_file)):
        app.router.add_get(path, h)
    return app


if __name__ == "__main__":
    rtc.run(make_app())
