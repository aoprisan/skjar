#!/usr/bin/env python3
"""Runs skjar on a real kernel in QEMU and checks that the text console always comes back.

    python3 tools/qemu.py            # from the repository root, after building the apps

Boots a small Linux with virtio-gpu, starts the counter by typing at the text console on tty1,
compares the screen with the headless render, then ends the UI in several ways. After each, it
types at the console again and wants the same picture as before the UI ever ran.

Needs qemu-system-x86_64, busybox (static), cpio, zstd and, unless KERNEL and MODULES are set,
apt-get on Ubuntu to download a kernel into out/qemu. Four guests run at once, one per group of checks. KERNEL is a vmlinuz; MODULES is its
lib/modules/VERSION. Runs without KVM. Screenshots stay in out/qemu.
"""
import concurrent.futures, glob, json, os, re, shutil, socket, struct, subprocess, sys, time, zlib

W, H = 1280, 800
OUT = os.path.abspath("out/qemu")
APPS = ["counter", "outputs"]
INIT = r"""#!/bin/sh
export PATH=/bin
mount -t proc p /proc; mount -t sysfs s /sys; mount -t devtmpfs d /dev
mkdir -p /dev/pts; mount -t devpts d /dev/pts
for m in virtio_dma_buf virtio-gpu; do insmod /mod/$m.ko; done
n=0; while [ ! -e /dev/dri/card0 ] && [ $n -lt 100 ]; do sleep 0.1; n=$((n+1)); done
echo 0 > /proc/sys/kernel/printk
echo 0 > /sys/class/graphics/fbcon/cursor_blink
# A cursor that blinks or not would make two screenshots of the same text differ.
printf '\033[?25l' > /dev/tty1
export PS1='$ '
while true; do setsid sh -c 'exec sh -i </dev/tty1 >/dev/tty1 2>&1'; done &
PS1= exec setsid sh -c 'exec </dev/ttyS0 >/dev/ttyS0 2>&1; stty -echo; echo guest ready; exec sh'
"""
# Runs on the guest's serial line: Ubuntu's busybox has no pgrep.
PID_OF = r"""#!/bin/sh
for p in /proc/[0-9]*; do
  case "$(tr '\0' ' ' < $p/cmdline 2>/dev/null)" in *"counter $1 "*) echo ${p#/proc/};; esac
done
"""
# Typed by name, so that the test needs few keys. `mark` proves the keyboard and the screen work.
SCRIPTS = {
    "mark": "clear; echo console works $((6*7)); echo $((6*7)) > /tmp/mark\n",
    "ui": "counter --screen /dev/dri/card0 /dev/tty 300 > /tmp/log 2>&1; echo code $? >> /tmp/log\n",
    "brief": "counter --screen /dev/dri/card0 /dev/tty 1 > /tmp/log 2>&1; echo code $? >> /tmp/log\n",
    "bare": "counter --child /dev/dri/card0 /dev/tty 300 > /tmp/log 2>&1; echo code $? >> /tmp/log\n",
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


def initramfs(modules):
    root = f"{OUT}/root"
    shutil.rmtree(root, ignore_errors=True)
    for d in ["bin", "mod", "proc", "sys", "dev", "tmp", "t", "skjar"]:
        os.makedirs(f"{root}/{d}")
    shutil.copy(shutil.which("busybox"), f"{root}/bin/busybox")
    for name in run(f"{root}/bin/busybox", "--list", capture_output=True, text=True).stdout.split():
        if name != "busybox":
            os.symlink("busybox", f"{root}/bin/{name}")
    for app in APPS:
        shutil.copy(f"out/{app}", f"{root}/bin/{app}")
        for lib in re.findall(r"(/\S+)", run("ldd", f"out/{app}", capture_output=True, text=True).stdout):
            os.makedirs(root + os.path.dirname(lib), exist_ok=True)
            shutil.copy(lib, root + lib)
    shutil.copytree("skjar/fonts", f"{root}/skjar/fonts")
    for m in ["virtio_dma_buf", "virtio-gpu"]:
        src = glob.glob(f"{modules}/kernel/drivers/**/{m}.ko*", recursive=True)[0]
        if src.endswith(".zst"):
            run("zstd", "-dqf", src, "-o", f"{root}/mod/{m}.ko")
        else:
            shutil.copy(src, f"{root}/mod/{m}.ko")
    for name, text in {**{f"t/{k}": v for k, v in SCRIPTS.items()}, "init": INIT, "bin/pid_of": PID_OF}.items():
        with open(f"{root}/{name}", "w") as f:
            f.write(text)
        os.chmod(f"{root}/{name}", 0o755)
    names = run("find", ".", "-print0", cwd=root, capture_output=True).stdout
    image = run("cpio", "-o0", "-H", "newc", "--quiet", cwd=root, input=names, capture_output=True).stdout
    with open(f"{OUT}/initramfs", "wb") as f:
        f.write(image)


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


class Guest:
    def __init__(self, vmlinuz, name):
        self.dir = f"{OUT}/{name}"
        shutil.rmtree(self.dir, ignore_errors=True)
        os.makedirs(self.dir)
        self.qemu = subprocess.Popen([
            "qemu-system-x86_64", "-machine", "pc,accel=tcg", "-cpu", "max", "-m", "512",
            "-kernel", vmlinuz, "-initrd", f"{OUT}/initramfs",
            "-append", "console=ttyS0 quiet fbcon=nodefer panic=-1", "-no-reboot", "-nic", "none",
            "-vga", "none", "-device", f"virtio-gpu-pci,xres={W},yres={H}", "-display", "none",
            "-serial", f"unix:{self.dir}/serial,server=on,wait=off", "-qmp", f"unix:{self.dir}/qmp,server=on,wait=off"])
        self.serial, self.qmp = self.dial("serial"), self.dial("qmp").makefile("rw")
        self.qmp.readline()
        self.ask("qmp_capabilities")
        self.count = 0
        # Anything sent before the guest opens its serial line is lost.
        self.read(r"guest ready\r?\n", 60)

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
            self.ask("send-key", keys=[{"type": "qcode", "data": names.get(ch, ch)}])
            time.sleep(0.15)

    def shot(self, name):
        path = f"{self.dir}/{name}.png"
        self.ask("screendump", filename=path, format="png")
        return read_png(path)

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

    def __init__(self, vmlinuz, want, name):
        self.g, self.want, self.name = Guest(vmlinuz, name), want, name
        self.log, self.failed = [], 0

    def say(self, text):
        self.log.append(text)

    def check(self, what, ok):
        self.say(f"{'ok  ' if ok else 'FAIL'} {what}")
        self.failed += not ok

    def boot(self):
        self.g.until("ls /dev/dri", "card0", 180)
        typed, self.text = self.g.console("before", 60)
        px = self.text[2]
        lit = sum(1 for i in range(0, len(px), 3) if px[i:i + 3] != b"\0\0\0")
        self.check(f"the text console works before the UI ({lit} lit pixels)", typed and 200 < lit < W * H / 10)

    def start(self, script):
        self.g.sh("rm -f /tmp/log")
        self.g.type(f"sh /t/{script}\n")
        self.g.until("cat /tmp/log 2>&1", "holding", 60)

    def kill(self, sig, role):
        """`role` is --screen for the parent or --child for the UI."""
        got = self.g.sh(f"p=$(pid_of {role}); echo pid $p; kill -{sig} $p")
        if not re.fullmatch(r"pid \d+\n", got):
            raise RuntimeError(f"kill -{sig} {role}: {got!r}")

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
    t.check("the screen is the headless render, pixel for pixel", t.g.shot("counter") == t.want)
    typed, now = t.g.console("typed-under-ui", 3)
    t.check("typing under the UI reaches no shell and changes no pixel", not typed and now == t.want)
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


def lane(vmlinuz, want, checks):
    t = Lane(vmlinuz, want, checks.__name__)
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
    run(os.path.abspath("out/counter"), str(W), str(H), capture_output=True)
    os.replace("counter.png", f"{OUT}/expected.png")
    want = read_png(f"{OUT}/expected.png")
    lanes = [killed, told, stuck, unsupervised]
    with concurrent.futures.ThreadPoolExecutor(len(lanes)) as pool:
        failed = sum(pool.map(lambda c: lane(vmlinuz, want, c), lanes))
    print(f"{failed} failed" if failed else "all passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
