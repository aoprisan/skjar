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
# Where `notes` keeps its files, here and in the guest: a dialog shows the path.
NOTES = f"{OUT}/notes-files"
APPS = ["hello", "counter", "outputs", "widgets", "notes", "hwtest"]
MODS = ["virtio_dma_buf", "virtio-gpu", "virtio_input", "cirrusfb", "hid", "uhid", "hid-multitouch", "i2c-stub", "ktz8866"]
# Where the counter has them at 1280x800.
MORE, TOGGLE = (1208, 96), (1212, 179)
# Millimetres; the kernel passes on whole centimetres. Sharp enough for 200 percent, but then a program would have too little room: 150.
DENSE = (150, 90)
# What the `widgets` lane does, in the words of skjar's `events_of`.
FORM = ["drag:507,86,1000,86", "drag:300,330,300,230", "300,216", "wheel:300,216,-2", "300,216", "673,253", "900,330",
        "type:-7", "backspace", "home", "type:x"]
INIT = r"""#!/bin/sh
export PATH=/bin
mount -t proc p /proc; mount -t sysfs s /sys; mount -t devtmpfs d /dev
mkdir -p /dev/pts; mount -t devpts d /dev/pts
for m in virtio_dma_buf virtio-gpu virtio_input; do insmod /mod/$m.ko; done
grep -q touchpad /proc/cmdline && for m in hid uhid hid-multitouch; do insmod /mod/$m.ko; done
grep -q old_card /proc/cmdline && insmod /mod/cirrusfb.ko mode_option=1024x768-16@60
# A chip that only remembers what it is told, behind the kernel's real driver for a backlight.
grep -q backlight /proc/cmdline && insmod /mod/i2c-stub.ko chip_addr=0x11 && insmod /mod/ktz8866.ko &&
  for b in /sys/bus/i2c/devices/i2c-*; do case "$(cat $b/name)" in "SMBus stub"*) echo ktz8866 0x11 > $b/new_device;; esac; done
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
  case "$(tr '\0' ' ' < $p/cmdline 2>/dev/null)" in *"hello $1 "*|*"counter $1 "*|*"notes $1 "*|*"hwtest $1 "*) echo ${p#/proc/};; esac
done
"""
# Typed by name, so that the test needs few keys. `mark` proves the keyboard and the screen work.
SCRIPTS = {
    "mark": "clear; echo console works $((6*7)); echo $((6*7)) > /tmp/mark\n",
    "ui": "counter --screen /dev/dri/card0 /dev/tty 300 > /tmp/log 2>&1; echo code $? >> /tmp/log\n",
    "hello": "echo running > /tmp/log; hello; echo code $? >> /tmp/log\n",
    "brief": "counter --screen /dev/dri/card0 /dev/tty 1 > /tmp/log 2>&1; echo code $? >> /tmp/log\n",
    "form": "widgets --screen /dev/dri/card0 /dev/tty 300 > /tmp/log 2>&1; echo code $? >> /tmp/log\n",
    "page": f"NOTES_LOG=1 notes --folder {NOTES} --screen /dev/dri/card0 /dev/tty 300 > /tmp/log 2>&1; echo code $? >> /tmp/log\n",
    "hw": "hwtest --screen /dev/dri/card0 /dev/tty > /tmp/log 2>&1; echo code $? >> /tmp/log\n",
    "right": "counter --screen /dev/dri/card0 /dev/tty 300 90 > /tmp/log 2>&1; echo code $? >> /tmp/log\n",
    "tilted": "counter --screen /dev/dri/card0 /dev/tty 300 > /tmp/log 2>&1; echo code $? >> /tmp/log\n",
    "over": "counter --screen /dev/fb0 /dev/tty 300 180 > /tmp/log 2>&1; echo code $? >> /tmp/log\n",
    "twice": "counter --screen /dev/dri/card0 /dev/tty 300 auto 200 > /tmp/log 2>&1; echo code $? >> /tmp/log\n",
    "rests": "SKJAR_DIM=6 SKJAR_OFF=12 counter --screen /dev/dri/card0 /dev/tty 300 > /tmp/log 2>&1; echo code $? >> /tmp/log\n",
    "dims": "SKJAR_DIM=3 SKJAR_OFF=0 counter --screen /dev/dri/card0 /dev/tty 300 > /tmp/log 2>&1; echo code $? >> /tmp/log\n",
    "old": "SKJAR_DIM=3 SKJAR_OFF=6 counter --screen /dev/fb0 /dev/tty 300 > /tmp/log 2>&1; echo code $? >> /tmp/log\n",
    "limited": "SKJAR_DIM=2 SKJAR_OFF=4 counter --screen /dev/dri/card0 /dev/tty 8 > /tmp/log 2>&1; echo code $? >> /tmp/log\n",
    "wrong": "SKJAR_DIM=soon counter --screen /dev/dri/card0 /dev/tty 8 > /tmp/log 2>&1; echo code $? >> /tmp/log\n",
    "bare": "counter --child /dev/dri/card0 /dev/tty 300 0 auto > /tmp/log 2>&1; echo code $? >> /tmp/log\n",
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


def modules():
    """Ubuntu's modules with those of linux-modules-extra, which has the touchscreens and card readers."""
    vmlinuz, _ = kernel()
    ver = os.path.basename(vmlinuz).removeprefix("vmlinuz-")
    tree = f"{OUT}/kernel-extra"
    if not os.path.exists(f"{tree}/done"):
        shutil.rmtree(tree, ignore_errors=True)
        os.makedirs(tree)
        for package in ["linux-modules", "linux-modules-extra"]:
            if not glob.glob(f"{OUT}/debs/{package}-{ver}_*.deb"):
                run("apt-get", "download", f"{package}-{ver}", cwd=f"{OUT}/debs")
            run("dpkg", "-x", glob.glob(f"{OUT}/debs/{package}-{ver}_*.deb")[0], tree)
        run("depmod", "-b", tree, ver)
        open(f"{tree}/done", "w").close()
    return vmlinuz, ver, f"{tree}/lib/modules/{ver}"


def new_root(root, apps):
    """A tree with busybox, and the apps with their libraries. No font: they carry their own."""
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


def edid(w, h, mm_w, mm_h):
    """What a display of this size says about itself."""
    # 60 Hz, with 160 columns and 23 lines of blanking.
    clock = round((w + 160) * (h + 23) * 60 / 10000)
    timing = struct.pack("<H", clock) + bytes([
        w & 255, 160, w >> 8 << 4, h & 255, 23, h >> 8 << 4, 48, 32, 3 << 4 | 6, 0,
        mm_w & 255, mm_h & 255, mm_w >> 8 << 4 | mm_h >> 8, 0, 0, 0x1a])
    name = b"\0\0\0\xfc\0" + b"small\n".ljust(13)
    head = bytes.fromhex("00ffffffffffff00") + b"\x4d\x4b" + bytes(6) + bytes([1, 36, 1, 4, 0xa5, mm_w // 10, mm_h // 10, 120, 2])
    raw = head + bytes(10) + bytes(3) + b"\1" * 16 + timing + name + bytes(36) + b"\0"
    assert len(raw) == 127
    return raw + bytes([-sum(raw) & 255])


def initramfs(modules):
    root = f"{OUT}/root"
    new_root(root, APPS)
    os.makedirs(f"{root}/mod")
    os.makedirs(f"{root}/t")
    os.makedirs(f"{root}/lib/firmware/edid", exist_ok=True)
    with open(f"{root}/lib/firmware/edid/dense.bin", "wb") as f:
        f.write(edid(W, H, *DENSE))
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
        more = []
        if app == "notes":
            # It saves for real, so each time from the start.
            shutil.rmtree(NOTES, ignore_errors=True)
            more = ["--folder", NOTES]
        run(os.path.abspath(f"out/{app}"), *more, *map(str, size), *events, capture_output=True)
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
        # After each packet of `send`. A finger that lifts later than 60 ms after its last move has rested.
        self.pause = 0.1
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
        time.sleep(self.pause)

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

    def sees(self, what, want, cursor=None, dot=1):
        """The screen shows `want`, and a cursor only at `cursor`, each of its dots that many pixels wide."""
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
                        return [r[x * 3:(x + 12 * dot) * 3] for r in rows[y:y + 19 * dot]]
                    return rows[:y] + [r[:x * 3] + r[(x + 12 * dot) * 3:] for r in rows[y:y + 19 * dot]] + rows[y + 19 * dot:]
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


def starter(t):
    """The app that others copy. Neither it nor the guest has any font file."""
    t.start("hello")
    time.sleep(3)
    first = t.g.shot("hello")
    lit = len(set(first[2][i:i + 3] for i in range(0, len(first[2]), 3)))
    t.check(f"it shows its page, in {lit} colors", first != t.text and lit > 20)
    # More has the focus after one Tab.
    t.g.press("tab")
    focused = t.g.shot("hello-focus")
    t.g.press("ret")
    time.sleep(1)
    t.check("Tab and Enter each change it", len({first[2], focused[2], t.g.shot("hello-tapped")[2]}) == 3)
    t.g.press("esc")
    t.ended(0)
    t.back("after Escape")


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


def fingers(t, size=(W, H)):
    """Returns what puts a finger down in a slot, moves it, or lifts it."""
    ids, now = iter(range(1, 1000)), {}

    def finger(slot, what, at=None):
        if what != "data":
            now[slot] = next(ids) if what == "begin" else -1
        ev = [("mtt", {"type": what, "slot": slot, "tracking-id": now[slot], "axis": "x", "value": 0})] if what != "data" else []
        for axis, v, n in [("x", at[0], size[0]), ("y", at[1], size[1])] if at else []:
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
    # Let go while moving, it would roll on.
    time.sleep(0.4)
    finger(0, "end")
    finger(0, "begin", (300, 216))
    finger(0, "end")
    t.logs("a finger scrolls the list, then picks the row now under it", "picked Option.Some { value: 3 }")
    tablet_to(t, (300, 216))
    for _ in range(2):
        t.g.send(button(True, "wheel-down"))
        t.g.send(button(False, "wheel-down"))
    # The list glides there first.
    time.sleep(1)
    click(t, (300, 216))
    t.logs("the wheel scrolls it to its end", "picked Option.Some { value: 7 }")
    # Hold the scroll bar, up and down again.
    tablet_to(t, (624, 330))
    t.g.send(button(True))
    for y in range(330, 180, -10):
        tablet_to(t, (624, y))
    t.g.send(button(False))
    t.sees("the scroll bar pulls it to its start", t.frames["bar"], (624, 190))
    tablet_to(t, (624, 220))
    t.g.send(button(True))
    for y in range(190, 400, 10):
        tablet_to(t, (624, y))
    t.g.send(button(False))
    click(t, (673, 253))
    click(t, (900, 330))
    for k in ["minus", "7", "backspace", "home", "x"]:
        t.g.press(k)
    t.logs("a checkbox, and typing with Backspace and Home", 'name xskjar-, on [true, true, false]')
    t.sees("the screen agrees", t.frames["form"], (900, 330))
    # The name is xskjar- now. Two clicks are 0.4 s apart at most.
    tablet_to(t, (690, 330))
    for down in (True, False, True, False):
        t.g.send(button(down))
    t.sees("a double click selects the word", render("form-word", *FORM, "double:690,330", app="widgets"), (690, 330))
    t.g.press("ctrl", "c")
    tablet_to(t, (900, 330))
    t.g.send(button(True))
    tablet_to(t, (600, 330))
    t.g.send(button(False))
    t.sees("a mouse drags over all of it", render("form-drag", *FORM, "drag:900,330,600,330", app="widgets"), (600, 330))
    t.g.press("ctrl", "v")
    t.logs("and the word takes its place", "name xskjar, on [true, true, false]")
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


def tilted(t):
    """The kernel knows that the panel is mounted on its side, and turns its own text, too."""
    finger = fingers(t)
    # Its numbers count quarter turns clockwise.
    got = t.g.sh("cat /sys/class/graphics/fbcon/rotate").strip()
    t.check(f"the kernel's console is turned by {got} quarters", got == "3")
    w, h = H, W
    more, toggle = (w - (W - MORE[0]), MORE[1]), (w - (W - TOGGLE[0]), TOGGLE[1])
    want = render("tilted", *["%d,%d" % at for at in (more, more, toggle)], size=(w, h))
    t.start("tilted")
    for x, y in [more, more, toggle]:
        finger(0, "begin", (y, H - 1 - x))
        finger(0, "end")
    t.logs("without being told, taps land on what is shown there", "n 2, dim true")
    t.sees("the UI is turned like the kernel's text", turn(want, 270))
    t.g.press("esc")
    t.ended(0)
    t.back("after Escape")


class Touchpad:
    """Made up by the guest's `uhid`, and driven by its real `hid-multitouch`."""
    NAME = b"Test Touchpad"

    def __init__(self, t):
        self.t, self.n = t, 0
        d = b"\x05\x0d\x09\x05\xa1\x01\x85\x01" + self.finger() * 2
        # Contact count, then the button.
        d += bytes.fromhex("050d 0954 1500 2505 3500 4500 5500 6500 7508 9501 8102".replace(" ", ""))
        d += bytes.fromhex("0509 0901 1500 2501 7501 9501 8102 7507 8103".replace(" ", ""))
        # How many contacts it can have.
        d += bytes.fromhex("050d 8502 0955 2505 7508 9501 b102 c0".replace(" ", ""))
        make = struct.pack("<I128s64s64sHHIIII", 11, self.NAME, b"", b"", len(d), 3, 0x1234, 0x5678, 1, 0) + d
        # The driver asks for the feature; answers to questions not asked yet are ignored.
        answers = b"".join(struct.pack("<IIHH", 10, i, 0, 2) + b"\x02\x02" for i in range(1, 9))
        self.put("make", make)
        self.put("answers", answers)
        t.g.sh("exec 9<>/dev/uhid; (cat <&9 > /dev/null 2>&1 &); cat /tmp/make >&9")
        for _ in range(60):
            t.g.sh("dd if=/tmp/answers bs=14 2>/dev/null >&9")
            if "Test Touchpad" in t.g.sh("cat /proc/bus/input/devices"):
                break
            time.sleep(0.2)
        t.g.until("cat /proc/bus/input/devices", "Test Touchpad", 10)

    @staticmethod
    def finger():
        """Tip and confidence bits, contact id, x to 1000 and y to 600 in tenths of a millimetre."""
        return bytes.fromhex("050d 0922 a102 1500 2501 7501 9502 0942 0947 8102 7506 9501 8103"
                             "7508 2505 0951 8102 0501 550e 6511 7510 3500 26e803 46e803 0930 8102"
                             "265802 465802 0931 8102 5500 6500 4500 c0".replace(" ", ""))

    def put(self, name, data):
        """Through the serial line, in pieces short enough for the shell."""
        self.t.g.sh(f": > /tmp/{name}")
        for i in range(0, len(data), 200):
            self.t.g.sh("printf '" + "".join("\\%03o" % b for b in data[i:i + 200]) + f"' >> /tmp/{name}")

    def stroke(self, steps, pause=""):
        """Each step is a list of fingers (id, x, y), and whether the button is down."""
        out, was = b"", []
        for fingers, down in steps:
            # A finger that lifts is reported once more, without its tip.
            all = [(3, *f) for f in fingers] + [(2, *f) for f in was if f[0] not in [g[0] for g in fingers]]
            was = fingers
            r = b"\x01" + b"".join(struct.pack("<BBHH", *f) for f in all) + bytes(6 * (2 - len(all)))
            r += bytes([len(all), down])
            out += struct.pack("<IH", 12, len(r)) + r
        size = len(out) // len(steps)
        self.put("steps", out)
        if pause:
            self.t.g.sh(f"i=0; while [ $i -lt {len(steps)} ]; do dd if=/tmp/steps bs={size} skip=$i count=1 2>/dev/null >&9; sleep {pause}; i=$((i+1)); done")
        else:
            self.t.g.sh(f"dd if=/tmp/steps bs={size} 2>/dev/null >&9")

    def tap(self):
        self.stroke([([(1, 500, 300)], 0), ([(1, 502, 300)], 0), ([], 0)])

    def cursor(self, frame):
        """Where the screen differs from `frame`, which is the arrow's tip."""
        now = self.t.g.shot("cursor")[2]
        w = W * 3
        rows = [y for y in range(H) if now[y * w:(y + 1) * w] != frame[2][y * w:(y + 1) * w]]
        if not rows:
            return None
        xs = [x for y in rows for x in range(W) if now[y * w + x * 3:y * w + x * 3 + 3] != frame[2][y * w + x * 3:y * w + x * 3 + 3]]
        return min(xs), rows[0]

    def go(self, frame, at):
        """Moves the pointer near `at`, looking where it is after each stroke."""
        for _ in range(12):
            now = self.cursor(frame)
            if now and abs(now[0] - at[0]) < 12 and abs(now[1] - at[1]) < 8:
                return now
            dx, dy = (at[0] - now[0], at[1] - now[1]) if now else (-20, -20)
            # In tenths of a millimetre, at 6 pixels a millimetre or more, and 100 mm by 60 to do it in.
            dx, dy = (max(-m, min(m, round(d * 10 / 9))) for d, m in ((dx, 400), (dy, 250)))
            if max(abs(dx), abs(dy)) < 14:
                dx, dy = dx * 2, dy * 2
            n = 10
            self.stroke([([(1, 500 + dx * k // n, 300 + dy * k // n)], 0) for k in range(n + 1)] + [([], 0)], "0.03")
            time.sleep(0.2)
        raise RuntimeError(f"the pointer is at {now}, not {at}")


def touchpad(t):
    pad = Touchpad(t)
    got = t.g.sh("cat /proc/bus/input/devices")
    t.check("the kernel's own driver took it for a touchpad", re.search(r"Test Touchpad.*?B: PROP=(\d)", got, re.S)[1] in "15")
    t.start("form")
    first = t.frames["form0"]
    at = pad.go(first, (200, 312))
    t.check(f"one finger moves the pointer, to {at}", True)
    pad.tap()
    t.logs("a tap clicks", "picked Option.Some { value: 3 }")
    # Two fingers up, let go while moving.
    pad.stroke([([(1, 400, 550 - 20 * k), (2, 600, 550 - 20 * k)], 0) for k in range(6)] + [([], 0)], "0.02")
    time.sleep(0.3)
    was = None
    for _ in range(20):
        now = t.g.shot("rolling")[2]
        if now == was:
            break
        was = now
        time.sleep(0.2)
    pad.tap()
    t.logs("two fingers roll the list to its end", "picked Option.Some { value: 10 }")
    t.g.press("esc")
    t.ended(0)
    t.back("after Escape")


def small(t):
    """A screen that the widgets don't fit on: the page scrolls."""
    size = SIZES[small]
    finger = fingers(t, size)

    def frame(name, *events):
        return render(name, *events, app="widgets", size=size)

    t.start("form")
    t.sees("the page has a scroll bar", frame("small0"))
    # Between the list and the box beside it, where only the page can move. Up, slowly, then let go at rest.
    finger(0, "begin", (314, 340))
    for y in range(335, 275, -5):
        finger(0, "data", (314, y))
    time.sleep(0.4)
    finger(0, "end")
    want = frame("small1", "drag:314,340,314,280")
    # What was at row 100 is 60 rows higher, but for the bar on the right.
    row = lambda f, y: f[2][y * size[0] * 3:(y * size[0] + 600) * 3]
    t.check("the page itself moves in the headless render", row(want, 40) == row(frame("small0"), 100) != row(want, 100))
    t.sees("it goes with a finger, as far as that goes", want)
    t.g.pause = 0.02
    finger(0, "begin", (314, 280))
    for y in range(277, 229, -3):
        finger(0, "data", (314, y))
    finger(0, "end")
    t.g.pause = 0.1
    down = ["scroll:314,280,-999"]
    t.sees("let go 18 pixels before its end, it rolls there", frame("small2", *down))
    finger(0, "begin", (215, 298))
    finger(0, "end")
    t.logs("a tap lands on what is there now", "dim true")
    # Tab goes round from nothing to the slider, which is out of view.
    t.g.press("tab")
    t.g.press("right")
    t.logs("the keyboard uses what Tab brought back", "volume 35,")
    t.sees("and it is in view", frame("small3", *down, "215,298", "tab", "right"))
    t.g.press("esc")
    t.ended(0)
    t.back("after Escape")


def typing(t):
    """The on-screen keyboard, on a screen where the page must make room for it."""
    size = SIZES[typing]
    finger = fingers(t, size)
    done = []

    def tap(*spots):
        for x, y in spots:
            finger(0, "begin", (x, y))
            finger(0, "end")
            done.append(f"tap:{x},{y}")

    def frame(name):
        return render(name, *done, app="widgets", size=size)

    t.start("form")
    before = frame("typing0")
    t.sees("no keyboard at first", before)
    field, q, a, e, shift, digits, back, ready = (500, 330), (32, 216), (64, 256), (160, 216), (48, 296), (48, 336), (592, 296), (592, 336)
    tap(field)
    want = frame("typing1")
    row = lambda f, y: f[2][y * size[0] * 3:(y + 1) * size[0] * 3]
    t.check("the headless render has it", row(want, 340) != row(before, 340))
    t.sees("a finger on the field opens it, and the field stays in view", want)
    tap(q, shift, a, e)
    t.logs("its keys type, one of them a capital", "name skjarqAe,")
    tap(digits, q, back, back)
    t.logs("digits, and back", "name skjarqA,")
    t.sees("the digits are on screen", frame("typing2"))
    t.g.press("x")
    done.append("type:x")
    t.logs("a real keyboard types too", "name skjarqAx,")
    # Two thumbs, each landing before the other has lifted. The digits are still up: 1, 2, 3, 4.
    keys = [(x, 216) for x in (32, 96, 160, 224)]
    finger(0, "begin", keys[0])
    finger(1, "begin", keys[1])
    finger(0, "end")
    finger(0, "begin", keys[2])
    finger(1, "end")
    finger(1, "begin", keys[3])
    finger(0, "end")
    finger(1, "end")
    done.append("type:1234")
    t.logs("two thumbs that overlap type every digit, in order", "name skjarqAx1234,")
    t.sees("and no key stays lit", frame("typing-thumbs"))
    # Long enough that some is left when the finger lifts.
    t.g.type("z" * 60)
    done.append("type:" + "z" * 60)
    full = "skjarqAx1234" + "z" * 60
    t.logs("a long text", f"name {full},")

    def name():
        return re.findall(r"name (\w*), on", t.g.sh("sleep 1; tail -n 1 /tmp/log"))[-1]

    finger(0, "begin", back)
    time.sleep(1.5)
    finger(0, "end")
    left = name()
    t.check(f"delete repeats while a finger rests on it: {len(full)} letters, then {len(left)}", len(left) < len(full) - 5 and full.startswith(left))
    t.check("and stops when it lifts", left != "" and name() == left)
    done.extend(["backspace"] * (len(full) - len(left)))
    t.sees("the screen agrees", frame("typing-deleted"))
    # Back to letters. Romanian ones come from holding a key, and from AltGr on a real keyboard.
    tap(digits)
    finger(0, "begin", a)
    done.append("hold:%d,%d" % a)
    t.sees("a held letter offers its relatives", frame("typing-fan"))
    finger(0, "data", (32, 216))
    finger(0, "end")
    done.append("slide:32,216")
    t.logs("sliding to one types it", f"name {left}\u0103,")
    t.g.press("alt_r", "s")
    t.g.press("alt_r", "shift", "t")
    done.append("type:\u0219\u021a")
    t.logs("AltGr types others", f"name {left}\u0103\u0219\u021a,")
    t.sees("and they are on screen", frame("typing-letters"))
    # A finger that rests on the field selects its only word, and the keyboard offers to edit.
    now, spot = left + "\u0103\u0219\u021a", (500, 164)
    cut, copy, paste, everything = [(x, 216) for x in (80, 240, 400, 560)]
    start, right, end, select = (80, 256), (400, 256), (560, 256), (80, 296)
    finger(0, "begin", spot)
    time.sleep(0.7)
    finger(0, "end")
    done.extend(["hold:%d,%d" % spot, "slide:%d,%d" % spot])
    t.sees("a resting finger selects a word and brings the keys to edit it", frame("typing-edits"))
    tap(copy, start, paste)
    t.logs("copied, and pasted at the start", f"name {now}{now},")
    tap(start, select, right, right, cut)
    t.logs("two letters selected and cut", f"name {(now + now)[2:]},")
    tap(end, paste)
    t.logs("and pasted at the end", f"name {(now + now)[2:]}{now[:2]},")
    tap((240, 296))
    t.logs("Undo takes that back", f"name {(now + now)[2:]},")
    tap((400, 296))
    t.logs("and Redo does it again", f"name {(now + now)[2:]}{now[:2]},")
    t.sees("the screen agrees with that", frame("typing-pasted"))
    tap(everything)
    t.g.press("k")
    done.append("type:k")
    t.logs("typing replaces what is selected", "name k,")
    t.g.press("ctrl", "a")
    t.g.press("ctrl", "x")
    t.g.press("ctrl", "v")
    t.g.press("ctrl", "v")
    t.g.press("shift", "left")
    t.g.press("m")
    done.extend(["all", "cut", "paste", "paste", "select:left", "type:m"])
    t.logs("a real keyboard selects, cuts and pastes, too", "name km,")
    t.sees("with the same picture", frame("typing-keyed"))
    tap(ready)
    t.sees("Done closes it", frame("typing3"))
    t.g.press("esc")
    t.ended(0)
    t.back("after Escape")


def writing(t):
    """Several lines of text, by keyboard and finger, in a box that fills the screen."""
    size = SIZES[writing]
    finger = fingers(t, size)
    done = []

    def frame(name):
        return render(name, *done, app="notes", size=size)

    def tap(*spots):
        for x, y in spots:
            finger(0, "begin", (x, y))
            finger(0, "end")
            done.append(f"tap:{x},{y}")

    t.start("page")
    t.sees("an empty page says what it is for", frame("writing0"))
    tap((300, 150))
    t.sees("the keyboard opens with Enter, and the page gives way", frame("writing1"))
    # h, i, Enter, o, k.
    tap((368, 256), (480, 216), (496, 336), (544, 216), (496, 256))
    t.logs("its keys type two lines", "wrote hi|ok.")
    t.sees("they are on screen", frame("writing2"))
    tap((592, 336))
    t.sees("Done gives the page its room back", frame("writing3"))
    t.g.press("ret")
    done.append("enter")
    for n in range(20):
        t.g.type(f"{n}\n")
        done.extend([f"type:{n}", "enter"])
    rows = "|".join(map(str, range(20)))
    t.logs("a real keyboard's Enter does, too", f"wrote hi|ok|{rows}|.")
    t.sees("the text has scrolled to its end", frame("writing4"))
    # Three up from the empty last line is 17: select that line, and move it to the start.
    for key in (["up"], ["up"], ["up"], ["shift", "down"], ["ctrl", "x"], ["ctrl", "home"], ["ctrl", "v"]):
        t.g.press(*key)
    done.extend(["up", "up", "up", "select:down", "cut", "top", "paste"])
    t.logs("a line cut near the end and pasted at the start", f"wrote 17|hi|ok|{rows.replace('|17', '')}|.")
    t.sees("where it can be seen", frame("writing5"))
    # Let go at rest, or it would roll on.
    finger(0, "begin", (300, 250))
    for y in range(245, 185, -5):
        finger(0, "data", (300, y))
    time.sleep(0.4)
    finger(0, "end")
    done.append("scroll:300,250,-60")
    t.sees("a finger scrolls the text", frame("writing6"))
    t.g.press("ctrl", "z")
    t.g.press("ctrl", "z")
    t.logs("Ctrl-Z twice brings the line back where it was", f"wrote hi|ok|{rows}|.")
    t.g.press("ctrl", "shift", "z")
    t.logs("Ctrl-Shift-Z cuts it again", f"wrote hi|ok|{rows.replace('|17', '')}|.")
    t.g.press("ctrl", "y")
    done.extend(["undo", "undo", "redo", "redo"])
    t.logs("and Ctrl-Y pastes it", f"wrote 17|hi|ok|{rows.replace('|17', '')}|.")
    t.sees("the screen agrees", frame("writing7"))
    t.g.press("esc")
    done.append("escape")
    t.sees("Escape asks whether to save", frame("writing8"))
    # Don't.
    t.g.press("tab")
    t.g.press("ret")
    t.ended(0)
    t.back("after Escape")


def filing(t):
    """Notes in files: saved, opened, renamed, deleted, not lost by mistake, and not written over another program's work."""
    size = SIZES[filing]
    finger = fingers(t, size)
    done = []

    def frame(name):
        return render(name, *done, app="notes", size=size)

    def tap(*at):
        finger(0, "begin", at)
        finger(0, "end")
        done.append(f"tap:{at[0]},{at[1]}")

    def types(text):
        t.g.type(text)
        done.append(f"type:{text}")

    def key(name, word):
        t.g.press(name)
        done.append(word)

    def holds(what, text, name="list"):
        got = t.g.sh(f"cat {NOTES}/{name}.txt; echo .")
        t.check(f"{what}: {got!r}", got.replace("\r", "") == f"{text}.\n")

    new, load, save = (381, 46), (451, 46), (585, 46)
    t.start("page")
    tap(300, 150)
    types("milk")
    tap(*save)
    t.sees("a new note asks for its name", frame("filing0"))
    tap(320, 159)
    types("list")
    t.sees("the keyboard leaves the name in view", frame("filing1"))
    key("ret", "enter")
    t.logs("Enter saves it", "saved list.")
    holds("the file is there", "milk")
    t.sees("the page says so", frame("filing2"))
    tap(*new)
    tap(300, 150)
    types("eggs")
    tap(*load)
    t.sees("another text would be lost: it asks", frame("filing3"))
    # Don't save. Then the first of the list.
    tap(400, 178)
    t.sees("the notes there are", frame("filing4"))
    tap(250, 106)
    tap(398, 298)
    t.logs("Open brings the note back", "opened list.")
    t.sees("on the screen, too", frame("filing5"))
    tap(*load)
    tap(240, 240)
    tap(460, 158)
    types("2")
    t.sees("renaming begins with the old name", frame("filing6"))
    key("ret", "enter")
    t.logs("Enter renames it", "renamed list to list2.")
    holds("the file has moved", "milk", "list2")
    t.sees("the list shows it, picked", frame("filing7"))
    tap(398, 240)
    t.sees("deleting asks first", frame("filing8"))
    key("esc", "escape")
    t.sees("Escape goes back to the list", frame("filing9"))
    key("esc", "escape")
    t.sees("and then to the page, with the new name", frame("filing10"))
    # What another program does isn't in the headless runs, so only files from here on.
    t.g.sh(f"printf tea > {NOTES}/list2.txt")
    tap(300, 150)
    t.g.type("x")
    t.g.press("shift", "tab")
    t.g.press("ret")
    time.sleep(1)
    holds("another program's change isn't written over", "tea", "list2")
    t.g.press("tab")
    t.g.press("ret")
    t.logs("unless told to", "saved list2.")
    got = t.g.sh(f"cat {NOTES}/list2.txt; echo .")
    t.check(f"then it is: {got!r}", "x" in got and "milk" in got.replace("x", ""))
    # Open, Delete, Delete.
    for at in (load, (398, 240), (398, 219)):
        finger(0, "begin", at)
        finger(0, "end")
    t.logs("a note is deleted", "deleted list2.")
    got = t.g.sh(f"ls {NOTES}; echo .")
    t.check(f"its file is gone: {got!r}", ".txt" not in got)
    t.g.press("esc")
    t.g.press("esc")
    t.ended(0)
    t.back("after Escape")


def searching(t):
    """Finding a word in a note, by keyboard and finger."""
    size = SIZES[searching]
    finger = fingers(t, size)
    done = []

    def frame(name):
        return render(name, *done, app="notes", size=size)

    def tap(*at):
        finger(0, "begin", at)
        finger(0, "end")
        done.append(f"tap:{at[0]},{at[1]}")

    def key(word, *names):
        t.g.press(*names)
        done.append(word)

    def types(text):
        t.g.type(text)
        done.append(f"type:{text}")

    find, back, on = (519, 46), (480, 46), (523, 46)
    t.start("page")
    key("backtab", "shift", "tab")
    for n in range(24):
        types(f"{n} milk" if n % 8 == 3 else f"{n}")
        key("enter", "ret")
    key("top", "ctrl", "home")
    key("find", "ctrl", "f")
    types("mil")
    t.sees("Ctrl-F finds the first of three", frame("searching0"))
    key("enter", "ret")
    key("enter", "ret")
    t.sees("Enter goes on, and the text scrolls there", frame("searching1"))
    tap(*on)
    t.sees("after the last comes the first", frame("searching2"))
    tap(*back)
    t.sees("and before the first the last", frame("searching3"))
    key("escape", "esc")
    t.sees("Escape leaves the word selected", frame("searching4"))
    types("x")
    t.sees("typing replaces it", frame("searching5"))
    tap(*find)
    t.sees("after a finger, the keyboard comes and the text gives way", frame("searching6"))
    types("zz")
    t.sees("what isn't there isn't found", frame("searching7"))
    key("escape", "esc")
    key("escape", "esc")
    t.sees("a second Escape asks to save, and the page is back", frame("searching8"))
    t.g.press("tab")
    t.g.press("ret")
    t.ended(0)
    t.back("after Escape")


def drafts(t):
    """Ctrl-S, and what is typed survives a crash of the UI and a power cut, on a real file system."""
    disk = f"{OUT}/drafts.img"
    if os.path.exists(disk):
        os.remove(disk)
    run("truncate", "-s", "32M", disk)
    run("mke2fs", "-q", "-t", "ext4", disk)
    t.g.ask("blockdev-add", **{"driver": "raw", "node-name": "notes", "file": {"driver": "file", "filename": disk}})
    t.g.ask("device_add", driver="virtio-blk-pci", drive="notes", id="notes")
    t.g.until("ls /dev/vda 2>&1", "/dev/vda\n")
    t.check("the disk is there", "notes-files ext4" in t.g.sh(f"mkdir -p {NOTES}; mount -t ext4 /dev/vda {NOTES}; cat /proc/mounts"))

    def drafted(text):
        # Its last line, once the pause after typing is over.
        t.g.until(f"tail -n 1 {NOTES}/.draft-1 2>&1; echo", text)

    t.start("page")
    # Backwards from the page's start is its end: the text.
    t.g.press("shift", "tab")
    t.g.type("milk")
    drafted("milk")
    t.kill("KILL", "--child")
    t.ended(1)
    t.start("page")
    t.check("after a crash the text comes back", "brought back" in t.g.sh("cat /tmp/log"))
    time.sleep(1)
    t.g.shot("back")
    t.g.press("esc")
    t.g.press("shift", "tab")
    t.g.press("ctrl", "s")
    time.sleep(0.5)
    t.g.type("list")
    t.g.press("ctrl", "s")
    t.logs("Ctrl-S asks for a name, and takes it", "saved list.")
    got = t.g.sh(f"cat {NOTES}/list.txt; echo .; ls -A {NOTES}")
    t.check(f"the file has it, and the draft is gone: {got!r}", "milk." in got and "draft-1\n" not in got.replace("\r", ""))
    t.g.type("x")
    t.logs("the text has the focus again", "x")
    t.g.press("ctrl", "s")
    t.logs("Ctrl-S again asks nothing", "saved list.")
    t.g.type("yz")
    drafted("yz")
    t.g.qemu.kill()
    t.g.qemu.wait()
    # Plays back the journal, as mounting would. 1 is "errors corrected".
    code = subprocess.run(["e2fsck", "-fy", disk], capture_output=True).returncode
    cat = lambda name: run("debugfs", "-R", f"cat /{name}", disk, capture_output=True, text=True).stdout
    note, draft = cat("list.txt"), cat(".draft-1")
    t.check(f"after a power cut the note is as saved, and the draft has the rest: {code}, {note!r}, {draft!r}",
            code < 4 and sorted(note) == sorted("milkx") and draft.startswith(f"notes draft 1\nlist\n5\n{note}") and sorted(draft.split("5\n", 1)[1][5:]) == sorted("milkxyz"))


def popups(t):
    """A drop-down, a dialog and a notice."""
    size = SIZES[popups]
    finger = fingers(t, size)
    done = []

    def tap(*at):
        finger(0, "begin", at)
        finger(0, "end")
        done.append(f"tap:{at[0]},{at[1]}")

    def frame(name):
        return render(name, *done, app="widgets", size=size)

    def key(name, word):
        t.g.press(name)
        done.append(word)

    t.start("form")
    first = frame("popups0")
    t.sees("nothing is open at first", first)
    tap(458, 426)
    want = frame("popups-list")
    t.check("the headless render opens the list", want != first)
    t.sees("a finger opens the drop-down", want)
    t.g.press("esc")
    done.append("escape")
    t.sees("Escape closes it, and not the program", first)
    tap(458, 426)
    key("down", "down")
    key("ret", "enter")
    t.logs("keys choose from it", "pace 2, asks false")
    tap(554, 426)
    t.logs("a button asks", "asks true")
    t.sees("in a dialog, over a dimmed page", frame("popups-dialog"))
    tap(210, 426)
    t.logs("a tap beside it closes it, without reaching the toggle there", "dim false, pace 2, asks false")
    tap(554, 426)
    key("tab", "tab")
    key("tab", "tab")
    key("ret", "enter")
    t.logs("keys answer it", "pace 1, asks false")
    noted = frame("popups-notice")
    t.sees("a notice says so", noted)
    # Its time is that of the guest, and runs from when it first showed.
    time.sleep(7)
    t.sees("and goes by itself", first)
    t.check("the headless render had it", noted != first)
    t.g.press("esc")
    t.ended(0)
    t.back("after Escape")


def dense(t):
    """A small panel with many pixels says how small it is, and everything is drawn larger."""
    finger = fingers(t)
    done = ["zoom:2"]

    def frame(name):
        return render(name, *done, app="widgets")

    got = t.g.sh("outputs").strip()
    t.say("     " + got.replace("\n", "\n     "))
    t.check("the kernel passes on what the display measures", f"{DENSE[0]}x{DENSE[1]} mm" in got and "1280x800, at 150 percent" in got)
    t.start("form")
    first = frame("dense0")
    t.check("the headless render is larger, too", first != t.frames["form0"])
    t.sees("150 percent by itself", first)
    tablet_to(t, (300, 40))
    t.sees("a cursor shows there, and nothing else", first, (300, 40), 2)
    now, low = t.g.shot("cursor")[2], (62 * W + 300) * 3
    # Its 11th row, of ten filled dots: a cursor of the plain size ends before.
    t.check("it is twice as large", now[low:low + 60] != first[2][low:low + 60])
    row = (300, 372)
    finger(0, "begin", row)
    finger(0, "end")
    done.append("tap:%d,%d" % row)
    want = frame("dense1")
    t.logs("a finger picks the row it is on", "picked Option.Some { value: 1 }")
    t.sees("the screen agrees, without a cursor", want)
    t.g.press("ctrl", "equal")
    done.append("zoom:1")
    t.sees("Ctrl-plus: 175 percent", frame("dense2"))
    for _ in range(3):
        t.g.press("ctrl", "minus")
    done.append("zoom:-3")
    t.sees("Ctrl-minus: 100 percent", frame("dense3"))
    t.g.press("ctrl", "0")
    t.sees("Ctrl-0: as at the start", want)
    t.g.press("esc")
    t.ended(0)
    t.back("after Escape")
    t.start("twice")
    t.sees("a program told 200 percent", render("dense4", "zoom:4"))
    t.g.press("esc")
    t.ended(0)
    t.back("after that")


def turn(picture, degrees):
    """Clockwise."""
    w, h, px = picture
    rows = [[px[i:i + 3] for i in range(y * w * 3, (y + 1) * w * 3, 3)] for y in range(h)]
    for _ in range(degrees // 90):
        rows = [list(r) for r in zip(*rows[::-1])]
    return len(rows[0]), len(rows), b"".join(b"".join(r) for r in rows)


DPMS = "cat /sys/class/drm/card0-Virtual-1/dpms"
BRIGHT = "cat /sys/class/backlight/*/brightness"


def waits(t, what, cmd, want, limit=25):
    try:
        t.g.until(cmd, want, limit)
        t.check(what, True)
    except TimeoutError as e:
        t.check(f"{what}: {e}", False)


def shaded(frame):
    return (*frame[:2], bytes(v >> 1 for v in frame[2]))


def resting(t):
    """Nobody is there: dim, then off, and back. This guest's display has a backlight of its own."""
    finger = fingers(t)
    dark = lambda what: waits(t, what, DPMS, "Off")

    def lit(what, level="1000\n"):
        t.check(what, "On" in t.g.sh(DPMS) and t.g.sh(BRIGHT) == level)

    t.g.sh("echo 1000 > $(ls /sys/class/backlight/*/brightness)")
    t.check("the kernel has a backlight, set to 1000", t.g.sh(BRIGHT) == "1000\n")
    t.start("rests")
    waits(t, "without input the backlight goes down to a fifth", BRIGHT, "200\n")
    t.check("the panel is still on, with the same picture", "On" in t.g.sh(DPMS) and t.g.shot("dim") == t.frames["start"])
    finger(0, "begin", MORE)
    finger(0, "end")
    t.logs("a tap while it is dim counts", "n 1, dim false")
    lit("and it is bright again")
    dark("then the panel goes off")
    used = "p=$(pid_of --child); cut -d ' ' -f 14,15 /proc/$p/stat; grep ctxt /proc/$p/status"
    before = t.g.sh(used)
    time.sleep(4)
    t.check("four dark seconds: no CPU time and not one wake-up", "ctxt" in before and t.g.sh(used) == before)
    # Two fingers, and the first to come is not the last to go.
    finger(0, "begin", MORE)
    lit("a touch switches it on, before the finger lifts")
    finger(1, "begin", MORE)
    finger(0, "end")
    finger(1, "end")
    time.sleep(1)
    t.check("but presses nothing", "n 2" not in t.g.sh("cat /tmp/log"))
    finger(0, "begin", MORE)
    finger(0, "end")
    t.logs("the next tap does", "n 2, dim false")
    dark("off again")
    t.g.press("tab")
    lit("a key switches it on")
    t.g.press("tab")
    t.g.press("ret")
    time.sleep(1)
    # The first Tab was dropped, so this one led to the first button.
    t.check("without doing what it otherwise does", "n 3" not in t.g.sh("cat /tmp/log"))
    want = render("rested", "%d,%d" % MORE, "%d,%d" % MORE, "tab", "enter")
    t.sees("the screen agrees", want)
    dark("off once more")
    t.g.press("ctrl", "alt", "f2")
    t.g.until("cat /sys/class/tty/tty0/active", "tty2", 10)
    lit("Ctrl-Alt-F2 in the dark leads to a console that can be seen")
    typed, _ = t.g.console("tty2")
    time.sleep(13)
    t.check("which takes typing, and stays bright", typed and "On" in t.g.sh(DPMS) and t.g.sh(BRIGHT) == "1000\n")
    t.g.press("ctrl", "alt", "f1")
    t.g.until("cat /sys/class/tty/tty0/active", "tty1", 10)
    t.sees("back again, the UI is whole", want)
    dark("and rests again")
    t.kill("KILL", "--child")
    t.ended(1)
    lit("after SIGKILL in the dark, the panel is on and as bright as before")
    t.back("after SIGKILL in the dark")


def dozing(t):
    """No backlight, so the picture itself gets darker. And how resting goes with the other limits."""
    finger = fingers(t)
    t.start("dims")
    t.sees("without a backlight the picture has half of each value", shaded(t.frames["start"]))
    time.sleep(4)
    t.check("SKJAR_OFF=0 leaves the panel on", "On" in t.g.sh(DPMS))
    finger(0, "begin", TOGGLE)
    finger(0, "end")
    t.logs("a tap counts", "n 0, dim true")
    want = render("dozed", "%d,%d" % TOGGLE)
    t.sees("and is seen in full", want)
    t.sees("then it is dim again", shaded(want))
    t.kill("TERM", "--screen")
    t.ended(143)
    t.back("after SIGTERM while dim")
    t.start("limited")
    waits(t, "off after four seconds", DPMS, "Off")
    t.ended(0)
    t.check("the panel is on after the end by itself", "On" in t.g.sh(DPMS))
    t.back("after ending in the dark")
    t.start("old")
    t.sees("an fbdev gets dim, too", shaded(t.frames["start"]))
    waits(t, "and off", DPMS, "Off")
    finger(0, "begin", MORE)
    waits(t, "a touch switches it on", DPMS, "On", 5)
    finger(0, "end")
    t.sees("and presses nothing", t.frames["start"])
    waits(t, "off again", DPMS, "Off")
    t.kill("KILL", "--child")
    t.ended(1)
    t.check("SIGKILL in the dark: the screen is on before anything is typed", "On" in t.g.sh(DPMS))
    t.back("after SIGKILL in the dark on an fbdev")
    t.g.type("sh /t/wrong\n")
    t.ended(1)
    t.check("a wrong SKJAR_DIM is named", "SKJAR_DIM=soon is not a number" in t.g.sh("cat /tmp/log"))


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
    # Neither QEMU nor the driver's registers tell whether the screen is off; `dozing` sees to that.
    t.start("rests")
    time.sleep(14)
    t.g.press("tab")
    sees("after the time for being off, a key brings back the same picture")
    t.g.press("esc")
    t.ended(0)
    t.back("after Escape")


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
    starter: [], killed: [], told: [], stuck: [], unsupervised: [], keys: [], switch: [],
    mouse: ["virtio-mouse-pci"], tablet: ["virtio-tablet-pci"], touch: ["virtio-multitouch-pci"],
    hwtest: ["-drive driver=null-co,read-zeroes=on,size=64M,if=none,id=good", "virtio-blk-pci,drive=good",
             "-drive driver=blkdebug,image.driver=null-co,image.read-zeroes=on,image.size=256M,inject-error.0.event=none,"
             "inject-error.0.iotype=read,inject-error.0.errno=5,inject-error.0.sector=300000,if=none,id=bad", "virtio-blk-pci,drive=bad"],
    # QEMU gives buttons and the wheel to the last one, and the touchscreen has no wheel.
    widgets: ["virtio-multitouch-pci", "virtio-tablet-pci"],
    turned: ["virtio-multitouch-pci"], tilted: ["virtio-multitouch-pci"], old_card: [], touchpad: [], small: ["virtio-multitouch-pci"],
    typing: ["virtio-multitouch-pci"], writing: ["virtio-multitouch-pci"], filing: ["virtio-multitouch-pci"], searching: ["virtio-multitouch-pci"], drafts: ["virtio-keyboard-pci"], popups: ["virtio-multitouch-pci"],
    dense: ["virtio-multitouch-pci", "virtio-tablet-pci"], resting: ["virtio-multitouch-pci"], dozing: ["virtio-multitouch-pci"],
}


SIZES = {small: (640, 360), typing: (640, 360), writing: (640, 360), filing: (640, 360), searching: (640, 360), drafts: (640, 360), popups: (640, 480)}


def direct(vmlinuz, old=False, more="", size=(W, H)):
    """Starts the kernel without firmware or boot loader."""
    card = ["-vga", "cirrus"] if old else ["-vga", "none", "-device", f"virtio-gpu-pci,xres={size[0]},yres={size[1]}"]
    return ["-machine", "pc,accel=tcg", "-m", "512", "-kernel", vmlinuz, "-initrd", f"{OUT}/initramfs",
            "-append", "console=ttyS0 quiet fbcon=nodefer panic=-1" + " old_card" * old + more, *card]


KERNEL_ARGS = {tilted: " video=Virtual-1:panel_orientation=left_side_up", touchpad: " touchpad", resting: " backlight",
               dense: " drm.edid_firmware=Virtual-1:edid/dense.bin"}


def lane(vmlinuz, frames, checks):
    old = checks is old_card
    t = Lane(Guest(checks.__name__, direct(vmlinuz, old, KERNEL_ARGS.get(checks, ""), SIZES.get(checks, (W, H))), LANES[checks]), frames, checks.__name__, not old)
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
    initramfs(modules if os.environ.get("KERNEL") else globals()["modules"]()[2])
    more, toggle = "%d,%d" % MORE, "%d,%d" % TOGGLE
    frames = {
        "start": render("start"),
        "pointed": render("pointed", more, more, toggle),
        "keyed": render("keyed", "tab", "tab", "enter", "enter", "enter", "backtab", "enter"),
        "slid": render("slid", "tab", "tab", "enter", "enter", "enter", "backtab", "enter", "tab", "tab", "enter"),
        "twenty": render("twenty", "tab", "tab", *["enter"] * 20),
        "form0": render("form0", app="widgets"),
        "bar": render("bar", *FORM[:5], "wheel:300,216,99", app="widgets"),
        "form": render("form", *FORM, app="widgets"),
    }
    lanes = [f for f in LANES if f.__name__ in sys.argv[1:] or not sys.argv[1:]]
    # The longest first, so that it isn't what everything ends up waiting for.
    lanes.sort(key=lambda f: f not in (switch, hwtest, turned, old_card, touchpad, small, typing, writing, filing, searching, drafts, popups, dense, resting, dozing))
    with concurrent.futures.ThreadPoolExecutor(os.cpu_count()) as pool:
        failed = sum(pool.map(lambda c: lane(vmlinuz, frames, c), lanes))
    print(f"{failed} failed" if failed else "all passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
