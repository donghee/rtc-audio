# /// script
# requires-python = ">=3.12,<3.14"
# dependencies = ["aiortc>=1.17", "aiohttp>=3.9"]
# ///
"""talk-to-genie: 리눅스 가상 스피커(rtc_speaker)의 소리를 WebRTC 로 브라우저에 보내고,
브라우저 마이크 소리를 받아 가상 마이크(rtc_mic)로 넣는다.

브라우저에서 http://<이 컴퓨터>:8790 (마이크까지는 https://<이 컴퓨터>:8791) 을 열고 ▶ / 🎙 를 누른다. 앱 설치 없음.
실행: talk-to-genie start   (가상 스피커가 없으면 만들고 이 서버를 띄운다)
"""
import asyncio, fractions, json, logging, os, ssl, time
from aiohttp import web
from aiortc import RTCPeerConnection, RTCSessionDescription, RTCConfiguration, MediaStreamTrack
from aiortc.contrib.media import MediaRelay
import av

PORT = int(os.environ.get("RTC_AUDIO_PORT", "8790"))
SOURCE = os.environ.get("RTC_AUDIO_SOURCE", "rtc_speaker.monitor")
HTTPS_PORT = int(os.environ.get("RTC_AUDIO_HTTPS_PORT", "8791"))
MIC_SINK = os.environ.get("RTC_AUDIO_MIC_SINK", "rtc_mic_sink")     # 브라우저 마이크 소리를 여기에 재생 → "RTC-Mic" 입력으로 보인다
CERTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "certs")
RATE, CH, SAMPLES = 48000, 2, 960            # 20ms 씩
BYTES = SAMPLES * CH * 2
log = logging.getLogger("talk-to-genie")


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
   background:#2a2a2a;transition:background .3s,box-shadow .3s;position:relative;overflow:hidden}
#m{position:absolute;inset:0;width:100%;height:100%;pointer-events:none}#e{position:relative}
.on #c{background:#2d6cdf;box-shadow:0 0 0 .6rem rgba(45,108,223,.25)}
.wait #c{background:#444}
#s{margin-top:1.4rem;font-size:1rem;color:#999;min-height:1.3em}
#i{margin-top:2.2rem;max-width:20rem;padding:0 1.2rem;font-size:.85rem;line-height:1.5;color:#777;text-align:left}
#i b{color:#aaa;font-weight:600}#i code{color:#aaa;font-family:ui-monospace,monospace}
#h{position:fixed;bottom:1.2rem;width:100%;text-align:center;font-size:.8rem;color:#666}
#h a{color:#8ab4f8}
</style></head>
<body><div id="t"><div id="c"><canvas id="m"></canvas><span id="e">🎧</span></div><div id="s">Tap to connect</div>
<div id="i">On Linux this shows up as the output device <b>RTC-Speaker</b> and the input device <b>RTC-Mic</b>.<br>
<code>talk-to-genie all</code> makes RTC-Speaker and RTC-Mic the default output and input, so all Linux audio and the microphone go through this page.<br>
<code>talk-to-genie local</code> switches the defaults back to the original speaker and microphone.</div></div><div id="h"></div>
<audio id="a" autoplay playsinline></audio>
<script>
// 버튼 하나: 누르면 듣기 + (https 면) 마이크를 한 연결로 켠다. 다시 누르면 끈다. 화면 어디를 눌러도 된다.
const t=document.getElementById('t'),c=document.getElementById('c'),s=document.getElementById('s'),a=document.getElementById('a'),h=document.getElementById('h');
const canMic=window.isSecureContext&&navigator.mediaDevices;
if(!canMic) h.innerHTML='Mic needs <a href="https://'+location.hostname+':8791/">https</a> · first time? Install the <a href="http://'+location.hostname+':8790/ca.crt">certificate</a>';
let pc=null,mic=null;
const e=document.getElementById('e'),m=document.getElementById('m'),g=m.getContext('2d');
// 마이크 레벨: 브라우저가 잡은 마이크 소리(에코·잡음 제거, 자동 음량 뒤)를 원 안에 dBFS 로 그린다.
//   수위 = RMS 레벨(-60~0 dBFS), 올라갈 때 50 ms · 내려갈 때 300 ms 로 따라간다.
//   선 = 샘플 최고점, 1.5 초 멈췄다가 초당 20 dB 로 내려온다. -1 dBFS 를 넘으면 빨간색(거의 찢어짐).
let ac=null,raf=0;
function meter(stream){
  ac=new (window.AudioContext||window.webkitAudioContext)();ac.resume();
  const an=ac.createAnalyser();an.fftSize=2048;const z=ac.createGain();z.gain.value=0;   // 소리는 내지 않고 재기만(Safari 는 출력까지 이어야 돈다)
  ac.createMediaStreamSource(stream).connect(an);an.connect(z);z.connect(ac.destination);
  const buf=new Float32Array(an.fftSize);let P=1e-10,pk=-100,pkT=0,last=performance.now();
  const y=d=>.06+.88*Math.min(1,Math.max(0,(d+60)/60));   // 원 위아래 끝은 좁아서 6% 씩 비운다
  function draw(now){
    const dt=Math.max(0,(now-last)/1000);last=now;
    an.getFloatTimeDomainData(buf);let sum=0,mx=0;
    for(let i=0;i<buf.length;i++){const v=buf[i];sum+=v*v;const q=Math.abs(v);if(q>mx)mx=q;}
    const p=sum/buf.length;P+=(p-P)*(1-Math.exp(-dt/(p>P?0.05:0.3)));
    const r=10*Math.log10(Math.max(P,1e-10)),pd=20*Math.log10(Math.max(mx,1e-5));
    if(pd>=pk){pk=pd;pkT=now;}else if(now-pkT>1500)pk=Math.max(pd,pk-20*dt);
    const W=m.clientWidth,H=m.clientHeight,k=window.devicePixelRatio||1;
    if(m.width!==Math.round(W*k)){m.width=Math.round(W*k);m.height=Math.round(H*k);}
    g.setTransform(k,0,0,k,0,0);g.clearRect(0,0,W,H);
    const top=H*(1-y(r)),gr=g.createLinearGradient(0,top,0,H);
    gr.addColorStop(0,'rgba(255,255,255,.38)');gr.addColorStop(1,'rgba(255,255,255,.10)');
    g.fillStyle=gr;g.fillRect(0,top,W,H-top);
    g.fillStyle='rgba(255,255,255,.55)';g.fillRect(0,top,W,1);
    const py=H*(1-y(pk)),hw=.7*Math.sqrt(Math.max(0,(H/2)**2-(py-H/2)**2));   // 선 길이 = 그 높이의 원 폭의 70%
    g.fillStyle=pk>-1?'#ff6b6b':'rgba(255,255,255,.9)';g.fillRect(W/2-hw,py-1,2*hw,2);
    if(W>=100){g.font='600 '+Math.round(W*.08)+'px ui-monospace,Menlo,monospace';g.textAlign='center';
      g.fillStyle='rgba(255,255,255,.85)';g.fillText((r<-99?'−∞':Math.round(r).toString().replace('-','−'))+' dBFS',W/2,H*.85);}
    raf=requestAnimationFrame(draw);
  }
  raf=requestAnimationFrame(draw);
}
function unmeter(){cancelAnimationFrame(raf);raf=0;ac&&ac.close();ac=null;g.setTransform(1,0,0,1,0,0);g.clearRect(0,0,m.width,m.height);}
function set(state,text){t.className=state;e.textContent=state==='on'?(mic?'🎙':'🎧'):'🎧';s.textContent=text;}
// 끊기면 저절로 다시 잇는다. want: 사용자가 켠 채로 두었는가(다시 눌러 끄기 전까지). 마이크와 재생은 켜 둔 채 연결만 새로 만든다:
// 새로 열면 iOS 가 다시 누르라고 한다
let want=false,tries=0,timer=0,ms=null,turn=0;      // turn: 지금 하는 시도의 번호. 늦게 끝난 옛 시도가 새 연결을 건드리지 않게
let blocked=false;
function play(){a.play().then(()=>{blocked=false;},e=>{if(want&&e.name==='NotAllowedError'){blocked=true;set('wait','Tap once more');}});}
function drop(){turn++;clearTimeout(timer);const p=pc;pc=null;if(p){p.onconnectionstatechange=p.ontrack=null;p.close();}}
function stop(){want=false;tries=0;drop();unmeter();mic&&mic.getTracks().forEach(x=>x.stop());mic=null;a.pause();set('','Tap to connect');}
function retry(now){if(!want)return;drop();set('wait','Reconnecting…');
  timer=setTimeout(()=>link().catch(()=>retry()),now?0:Math.min(8000,500*2**tries++));}
async function getMic(){
  if(!canMic||mic&&mic.getTracks().some(x=>x.readyState==='live'))return;      // 전화가 오면 iOS 가 마이크를 끊는다. 그때만 다시 연다
  unmeter();
  try{mic=await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true,noiseSuppression:true,autoGainControl:true}});}catch(err){mic=null;}
  if(mic) try{meter(mic);}catch(err){}
}
async function link(){const id=turn;try{await dial(id);}catch(e){if(id===turn)throw e;}}
async function dial(id){
  await getMic();if(!want||id!==turn)return;
  const p=pc=new RTCPeerConnection({iceServers:[]});
  if(mic) mic.getTracks().forEach(x=>p.addTrack(x,mic)); else p.addTransceiver('audio',{direction:'recvonly'});
  p.ontrack=e=>{ms.getTracks().forEach(x=>ms.removeTrack(x));ms.addTrack(e.track);play();};
  p.onconnectionstatechange=()=>{if(p!==pc)return;const st=p.connectionState;clearTimeout(timer);
    if(st==='connected'){tries=0;set('on',mic?'Listening · mic on':'Listening');}
    else if(st==='disconnected'){set('wait','Reconnecting…');timer=setTimeout(retry,2500);}      // 잠깐이면 저절로 돌아온다
    else if(st==='failed'||st==='closed')retry();};
  timer=setTimeout(retry,12000);      // 이 안에 이어지지 않으면 처음부터 다시
  await p.setLocalDescription(await p.createOffer());
  await new Promise(r=>{if(p.iceGatheringState==='complete')r();else{p.onicegatheringstatechange=()=>{if(p.iceGatheringState==='complete')r();};setTimeout(r,1500);}});
  const res=await fetch('/offer',{method:'POST',headers:{'Content-Type':'application/json'},signal:AbortSignal.timeout&&AbortSignal.timeout(8000),
    body:JSON.stringify({sdp:p.localDescription.sdp,type:p.localDescription.type,mic:!!mic})});
  if(!res.ok)throw new Error('server '+res.status);
  const ans=await res.json();if(p===pc)await p.setRemoteDescription(ans);
}
async function start(){
  want=true;ms=new MediaStream();a.srcObject=ms;a.play().catch(()=>{});   // 누른 순간에 재생을 열어 둔다(iOS)
  set('wait','Connecting…');await link();
}
const lost=()=>want&&(!pc||['disconnected','failed','closed'].includes(pc.connectionState));
addEventListener('online',()=>{if(lost()){tries=0;retry(true);}});      // 망이 돌아왔거나 화면으로 돌아오면 기다리지 않고 잇는다
document.addEventListener('visibilitychange',()=>{if(!document.hidden&&lost()){tries=0;retry(true);}});
t.onclick=async()=>{if(want&&blocked){play();if(pc&&pc.connectionState==='connected')set('on',mic?'Listening · mic on':'Listening');return;}
  if(want){stop();return;}try{await start();}catch(e){if(want)retry();}};
</script></body></html>"""


async def ca(request):
    return web.FileResponse(os.path.join(CERTS, "ca.crt"), headers={"Content-Type": "application/x-x509-ca-cert",
                            "Content-Disposition": "attachment; filename=talk-to-genie-ca.crt"})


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


def make_app(page=PAGE):
    """오디오 경로(/, /offer, /ca.crt)를 가진 앱. 다른 프로그램이 import 해서 페이지를 바꾸거나 경로를 더할 수 있다."""
    app = web.Application()

    async def index(request):
        return web.Response(text=page, content_type="text/html")
    app.router.add_get("/", index)
    app.router.add_post("/offer", offer)
    app.router.add_get("/ca.crt", ca)
    app.on_shutdown.append(on_shutdown)
    return app


def run(app):
    """http(PORT)와 https(HTTPS_PORT)로 앱을 띄운다."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")

    async def main():
        runner = web.AppRunner(app); await runner.setup()
        await web.TCPSite(runner, "0.0.0.0", PORT).start()
        sc = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        sc.load_cert_chain(os.path.join(CERTS, "server.crt"), os.path.join(CERTS, "server.key"))
        await web.TCPSite(runner, "0.0.0.0", HTTPS_PORT, ssl_context=sc).start()
        log.info("listening http :%d, https :%d (source %s, mic -> %s)", PORT, HTTPS_PORT, SOURCE, MIC_SINK)
        await asyncio.Event().wait()
    asyncio.run(main())


if __name__ == "__main__":
    import voice_tap
    app = make_app()    # talk-to-genie start 를 실행한 tmux 창이 Claude 창이면, 마이크가 연결될 때 녹음을 켠다 (끄기: RTC_AUDIO_VOICE_TAP=0)
    app.middlewares.append(voice_tap.on_webrtc(voice_tap.find("RTC_AUDIO_VOICE_TAP"), os.environ.get("TMUX_PANE", ""), log, pcs))
    run(app)
