# Plan

Goal: one process owns the screen and runs a small Elm-style UI from a TTY, on a kiosk or from a bootable ISO.

Out of scope: bare metal (Blood has no such target; use fbui), TTF shaping, windows, GPU, PDF.

## Phase 0: the parts above the device. Done, headless

- Surface, `.fbf` text, copy-out, layout, diff and damage, focus, tap. 10 tests pass.
- Partial repaint is tested pixel for pixel against a full repaint.
- `crashcheck`: termios restored on a pty after a trap, SIGKILL and a normal exit, with an unsupervised control. The `KD_*` and `K_*` half of `Saved` first ran in Phase 1.

## Phase 1: pixels on a real display. Done in QEMU, not yet on hardware

Ran in QEMU 8.2 (`virtio-gpu-pci`, no KVM) on Ubuntu's 6.8.0-163 kernel, x86-64, with Blood 0.0.25. `python3 tools/qemu.py` repeats all of it in about 30 seconds:

- `outputs` lists connectors, modes and CRTCs, and sets nothing.
- The counter runs at 1280x800 through two dumb buffers, `SETCRTC` and page flips. After seven partial repaints the screen equals the headless render, pixel for pixel.
- Started from the shell on tty1, the UI gets `KD_GRAPHICS` and `K_OFF`: typing reaches no shell and changes no pixel.
- After each of these, typing at the console works and the screen equals the one from before the UI: SIGKILL to the UI, SIGTERM to the parent, SIGTERM with a stuck UI (killed after 2 s), and a normal end.
- Control: the same UI with no parent, killed by SIGKILL, leaves the console dead.

**Still to do: the same on one real machine.** There is no input until Phase 2 and the keyboard is off while the UI runs, so keep SSH open. `counter --screen` ends by itself after about 12 seconds.

Limits:

- SIGKILL to the parent can't be guarded against. The UI runs on to its end and the console stays without keyboard or text.
- Only SIGINT, SIGTERM, SIGHUP and SIGQUIT are forwarded.
- One output, at its preferred mode; no hotplug. `present` waits for its flip, so the UI does nothing else meanwhile. Phase 2's loop changes that.
- virtio-gpu says nothing about tearing or real vertical sync.

## Phase 2: input

- Read evdev `InputEvent`s from `/dev/input/event*`; a US keymap is enough.
- Pointer, touch (type B slots) and keys become `Event`s. Decode in a pure function; fuzz it.
- One `epoll` loop over input, page-flip events and a timer. No busy waiting.
- Ctrl-Alt-Fn: `VT_PROCESS`, drop and retake DRM master, full repaint on return.

**Done when** the counter works by mouse, touch and keyboard in QEMU, and switching VTs back and forth 20 times leaves it working.

## Phase 3: eight widgets

Have: label, button, toggle, row and column. Add: progress bar, slider, scrolling list, text input, checkbox group.

- Damage becomes a short list of boxes, not one covering box: two distant changes repaint everything between them today.
- PNG goldens for each widget, plus the full-against-partial test.

## Phase 4: a real use

The hardware-test ISO: a test backend and a skjar UI as separate processes. The supervisor from Phase 0 already splits UI from console, so add the backend as a third process that a UI crash doesn't touch.

## Phase 5: optional

fbdev fallback, RGB565 speed (5 ms a 1080p frame in the spike, against 2 ms for XRGB), rotation, animation through Blood's `motion` package.

## Known limits today

- Labels don't wrap or ellipsize.
- `Ui.show` rebuilds a map of keys every frame. Fine for hundreds of nodes; measure before changing.
- ABI structs are for 64-bit Linux. Checked on x86-64 only.
