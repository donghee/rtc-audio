# /// script
# requires-python = ">=3.12,<3.14"
# dependencies = ["aiortc>=1.17", "aiohttp>=3.9"]
# ///
"""rtc-audio-term: rtc-audio 페이지 아래에 tmux 터미널 화면(보기 전용)을 붙인 예제.

rtc-audio 의 server.py 를 import 해서 오디오는 그대로 쓰고,
페이지에 터미널 칸을 넣고 /tty/ 경로로 ttyd(127.0.0.1)를 중계한다.
실행은 같은 폴더의 rtc-audio-term start 로 한다.
"""
import asyncio, os, sys
from aiohttp import web, ClientSession, WSMsgType

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
import server as rtc  # rtc-audio 본체

TTY = "http://127.0.0.1:%d" % int(os.environ.get("RTC_AUDIO_TERM_PORT", "8792"))

CSS = """#f{border:0;width:100%;flex:1;background:#000}
body{display:flex;flex-direction:column}#t{height:auto;padding:1rem 0 .6rem}
#c{width:4.5rem;height:4.5rem;font-size:1.8rem}#s{margin-top:.5rem}#i,#h{display:none}
"""
PAGE = (rtc.PAGE
        .replace("</style>", CSS + "</style>", 1)
        .replace('<audio id="a"', '<iframe id="f" title="terminal" src="/tty/"></iframe>\n<audio id="a"', 1))


async def tty(request):
    """같은 주소로 ttyd 를 중계한다. 웹소켓(화면)과 일반 요청(페이지·스크립트) 둘 다."""
    url = TTY + request.path_qs
    async with ClientSession() as s:
        if request.headers.get("Upgrade", "").lower() == "websocket":
            ws = web.WebSocketResponse(protocols=("tty",))
            await ws.prepare(request)
            async with s.ws_connect(url, protocols=("tty",)) as up:
                async def down():
                    async for m in up:
                        if m.type == WSMsgType.BINARY: await ws.send_bytes(m.data)
                        elif m.type == WSMsgType.TEXT: await ws.send_str(m.data)
                    await ws.close()
                t = asyncio.ensure_future(down())
                async for m in ws:
                    if m.type == WSMsgType.BINARY: await up.send_bytes(m.data)
                    elif m.type == WSMsgType.TEXT: await up.send_str(m.data)
                t.cancel()
            return ws
        try:
            async with s.get(url) as r:
                return web.Response(body=await r.read(), status=r.status,
                                    content_type=r.content_type, charset=r.charset)
        except OSError:
            return web.Response(status=503, text="ttyd is not running (rtc-audio-term start)")


if __name__ == "__main__":
    app = rtc.make_app(PAGE)
    app.router.add_get("/tty/{tail:.*}", tty)
    rtc.run(app)
