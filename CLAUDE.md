# CLAUDE.md

skjar draws fullscreen UIs directly to a Linux display, in Blood. `PLAN.md` holds the phases; do them in order and record results there.

## Blood

- Pinned to **0.0.25**. Blood is pre-alpha and changes every release: don't write signatures from memory. Look them up with `blood map --sig 'std.sys.*'`, or grep `~/.blood/toolchains/v0.0.25/share/skill/std.sig`.
- Finish every change with `blood check --all-errors && blood test && blood lint`. Build all three apps too: `blood test` doesn't check `main`. After a change to `drm`, `scanout`, `console`, `evdev`, `input` or `screen`, also run `python3 tools/qemu.py` (a minute; name lanes to run only those).
- Don't raise the toolchain pin unless asked.

## Map

| File | Holds |
|---|---|
| `skjar/abi.blood` | Kernel constants, `@repr(C)` structs, the `Kernel` extern service |
| `skjar/scanout.blood` | Mapped scan-out buffer, copy-out in XRGB8888 or RGB565; `Scratch`, for arrays the kernel fills |
| `skjar/drm.blood` | List outputs, set the mode, two dumb buffers, page flips |
| `skjar/input.blood` | Raw input records to `Event`s: mouse, tablet, touch, US keys. Pure |
| `skjar/evdev.blood` | Finds, opens and reads `/dev/input/event*` |
| `skjar/screen.blood` | The event loop: display, devices and console switches in one `wait` |
| `skjar/cursor.blood` | Mouse cursor, drawn for the copy-out only |
| `skjar/surface.blood` | Shadow surface, clip, fills, blending |
| `skjar/font.blood` | fbui's `.fbf` bitmap fonts |
| `skjar/view.blood` | Declared tree and layout |
| `skjar/ui.blood` | Diff, damage, paint, focus, events |
| `skjar/console.blood` | Save, seize, supervise, restore |
| `tools/abi.c` | Prints the real numbers from kernel headers |
| `tools/qemu.py` | Boots a kernel with virtio-gpu, drives the counter by every input, switches consoles, kills the UI, compares screens |

## Rules that aren't obvious

1. **A trap runs no `defer`.** Never rely on cleanup in the drawing process. Anything the console needs back goes in `Saved`, which the parent restores.
2. **`view`, `ui` and `input` stay pure**: no clock, no file, no device. New input arrives as an `Event`, time as an argument.
3. **Nodes hold a message value, not a callback.** Blood can't store a closure that captures.
4. **Keys are unique in a tree.** The diff matches nodes by key.
5. **Raw pointers live only in `scanout.blood`**, with bounds asserted before the row is written. Kernel-filled arrays (connector ids, modes) go through `Scratch` there.
6. **New kernel struct**: add it to `tools/abi.c`, run that, then add the size to the "abi sizes" test.
7. No C sources and no `ui` dependency. If one looks necessary, stop and ask.
8. A capability is "verified" only when it ran. Say headless, QEMU or hardware, and which.
9. **The kernel sends input changes only.** A touch at the slot's last x carries no x. Keep positions per slot across contacts, and ask the device (`Device.sync`) after opening it or losing records.
10. **No input device stays open while another console shows.** evdev would deliver what is typed there, passwords included.
