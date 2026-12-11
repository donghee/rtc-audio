# /// script
# requires-python = ">=3.12,<3.14"
# dependencies = ["aiortc>=1.17", "aiohttp>=3.9"]
# ///
"""RTC 오디오: 리눅스 가상 스피커(rtc_speaker)의 소리를 WebRTC 로 브라우저에 보내고,
브라우저 마이크 소리를 받아 가상 마이크(rtc_mic)로 넣는다.

브라우저에서 http://<이 컴퓨터>:8790 (마이크까지는 https://<이 컴퓨터>:8791) 을 열고 ▶ / 🎙 를 누른다. 앱 설치 없음.
실행: rtc-audio start   (가상 스피커가 없으면 만들고 이 서버를 띄운다)
"""
import asyncio, fractions, json, logging, os, ssl, time
from aiohttp import web, ClientSession, WSMsgType
from aiortc import RTCPeerConnection, RTCSessionDescription, RTCConfiguration, MediaStreamTrack
from aiortc.contrib.media import MediaRelay
import av

PORT = int(os.environ.get("RTC_AUDIO_PORT", "8790"))
SOURCE = os.environ.get("RTC_AUDIO_SOURCE", "rtc_speaker.monitor")
HTTPS_PORT = int(os.environ.get("RTC_AUDIO_HTTPS_PORT", "8791"))
MIC_SINK = os.environ.get("RTC_AUDIO_MIC_SINK", "rtc_mic_sink")     # 브라우저 마이크 소리를 여기에 재생 → "RTC-Mic" 입력으로 보인다
CERTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "certs")
HERE = os.path.dirname(os.path.abspath(__file__))
RATE, CH, SAMPLES = 48000, 2, 960            # 20ms 씩
BYTES = SAMPLES * CH * 2
log = logging.getLogger("rtc-audio")


class ParecTrack(MediaStreamTrack):
    """parec 로 PipeWire 모니터를 실시간으로 읽어 20ms 오디오 프레임을 낸다."""
    kind = "audio"

    def __init__(self):
        super().__init__()
        self.proc = None
        self.pts = 0

    async def _start(self):
        self.proc = await asyncio.create_subprocess_exec(
            "parec", "-d", SOURCE, "--format=s16le", f"--rate={RATE}", f"--channels={CH}",
            "--latency-msec=20", "--raw", stdout=asyncio.subprocess.PIPE)

    async def recv(self):
        if self.proc is None:
            await self._start()
        data = await self.proc.stdout.readexactly(BYTES)
        frame = av.AudioFrame(format="s16", layout="stereo", samples=SAMPLES)
        frame.planes[0].update(data)
        frame.sample_rate = RATE
        frame.pts = self.pts
        frame.time_base = fractions.Fraction(1, RATE)
        self.pts += SAMPLES
        return frame

    def stop(self):
        super().stop()
        if self.proc and self.proc.returncode is None:
            self.proc.kill()


async def pipe_mic(track, peer):
    """브라우저에서 온 마이크 트랙을 48kHz 모노 s16 으로 바꿔 pacat 으로 rtc_mic_sink 싱크에 재생한다."""
    proc = await asyncio.create_subprocess_exec(
        "pacat", "--playback", "-d", MIC_SINK, "--format=s16le", f"--rate={RATE}", "--channels=1",
        "--latency-msec=40", "--raw", stdin=asyncio.subprocess.PIPE)
    rs = av.AudioResampler(format="s16", layout="mono", rate=RATE)
    log.info("mic from %s: start", peer)
    try:
        while True:
            frame = await track.recv()
            for f in rs.resample(frame):
                proc.stdin.write(bytes(f.planes[0])[: f.samples * 2])
            await proc.stdin.drain()
    except Exception as e:
        log.info("mic from %s: end (%s)", peer, type(e).__name__)
    finally:
        if proc.returncode is None:
            proc.kill()


relay = MediaRelay()
source_track = None
pcs = set()

PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,user-scalable=no">
<meta name="apple-mobile-web-app-capable" content="yes"><meta name="theme-color" content="#111">
<title>RTC Audio</title>
<style>
html,body{margin:0;height:100%;background:#111;color:#eee;font-family:-apple-system,sans-serif;-webkit-user-select:none;user-select:none}
#t{height:100%;display:flex;flex-direction:column;align-items:center;justify-content:center;cursor:pointer;-webkit-tap-highlight-color:transparent}
#c{width:9rem;height:9rem;border-radius:50%;display:flex;align-items:center;justify-content:center;font-size:3.6rem;
   background:#2a2a2a;transition:background .3s,box-shadow .3s}
.on #c{background:#2d6cdf;box-shadow:0 0 0 .6rem rgba(45,108,223,.25)}
.wait #c{background:#444}
#s{margin-top:1.4rem;font-size:1rem;color:#999;min-height:1.3em}
#i{margin-top:2.2rem;max-width:20rem;padding:0 1.2rem;font-size:.85rem;line-height:1.5;color:#777;text-align:left}
#i b{color:#aaa;font-weight:600}#i code{color:#aaa;font-family:ui-monospace,monospace}
#h{position:fixed;bottom:1.2rem;width:100%;text-align:center;font-size:.8rem;color:#666}
#h a{color:#8ab4f8}
#f{display:none;border:0;width:100%;background:#000}
body.term #t{height:auto;padding:1rem 0 .6rem}body.term #c{width:4.5rem;height:4.5rem;font-size:1.8rem}
body.term #s{margin-top:.5rem}body.term #i,body.term #h{display:none}
body.term{display:flex;flex-direction:column}body.term #f{display:block;flex:1}
</style></head>
<body><div id="t"><div id="c">🎧</div><div id="s">Tap to connect</div>
<div id="i">On Linux this shows up as the output device <b>RTC-Speaker</b> and the input device <b>RTC-Mic</b>.<br>
<code>rtc-audio all</code> makes RTC-Speaker and RTC-Mic the default output and input, so all Linux audio and the microphone go through this page.<br>
<code>rtc-audio local</code> switches the defaults back to the original speaker and microphone.</div></div><div id="h"></div>
<iframe id="f" title="terminal"></iframe>
<audio id="a" autoplay playsinline></audio>
<script>
// 버튼 하나: 누르면 듣기 + (https 면) 마이크를 한 연결로 켠다. 다시 누르면 끈다. 화면 어디를 눌러도 된다.
const t=document.getElementById('t'),c=document.getElementById('c'),s=document.getElementById('s'),a=document.getElementById('a'),h=document.getElementById('h');
const canMic=window.isSecureContext&&navigator.mediaDevices;
if(!canMic) h.innerHTML='Mic needs <a href="https://'+location.hostname+':8791/">https</a> · first time? Install the <a href="http://'+location.hostname+':8790/ca.crt">certificate</a>';
let pc=null,mic=null;
function set(state,text){t.className=state;c.textContent=state==='on'?(mic?'🎙':'🎧'):'🎧';s.textContent=text;}
function stop(){pc&&pc.close();pc=null;mic&&mic.getTracks().forEach(x=>x.stop());mic=null;a.pause();set('','Tap to connect');}
async function start(){
  const ms=new MediaStream();a.srcObject=ms;a.play().catch(()=>{});   // 누른 순간에 재생을 열어 둔다(iOS)
  set('wait','Connecting…');
  if(canMic){try{mic=await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true,noiseSuppression:true,autoGainControl:true}});}catch(e){mic=null;}}
  pc=new RTCPeerConnection({iceServers:[]});
  if(mic) mic.getTracks().forEach(x=>pc.addTrack(x,mic)); else pc.addTransceiver('audio',{direction:'recvonly'});
  pc.ontrack=e=>{ms.addTrack(e.track);a.play().catch(()=>set('wait','Tap once more'));};
  pc.onconnectionstatechange=()=>{const st=pc&&pc.connectionState;
    if(st==='connected') set('on',mic?'Listening · mic on':'Listening');
    else if(['failed','disconnected'].includes(st)){stop();s.textContent='Disconnected — tap again';}};
  await pc.setLocalDescription(await pc.createOffer());
  await new Promise(r=>{if(pc.iceGatheringState==='complete')r();else{pc.onicegatheringstatechange=()=>{if(pc.iceGatheringState==='complete')r();};setTimeout(r,1500);}});
  const res=await fetch('/offer',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({sdp:pc.localDescription.sdp,type:pc.localDescription.type,mic:!!mic})});
  await pc.setRemoteDescription(await res.json());
}
// 터미널 화면(rtc-audio term)이 켜져 있으면 페이지 아래에 넣는다
fetch('/term').then(r=>r.json()).then(j=>{if(j.port){document.getElementById('f').src='/tty/';document.body.classList.add('term');}}).catch(()=>{});
t.onclick=async()=>{if(pc){stop();return;}try{await start();}catch(e){stop();s.textContent='Error: '+e;}};
</script></body></html>"""


async def index(request):
    return web.Response(text=PAGE, content_type="text/html")


async def term(request):
    # rtc-audio term 이 띄운 ttyd 가 살아 있으면 그 포트를 알려 준다
    try:
        os.kill(int(open(os.path.join(HERE, "term.pid")).read()), 0)
        return web.json_response({"port": int(os.environ.get("RTC_AUDIO_TERM_PORT", "8792"))})
    except (OSError, ValueError):
        return web.json_response({"port": None})


TTY = "http://127.0.0.1:%d" % int(os.environ.get("RTC_AUDIO_TERM_PORT", "8792"))


async def tty(request):
    # 같은 주소로 ttyd(127.0.0.1 에만 열림)를 중계한다: 페이지와 같은 포트·인증서라 브라우저가 막지 않는다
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
                return web.Response(body=body, status=r.status,
                                    content_type=r.content_type, charset=r.charset)
        except OSError:
            return web.Response(status=503, text="terminal is off (rtc-audio term)")


async def ca(request):
    return web.FileResponse(os.path.join(CERTS, "ca.crt"), headers={"Content-Type": "application/x-x509-ca-cert",
                            "Content-Disposition": "attachment; filename=rtc-audio-ca.crt"})


async def offer(request):
    global source_track
    params = await request.json()
    pc = RTCPeerConnection(RTCConfiguration(iceServers=[]))
    pcs.add(pc)

    @pc.on("connectionstatechange")
    async def _():
        log.info("client %s: %s", request.remote, pc.connectionState)
        if pc.connectionState in ("failed", "closed", "disconnected"):
            await pc.close(); pcs.discard(pc)

    # 한 연결로 듣기(서버 → 브라우저)와, mic 면 마이크(브라우저 → 서버)까지 함께 다룬다
    if params.get("mic", False):
        @pc.on("track")
        def on_track(track):
            if track.kind == "audio":
                asyncio.ensure_future(pipe_mic(track, request.remote))
    if source_track is None or source_track.readyState == "ended":
        source_track = ParecTrack()
    await pc.setRemoteDescription(RTCSessionDescription(sdp=params["sdp"], type=params["type"]))
    pc.addTrack(relay.subscribe(source_track))   # 브라우저가 연 오디오 자리(sendrecv 또는 recvonly)에 듣기 트랙을 붙인다
    await pc.setLocalDescription(await pc.createAnswer())
    return web.json_response({"sdp": pc.localDescription.sdp, "type": pc.localDescription.type})


async def on_shutdown(app):
    await asyncio.gather(*[pc.close() for pc in pcs])
    if source_track:
        source_track.stop()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    app = web.Application()
    app.router.add_get("/", index)
    app.router.add_post("/offer", offer)
    app.router.add_get("/ca.crt", ca)
    app.router.add_get("/term", term)
    app.router.add_get("/tty/{tail:.*}", tty)
    app.on_shutdown.append(on_shutdown)

    async def main():
        runner = web.AppRunner(app); await runner.setup()
        await web.TCPSite(runner, "0.0.0.0", PORT).start()
        sc = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        sc.load_cert_chain(os.path.join(CERTS, "server.crt"), os.path.join(CERTS, "server.key"))
        await web.TCPSite(runner, "0.0.0.0", HTTPS_PORT, ssl_context=sc).start()
        log.info("listening http :%d, https :%d (source %s, mic -> %s)", PORT, HTTPS_PORT, SOURCE, MIC_SINK)
        await asyncio.Event().wait()
    asyncio.run(main())
