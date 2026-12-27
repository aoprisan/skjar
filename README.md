# skjar

Fullscreen UIs drawn straight to a Linux display, in [Blood](https://blood-lang.org): no X11, no Wayland, no C.
A small, Linux-only sibling of [fbui](https://github.com/aoprisan/fbui).

![The counter app](docs/counter.png)

**Status: Phase 0.** Everything above the device works headless. There is no DRM, fbdev or evdev backend yet, so nothing reaches a real screen. See `PLAN.md`.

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
blood build crashcheck.main -o out/crashcheck && ./out/crashcheck   # console survives a crash
```

Run from the repository root: fonts load from `skjar/fonts/`. Needs Blood 0.0.25 and Clang 16+.

MIT OR Apache-2.0. The Inter fonts are under the SIL Open Font License (`skjar/fonts/Inter-LICENSE.txt`).
