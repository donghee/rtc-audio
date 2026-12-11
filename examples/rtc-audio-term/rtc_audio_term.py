# /// script
# requires-python = ">=3.12,<3.14"
# dependencies = ["aiortc>=1.17", "aiohttp>=3.9", "fonttools>=4.40", "brotli"]
# ///
"""rtc-audio-term: rtc-audio 페이지 아래에 tmux 터미널 화면을 붙인 예제 (기본: 입력 가능, --read-only 로 보기 전용).

rtc-audio 의 server.py 를 import 해서 오디오는 그대로 쓰고, 페이지에 터미널 칸(/tty/)을 넣는다.
터미널은 xterm.js(베타: Kitty 그래픽·Sixel·iTerm 이미지)로 그리고, /tty/ws 웹소켓에서 pty 로
`tmux attach -t <대상>` 을 띄워 잇는다. 대상: RTC_AUDIO_TERM_TARGET, 보기 전용: RTC_AUDIO_TERM_READONLY=1.
실행은 같은 폴더의 rtc-audio-term start 로 한다.
"""
import asyncio, base64, fcntl, io, json, os, pty, signal, struct, subprocess, sys, tarfile, termios, urllib.request
from aiohttp import web, WSMsgType

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
import server as rtc  # rtc-audio 본체

HERE = os.path.dirname(os.path.abspath(__file__))
TARGET = os.environ.get("RTC_AUDIO_TERM_TARGET", "")
READONLY = os.environ.get("RTC_AUDIO_TERM_READONLY") == "1"
# 페이지에서 원을 눌러 마이크까지 연결되면 대상 창에서 claude-voice-tap 을 실행해 Claude 음성 입력(녹음)을 바로 켠다.
# 끄기: RTC_AUDIO_TERM_VOICE_TAP=0. 다른 실행 파일: RTC_AUDIO_TERM_VOICE_TAP=<경로>
VOICE_TAP = os.environ.get("RTC_AUDIO_TERM_VOICE_TAP") or __import__("shutil").which("claude-voice-tap") or ""
if VOICE_TAP == "0":
    VOICE_TAP = ""

# xterm.js 와 애드온: 버전을 고정해 npm 저장소에서 처음 한 번 받아 vendor/ 에 둔다(폰은 인터넷 없이도 연다).
# 이미지 애드온의 Kitty 그래픽 지원은 아직 베타판에만 있다.
XTERM = [("@xterm/xterm", "6.1.0-beta.340", ["lib/xterm.mjs", "css/xterm.css"]),
         ("@xterm/addon-fit", "0.12.0-beta.336", ["lib/addon-fit.mjs"]),
         ("@xterm/addon-image", "0.10.0-beta.335", ["lib/addon-image.mjs"]),
         ("@xterm/addon-unicode11", "0.10.0-beta.334", ["lib/addon-unicode11.mjs"])]
VENDOR = os.path.join(HERE, "vendor")


def vendor():
    """vendor/<이름>-<버전>/ 에 필요한 파일만 꺼낸다. 이미 있으면 건너뛴다. {파일 이름: 경로} 를 돌려준다."""
    files = {}
    for pkg, ver, want in XTERM:
        d = os.path.join(VENDOR, "%s-%s" % (pkg.split("/")[1], ver))
        paths = [os.path.join(d, os.path.basename(w)) for w in want]
        if not all(os.path.exists(p) for p in paths):
            url = "https://registry.npmjs.org/%s/-/%s-%s.tgz" % (pkg, pkg.split("/")[1], ver)
            with urllib.request.urlopen(url, timeout=60) as r, tarfile.open(fileobj=io.BytesIO(r.read())) as t:
                os.makedirs(d, exist_ok=True)
                for w, p in zip(want, paths):
                    open(p, "wb").write(t.extractfile("package/" + w).read())
        files.update({os.path.basename(p): p for p in paths})
    return files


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


# 터미널 페이지에 넣을 글꼴: 아이콘 영역에만 쓰이고(unicode-range), 나머지 글자는 원래 글꼴로 그린다
_font = icon_font()
FONT_CSS = ("@font-face{font-family:'NF Icons';src:url(data:font/woff2;base64,%s) format('woff2');"
            "unicode-range:U+E000-F8FF,U+F0000-FFFFD}" % base64.b64encode(_font).decode()) if _font else ""
FILES = vendor()

TERM_PAGE = """<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,user-scalable=no">
<link rel="stylesheet" href="v/xterm.css">
<style>%s
html,body{margin:0;height:100%%;background:#000;overflow:hidden}body{display:flex;flex-direction:column}
#w{flex:1;min-height:0;position:relative}#x{position:absolute;inset:0}
#kb{position:absolute;right:.6rem;bottom:.6rem;z-index:10;width:2.6rem;height:2.3rem;padding:0;border:0;border-radius:.5rem;
  background:rgba(45,108,223,.55);color:#fff;display:flex;align-items:center;justify-content:center;-webkit-tap-highlight-color:transparent}
#kb:active,.open #kb{background:#2d6cdf}
#k{display:none;margin:0;padding:.3rem .4rem;background:#1a1a1a;border-top:1px solid #333}
.open #k{display:flex}
#k input{flex:1;min-width:0;height:2.2rem;box-sizing:border-box;padding:0 .5rem;font-size:16px;color:#eee;background:#000;
  border:1px solid #444;border-radius:.4rem}
.ro #kb,.ro #k{display:none}</style></head>
<body><div id="w"><div id="x"></div>
<button type="button" id="kb" aria-label="keyboard"><svg width="22" height="16" viewBox="0 0 22 16"
 fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><rect x="1" y="1" width="20" height="14" rx="2.5"/>
 <path d="M5.5 5h0M9 5h0M12.5 5h0M16 5h0M5.5 8.5h0M9 8.5h0M12.5 8.5h0M16 8.5h0M7 12h8"/></svg></button></div>
<form id="k" autocomplete="off"><input id="ki" placeholder="한글 입력 → Enter" autocapitalize="off" autocorrect="off"
 spellcheck="false" enterkeyhint="send"></form><script type="module">
import {Terminal} from './v/xterm.mjs';
import {FitAddon} from './v/addon-fit.mjs';
import {ImageAddon} from './v/addon-image.mjs';
import {Unicode11Addon} from './v/addon-unicode11.mjs';
const RO=%s, el=document.getElementById('x');
const term=new Terminal({fontSize:12,fontFamily:"'NF Icons',Menlo,Consolas,'Liberation Mono',Courier,monospace",
  allowProposedApi:true,scrollback:1000,disableStdin:RO,theme:{background:'#000000'}});
const fit=new FitAddon();term.loadAddon(fit);
term.loadAddon(new Unicode11Addon());term.unicode.activeVersion='11';
term.loadAddon(new ImageAddon());   // Sixel · iTerm 인라인 이미지 · Kitty 그래픽
term.open(el);window.term=term;   // 개발자 도구에서 살펴볼 수 있게
let ws=null;
// 크기: 칸 수와 픽셀 크기를 같이 보낸다(이미지 도구가 픽셀 크기로 그림 크기를 정한다)
function size(){if(ws&&ws.readyState===1)ws.send(JSON.stringify({cols:term.cols,rows:term.rows,w:el.clientWidth,h:el.clientHeight}));}
function connect(){
  ws=new WebSocket((location.protocol==='https:'?'wss://':'ws://')+location.host+location.pathname.replace(/\\/?$/,'/')+'ws');
  ws.binaryType='arraybuffer';
  ws.onopen=()=>{fit.fit();size();};
  ws.onmessage=e=>term.write(new Uint8Array(e.data));
  ws.onclose=()=>setTimeout(connect,1500);   // 서버가 다시 켜지면 저절로 다시 붙는다
}
const enc=new TextEncoder();
function send(d){if(!RO&&ws&&ws.readyState===1)ws.send(enc.encode(d));}
term.onData(send);
term.onBinary(d=>{if(!RO&&ws&&ws.readyState===1)ws.send(Uint8Array.from(d,c=>c.charCodeAt(0)));});
term.onResize(size);
new ResizeObserver(()=>fit.fit()).observe(el);
for(const ev of ['click','touchend'])el.addEventListener(ev,()=>term.focus());   // iOS: 탭할 때 포커스를 줘야 키보드가 뜬다
// 탭 → 클릭: xterm.js 는 터치를 스크롤로 쓰느라 브라우저가 만드는 마우스 클릭을 막고, 탭은 자기 이벤트로만 알린다.
// 그 탭 자리에 마우스 누름·뗌을 만들어 넘겨서 tmux 같은 프로그램이 클릭을 받게 한다(닫기 버튼, 창 고르기 등)
const scr=el.querySelector('.xterm-screen');
scr.addEventListener('-xterm-gesturetap',e=>{const o={clientX:e.pageX-scrollX,clientY:e.pageY-scrollY,button:0,bubbles:true,cancelable:true,view:window};
  scr.dispatchEvent(new MouseEvent('mousedown',{...o,buttons:1}));scr.dispatchEvent(new MouseEvent('mouseup',{...o,buttons:0}));});
// 아래 입력줄: iOS 한글 입력기는 xterm.js 에서 자모가 흩어진다(xterm.js #6284). 여기서 브라우저 입력으로 완성한 글을
// Enter 에 한꺼번에 터미널에 넣는다. 빈 칸에서 Enter 는 터미널에 Enter. 폼 제출을 쓰는 건 조합이 끝난 뒤에 오기 때문
if(RO)document.body.classList.add('ro');
const ki=document.getElementById('ki');
const kb=document.getElementById('kb');
kb.onpointerdown=e=>e.preventDefault();   // 버튼이 포커스를 가져가지 않게
// 처음엔 터미널 위에 떠 있는 버튼만. 누르면 아래에 입력칸이 열리고 키보드가 뜬다. 다시 누르면 닫고 터미널로 돌아간다
kb.onclick=()=>{if(document.body.classList.toggle('open'))ki.focus();else{ki.blur();term.focus();}};
document.getElementById('k').onsubmit=e=>{e.preventDefault();if(ki.value){send(ki.value);ki.value='';}else send('\\r');};
connect();term.focus();
</script></body></html>""" % (FONT_CSS, "true" if READONLY else "false")

CSS = """#f{border:0;width:100%;flex:1;background:#000}
body{display:flex;flex-direction:column}#t{height:auto;padding:1rem 0 .6rem}
#c{width:4.5rem;height:4.5rem;font-size:1.8rem}#s{margin-top:.5rem}#i,#h{display:none}
"""
PAGE = (rtc.PAGE
        .replace("</style>", CSS + "</style>", 1)
        .replace('<audio id="a"', '<iframe id="f" title="terminal" src="/tty/"></iframe>\n<audio id="a"', 1))


async def term_page(request):
    return web.Response(text=TERM_PAGE, content_type="text/html")


async def term_file(request):
    p = FILES.get(request.match_info["name"])
    if not p:
        raise web.HTTPNotFound()
    return web.FileResponse(p, headers={"Content-Type": "text/css" if p.endswith(".css") else "text/javascript"})


async def term_ws(request):
    """브라우저 하나마다 pty 하나에 `tmux attach -t <대상>` 을 띄워 잇는다. 연결이 끊기면 그 tmux 클라이언트를 닫는다."""
    ws = web.WebSocketResponse(max_msg_size=0)
    await ws.prepare(request)
    if not TARGET:
        await ws.send_bytes(b"rtc-audio-term: no tmux target (RTC_AUDIO_TERM_TARGET)\r\n"); await ws.close(); return ws
    peer, keys = request.remote, 0
    rtc.log.info("tty %s: open (%s)", peer, request.headers.get("User-Agent", "")[:60])
    pid, fd = pty.fork()
    if pid == 0:   # 자식: 바로 tmux 로 바꾼다
        os.environ["TERM"] = "xterm-256color"
        try:
            os.execvp("tmux", ["tmux", "attach", "-t", TARGET])
        finally:
            os._exit(127)
    loop, q = asyncio.get_running_loop(), asyncio.Queue()

    def readable():
        try:
            data = os.read(fd, 65536)
        except OSError:
            data = b""
        q.put_nowait(data)
        if not data:
            loop.remove_reader(fd)
    loop.add_reader(fd, readable)

    async def pump():   # pty → 브라우저
        while (data := await q.get()):
            await ws.send_bytes(data)
        await ws.close()
    t = asyncio.ensure_future(pump())
    try:
        async for m in ws:   # 브라우저 → pty: 글자는 바이너리, 크기는 JSON 글
            if m.type == WSMsgType.BINARY and not READONLY:
                os.write(fd, m.data); keys += 1
            elif m.type == WSMsgType.TEXT:
                try:
                    r = json.loads(m.data)
                    c, rw = int(r["cols"]), int(r["rows"])
                    w, h = min(int(r.get("w", 0)), 65535), min(int(r.get("h", 0)), 65535)
                except (ValueError, KeyError, TypeError):
                    continue
                if c > 0 and rw > 0:
                    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rw, c, w, h))
    finally:
        t.cancel(); loop.remove_reader(fd)
        for sig in (signal.SIGHUP, signal.SIGTERM, signal.SIGKILL):
            try:
                os.kill(pid, sig)
            except ProcessLookupError:
                break
            for _ in range(10):
                if os.waitpid(pid, os.WNOHANG)[0]:
                    break
                await asyncio.sleep(0.05)
            else:
                continue
            break
        os.close(fd)
        rtc.log.info("tty %s: closed (%d inputs)", peer, keys)   # 입력 내용은 남기지 않는다
    return ws


async def voice_tap_later(peer):
    """연결이 자리 잡을 때를 기다렸다가, 할 일이 "녹음 시작"일 때만 claude-voice-tap 을 실행한다.
    이미 녹음 중이면(누르면 끝내고 보냄) 또는 입력칸에 친 글이 있으면(누르면 그 글을 보냄) 건너뛴다."""
    await asyncio.sleep(3)
    async def run(*args):
        p = await asyncio.create_subprocess_exec(VOICE_TAP, *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        out, _ = await p.communicate()
        return p.returncode, out.decode(errors="replace").strip()
    rc, plan = await run("--dry-run", TARGET)
    if rc != 0 or "할 일: start" not in plan:
        rtc.log.info("voice-tap %s: 건너뜀 (%s)", peer, plan.splitlines()[-1][:80] if plan else rc)
        return
    rc, out = await run(TARGET)
    rtc.log.info("voice-tap %s: 녹음 시작 (exit %s)", peer, rc)


@web.middleware
async def voice_tap_on_connect(request, handler):
    resp = await handler(request)
    if VOICE_TAP and TARGET and not READONLY and request.method == "POST" and request.path == "/offer" and resp.status == 200:
        try:
            mic = (await request.json()).get("mic")
        except Exception:
            mic = False
        if mic:   # 마이크를 연결한 접속에만 (듣기만 하는 접속은 녹음을 켜지 않는다)
            asyncio.ensure_future(voice_tap_later(request.remote))
    return resp


if __name__ == "__main__":
    app = rtc.make_app(PAGE)
    app.middlewares.append(voice_tap_on_connect)
    app.router.add_get("/tty/", term_page)
    app.router.add_get("/tty/ws", term_ws)
    app.router.add_get("/tty/v/{name}", term_file)
    rtc.run(app)
