# skjar

Fullscreen UIs drawn straight to a Linux display, in [Blood](https://blood-lang.org): no X11, no Wayland, no C.
A small, Linux-only sibling of [fbui](https://github.com/aoprisan/fbui).

![Every widget](docs/widgets.png)

**Status: Phase 21.** Ten widgets: label, button, toggle, progress bar, slider, scrolling list, text input (also for passwords), [text box](docs/notes.png) for several lines, checkbox group and drop-down. [Dialogs](docs/dialog.png) and notices show on top of them. Text comes in three sizes, and all of it [scales](docs/large.png) from 75 to 300 percent. In QEMU they run on a DRM display by mouse, touch and keyboard. The UI switches consoles, dims and switches off a screen that nobody uses, and gives the text console back after a crash. A first real use, a bootable hardware test, runs in QEMU too. It has not run on real hardware yet. See `PLAN.md`.

```blood
fn draw(s: State, mut v: skjar.View<Msg>) {
    v.col("root", skjar.Box { pad: 24, gap: 14 }) { mut v =>
        v.label("n", "Clicked ${s.n} times")
        v.button("inc", "More", .Inc)
    }
}
```

## Use it in your project

**A preview:** tested headless with Blood 0.0.30 and in QEMU with 0.0.25, never on real hardware. Names may still change.

```sh
blood new myapp && cd myapp
blood pkg add github:aoprisan/skjar@v0.1.1 --path=skjar --allow-ffi --caps=.Clock --caps=.Env --caps=.Fs --caps=.Process
```

Then add `ffi: Ffi {}` to your `package.blood`, copy [`apps/hello/main.blood`](apps/hello/main.blood) over your `main.blood`, and change `namespace hello` to `namespace myapp`. `blood build myapp.main -o app` makes one file that needs no others: the fonts are inside. Run it as root on a text console, and keep SSH open the first time. Escape ends it.

How such a program works:

1. `main` starts the program again by `skjar.guard`. The first process only waits, and gives the console back if the second one crashes.
2. The second opens the console and a `Screen`, makes a `Ui`, and loops: draw the page into a `View`, `Ui.show` it, `Screen.show` what changed, then `Screen.next` for the events.
3. `Ui.event` turns an event into your own message, or into nothing. Your `update` changes the state.

Every widget is in [`apps/widgets/main.blood`](apps/widgets/main.blood), and [`apps/notes`](apps/notes) is a whole program. `blood map --sig 'skjar.*'` lists what there is, with `blood show --docs` for one of them. To see a page without a display, call `Ui.show` alone and save `u.surface`, as `counter` does.

`--allow-ffi` lets skjar call the C library, which means trusting it as much as your own code: it maps the display's memory and copies pixels there. The bounds are checked in [`skjar/scanout.blood`](skjar/scanout.blood), the only file that does so.

## Work on skjar itself

```sh
blood pkg fetch
blood check --all-errors && blood test && blood lint
mkdir -p out
blood build hello.main -o out/hello                                  # the smallest program, for a display only
blood build counter.main -o out/counter && ./out/counter            # writes counter.png
blood build widgets.main -o out/widgets && ./out/widgets            # writes widgets.png, every widget
blood build notes.main -o out/notes && ./out/notes                  # writes notes.png; an editor for short notes
blood build outputs.main -o out/outputs && ./out/outputs            # lists displays, changes nothing
blood build crashcheck.main -o out/crashcheck && ./out/crashcheck   # console survives a crash
```

On a text console, as root (or in the `video` and `input` groups, which is untested), `./out/counter --screen`, `./out/widgets --screen` or `./out/notes --screen` runs on the display. Escape ends it, and so do 60 seconds without input. A toggle or progress bar glides to its new value. Without a DRM card, `/dev/fb0` is used. For a panel mounted sideways, `./out/counter --screen /dev/dri/card0 /dev/tty 60 90` turns the picture clockwise by 90 degrees; without a number, the kernel says how the panel is mounted. On a small display with many pixels everything is drawn larger: `./out/outputs` says how much. Ctrl-plus and Ctrl-minus change it, Ctrl-0 goes back, and one more argument, such as `./out/widgets --screen /dev/dri/card0 /dev/tty 60 150`, sets it. What doesn't fit on the screen scrolls. A finger on a text input opens an [on-screen keyboard](docs/keyboard.png) (US layout). [Holding a letter](docs/golden/letters.png) offers its relatives, such as `ă` and `â`; on a real keyboard AltGr with a, q, i, s and t types `ă â î ș ț`. In a text input, Shift with the arrows, a dragged mouse or a double click selects, and Ctrl with A, X, C and V works as usual. Ctrl-Z takes edits back, and Ctrl-Y or Ctrl-Shift-Z does them again. A finger that rests on it selects a word and brings [keys to edit it](docs/golden/edits.png). Touchpads work, too: tap to click, two fingers to scroll. `notes` keeps what you write as text files in `$HOME/notes`, or in the folder after `--folder`, as in `./out/notes --folder /mnt/usb --screen`. It [opens, renames and deletes](docs/notes-open.png) them, and asks before anything unsaved is lost. Ctrl-S saves, and Ctrl-F [finds a word](docs/notes-find.png), with or without its accents. After a crash or a power cut, what you had typed [comes back](docs/notes-back.png) at the next start, except for the last seconds. With 0 as the number of seconds, as in `./out/notes --screen /dev/dri/card0 /dev/tty 0`, a program runs until Escape. Then the screen gets dim after two minutes without input and goes off after five, and any key or touch brings it back. `SKJAR_DIM=30 SKJAR_OFF=90` before the command sets other times in seconds, 0 for never. Keep SSH open the first time: the keyboard belongs to the UI while it runs.

## The hardware test

![Hardware test](docs/hwtest.png)

```sh
blood build hwtest.main -o out/hwtest
python3 tools/iso.py            # writes out/hwtest.iso; its header lists what it needs
python3 tools/iso.py test       # boots it in QEMU, by BIOS and by UEFI
```

Write `out/hwtest.iso` to a USB stick with `dd` (this erases the stick) and boot from it, by BIOS or UEFI, with Secure Boot off. It tests processor, memory, disks, display, pointer and keyboard. It reads disks but never writes to them. Root shells without a password wait on Alt-F2 and Alt-F3. On a running system, `./out/hwtest --screen` does the same on a text console.

## Checks

`python3 tools/qemu.py` checks all that in QEMU, without touching your display. Its header lists what it needs.

Run from the repository root: fonts load from `skjar/fonts/`. Needs Blood 0.0.30 and Clang 16+ (18+ on arm64).

MIT OR Apache-2.0. The Inter fonts are under the SIL Open Font License (`skjar/fonts/Inter-LICENSE.txt`).
