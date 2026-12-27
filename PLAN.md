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

**Still to do: the same on one real machine.** Keep SSH open the first time: the keyboard belongs to the UI while it runs. Escape ends `counter --screen`, and so do 60 seconds without input.

Limits:

- SIGKILL to the parent can't be guarded against. The UI runs on to its end and the console stays without keyboard or text.
- Only SIGINT, SIGTERM, SIGHUP and SIGQUIT are forwarded.
- One output, at its preferred mode; no hotplug.
- virtio-gpu says nothing about tearing or real vertical sync.

## Phase 2: input. Done in QEMU, not yet on hardware

Ran in QEMU 8.2 on the same kernel as Phase 1, with `virtio-mouse-pci`, `virtio-tablet-pci`, `virtio-multitouch-pci` and the PC's PS/2 keyboard. `python3 tools/qemu.py` repeats both phases in about a minute:

- The counter works by mouse, tablet, touch and keyboard. After each, the screen equals the headless render of the same events, apart from the cursor.
- A second tap on the same spot works, though the kernel then sends no position. Decoding is pure, and fuzzed headless with 3000 random record sequences.
- One `epoll` loop (`Screen.wait`) covers input, flips, console switches and a timeout. Four idle seconds cost no CPU time and no wake-up.
- 20 trips to another console and back, half by Ctrl-Alt-Fn and half by `chvt`: the other console shows its text and takes typing, no key typed there reaches the UI, and one Enter counts once after each return.
- SIGKILL to the UI while another console shows: that one doesn't notice, and the UI's own comes back as text.

**Still to do: a real mouse, touchscreen and keyboard, and switching to a console that runs X or Wayland.**

Limits:

- Devices are found at the start and after each console switch. One plugged in later waits for the next switch.
- Touchpads don't move the pointer; their buttons click. Mice have no acceleration, and there is no right button. The wheel came with Phase 3.
- One finger at a time. The single-touch panel path is only tested headless.
- US keymap only. Caps Lock starts off whatever its light says, and the number pad sends only Enter.

## Phase 3: eight widgets. Done headless and in QEMU, not yet on hardware

Label, button, toggle, progress bar, slider, scrolling list, text input and checkbox group, inside rows and columns. `apps/widgets` shows them all.

- Damage is a list of up to 8 boxes that never overlap (`damage.blood`). Fuzzed headless: every added box is covered exactly once.
- `docs/golden` holds a PNG for each widget, and one for rows and columns. The "goldens" test compares pixels.
- Partial repaints equal a full one after 40 random runs of 25 frames, over every widget but label and toggle, which an older test covers. Leaving out one repaint on purpose fails that test.
- In QEMU, the `widgets` lane of `tools/qemu.py` drags the slider and scrolls the list by finger, turns the wheel, ticks a box and types. The screen then equals the headless render.

Widgets with a value change at once when used, so several events between two frames add up. The program has the last word: whatever its next `draw` says is shown.

Limits:

- A list scrolls to a row chosen by key, not to one the program selects. It has no momentum, and its scroll bar can't be dragged.
- An input has no selection, clipboard or undo, and holds one line.
- The program writes its own event loop, around `Screen.next`: over types it doesn't know, the borrow checker refuses one in the library.

## Phase 4: a real use

The hardware-test ISO: a test backend and a skjar UI as separate processes. The supervisor from Phase 0 already splits UI from console, so add the backend as a third process that a UI crash doesn't touch.

## Phase 5: optional

fbdev fallback, RGB565 speed (5 ms a 1080p frame in the spike, against 2 ms for XRGB), rotation, animation through Blood's `motion` package.

## Known limits today

- Labels don't wrap or ellipsize.
- `Ui.show` rebuilds a map of keys every frame. Fine for hundreds of nodes; measure before changing.
- ABI structs are for 64-bit Linux. Checked on x86-64 only.
