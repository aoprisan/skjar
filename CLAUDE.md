# CLAUDE.md

skjar draws fullscreen UIs directly to a Linux display, in Blood. `PLAN.md` holds the phases; do them in order and record results there.

## Blood

- Pinned to **0.0.27**. Blood is pre-alpha and changes every release: don't write signatures from memory. Look them up with `blood map --sig 'std.sys.*'`, or grep `~/.blood/toolchains/v0.0.27/share/skill/std.sig`.
- Finish every change with `blood check --all-errors && blood test && blood lint`. Build all seven apps too, one after the other (builds at the same time refuse each other): `blood test` doesn't check `main`. After a change to `drm`, `scanout`, `console`, `evdev`, `input`, `screen`, `fbdev`, `turn` or `host`, also run `python3 tools/qemu.py` (about two minutes; name lanes to run only those).
- Don't raise the toolchain pin unless asked.

## Map

| File | Holds |
|---|---|
| `skjar/abi.blood` | Kernel constants, `@repr(C)` structs, the `Kernel` extern service |
| `skjar/scanout.blood` | Mapped scan-out buffer, copy-out in XRGB8888 or RGB565; `Scratch`, for arrays the kernel fills |
| `skjar/drm.blood` | List outputs, set the mode, two dumb buffers, page flips; `Display`, also over fbdev |
| `skjar/fbdev.blood` | What `/dev/fb0` says about itself, for a `Display` without flips |
| `skjar/turn.blood` | Turned panels: where a point or box of the picture ends up. Pure |
| `skjar/input.blood` | Raw input records to `Event`s: mouse, tablet, touch, touchpad, US keys. Pure |
| `skjar/evdev.blood` | Finds, opens and reads `/dev/input/event*` |
| `skjar/screen.blood` | The event loop: display, devices, hotplug, console switches and one descriptor of the program in one `wait` |
| `skjar/cursor.blood` | Mouse cursor, drawn for the copy-out only |
| `skjar/surface.blood` | Shadow surface, clip, fills, blending |
| `skjar/font.blood` | fbui's `.fbf` bitmap fonts; wrapping and shortening text |
| `skjar/inter.blood` | The fonts, packed into code by `tools/fonts.py`. Don't edit |
| `skjar/scale.blood` | The scale, a font for each text size at it, and what suits a display. Pure |
| `skjar/view.blood` | Declared tree and layout: all widths, then all heights |
| `skjar/damage.blood` | The changed parts: a few boxes that never overlap. Pure |
| `skjar/paint.blood` | Draws each kind of node, cut to its own box. Pure |
| `skjar/host.blood` | For programs: guard the console, wait with a limit, load the fonts, spell events for headless runs |
| `skjar/keys.blood` | On-screen keyboard: its keys, where they are, which one a finger is on, and what holding one offers. Pure |
| `skjar/undo.blood` | What was changed in one input, to take it back and do it again. Pure |
| `skjar/ui.blood` | Diff, damage, focus, glides, scrolling, pop-ups, and what each widget does with an event |
| `skjar/rest.blood` | When an unused screen gets dim and goes off, and which input only wakes it. Pure |
| `skjar/light.blood` | The backlight in `/sys/class/backlight` |
| `skjar/console.blood` | Save, seize, supervise, restore |
| `apps/hello/main.blood` | The smallest program, which the README tells others to copy: keep it short, and working as a downloaded package's user |
| `apps/hwtest/model.blood` | Tests, their states, and the lines UI and backend exchange. Pure |
| `apps/hwtest/work.blood` | The processor, memory and disk tests, in slices of about 20 ms |
| `apps/hwtest/backend.blood` | The test process: queue, socket, and the report file it recovers from |
| `apps/hwtest/ui.blood` | The pages. Pure |
| `apps/hwtest/main.blood` | Which process does what, and the UI's loop |
| `apps/notes/page.blood` | The page, its dialogs, and which `Job` a message causes. Pure |
| `apps/notes/find.blood` | Finding a word, whatever its capitals and accents. Pure |
| `apps/notes/draft.blood` | What a draft holds, and when to write it. Pure |
| `apps/notes/store.blood` | Does the jobs: notes and drafts as files, never over another program's change unasked |
| `apps/notes/main.blood` | Its loop, and headless runs, which save for real, without drafts: give them a `--folder` |
| `tools/fonts.py` | Packs `skjar/fonts` into `inter.blood`: run it after changing a font |
| `tools/iso.py` | Builds `out/hwtest.iso`, and with `test` boots it by BIOS and UEFI |
| `tools/abi.c` | Prints the real numbers from kernel headers |
| `tools/qemu.py` | Boots a kernel with virtio-gpu, drives the counter, the widgets and the notes by every input, switches consoles, turns the panel, makes it small and dense, lets it go dark, does without DRM, kills the UI and the hardware test's backend, compares screens |

## Rules that aren't obvious

1. **A trap runs no `defer`.** Never rely on cleanup in the drawing process. Anything the console needs back goes in `Saved`, which the parent restores.
2. **`view`, `ui` and `input` stay pure**: no clock, no file, no device. New input arrives as an `Event`, time as an argument.
3. **Nodes hold a message value, or a plain `fn` from the new value to a message**, never a closure that captures. Blood can't store one.
4. **Keys are unique in a tree.** The diff matches nodes by key.
5. **Raw addresses are used only in `scanout.blood`**, with bounds asserted before the row is written. No `std.Unsafe` outside tests: Blood refuses it in a downloaded package, so `Kernel.copy_*` and `read_*`, which are C's `memcpy`, do it. Kernel-filled arrays (connector ids, modes) go through `Scratch` there.
6. **New kernel struct**: add it to `tools/abi.c`, run that, then add the size to the "abi sizes" test.
7. No C sources and no `ui` dependency. If one looks necessary, stop and ask.
8. A capability is "verified" only when it ran. Say headless, QEMU or hardware, and which.
9. **The kernel sends input changes only.** A touch at the slot's last x carries no x. Keep positions per slot across contacts, and ask the device (`Device.sync`) after opening it or losing records.
10. **No input device stays open while another console shows.** evdev would deliver what is typed there, passwords included.
11. **A golden that differs** leaves the new picture in `out/golden`. Look at it, and copy it to `docs/golden` only if the change was meant.
12. **A node draws only inside its own rect**, and the same way whatever part is asked for. New widget state that changes pixels must call `touch`.
13. **The hardware test never writes to a disk.** Open block devices read-only.
14. After a change to `apps/hwtest`, run `python3 tools/qemu.py hwtest`, and after one to `tools/iso.py`, build the ISO and run its `test`.
15. **A glide's value is fixed by `show`**, not by `paint`, so that all parts of a frame agree. Without a time, everything jumps: goldens and headless runs rely on it.
16. The panel's coordinates exist only in `Scanout.present` and `Decoder.flush`. Everything else is upright.
17. **A list or scroll area has two offsets**: `at` is what is on screen, and what a tap means; `goal` is where it is going. `step_roll` brings one to the other; under a finger, `scroll_to` sets both.
18. A made-up HID device in `tools/qemu.py` must report a lifting finger once more, without its tip. The kernel ignores one that just vanishes.
19. **`Node.rect` is where a node is, `Node.seen` the part in view.** Hits, damage and clips use `seen`; both are screen positions, already scrolled by `show`.
20. **`Event.Finger` comes before a finger's `Down`**, never before a mouse's. With the on-screen keyboard, focus changes on `Up`: the page moves when it opens or closes, and must not do so under a press.
21. **A press may end in `Cancel`** instead of `Up`: whatever drops a device or its records must send it. What repeats while held relies on it.
22. **A `Pop` node is a root of its own**, after the page's: walk up with `View.above`, never `parent` until 0. Whatever a pointer or Tab can reach starts at `top_of`.
23. **Every size in pixels goes through `Face.px`**, except what a program gave: `View.grow` has already scaled that. At 100 percent `px` changes nothing, so a forgotten one shows only at another scale: look at `zoom:4` as well. A new font size goes into `Fonts.load`.
24. **An input's text is drawn and measured with `Node.looks`**, never `text`: it may be a password. A character that some key types must be in every font: the "letters" test checks.
25. The strip over a held key (`Board.fan`) covers part of the page, outside `Board.at`. Whatever closes the keyboard must damage both.
26. **What is selected lies between `caret` and `anchor`.** Set both with `put_caret`, unless the selection should grow. `slid`, how far the text is shifted, belongs to `follow` alone.
27. `Event.Twice` comes before the second `Down` of a double click, never before a finger's. A press that selects doesn't scroll, and its `Up` presses nothing.
28. **`Node.lines` belongs to `Node.text`** and the width of an area: whatever changes either calls `wrap`. A caret where a long word breaks is in the later line, and `line_end` keeps out of it.
29. An area scrolls to its caret only when that moves (`Ui.seek`) or the area changes size. Otherwise the wheel couldn't leave it.
30. **An edit is noted by the `show` after it** (`note_edits`), from the text the program shows then. All edits go through `Ui.replace`; a caret moved by anything else sets `run` to `.None`.
31. **Only the next `show` carries out `Ui.select`**, on the text that is shown then. A program's state is pure, so `notes` leaves the wish in `State.go` for its loop.
32. An area scrolls to its current mark only when that changes or the area's size does, and never while it has the focus.
33. **While the panel is off there may be no flip**: `is_ready` is false. Whatever makes `Screen` lose the display calls `glow(.Full)` first, and what a crash leaves dim or off is the parent's to put right.
34. `Seat.stirred` means that a used device reported something, `Seat.down` counts keys and buttons. Input that arrives in the dark is dropped in `Screen.next`, until nothing is down.
35. **A program that uses skjar reads no file of skjar.** What it needs goes into the code, like the fonts.
