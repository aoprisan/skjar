# skjar

Fullscreen UIs drawn straight to a Linux display, in [Blood](https://blood-lang.org): no X11, no Wayland, no C.
A small, Linux-only sibling of [fbui](https://github.com/aoprisan/fbui).

![Every widget](docs/widgets.png)

**Status: Phase 3.** Eight widgets: label, button, toggle, progress bar, slider, scrolling list, text input and checkbox group. In QEMU they run on a DRM display by mouse, touch and keyboard. The UI switches consoles and gives the text console back after a crash. It has not run on real hardware yet. See `PLAN.md`.

```blood
fn draw(s: State, mut v: skjar.View<Msg>) {
    v.col("root", skjar.Box { pad: 24, gap: 14 }) { mut v =>
        v.label("n", "Clicked ${s.n} times")
        v.button("inc", "More", .Inc)
    }
}
```

```sh
blood pkg lock
blood check --all-errors && blood test && blood lint
mkdir -p out
blood build counter.main -o out/counter && ./out/counter            # writes counter.png
blood build widgets.main -o out/widgets && ./out/widgets            # writes widgets.png, every widget
blood build outputs.main -o out/outputs && ./out/outputs            # lists displays, changes nothing
blood build crashcheck.main -o out/crashcheck && ./out/crashcheck   # console survives a crash
```

On a text console, as root (or in the `video` and `input` groups, which is untested), `./out/counter --screen` or `./out/widgets --screen` runs on the display. Escape ends it, and so do 60 seconds without input. Keep SSH open the first time: the keyboard belongs to the UI while it runs.

`python3 tools/qemu.py` checks all that in QEMU, without touching your display. Its header lists what it needs.

Run from the repository root: fonts load from `skjar/fonts/`. Needs Blood 0.0.25 and Clang 16+.

MIT OR Apache-2.0. The Inter fonts are under the SIL Open Font License (`skjar/fonts/Inter-LICENSE.txt`).
