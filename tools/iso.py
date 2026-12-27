#!/usr/bin/env python3
"""Builds out/hwtest.iso, which boots a PC into apps/hwtest: GRUB, Ubuntu's kernel, busybox, nothing else.

    blood build hwtest.main -o out/hwtest
    python3 tools/iso.py            # build
    python3 tools/iso.py test       # boot that file in QEMU, by BIOS from a CD and by UEFI from a USB stick

Boots from a CD or a USB stick, by BIOS or UEFI, with Secure Boot off. It draws on the picture the
firmware set up (the kernel's simpledrm), so it needs no graphics driver. Disk, USB, touch and
touchpad drivers load as the kernel finds the devices. It never mounts or writes a disk.

Needs busybox-static, cpio, zstd, kmod, xorriso, mtools, grub-pc-bin and grub-efi-amd64-bin, and
apt-get on Ubuntu to download the kernel; the test also qemu-system-x86 and ovmf.
"""
import glob, os, shutil, sys, tempfile, time
import qemu
from qemu import OUT, run

ISO = os.path.abspath("out/hwtest.iso")
# Folders and modules under kernel/drivers. What they depend on comes along.
WANT = [
    "ata", "nvme/host", "usb/host", "usb/storage", "hid", "i2c", "mfd", "mmc", "pinctrl", "platform/x86/intel/intel-hid.ko",
    "input/keyboard", "input/mouse", "input/touchscreen", "input/rmi4", "pci/controller/vmd.ko", "gpio",
    "virtio", "scsi/megaraid", "scsi/mpt3sas", "scsi/aacraid", "scsi/smartpqi", "scsi/hpsa.ko",
]
INIT = r"""#!/bin/sh
export PATH=/bin HOME=/ TERM=linux
mount -t proc p /proc; mount -t sysfs s /sys; mount -t devtmpfs d /dev
mkdir -p /dev/pts; mount -t devpts d /dev/pts
echo 3 > /proc/sys/kernel/printk
mount -t tmpfs r /run
# Loads a driver for each device that is there, and for each that comes later.
mdev -d
for u in $(find /sys/devices -name uevent); do echo add > $u; done
n=0; while [ ! -e /dev/dri/card0 ] && [ ! -e /dev/fb0 ] && [ $n -lt 100 ]; do sleep 0.1; n=$((n+1)); done
# Shells on the other consoles, and on the serial line if there is one.
for t in 2 3; do while true; do setsid sh -c "exec sh -i </dev/tty$t >/dev/tty$t 2>&1"; sleep 1; done & done
if stty -F /dev/ttyS0 > /dev/null 2>&1; then
  while true; do setsid sh -c 'exec </dev/ttyS0 >/dev/ttyS0 2>&1; stty -echo; echo guest ready; PS1= exec sh'; sleep 1; done &
fi
# Opened after setsid, so that it becomes the controlling terminal, which is what /dev/tty means.
exec setsid sh -c 'exec sh /main </dev/tty1 >/dev/tty1 2>&1'
"""
MAIN = r"""cd /
while true; do
  clear
  if hwtest --screen /dev/dri/card0 /dev/tty; then
    echo
    echo "Press Enter to switch the machine off, or type sh for a shell."
    read what
    [ "$what" = sh ] || { sync; poweroff -f; }
  else
    echo
    echo "The test program ended with an error. This is a shell; leave it to try again."
  fi
  sh -i
done
"""
# With all_video under UEFI, GRUB may drive the card itself and leave another mode than the firmware
# tells the kernel about.
GRUB = """if [ "$grub_platform" = efi ]; then insmod efi_gop; else insmod all_video; fi
insmod gfxterm
set gfxmode=auto
set gfxpayload=keep
terminal_output gfxterm
set timeout=2
menuentry "Hardware test" {
    linux /boot/vmlinuz console=ttyS0 console=tty1 quiet
    initrd /boot/initramfs
}
menuentry "Hardware test, 1024x768, with kernel messages" {
    set gfxpayload=1024x768x32,1024x768
    linux /boot/vmlinuz console=ttyS0 console=tty1
    initrd /boot/initramfs
}
"""


def modules():
    """Ubuntu's modules with those of linux-modules-extra, which has the touchscreens and card readers."""
    vmlinuz, _ = qemu.kernel()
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


def choose(tree):
    needs = {}
    for line in open(f"{tree}/modules.dep"):
        name, deps = line.split(":")
        needs[name] = deps.split()
    roots = [f"kernel/drivers/{w}" for w in WANT]
    for r in roots:
        if not any(n.startswith(r) for n in needs):
            sys.exit(f"this kernel has no {r}")
    # A folder means what is under it, and hid.ko isn't hid/.
    first = [n for n in needs if any(n.startswith(r if ".ko" in r else r + "/") for r in roots)]
    return sorted(set(first).union(*(needs[n] for n in first)))


def build():
    vmlinuz, ver, tree = modules()
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        root = f"{tmp}/root"
        qemu.new_root(root, ["hwtest"])
        to = f"{root}/lib/modules/{ver}"
        names = choose(tree)
        for n in names:
            os.makedirs(os.path.dirname(f"{to}/{n}"), exist_ok=True)
            qemu.unpack_module(f"{tree}/{n}", f"{to}/{n.removesuffix('.zst')}")
        for f in ["modules.builtin", "modules.order", "modules.builtin.modinfo"]:
            shutil.copy(f"{tree}/{f}", to)
        run("depmod", "-b", root, ver)
        os.makedirs(f"{root}/etc")
        qemu.write_scripts(root, {"init": INIT, "main": MAIN, "bin/pid_of": qemu.PID_OF,
                                  "etc/mdev.conf": '$MODALIAS=.* 0:0 660 @modprobe -q "$MODALIAS"\n'})
        os.makedirs(f"{tmp}/iso/boot/grub")
        shutil.copy(vmlinuz, f"{tmp}/iso/boot/vmlinuz")
        with open(f"{tmp}/iso/boot/grub/grub.cfg", "w") as f:
            f.write(GRUB)
        with open(f"{tmp}/iso/boot/initramfs", "wb") as f:
            run("zstd", "-q", "-9", "-T0", input=qemu.pack(root), stdout=f)
        run("grub-mkrescue", "-o", ISO, f"{tmp}/iso", "--", "-volid", "SKJAR_HWTEST", capture_output=True)
    print(f"{ISO}: {os.path.getsize(ISO) >> 20} MiB, {len(names)} drivers")


def boot(t):
    """The keyboard is there from the start; the mouse comes later, as USB devices do."""
    state = qemu.hw_state(t, "the backend is up without anyone typing", ["cpu new"], 60)
    t.say("     " + t.g.sh("readlink -f /sys/class/drm/card0/device/driver; ls /sys/block | tr '\\n' ' '").strip().replace("\n", ", "))
    time.sleep(3)
    size = t.g.shot("booted")[:2]
    qemu.hw_agrees(t, f"the screen ({size[0]}x{size[1]}) is the headless render", state, size=size)
    # QEMU drops keys that nothing reads yet.
    t.g.until("cat /proc/bus/input/devices", "USB Keyboard", 30)
    time.sleep(1)
    for _ in range(3):
        t.g.press("shift", "tab")
    t.g.press("ret")
    state = qemu.hw_state(t, "a USB keyboard starts the tests, and all pass", ["cpu passed", "memory passed", "disks passed"], 120)
    t.check("the disks are found by their loaded drivers", "sda" in state and "nvme0n1" in state)
    t.g.ask("device_add", driver="usb-tablet", id="late")
    t.g.until("cat /proc/bus/input/devices", "Tablet", 20)
    time.sleep(1)
    at = (size[0] - 44, 455)
    t.g.send(*[("abs", {"axis": a, "value": round(v * 32767 / (n - 1))}) for a, v, n in [("x", at[0], size[0]), ("y", at[1], size[1])]])
    t.g.send(qemu.button(True))
    t.g.send(qemu.button(False))
    t.g.until("pid_of --screen; echo end", "end", 10)
    time.sleep(3)
    t.check("a USB mouse plugged in later presses Finish", t.g.sh("pid_of --screen; pid_of --backend") == "")
    t.g.shot("report")
    t.g.press("ret")
    try:
        t.g.qemu.wait(20)
        t.check("Enter switches the machine off", t.g.qemu.returncode == 0)
    except Exception:
        t.check("Enter switches the machine off", False)


def test(name):
    common = ["-m", "1024", "-vga", "std", "-device", "qemu-xhci"]
    ways = {
        "iso-bios": ["-machine", "pc,accel=tcg", *common, "-cdrom", ISO],
        "iso-uefi": ["-machine", "q35,accel=tcg", *common, "-bios", "/usr/share/ovmf/OVMF.fd",
                     "-drive", f"file={ISO},format=raw,readonly=on,if=none,id=stick", "-device", "usb-storage,drive=stick,bootindex=0"],
    }
    disks = [a for i, d in enumerate(["ide-hd,bus=ahci.0", "nvme,serial=x"])
             for a in (f"-drive driver=null-co,read-zeroes=on,size=128M,if=none,id=d{i}", f"{d},drive=d{i}")]
    t = qemu.Lane(qemu.Guest(name, ways[name], ["usb-kbd", "ahci,id=ahci", *disks]), {}, name)
    try:
        boot(t)
    except Exception as e:
        t.check(f"{type(e).__name__}: {e}", False)
    finally:
        t.g.qemu.kill()
        t.g.qemu.wait()
    print(f"[{t.name}]\n" + "\n".join(t.log), flush=True)
    return t.failed


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    if sys.argv[1:] == ["test"]:
        with qemu.concurrent.futures.ThreadPoolExecutor(2) as pool:
            failed = sum(pool.map(test, ["iso-bios", "iso-uefi"]))
        print(f"{failed} failed" if failed else "all passed")
        sys.exit(1 if failed else 0)
    build()
