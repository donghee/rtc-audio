"""termpic: what imgcat, vidcat, pdfcat and webcat share: the command line, and pictures in a floating tmux pane on every terminal
that can show them.

A frame goes straight to each terminal's tty with the Kitty graphics protocol. tmux only provides the empty pane.
"""
import argparse, base64, fcntl, os, re, signal, struct, subprocess, sys, tempfile, termios, threading, time

NAME = os.path.basename(sys.argv[0])
HERE = os.path.dirname(os.path.realpath(__file__))
# 두 그림을 번갈아 쓴다: 새 장면이 그려질 때까지 앞 장면이 남아 있어 깜빡이지 않는다.
# 번호는 프로그램마다 다르다: 앞 그림을 치우면서 방금 띄운 새 그림까지 지우지 않게
IDS = tuple(10000 + os.getpid() % 500000 * 2 + i for i in (0, 1))
WIPE = "".join("\033_Ga=d,d=I,i=%d,q=2\033\\" % i for i in IDS)


DOCS = (".hwp", ".hwpx", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".odt", ".ods", ".odp", ".rtf")      # pdfcat 이 PDF 로 바꿔 보여 주는 것


def run(*a, data=None):
    return subprocess.run(a, capture_output=True, **({"input": data} if data is not None else {"stdin": subprocess.DEVNULL}))


def tmux(*a): return run("tmux", *a).stdout.decode(errors="replace").strip()


def start(main):
    """close 나 Ctrl-C 로 끝나는 것은 오류가 아니다."""
    try: main()
    except KeyboardInterrupt: pass


def die(why, code=1):
    print("%s: %s" % (NAME, why), file=sys.stderr); sys.exit(code)


def cell(tty):
    """글자 한 칸의 (폭, 높이) 픽셀. 서버가 브라우저에서 받은 값을 pty 에 넣어 둔다."""
    with open(tty) as f: r, c, w, h = struct.unpack("HHHH", fcntl.ioctl(f, termios.TIOCGWINSZ, b"\0" * 8))
    return (w / c, h / r) if w and h and c and r else (8, 16)


def targets(o):
    """보낼 터미널 [(tty, "jpg"|"png")], 최근에 쓴 순서. rtc-audio-term 서버 아래에서 도는 tmux 는 브라우저다. 나머지는 tmux 가 터미널에 물어서 안다."""
    try: server = open(os.path.join(HERE, "..", "..", "server.pid")).read().strip()
    except OSError: server = None
    def browser(pid):
        while pid not in ("0", "1", server):
            try: pid = open("/proc/%s/stat" % pid).read().rsplit(")", 1)[1].split()[1]
            except OSError: return False
        return pid == server
    out = []
    for l in tmux("list-clients", "-F", "#{client_activity}|#{client_tty}|#{client_pid}|#{client_termtype}").splitlines():
        at, tty, pid, kind = l.split("|", 3); kind = "jpg" if browser(pid) else "png" if re.match("(lib)?ghostty|kitty", kind.lower()) else None
        if kind and (not o.to or tty in o.to) and (kind == "jpg" or not o.browser): out.append((int(at), tty, kind))
    out.sort(reverse=True)
    return [x[1:] for x in (out if o.all or o.to else [x for x in out if x[0] > time.time() - 3600] or out[:1])]


# ── 명령 모양: X [open] 무엇 · X close · X help. 띄우면 바로 돌아오고, --wait 면 끝날 때까지 기다린다 ──
def cli(rows, *mine):
    """공통 옵션과 그 도구만의 것(mine: 이름과 add_argument 의 값)을 읽는다. 도움말은 그 도구의 맨 위 글이다. close 는 여기서 끝낸다."""
    argv = sys.argv[1:]; first = argv[0] if argv else ""
    argv = ["--" + first] if first in ("close", "help") else argv[1:] if first in ("open", "--open") else argv      # 'open' 이라는 파일은 ./open
    a = argparse.ArgumentParser(prog=NAME, usage=argparse.SUPPRESS, description=sys.modules["__main__"].__doc__.strip(), formatter_class=argparse.RawDescriptionHelpFormatter)
    for name, more in mine: a.add_argument(name, **more)
    g = a.add_argument_group("where and how (the same for imgcat, vidcat, pdfcat and webcat)")
    g.add_argument("--rows", type=int, metavar="N", default=rows, help="height in lines (default: %s)" % (rows or "fits what is shown"))
    for name, what in (("left", "top left instead of top right"), ("split", "a pane across the top instead of a floating one"), ("browser", "only on rtc-audio-term browsers"),
                       ("all", "also on terminals without a key press for an hour"), ("wait", "stay until it is closed instead of returning at once"), ("close", "the same as: %s close" % NAME)):
        g.add_argument("--" + name, action="store_true", help=what)
    g.add_argument("--to", action="append", default=[], metavar="TTY", help="only on this terminal, like /dev/pts/3 (repeatable)")
    o = a.parse_args(argv); o.argv = argv
    if o.close: print("%s: closed %d" % (NAME, stop())); sys.exit()
    return o


def panes():
    """이 도구가 띄운 칸 {번호: 적어 둔 상태}"""
    return {f[0]: f[2].strip() for l in tmux("list-panes", "-a", "-F", "#{pane_id} #{@termpic} #{@cat}").splitlines() if len(f := (l + "  ").split(" ", 2)) == 3 and f[1] == NAME}


def stop():
    """이 도구로 띄운 것을 모두 끝낸다. 아직 칸이 없는, 받는 중인 것도 찾는다."""
    old = panes(); pids = []
    for p in filter(str.isdigit, os.listdir("/proc")):
        try: c = open("/proc/%s/cmdline" % p, "rb").read().decode(errors="replace").split("\0")
        except OSError: continue
        if "--wait" in c and NAME in map(os.path.basename, c[:3]) and int(p) != os.getpid(): os.kill(int(p), signal.SIGTERM); pids.append(p)
    for _ in range(20):
        if not any(os.path.exists("/proc/" + p) for p in pids): break
        time.sleep(0.1)
    for p in panes(): tmux("kill-pane", "-t", p)
    return max(len(old), len(pids))


def background(o, what, alone=True):
    """자기를 뒤에서 다시 띄우고 칸이 뜨면 끝난다. 그 전에 끝나면 그 말과 종료 값을 전한다. --wait 면 그냥 돌아간다. alone: 먼저 띄운 것은 닫는다."""
    def quit(*_): raise KeyboardInterrupt
    if alone: stop()
    if o.wait:
        for g in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP): signal.signal(g, quit)
        return
    old, t = set(panes()), time.time()
    with tempfile.TemporaryFile() as log:
        p = subprocess.Popen([os.path.realpath(sys.argv[0]), "--wait", *o.argv], stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
        while p.poll() is None:
            up = set(panes()) - old
            if up or time.time() - t > 90: print("%s: %s. Stop: %s close" % (NAME, what if up else "still fetching; it opens when it is ready", NAME)); sys.exit()
            time.sleep(0.1)
        log.seek(0); print(log.read().decode(errors="replace").strip(), file=sys.stderr); sys.exit(p.returncode)


class Show:
    """칸 하나와 그것을 볼 터미널들. put 으로 그림을 주고 tick 을 되풀이해 부른다. 칸이 닫히면 tick 이 False."""
    def __init__(self, o, aspect, rows=None):
        to = targets(o)
        if not to: die("no attached terminal can show pictures (kitty, ghostty or an rtc-audio-term browser)", 3)
        self.pane = Pane(o.rows or rows, to[0][0], aspect, o.split, o.left); self.screens = [Screen(t, k, aspect, self.pane) for t, k in to]
        self.png, self.fits, self.seen = b"", {}, {}
        for s in self.screens: s.start()

    def __enter__(self): return self

    def __exit__(self, kind, *_):
        if kind: [signal.signal(g, signal.SIG_IGN) for g in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)]      # 치우는 동안 또 와도 그림이 남지 않게
        for s in self.screens: s.halt()
        for s in self.screens: s.close()
        self.pane.close()

    def put(self, png, light=False):
        """light: 자주 바뀌는 그림. 작고 거칠게 보낸다."""
        self.png, self.light, self.fits, self.seen = png, light, {}, {}; w, h = size(png)
        for s in self.screens: s.aspect = w / h

    def fit(self, s, cols):
        """그 터미널에 맞는 크기와 형식. 보이는 크기의 두 배면 고해상도 화면에도 충분하다. 투명한 그림은 브라우저에도 PNG."""
        px = max(64, int(cols * cell(s.tty)[0] * (1.2 if self.light else 2))); key = s.kind, px // 64
        if key not in self.fits:
            form = ["-quality", "70" if self.light else "88", "jpg:-"] if s.kind == "jpg" and self.png[25] not in (4, 6) else [*(["-colors", "128"] if self.light else []), "png:-"]
            self.fits[key] = run("magick", "png:-", "-resize", "%dx>" % px, *form, data=self.png).stdout or self.png
        return self.fits[key]

    def tick(self):
        """자리가 바뀌었으면 다시 그린다. 브라우저는 tmux 가 화면을 새로 그리면 그림이 지워지므로 가끔 다시 그린다."""
        for s in self.screens if self.png else []:
            at = s.at(); was, t = self.seen.get(s, (None, 0))
            if at != was or at and s.kind == "jpg" and time.time() - t > 5: self.seen[s] = at, time.time(); s.put(self.fit(s, at[3]) if at else b"")
        return self.pane.look()


def size(png): return int.from_bytes(png[16:20], "big"), int.from_bytes(png[20:24], "big")


class Pane:
    """그림만 놓는 빈 칸. 아래 칸의 글자가 올라가도 이 칸의 줄은 움직이지 않는다."""
    def __init__(self, rows, tty, aspect, split, left):
        t = os.environ.get("TMUX_PANE") or tmux("display-message", "-p", "-c", tty, "#{pane_id}"); W, H = map(int, tmux("display-message", "-p", "-t", t, "#{window_width} #{window_height}").split())
        cw, ch = cell(tty); rows = max(3, min(rows, H - 4)); cols = min(W - 4, round(rows * ch * aspect / cw)); rows = max(3, min(rows, round(cols * cw / aspect / ch)))
        # 다른 그림 칸과 겹치지 않는 첫 자리: 오른쪽 위, 왼쪽 위, 오른쪽 아래, 왼쪽 아래. 없으면 원래 자리
        used = [list(map(int, f[:4])) for l in tmux("list-panes", "-t", t, "-F", "#{pane_left} #{pane_top} #{pane_width} #{pane_height} #{@termpic}").splitlines() if len(f := l.split()) == 5]
        r, b = W - cols - 3, H - rows - 3; spots = [(r, 1), (1, 1), (r, b), (1, b)]; spots = [spots[1], spots[0], *spots[2:]] if left else spots
        x, y = next((p for p in spots if all(p[0] + cols + 2 < u[0] or u[0] + u[2] < p[0] or p[1] + rows + 2 < u[1] or u[1] + u[3] < p[1] for u in used)), spots[0])
        where = ["split-window", "-v", "-b", "-f", "-l", str(rows)] if split else ["new-pane", "-x", str(cols + 2), "-y", str(rows + 2), "-X", str(x), "-Y", str(y)]      # 2: 테두리
        self.id = tmux(*where, "-E", "-d", "-t", t, "-P", "-F", "#{pane_id}") or die("could not open a tmux pane (try --split)")      # -E: 프로그램이 없는 빈 칸. 키를 쳐도 아무 일도 없다
        tmux("set-option", "-p", "-t", self.id, "@termpic", NAME); self.where = {}; self.look()

    def look(self):
        """브라우저마다 이 칸이 놓인 자리 {tty: (줄, 칸, 줄 수, 칸 수)}. 다른 창을 보고 있는 브라우저는 뺀다."""
        me = tmux("display-message", "-p", "-t", self.id, "#{window_id} #{pane_top} #{pane_left} #{pane_height} #{pane_width}").split()
        if len(me) != 5: self.where = {}; return False
        top, left, h, w = map(int, me[1:]); out = {}
        for l in tmux("list-clients", "-F", "#{client_tty}|#{window_id}|#{window_offset_y}|#{window_offset_x}|#{?#{==:#{status-position},top},#{status},0}").splitlines():
            tty, win, oy, ox, st = l.split("|")
            if win == me[0]: out[tty] = (top - int(oy or 0) + (1 if st == "on" else int(st) if st.isdigit() else 0) + 1, left - int(ox or 0) + 1, h, w)
        self.where = out; return True

    def note(self, text): tmux("set-option", "-p", "-t", self.id, "@cat", text)      # 다른 명령(pdfcat next, webcat click)이 읽는 상태

    def close(self): tmux("kill-pane", "-t", self.id)


class Screen(threading.Thread):
    """터미널 하나. 느리면 밀린 장면은 버리고 가장 새 장면만 보낸다."""
    def __init__(self, tty, kind, aspect, pane):
        super().__init__(daemon=True); self.tty, self.kind, self.aspect, self.pane = tty, kind, aspect, pane
        self.fd = os.open(tty, os.O_WRONLY | os.O_NOCTTY)
        self.cv, self.frame, self.stop, self.sent, self.n, self.drawn = threading.Condition(), None, False, 0, 0, False

    def put(self, jpg):
        with self.cv: self.frame = jpg; self.cv.notify()

    def at(self):
        """(줄, 칸, 그림 줄 수, 그림 칸 수). 창 크기가 바뀌어도 따라간다. 지금 그릴 자리가 없으면 None."""
        r, c = os.get_terminal_size(self.fd)[::-1]; cw, ch = cell(self.tty); y, x, h, w = self.pane.where.get(self.tty, (0, 0, 0, 0)); w = min(w, c - x + 1); h = min(h, r - y + 1)
        if y < 1 or x < 1 or h < 2 or w < 4: return None
        rows = h; cols = round(rows * ch * self.aspect / cw)
        if cols > w: cols = w; rows = max(1, min(h, round(cols * cw / self.aspect / ch)))
        return y, x + (w - cols) // 2, rows, cols

    def write(self, s):
        b = s.encode()
        while b: b = b[os.write(self.fd, b):]      # 한 번의 write 는 tmux 의 출력과 섞이지 않는다

    def run(self):
        try:
            while True:
                with self.cv:
                    while self.frame is None and not self.stop: self.cv.wait()
                    if self.stop: break
                    jpg, self.frame = self.frame, None
                at = self.at()
                if at is None:              # 다른 창을 보고 있다: kitty 는 그림을 그대로 남겨 두므로 치운다
                    if self.drawn: self.write(WIPE); self.drawn = False
                    continue
                self.drawn = True
                # kitty 는 번호가 큰 그림을 위에 그린다. 새 그림을 놓자마자 앞 그림을 지워야 늘 새 장면이 보인다.
                # xterm.js 는 그림을 늦게 풀어서, 바로 지우면 깜빡인다 (같은 번호를 다시 쓸 때 지워진다)
                drop = "\033_Ga=d,d=I,i=%d,q=2\033\\" % IDS[(self.n + 1) % 2] if self.kind == "png" else ""
                y, x, r, c = at; b64 = base64.b64encode(jpg).decode(); parts = [b64[i:i + 4096] for i in range(0, len(b64), 4096)]
                # f=100 은 PNG 자리지만 브라우저는 내용을 보고 풀어서 JPEG 도 그린다 (kitty 는 PNG 만). c·r 로 크기를 고정한다
                head = "a=T,f=100,i=%d,c=%d,r=%d,C=1,q=2," % (IDS[self.n % 2], c, r)
                self.write("\0337\033[%d;%dH" % (y, x) + "".join("\033_G%sm=%d;%s\033\\" % (head if i == 0 else "q=2,", i < len(parts) - 1, p)
                                                                 for i, p in enumerate(parts)) + drop + "\0338")
                self.n += 1; self.sent += len(b64)
        except OSError:
            pass        # 브라우저가 닫혔다

    def halt(self):
        with self.cv: self.stop = True; self.cv.notify()

    def close(self):
        self.join(1)
        if self.is_alive(): return      # 끊긴 채 남은 터미널: 여기에 쓰면 같이 멈춘다
        try:
            self.write(WIPE)
            subprocess.run(["tmux", "refresh-client", "-t", self.tty], stderr=subprocess.DEVNULL)
            os.close(self.fd)
        except OSError:
            pass
