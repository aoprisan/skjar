# Plan

Goal: one process owns the screen and runs a small Elm-style UI from a TTY, on a kiosk or from a bootable ISO.

Out of scope: bare metal (Blood has no such target; use fbui), TTF shaping, windows, GPU, PDF.

## Phase 0: the parts above the device. Done, headless

- Surface, `.fbf` text, copy-out, layout, diff and damage, focus, tap. 10 tests pass.
- Partial repaint is tested pixel for pixel against a full repaint.
- `crashcheck`: termios restored on a pty after a trap, SIGKILL and a normal exit, with an unsupervised control. The `KD_*` and `K_*` half of `Saved` has **not** run on a real VT.

## Phase 1: pixels on a real display

The riskiest phase, so it comes first. `fbui-platform/src/display/drm.rs` and `src/vt.rs` are the reference.

- Open `/dev/dri/card0`; pick the first connected connector, its preferred mode and a CRTC.
- Two dumb buffers: create, `ADDFB`, `MAP_DUMB`, `Scanout.map`. `Scanout.map` passes offset 0 today; it needs `MapDumb.offset`.
- `SETCRTC`, then page flips. With two buffers, copy the damage of the last two frames.
- `KD_GRAPHICS` and `K_OFF` in the child. The parent restores.
- The parent must also survive: forward SIGTERM and SIGINT to the child, wait, then restore. If the parent itself gets SIGKILL nothing can help; document it.

**Done when** the counter shows in QEMU (`-device virtio-gpu-pci`), and killing the child with SIGKILL leaves a usable text console. Then repeat on one real machine.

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
