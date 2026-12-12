"""termpic: what imgcat and vidcat share: pictures in a floating tmux pane on every terminal that can show them.

A frame goes straight to each terminal's tty with the Kitty graphics protocol. tmux only provides the empty pane.
"""
import base64, fcntl, os, struct, subprocess, sys, termios, threading, time

HERE = os.path.dirname(os.path.realpath(__file__))
# 두 그림을 번갈아 쓴다: 새 장면이 그려질 때까지 앞 장면이 남아 있어 깜빡이지 않는다.
# 번호는 프로그램마다 다르다: 앞 그림을 치우면서 방금 띄운 새 그림까지 지우지 않게
IDS = tuple(10000 + os.getpid() % 500000 * 2 + i for i in (0, 1))
WIPE = "".join("\033_Ga=d,d=I,i=%d,q=2\033\\" % i for i in IDS)


def browser_ttys():
    """Ptys of the tmux clients that the rtc-audio-term server started, one per attached browser."""
    try:
        top = int(open(os.path.join(HERE, "..", "..", "server.pid")).read())
    except (OSError, ValueError):
        return []
    kids = {}
    for p in filter(str.isdigit, os.listdir("/proc")):
        try:
            st = open("/proc/%s/stat" % p).read()
        except OSError:
            continue
        name, rest = st[st.index("(") + 1:st.rindex(")")], st[st.rindex(")") + 2:].split()
        kids.setdefault(int(rest[1]), []).append((int(p), name))
    ttys, todo = [], [top]
    while todo:   # 서버(uv) 아래를 따라 내려가며 tmux 클라이언트를 찾는다
        for pid, name in kids.get(todo.pop(), []):
            if name.startswith("tmux"):
                try:
                    ttys.append(os.readlink("/proc/%d/fd/0" % pid))
                except OSError:
                    pass
            else:
                todo.append(pid)
    return ttys


def tmux(*a):
    return subprocess.run(["tmux", *a], capture_output=True, text=True).stdout.strip()


def cell(tty):
    """글자 한 칸의 (폭, 높이) 픽셀. 서버가 브라우저에서 받은 값을 pty 에 넣어 둔다."""
    with open(tty) as f: r, c, w, h = struct.unpack("HHHH", fcntl.ioctl(f, termios.TIOCGWINSZ, b"\0" * 8))
    return (w / c, h / r) if w and h and c and r else (8, 16)


def targets(everyone=False, picked=(), browsers=False):
    """보낼 터미널 [(tty, "jpg"|"png")], 최근에 쓴 순서. 종류는 tmux 가 터미널에 물어서 안다."""
    web, out, idle = set(browser_ttys()), [], 0
    for l in tmux("list-clients", "-F", "#{client_activity}|#{client_tty}|#{client_termtype}").splitlines():
        at, tty, kind = l.split("|", 2)
        f = "jpg" if tty in web else "png" if kind.lower().startswith(("kitty", "ghostty", "libghostty")) else None
        if f and (not picked or tty in picked) and (f == "jpg" or not browsers): out.append((int(at), tty, f))
    out.sort(reverse=True)
    if not (everyone or picked):
        live = [x for x in out if x[0] > time.time() - 3600] or out[:1]; idle = len(out) - len(live); out = live
    return [x[1:] for x in out], idle


class Pane:
    """영상만 놓는 빈 칸. 아래 칸의 글자가 올라가도 이 칸의 줄은 움직이지 않는다."""
    def __init__(self, rows, ttys, aspect, split=False, left=False, mark="video"):
        t = os.environ.get("TMUX_PANE") or tmux("display-message", "-p", "-c", ttys[0], "#{pane_id}")
        run = ["-E", "-d", "-t", t, "-P", "-F", "#{pane_id}"]      # -E: 프로그램이 없는 빈 칸. 키를 쳐도 아무 일도 없다
        if split:
            self.id = tmux("split-window", "-v", "-b", "-f", "-l", str(rows), *run)
        else:
            W, H = map(int, tmux("display-message", "-p", "-t", t, "#{window_width} #{window_height}").split())
            cw, ch = cell(ttys[0]); rows = max(3, min(rows, H - 4)); cols = round(rows * ch * aspect / cw)
            if cols > W - 4: cols = W - 4; rows = max(3, round(cols * cw / aspect / ch))
            self.id = tmux("new-pane", "-x", str(cols + 2), "-y", str(rows + 2), "-X", str(1 if left else W - cols - 3), "-Y", "1", *run)     # 2: 테두리
        if not self.id: sys.exit("vidcat: could not open a tmux pane (try --split or --over)")
        tmux("set-option", "-p", "-t", self.id, "@termpic", mark)
        self.where = {}; self.look()

    def look(self):
        """브라우저마다 이 칸이 놓인 자리 {tty: (줄, 칸, 줄 수, 칸 수)}. 다른 창을 보고 있는 브라우저는 뺀다."""
        me = tmux("display-message", "-p", "-t", self.id, "#{window_id} #{pane_top} #{pane_left} #{pane_height} #{pane_width}").split()
        if len(me) != 5: self.where = {}; return False
        top, left, h, w = map(int, me[1:]); out = {}
        for l in tmux("list-clients", "-F", "#{client_tty}|#{window_id}|#{window_offset_y}|#{window_offset_x}|#{?#{==:#{status-position},top},#{status},0}").splitlines():
            tty, win, oy, ox, st = l.split("|")
            if win == me[0]: out[tty] = (top - int(oy or 0) + (1 if st == "on" else int(st) if st.isdigit() else 0) + 1, left - int(ox or 0) + 1, h, w)
        self.where = out; return True

    def close(self): tmux("kill-pane", "-t", self.id)


class Screen(threading.Thread):
    """터미널 하나. 느리면 밀린 장면은 버리고 가장 새 장면만 보낸다."""
    def __init__(self, tty, kind, rows, aspect, left, pane=None):
        super().__init__(daemon=True); self.kind = kind
        self.tty, self.rows, self.aspect, self.left, self.pane = tty, rows, aspect, left, pane
        self.fd = os.open(tty, os.O_WRONLY | os.O_NOCTTY)
        self.cv, self.frame, self.stop, self.sent, self.n, self.drawn = threading.Condition(), None, False, 0, 0, False

    def put(self, jpg):
        with self.cv: self.frame = jpg; self.cv.notify()

    def at(self):
        """(줄, 칸, 그림 줄 수, 그림 칸 수). 창 크기가 바뀌어도 따라간다. 지금 그릴 자리가 없으면 None."""
        r, c, w, h = struct.unpack("HHHH", fcntl.ioctl(self.fd, termios.TIOCGWINSZ, b"\0" * 8))
        cell = (w / c, h / r) if w and h and c and r else (8, 16)
        if self.pane:
            y, x, ph, pw = self.pane.where.get(self.tty, (0, 0, 0, 0)); pw = min(pw, c - x + 1); ph = min(ph, r - y + 1)
            if y < 1 or x < 1 or ph < 2 or pw < 4: return None
            rows = ph; cols = round(rows * cell[1] * self.aspect / cell[0])
            if cols > pw: cols = pw; rows = max(1, min(ph, round(cols * cell[0] / self.aspect / cell[1])))
            return y, x + (pw - cols) // 2, rows, cols
        rows = max(1, min(self.rows, r - 3)); cols = round(rows * cell[1] * self.aspect / cell[0])
        if cols > c: cols = c; rows = max(1, round(cols * cell[0] / self.aspect / cell[1]))
        return 2, (1 if self.left else c - cols + 1), rows, cols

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
