Paste this into Claude Code, in this folder:

> Read CLAUDE.md and PLAN.md. Run `blood pkg lock`, then `blood check --all-errors && blood test`, build both apps and run `out/crashcheck`, so we start from a known state.
>
> Then do Phase 1 only. Start with a program that opens the card and prints connectors, modes and CRTCs without changing anything, and show me its output from QEMU. Next add dumb buffers and SETCRTC, then page flips. Use fbui's `drm.rs` and `vt.rs` (github.com/aoprisan/fbui) as the reference for behaviour, not for structure.
>
> Write a script that boots a small Linux image in QEMU with virtio-gpu, runs the counter, takes a screenshot, kills the UI with SIGKILL and checks that the text console is back. Phase 1 is done when that script passes. Update PLAN.md with what ran and where, and stop there.
