#!/usr/bin/env python3
"""Runs skjar on a real kernel in QEMU: input, console switches, and getting the text console back.

    python3 tools/qemu.py            # from the repository root, after building the apps

Boots a small Linux with virtio-gpu and starts the counter by typing at the text console on tty1.
Each function in LANES gets a guest of its own. They drive the counter by mouse, tablet, touch and
keyboard and compare the screen with the headless render; switch consoles and back; and end the UI
in several ways, after which typing at the console must work and show the same picture as before.

    python3 tools/qemu.py touch switch      # only these

Needs qemu-system-x86_64, busybox (static), cpio, zstd and, unless KERNEL and MODULES are set,
apt-get on Ubuntu to download a kernel into out/qemu. As many guests run at once as there are CPUs. KERNEL is a vmlinuz; MODULES is its
lib/modules/VERSION. Runs without KVM. Screenshots stay in out/qemu, one folder for each guest.
"""
import concurrent.futures, glob, json, os, re, shutil, socket, struct, subprocess, sys, threading, time, zlib

W, H = 1280, 800
OUT = os.path.abspath("out/qemu")
# The headless apps write to one fixed name.
HEADLESS = threading.Lock()
APPS = ["counter", "outputs", "widgets", "hwtest"]
MODS = ["virtio_dma_buf", "virtio-gpu", "virtio_input", "cirrusfb"]
# Where the counter has them at 1280x800.
MORE, TOGGLE = (1208, 96), (1212, 179)
# What the `widgets` lane does, in the words of skjar's `events_of`.
FORM = ["drag:507,86,1000,86", "drag:300,330,300,230", "300,216", "wheel:300,216,-2", "300,216", "673,253", "900,330",
        "type:-7", "backspace", "home", "type:x"]
INIT = r"""#!/bin/sh
export PATH=/bin
mount -t proc p /proc; mount -t sysfs s /sys; mount -t devtmpfs d /dev
mkdir -p /dev/pts; mount -t devpts d /dev/pts
for m in virtio_dma_buf virtio-gpu virtio_input; do insmod /mod/$m.ko; done
grep -q old_card /proc/cmdline && insmod /mod/cirrusfb.ko mode_option=1024x768-16@60
n=0; while [ ! -e /dev/fb0 ] && [ $n -lt 100 ]; do sleep 0.1; n=$((n+1)); done
echo 0 > /proc/sys/kernel/printk
echo 0 > /sys/class/graphics/fbcon/cursor_blink
# A cursor that blinks or not would make two screenshots of the same text differ.
for t in 1 2; do printf '\033[?25l' > /dev/tty$t; done
export PS1='$ '
for t in 1 2; do while true; do setsid sh -c "exec sh -i </dev/tty$t >/dev/tty$t 2>&1"; done & done
PS1= exec setsid sh -c 'exec </dev/ttyS0 >/dev/ttyS0 2>&1; stty -echo; echo guest ready; exec sh'
"""
# Runs on the guest's serial line: Ubuntu's busybox has no pgrep.
PID_OF = r"""#!/bin/sh
for p in /proc/[0-9]*; do
  case "$(tr '\0' ' ' < $p/cmdline 2>/dev/null)" in *"counter $1 "*|*"hwtest $1 "*) echo ${p#/proc/};; esac
done
"""
# Typed by name, so that the test needs few keys. `mark` proves the keyboard and the screen work.
SCRIPTS = {
    "mark": "clear; echo console works $((6*7)); echo $((6*7)) > /tmp/mark\n",
    "ui": "counter --screen /dev/dri/card0 /dev/tty 300 > /tmp/log 2>&1; echo code $? >> /tmp/log\n",
    "brief": "counter --screen /dev/dri/card0 /dev/tty 1 > /tmp/log 2>&1; echo code $? >> /tmp/log\n",
    "form": "widgets --screen /dev/dri/card0 /dev/tty 300 > /tmp/log 2>&1; echo code $? >> /tmp/log\n",
    "hw": "hwtest --screen /dev/dri/card0 /dev/tty > /tmp/log 2>&1; echo code $? >> /tmp/log\n",
    "right": "counter --screen /dev/dri/card0 /dev/tty 300 90 > /tmp/log 2>&1; echo code $? >> /tmp/log\n",
    "over": "counter --screen /dev/fb0 /dev/tty 300 180 > /tmp/log 2>&1; echo code $? >> /tmp/log\n",
    "bare": "counter --child /dev/dri/card0 /dev/tty 300 0 > /tmp/log 2>&1; echo code $? >> /tmp/log\n",
}


def run(*cmd, **kw):
    return subprocess.run(cmd, check=True, **kw)


def kernel():
    if os.environ.get("KERNEL"):
        return os.environ["KERNEL"], os.environ["MODULES"]
    if not glob.glob(f"{OUT}/kernel/boot/vmlinuz-*"):
        os.makedirs(f"{OUT}/debs", exist_ok=True)
        deps = run("apt-cache", "depends", "linux-image-virtual", capture_output=True, text=True).stdout
        ver = re.search(r"linux-image-(\d\S+)", deps).group(1)
        run("apt-get", "download", f"linux-image-{ver}", f"linux-modules-{ver}", cwd=f"{OUT}/debs")
        for deb in glob.glob(f"{OUT}/debs/*.deb"):
            run("dpkg", "-x", deb, f"{OUT}/kernel")
    return glob.glob(f"{OUT}/kernel/boot/vmlinuz-*")[0], glob.glob(f"{OUT}/kernel/lib/modules/*")[0]


def new_root(root, apps):
    """A tree with busybox, the apps with their libraries, and the font."""
    shutil.rmtree(root, ignore_errors=True)
    for d in ["bin", "proc", "sys", "dev", "tmp", "run", "skjar"]:
        os.makedirs(f"{root}/{d}")
    shutil.copy(shutil.which("busybox"), f"{root}/bin/busybox")
    for name in run(f"{root}/bin/busybox", "--list", capture_output=True, text=True).stdout.split():
        if name != "busybox":
            os.symlink("busybox", f"{root}/bin/{name}")
    for app in apps:
        shutil.copy(f"out/{app}", f"{root}/bin/{app}")
        for lib in re.findall(r"(/\S+)", run("ldd", f"out/{app}", capture_output=True, text=True).stdout):
            os.makedirs(root + os.path.dirname(lib), exist_ok=True)
            shutil.copy(lib, root + lib)
    shutil.copytree("skjar/fonts", f"{root}/skjar/fonts")


def write_scripts(root, scripts):
    for name, text in scripts.items():
        with open(f"{root}/{name}", "w") as f:
            f.write(text)
        os.chmod(f"{root}/{name}", 0o755)


def pack(root):
    names = run("find", ".", "-print0", cwd=root, capture_output=True).stdout
    return run("cpio", "-o0", "-H", "newc", "--quiet", cwd=root, input=names, capture_output=True).stdout


def unpack_module(src, to):
    if src.endswith(".zst"):
        run("zstd", "-dqf", src, "-o", to)
    else:
        shutil.copy(src, to)


def initramfs(modules):
    root = f"{OUT}/root"
    new_root(root, APPS)
    os.makedirs(f"{root}/mod")
    os.makedirs(f"{root}/t")
    for m in MODS:
        unpack_module(glob.glob(f"{modules}/kernel/drivers/**/{m}.ko*", recursive=True)[0], f"{root}/mod/{m}.ko")
    write_scripts(root, {**{f"t/{k}": v for k, v in SCRIPTS.items()}, "init": INIT, "bin/pid_of": PID_OF})
    with open(f"{OUT}/initramfs", "wb") as f:
        f.write(pack(root))


def read_png(path):
    """8-bit RGB or RGBA, not interlaced: what QEMU and the counter write. Returns (w, h, RGB bytes)."""
    raw = open(path, "rb").read()
    at, data = 8, b""
    while at < len(raw):
        n, kind = struct.unpack(">I4s", raw[at:at + 8])
        body = raw[at + 8:at + 8 + n]
        if kind == b"IHDR":
            w, h, depth, color, _, _, lace = struct.unpack(">IIBBBBB", body)
            assert depth == 8 and color in (2, 6) and lace == 0, (depth, color, lace)
        elif kind == b"IDAT":
            data += body
        at += 12 + n
    data, bpp = zlib.decompress(data), 3 if color == 2 else 4
    stride, prev, out = w * bpp, bytearray(w * bpp), bytearray()
    for y in range(h):
        f, row = data[y * (stride + 1)], bytearray(data[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        for i in range(stride) if f else ():
            a = row[i - bpp] if i >= bpp else 0
            b, c = prev[i], prev[i - bpp] if i >= bpp else 0
            if f == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                add = a if pa <= pb and pa <= pc else b if pb <= pc else c
            else:
                add = (0, a, b, (a + b) // 2)[f]
            row[i] = (row[i] + add) & 255
        prev = row
        rgb = bytearray(row)
        if bpp == 4:
            del rgb[3::4]
        out += rgb
    return w, h, bytes(out)


def read_ppm(path):
    kind, size, top, px = open(path, "rb").read().split(b"\n", 3)
    assert kind == b"P6" and top == b"255"
    w, h = map(int, size.split())
    return w, h, px


def render(name, *events, app="counter", size=(W, H)):
    """What the app draws headless after these events."""
    with HEADLESS:
        run(os.path.abspath(f"out/{app}"), *map(str, size), *events, capture_output=True)
        os.replace(f"{app}.png", f"{OUT}/{name}.png")
    return read_png(f"{OUT}/{name}.png")


class Guest:
    def __init__(self, name, boot, devices):
        """`boot` is what starts it; an entry of `devices` is a device, or a whole option if it starts with "-"."""
        self.dir = f"{OUT}/{name}"
        shutil.rmtree(self.dir, ignore_errors=True)
        os.makedirs(self.dir)
        self.qemu = subprocess.Popen([
            "qemu-system-x86_64", "-cpu", "max", "-no-reboot", "-nic", "none", "-display", "none",
            "-serial", f"unix:{self.dir}/serial,server=on,wait=off", "-qmp", f"unix:{self.dir}/qmp,server=on,wait=off",
            *boot, *[a for d in devices for a in (d.split(" ", 1) if d[0] == "-" else ("-device", d))]])
        self.serial, self.qmp = self.dial("serial"), self.dial("qmp").makefile("rw")
        self.qmp.readline()
        self.ask("qmp_capabilities")
        self.count = 0
        # Anything sent before the guest opens its serial line is lost.
        self.read(r"guest ready\r?\n", 120)

    def dial(self, name):
        for _ in range(100):
            try:
                s = socket.socket(socket.AF_UNIX)
                s.connect(f"{self.dir}/{name}")
                return s
            except OSError:
                time.sleep(0.1)
        sys.exit("QEMU did not start")

    def ask(self, what, **args):
        self.qmp.write(json.dumps({"execute": what, "arguments": args}) + "\n")
        self.qmp.flush()
        while True:
            got = json.loads(self.qmp.readline())
            if "error" in got:
                raise RuntimeError(got["error"])
            if "return" in got:
                return got["return"]

    def sh(self, cmd, limit=20):
        """Runs `cmd` in the shell on the serial line, which the display and tty1 can't disturb."""
        self.count += 1
        tag = f"end-{self.count}"
        self.serial.sendall(f"{cmd}\necho {tag}-$?\n".encode())
        got = self.read(tag + r"-\d+\r?\n", limit)
        return got[:got.rindex(tag)].replace("\r", "")

    def read(self, want, limit):
        got, end = "", time.time() + limit
        while not re.search(want, got):
            self.serial.settimeout(max(end - time.time(), 0.01))
            try:
                got += self.serial.recv(65536).decode(errors="replace")
            except TimeoutError:
                raise TimeoutError(f"serial: no {want!r} after {limit} s, got {got[-300:]!r}") from None
        return got

    def until(self, cmd, want, limit=60):
        end = time.time() + limit
        while time.time() < end:
            got = self.sh(cmd)
            if want in got:
                return got
            time.sleep(0.3)
        raise TimeoutError(f"{cmd}: no {want!r} after {limit} s, last: {got!r}")

    def type(self, text):
        names = {" ": "spc", "/": "slash", "\n": "ret"}
        for ch in text:
            self.press(names.get(ch, ch))

    def press(self, *keys):
        self.ask("send-key", keys=[{"type": "qcode", "data": k} for k in keys])
        time.sleep(0.15)

    def send(self, *events):
        """One packet of mouse, tablet or touch events, each a (type, data) pair."""
        self.ask("input-send-event", events=[{"type": t, "data": d} for t, d in events])
        time.sleep(0.1)

    def shot(self, name):
        """The PNG is for people; decoding it here would be slow."""
        for kind in ["png", "ppm"]:
            self.ask("screendump", filename=f"{self.dir}/{name}.{kind}", format=kind)
        return read_ppm(f"{self.dir}/{name}.ppm")

    def console(self, name, limit=15):
        """Types `sh /t/mark`. Returns whether the keys arrived, and what the screen shows then."""
        self.sh("rm -f /tmp/mark")
        self.type("\nsh /t/mark\n")
        try:
            self.until("cat /tmp/mark 2>&1", "42", limit)
            typed = True
        except TimeoutError:
            typed = False
        time.sleep(1)
        return typed, self.shot(name)


class Lane:
    """One guest and the checks made in it."""

    def __init__(self, guest, frames, name, dri=True):
        self.dri = dri
        self.g, self.frames, self.name = guest, frames, name
        self.log, self.failed = [], 0

    def say(self, text):
        self.log.append(text)

    def check(self, what, ok):
        self.say(f"{'ok  ' if ok else 'FAIL'} {what}")
        self.failed += not ok

    def boot(self):
        self.g.until("ls /dev/dri /dev/fb0 2>&1", "card0" if self.dri else "/dev/fb0\n", 180)
        typed, self.text = self.g.console("before", 60)
        px = self.text[2]
        lit = sum(1 for i in range(0, len(px), 3) if px[i:i + 3] != b"\0\0\0")
        self.check(f"the text console works before the UI ({lit} lit pixels)", typed and 200 < lit < W * H / 10)

    def start(self, script):
        self.g.sh("rm -f /tmp/log")
        self.g.type(f"sh /t/{script}\n")
        self.g.until("cat /tmp/log 2>&1", "running", 60)

    def kill(self, sig, role):
        """`role` is --screen for the parent or --child for the UI."""
        got = self.g.sh(f"p=$(pid_of {role}); echo pid $p; kill -{sig} $p")
        if not re.fullmatch(r"\s*pid \d+\n", got):
            raise RuntimeError(f"kill -{sig} {role}: {got!r}")

    def logs(self, what, line):
        """The counter prints its state after each message, so this proves that the input arrived."""
        try:
            self.g.until("tail -n 1 /tmp/log", line, 10)
            self.check(what, True)
        except TimeoutError as e:
            self.check(f"{what}: {e}", False)

    def sees(self, what, want, cursor=None):
        """The screen shows `want`, and a cursor only at `cursor`."""
        name, end = re.sub(r"\W+", "-", what), time.time() + 5
        while True:
            now = self.g.shot(name)[2]
            if cursor is None:
                ok = now == want[2]
            else:
                def cut(px, inside):
                    x, y = cursor
                    w, h = want[:2]
                    rows = [px[r * w * 3:(r + 1) * w * 3] for r in range(h)]
                    if inside:
                        return [r[x * 3:(x + 12) * 3] for r in rows[y:y + 19]]
                    return rows[:y] + [r[:x * 3] + r[(x + 12) * 3:] for r in rows[y:y + 19]] + rows[y + 19:]
                ok = cut(now, False) == cut(want[2], False) and cut(now, True) != cut(want[2], True)
            if ok or time.time() > end:
                return self.check(what, ok)
            time.sleep(0.3)

    def ended(self, code):
        log = self.g.until("cat /tmp/log", "code ")
        self.say("     " + "\n     ".join(log.strip().splitlines()[-2:]))
        self.check(f"exit code {code}", f"code {code}\n" in log)

    def back(self, how):
        typed, now = self.g.console(how.replace(" ", "-"))
        self.check(f"{how}: typing at the console works", typed)
        self.check(f"{how}: the screen is the same as before the UI", now == self.text)


def killed(t):
    t.say(t.g.sh("uname -r; outputs").strip())
    t.start("ui")
    t.sees("the screen is the headless render, pixel for pixel", t.frames["start"])
    # Letters, spaces and Enter mean nothing to the counter while nothing has focus.
    typed, now = t.g.console("typed-under-ui", 3)
    t.check("typing under the UI reaches no shell and changes no pixel", not typed and now == t.frames["start"])
    t.kill("KILL", "--child")
    t.ended(1)
    t.back("after SIGKILL to the UI")
    t.start("brief")
    t.ended(0)
    t.back("after a second run that ends normally")


def told(t):
    t.start("ui")
    t.kill("TERM", "--screen")
    t.ended(143)
    t.back("after SIGTERM to the parent")


def stuck(t):
    t.start("ui")
    # A stopped process can't act on SIGTERM, so only the SIGKILL after the grace period ends it.
    t.kill("STOP", "--child")
    t.kill("TERM", "--screen")
    t.ended(143)
    t.back("after SIGTERM with a stuck UI")


def unsupervised(t):
    # Without this the checks above could pass on a console that nothing ever broke.
    t.start("bare")
    t.kill("KILL", "--child")
    t.g.until("cat /tmp/log", "code ")
    typed, now = t.g.console("unsupervised", 5)
    t.check("control: with no parent, SIGKILL leaves the console dead", not typed and now != t.text)


def button(down, which="left"):
    return "btn", {"down": down, "button": which}


def mouse(t):
    def move(dx, dy):
        t.g.send(("rel", {"axis": "x", "value": dx}), ("rel", {"axis": "y", "value": dy}))

    t.start("ui")
    move(MORE[0] - W // 2, MORE[1] - H // 2)
    t.sees("moving shows a cursor there and changes nothing else", t.frames["start"], MORE)
    for _ in range(2):
        t.g.send(button(True))
        t.g.send(button(False))
    t.logs("two clicks", "n 2, dim false")
    t.g.send(button(True))
    move(0, 300)
    t.g.send(button(False))
    move(TOGGLE[0] - MORE[0], TOGGLE[1] - MORE[1] - 300)
    t.g.send(button(True))
    t.g.send(button(False))
    t.logs("sliding off a button cancels it; the toggle works", "n 2, dim true")
    t.sees("the screen agrees", t.frames["pointed"], TOGGLE)


def tablet(t):
    t.start("ui")
    for at in [MORE, MORE, TOGGLE]:
        click(t, at)
    t.logs("clicks land where the tablet points", "n 2, dim true")
    t.sees("the screen agrees", t.frames["pointed"], TOGGLE)
    tablet_to(t, (W - 1, H - 1))
    time.sleep(0.5)
    t.check("a cursor at the last pixel hurts nothing", "running" in t.g.sh("cat /tmp/log") and t.g.sh("pid_of --child") != "")


def fingers(t):
    """Returns what puts a finger down in a slot, moves it, or lifts it."""
    ids, now = iter(range(1, 1000)), {}

    def finger(slot, what, at=None):
        if what != "data":
            now[slot] = next(ids) if what == "begin" else -1
        ev = [("mtt", {"type": what, "slot": slot, "tracking-id": now[slot], "axis": "x", "value": 0})] if what != "data" else []
        for axis, v, n in [("x", at[0], W), ("y", at[1], H)] if at else []:
            ev.append(("mtt", {"type": "data", "slot": slot, "tracking-id": now[slot], "axis": axis, "value": round(v * 32767 / (n - 1))}))
        t.g.send(*ev)
    return finger


def tablet_to(t, at):
    t.g.send(*[("abs", {"axis": a, "value": round(v * 32767 / (n - 1))}) for a, v, n in [("x", at[0], W), ("y", at[1], H)]])


def click(t, at):
    tablet_to(t, at)
    t.g.send(button(True))
    t.g.send(button(False))


def touch(t):
    finger = fingers(t)
    t.start("ui")
    finger(0, "begin", MORE)
    finger(0, "end")
    t.logs("a tap", "n 1, dim false")
    # The kernel leaves out a position that hasn't changed since the slot's last contact.
    finger(0, "begin", MORE)
    finger(0, "end")
    t.logs("a second tap on the same spot", "n 2, dim false")
    finger(0, "begin", TOGGLE)
    finger(1, "begin", MORE)
    finger(1, "end")
    finger(0, "end")
    t.logs("a second finger doesn't disturb the first", "n 2, dim true")
    t.sees("the screen agrees, with no cursor", t.frames["pointed"])


def widgets(t):
    finger = fingers(t)
    t.start("form")
    finger(0, "begin", (507, 86))
    finger(0, "data", (700, 200))
    finger(0, "data", (1000, 86))
    finger(0, "end")
    t.logs("a finger drags the slider, also from beside it", "volume 78,")
    finger(0, "begin", (300, 330))
    finger(0, "data", (300, 230))
    finger(0, "end")
    finger(0, "begin", (300, 216))
    finger(0, "end")
    t.logs("a finger scrolls the list, then picks the row now under it", "picked Option.Some { value: 3 }")
    tablet_to(t, (300, 216))
    for _ in range(2):
        t.g.send(button(True, "wheel-down"))
        t.g.send(button(False, "wheel-down"))
    click(t, (300, 216))
    t.logs("the wheel scrolls it to its end", "picked Option.Some { value: 7 }")
    click(t, (673, 253))
    click(t, (900, 330))
    for k in ["minus", "7", "backspace", "home", "x"]:
        t.g.press(k)
    t.logs("a checkbox, and typing with Backspace and Home", 'name xskjar-, on [true, true, false]')
    t.sees("the screen agrees", t.frames["form"], (900, 330))
    t.g.press("esc")
    t.ended(0)
    t.back("after Escape")


def keys(t):
    t.start("ui")
    for k in [["tab"], ["tab"], ["ret"], ["spc"], ["ret"], ["shift", "tab"], ["spc"]]:
        t.g.press(*k)
    t.logs("tab, enter, space and shift-tab", "n 2, dim false")
    t.sees("the screen agrees", t.frames["keyed"])
    for _ in range(2):
        t.g.press("tab")
    # The toggle slides: catch it on its way.
    shots = []
    t.g.ask("send-key", keys=[{"type": "qcode", "data": "spc"}])
    end = time.time() + 1.5
    while time.time() < end:
        t.g.ask("screendump", filename=f"{t.g.dir}/slide.ppm", format="ppm")
        now = read_ppm(f"{t.g.dir}/slide.ppm")[2]
        if not shots or shots[-1] != now:
            shots.append(now)
    t.check(f"the toggle slides: {len(shots)} different pictures", len(shots) >= 4)
    t.sees("it ends where the headless render has it", t.frames["slid"])
    used = "p=$(pid_of --child); cut -d ' ' -f 14,15 /proc/$p/stat; grep ctxt /proc/$p/status"
    before = t.g.sh(used)
    time.sleep(4)
    t.check("four idle seconds: no CPU time and not one wake-up", "ctxt" in before and t.g.sh(used) == before)
    t.g.press("esc")
    t.ended(0)
    t.back("after Escape")


def turned(t):
    """A panel mounted on its side, then one upside down through the kernel's fbdev emulation."""
    finger = fingers(t)
    w, h = H, W
    more, toggle = (w - (W - MORE[0]), MORE[1]), (w - (W - TOGGLE[0]), TOGGLE[1])
    want = render("right", *["%d,%d" % at for at in (more, more, toggle)], size=(w, h))
    t.start("right")
    for x, y in [more, more, toggle]:
        finger(0, "begin", (h - 1 - y, x))
        finger(0, "end")
    t.logs("turned by 90 degrees, a tap lands on what is shown there", "n 2, dim true")
    t.sees("the screen is the headless render, turned clockwise", turn(want, 90))
    t.g.press("esc")
    t.ended(0)
    t.back("after Escape")
    t.start("over")
    for x, y in [MORE, MORE, TOGGLE]:
        finger(0, "begin", (W - 1 - x, H - 1 - y))
        finger(0, "end")
    t.logs("fbdev, upside down: taps land", "n 2, dim true")
    t.sees("the screen is the headless render, upside down", turn(t.frames["pointed"], 180))
    t.g.press("esc")
    t.ended(0)
    t.back("after Escape from fbdev")


def turn(picture, degrees):
    """Clockwise."""
    w, h, px = picture
    rows = [[px[i:i + 3] for i in range(y * w * 3, (y + 1) * w * 3, 3)] for y in range(h)]
    for _ in range(degrees // 90):
        rows = [list(r) for r in zip(*rows[::-1])]
    return len(rows[0]), len(rows), b"".join(b"".join(r) for r in rows)


def old_card(t):
    """No DRM at all, only a driver of the old kind, with 16 bits a pixel."""
    size = (1024, 768)
    bayer = [0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5]

    def coarse(picture, dither):
        """The five, six and five bits that such a screen keeps."""
        w, h, px = picture
        add = [(b >> 1, b >> 2, b >> 1) if dither else (0, 0, 0) for b in bayer]
        out = bytearray()
        for y in range(h):
            for c, cut in enumerate((248, 252, 248)):
                for x in range(4):
                    more = add[(y & 3) * 4 + x][c]
                    row = px[(y * w + x) * 3 + c:(y + 1) * w * 3:12]
                    out += bytes(min(v + more, 255) & cut for v in row)
        return bytes(out)

    def sees(what, *events):
        want, end = coarse(render("old_card", *events, size=size), True), time.time() + 10
        while True:
            now = t.g.shot(re.sub(r"\W+", "-", what))
            ok = now[:2] == size and coarse(now, False) == want
            if ok or time.time() > end:
                return t.check(what, ok)
            time.sleep(0.3)

    got = t.g.sh("ls /dev/dri 2>&1; cat /proc/fb; outputs /dev/fb0").strip()
    t.say("     " + got.replace("\n", "\n     "))
    t.check("this guest has no DRM", "card0" not in got and "RGB565" in got)
    t.start("ui")
    sees("without the card it was told to use, the UI takes /dev/fb0; the screen is the headless render, dithered")
    keys = ["tab", "tab", "enter", "enter", "tab", "enter"]
    for k in keys:
        t.g.press({"enter": "ret"}.get(k, k))
    t.logs("keys", "n 2, dim true")
    sees("partial repaints agree", *keys)
    t.g.press("ctrl", "alt", "f2")
    t.g.until("cat /sys/class/tty/tty0/active", "tty2", 10)
    # Enough text to make the console scroll, which may move the visible part.
    t.g.sh("i=0; while [ $i -lt 200 ]; do echo line $i > /dev/tty2; i=$((i+1)); done")
    typed, _ = t.g.console("tty2")
    t.check("another console works meanwhile", typed)
    t.g.press("ctrl", "alt", "f1")
    t.g.until("cat /sys/class/tty/tty0/active", "tty1", 10)
    sees("back again, the UI is whole", *keys)
    t.kill("KILL", "--child")
    t.ended(1)
    t.back("after SIGKILL to the UI")


def switch(t):
    active = "cat /sys/class/tty/tty0/active"

    def go(to, by_key):
        t.g.press("ctrl", "alt", f"f{to}") if by_key else t.g.sh(f"chvt {to}")
        t.g.until(active, f"tty{to}", 10)

    go(2, True)
    typed, other = t.g.console("tty2-before")
    go(1, True)
    t.start("ui")
    t.g.press("tab")
    t.g.press("tab")
    good = typed
    for i in range(1, 21):
        # By Ctrl-Alt-Fn, which the UI must see to itself, and by another program.
        go(2, i % 2 == 1)
        if i == 3:
            # From here on QEMU types on this one. The UI must open it, but only once it is back.
            t.g.ask("device_add", driver="virtio-keyboard-pci", id="late")
            t.g.until("cat /proc/bus/input/devices", "Virtio Keyboard", 20)
        if i in (1, 10, 20):
            typed, now = t.g.console("tty2")
            t.check(f"trip {i}: the other console shows its text and takes typing", typed and now == other)
        else:
            t.g.press("ret")
        go(1, i % 2 == 1)
        t.g.press("ret")
        got = t.g.until("tail -n 1 /tmp/log", f"n {i},", 10)
        good = good and f"n {i}, dim false" in got
    t.check("20 trips, a keyboard plugged in during one: after each, one Enter counts once and those typed elsewhere never", good)
    t.sees("the screen agrees", t.frames["twenty"])
    go(2, True)
    t.kill("KILL", "--child")
    t.g.until("cat /tmp/log", "code ")
    typed, now = t.g.console("tty2-after")
    t.check("SIGKILL while away: the other console doesn't notice", typed and now == other)
    go(1, True)
    t.back("after SIGKILL while away")


def hw_state(t, what, want, limit=60):
    """Waits until the backend's file says all of `want`, and returns it."""
    end = time.time() + limit
    while True:
        got = t.g.sh("cat /run/hwtest-*/state")
        if all(w in got for w in want):
            t.check(what, True)
            return got
        if time.time() > end:
            t.check(f"{what}: {got!r}", False)
            return got
        time.sleep(0.3)


def hw_agrees(t, what, state, *events, cursor=None, size=(W, H)):
    """The screen is the headless render of the backend's report after these events."""
    path = f"{t.g.dir}/state"
    with open(path, "w", newline="") as f:
        f.write(state)
    want = render(f"hwtest-{t.name}", path, *events, app="hwtest", size=size)
    t.sees(what, want, cursor)


def hwtest(t):
    def pid(role):
        return t.g.sh(f"pid_of {role}").strip()

    t.g.sh("rm -f /tmp/log")
    t.g.type("sh /t/hw\n")
    t.g.until("cat /tmp/log 2>&1", "running", 60)
    # There is nothing to press before the backend's first report.
    hw_agrees(t, "the list of tests is up", hw_state(t, "the backend is up", ["keyboard new"]))
    for _ in range(3):
        t.g.press("shift", "tab")
    t.g.press("ret")
    hw_state(t, "one key press starts the queue", ["cpu running", "memory queued", "disks queued"])
    backend = pid("--backend")
    t.kill("KILL", "--child")
    t.g.until("grep -c running /tmp/log", "2", 30)
    t.check("SIGKILL to the UI: a new one comes up, and the backend is still the same process",
            backend != "" and pid("--backend") == backend and "signal(9), console restored: true" in t.g.sh("cat /tmp/log"))
    hw_state(t, "the processor test went on and passed", ["cpu passed"])
    hw_state(t, "so did the queue", ["memory passed", "disks failed"])
    # The guest itself stops the backend in the middle: memory takes only a second or two.
    t.g.sh("((until grep -q 'memory running' /run/hwtest-*/state; do sleep 0.05; done; kill -STOP $(pid_of --backend)) > /dev/null 2>&1 &)")
    for _ in range(3):
        t.g.press("shift", "tab")
    t.g.press("ret")
    hw_state(t, "the queue starts again", ["memory running"])
    time.sleep(3)
    one = t.g.shot("silent")
    time.sleep(1.5)
    t.check("a backend that hangs: the UI counts the seconds of silence", t.g.shot("silent-more") != one)
    t.kill("KILL", "--backend")
    hw_state(t, "SIGKILL to the backend: a new one marks that test and goes on with the next", ["cpu passed", "memory died", "disks"])
    got = hw_state(t, "the disk with one bad sector is found, by name and place", ["disks failed", "vdb can't be read at MiB 146"])
    hw_agrees(t, "the screen shows the new backend's report, with the focus kept", got, *["backtab"] * 3)
    # Plugged in while the UI runs.
    t.g.ask("device_add", driver="virtio-tablet-pci", id="late")
    t.g.until("cat /proc/bus/input/devices", "Tablet", 20)
    time.sleep(1)
    go = lambda row: (1236, 91 + 60 * row)
    click(t, go(1))
    hw_state(t, "a tablet plugged in later works: memory runs again", ["memory running"])
    got = hw_state(t, "memory passes", ["memory passed"])
    click(t, go(3))
    for colour in [b"\xff\0\0", b"\0\xff\0", b"\0\0\xff", b"\xff\xff\xff", b"\0\0\0"]:
        t.sees(f"the whole screen is #{colour.hex()}", (W, H, colour * (W * H)), go(3))
        click(t, go(3))
    click(t, (80, 78))
    hw_state(t, "display: the answer arrives", ["display passed"])
    click(t, go(4))
    for i in range(24):
        click(t, (110 + 211 * (i % 6), 90 + 180 * (i // 6)))
    hw_state(t, "pointer: every tile can be reached", ["pointer passed"])
    click(t, go(5))
    for c in "qwertyuiopasdfghjklzxcvbn":
        t.g.press(c)
    t.g.press("shift", "m")
    got = hw_state(t, "keyboard: every letter", ["keyboard passed"])
    t.g.ask("device_add", driver="virtio-keyboard-pci", id="pulled")
    t.g.until("cat /proc/bus/input/devices", "Virtio Keyboard", 20)
    time.sleep(1)
    t.g.send(("key", {"down": True, "key": {"type": "qcode", "data": "shift"}}))
    t.g.ask("device_del", id="pulled")
    t.g.until("grep -q 'Virtio Keyboard' /proc/bus/input/devices || echo pulled", "pulled", 20)
    # From "Run automatic tests" forward to the last test's button. With Shift stuck this would go backward.
    for _ in range(8):
        t.g.press("tab")
    t.g.press("ret")
    t.g.press("q")
    t.g.press("tab")
    t.g.press("ret")
    got = hw_state(t, "a keyboard pulled out with Shift down leaves no Shift behind", ["keyboard failed", "missing abcdefghijklmnoprstuvwxyz"])
    hw_agrees(t, "the screen agrees at the end", got, cursor=go(5))
    click(t, (1240, 455))
    t.ended(0)
    t.back("after Finish")
    log = t.g.sh("cat /tmp/log")
    t.check("the report is printed", "Disks           FAILED: vdb can't be read" in log and "Keyboard        FAILED: missing" in log)
    left = "pid_of --backend; pid_of --keep; pid_of --child; ls -d /run/hwtest-*"
    t.check("nothing is left behind", not re.search(r"^(\d|/run)", t.g.sh(left), re.M))
    t.g.sh("rm -f /tmp/log")
    t.g.type("sh /t/hw\n")
    t.g.until("cat /tmp/log 2>&1", "running", 60)
    t.kill("KILL", "--screen")
    time.sleep(1)
    t.check("SIGKILL to the first process: the backend ends too", pid("--backend") + pid("--keep") == "")


LANES = {
    killed: [], told: [], stuck: [], unsupervised: [], keys: [], switch: [],
    mouse: ["virtio-mouse-pci"], tablet: ["virtio-tablet-pci"], touch: ["virtio-multitouch-pci"],
    hwtest: ["-drive driver=null-co,read-zeroes=on,size=64M,if=none,id=good", "virtio-blk-pci,drive=good",
             "-drive driver=blkdebug,image.driver=null-co,image.read-zeroes=on,image.size=256M,inject-error.0.event=none,"
             "inject-error.0.iotype=read,inject-error.0.errno=5,inject-error.0.sector=300000,if=none,id=bad", "virtio-blk-pci,drive=bad"],
    # QEMU gives buttons and the wheel to the last one, and the touchscreen has no wheel.
    widgets: ["virtio-multitouch-pci", "virtio-tablet-pci"],
    turned: ["virtio-multitouch-pci"], old_card: [],
}


def direct(vmlinuz, old=False):
    """Starts the kernel without firmware or boot loader."""
    card = ["-vga", "cirrus"] if old else ["-vga", "none", "-device", f"virtio-gpu-pci,xres={W},yres={H}"]
    return ["-machine", "pc,accel=tcg", "-m", "512", "-kernel", vmlinuz, "-initrd", f"{OUT}/initramfs",
            "-append", "console=ttyS0 quiet fbcon=nodefer panic=-1" + " old_card" * old, *card]


def lane(vmlinuz, frames, checks):
    old = checks is old_card
    t = Lane(Guest(checks.__name__, direct(vmlinuz, old), LANES[checks]), frames, checks.__name__, not old)
    try:
        t.boot()
        checks(t)
    except Exception as e:
        t.check(f"{type(e).__name__}: {e}", False)
    finally:
        t.g.qemu.kill()
        t.g.qemu.wait()
    print(f"[{t.name}]\n" + "\n".join(t.log), flush=True)
    return t.failed


def main():
    os.makedirs(OUT, exist_ok=True)
    vmlinuz, modules = kernel()
    initramfs(modules)
    more, toggle = "%d,%d" % MORE, "%d,%d" % TOGGLE
    frames = {
        "start": render("start"),
        "pointed": render("pointed", more, more, toggle),
        "keyed": render("keyed", "tab", "tab", "enter", "enter", "enter", "backtab", "enter"),
        "slid": render("slid", "tab", "tab", "enter", "enter", "enter", "backtab", "enter", "tab", "tab", "enter"),
        "twenty": render("twenty", "tab", "tab", *["enter"] * 20),
        "form": render("form", *FORM, app="widgets"),
    }
    lanes = [f for f in LANES if f.__name__ in sys.argv[1:] or not sys.argv[1:]]
    # The longest first, so that it isn't what everything ends up waiting for.
    lanes.sort(key=lambda f: f not in (switch, hwtest, turned, old_card))
    with concurrent.futures.ThreadPoolExecutor(os.cpu_count()) as pool:
        failed = sum(pool.map(lambda c: lane(vmlinuz, frames, c), lanes))
    print(f"{failed} failed" if failed else "all passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
