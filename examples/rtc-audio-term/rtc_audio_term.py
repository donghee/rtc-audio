# /// script
# requires-python = ">=3.12,<3.14"
# dependencies = ["aiortc>=1.17", "aiohttp>=3.9", "fonttools>=4.40", "brotli"]
# ///
"""rtc-audio-term: rtc-audio 페이지 아래에 tmux 터미널 화면을 붙인 예제 (기본: 입력 가능, --read-only 로 보기 전용).

rtc-audio 의 server.py 를 import 해서 오디오는 그대로 쓰고,
페이지에 터미널 칸을 넣고 /tty/ 경로로 ttyd(127.0.0.1)를 중계한다.
실행은 같은 폴더의 rtc-audio-term start 로 한다.
"""
import asyncio, base64, io, os, subprocess, sys
from aiohttp import web, ClientSession, WSMsgType

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
import server as rtc  # rtc-audio 본체

TTY = "http://127.0.0.1:%d" % int(os.environ.get("RTC_AUDIO_TERM_PORT", "8792"))
HERE = os.path.dirname(os.path.abspath(__file__))


def icon_font():
    """Nerd Font 의 아이콘 영역(PUA)만 잘라 woff2 로. 처음 한 번 만들고 nf-icons.woff2 로 저장해 다시 쓴다.
    글꼴: RTC_AUDIO_TERM_FONT, 없으면 아이콘(U+F0AA5)을 가진 글꼴을 fc-match 로 찾는다. 못 찾으면 None."""
    cache = os.path.join(HERE, "nf-icons.woff2")
    src = os.environ.get("RTC_AUDIO_TERM_FONT") or subprocess.run(
        ["fc-match", "-f", "%{file}", ":charset=f0aa5"], capture_output=True, text=True).stdout.strip()
    if not src or not os.path.exists(src):
        return None
    if os.path.exists(cache) and os.path.getmtime(cache) >= os.path.getmtime(src):
        return open(cache, "rb").read()
    from fontTools import subset
    from fontTools.ttLib import TTFont
    f = TTFont(src)
    cps = [c for c in f.getBestCmap() if 0xE000 <= c <= 0xF8FF or c >= 0xF0000]
    o = subset.Options(); o.flavor = "woff2"; o.layout_features = []
    s = subset.Subsetter(o); s.populate(unicodes=cps); s.subset(f)
    b = io.BytesIO(); f.flavor = "woff2"; f.save(b)
    open(cache, "wb").write(b.getvalue())
    return b.getvalue()


# ttyd 페이지에 넣을 글꼴: 아이콘 영역에만 쓰이고(unicode-range), 나머지 글자는 원래 글꼴로 그린다.
# 페이지 안에 직접 넣어서 터미널이 그려지기 전에 준비된다
_font = icon_font()
FONT_CSS = ("<style>@font-face{font-family:'NF Icons';src:url(data:font/woff2;base64,%s) format('woff2');"
            "unicode-range:U+E000-F8FF,U+F0000-FFFFD}</style>" % base64.b64encode(_font).decode()) if _font else ""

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
                body = await r.read()
                if r.content_type == "text/html" and FONT_CSS:
                    body = body.replace(b"</head>", FONT_CSS.encode() + b"</head>", 1)
                return web.Response(body=body, status=r.status,
                                    content_type=r.content_type, charset=r.charset)
        except OSError:
            return web.Response(status=503, text="ttyd is not running (rtc-audio-term start)")


if __name__ == "__main__":
    app = rtc.make_app(PAGE)
    app.router.add_get("/tty/{tail:.*}", tty)
    rtc.run(app)
