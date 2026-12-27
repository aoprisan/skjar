# skjar

Fullscreen UIs drawn straight to a Linux display, in [Blood](https://blood-lang.org): no X11, no Wayland, no C.
A small, Linux-only sibling of [fbui](https://github.com/aoprisan/fbui).

![The counter app](docs/counter.png)

**Status: Phase 1.** The counter runs on a DRM display in QEMU, and the text console survives a crash. It has not run on real hardware yet, and there is no input: the counter plays a script. See `PLAN.md`.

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
blood build outputs.main -o out/outputs && ./out/outputs            # lists displays, changes nothing
blood build crashcheck.main -o out/crashcheck && ./out/crashcheck   # console survives a crash
```

On a text console, as root or in the `video` group, `./out/counter --screen` draws on the display for about 12 seconds. The keyboard is off meanwhile, so keep SSH open the first time.

`python3 tools/qemu.py` checks all that in QEMU, without touching your display. Its header lists what it needs.

Run from the repository root: fonts load from `skjar/fonts/`. Needs Blood 0.0.25 and Clang 16+.

MIT OR Apache-2.0. The Inter fonts are under the SIL Open Font License (`skjar/fonts/Inter-LICENSE.txt`).
