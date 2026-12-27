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

## Phase 4: the hardware test. Done in QEMU, not yet on hardware

`apps/hwtest` tests processor, memory, disks, display, pointer and keyboard. `tools/iso.py` packs it into a bootable `out/hwtest.iso` of 34 MiB.

Four processes, so that one crash costs little. The first owns the console and starts the others; the UI draws; the backend tests and keeps the results; a keeper restarts the backend. UI and backend speak lines of text over a Unix socket, and the backend also writes its report to a file, which a restarted backend reads.

Ran in QEMU 8.2, in the `hwtest` lane of `tools/qemu.py`, on virtio-gpu:

- SIGKILL to the UI during a test: a new UI shows up, the backend is the same process, and the test goes on.
- SIGKILL to the backend during the memory test: a new one marks that test as crashed and goes on with the next. A backend that hangs shows as silence, in seconds.
- A disk with one unreadable sector is reported with its name and place; a good one beside it isn't.
- All pages work by mouse and keyboard. At the end the console is back and nothing is left running, also after SIGKILL to the first process.

`python3 tools/iso.py test` boots the ISO in QEMU by BIOS from a CD and by UEFI from a USB stick, on the firmware's own picture (`simpledrm`), without a graphics driver. A USB keyboard starts the tests, they find a SATA and an NVMe disk through drivers loaded at boot, a USB pointer plugged in later works, and Finish leads to power off.

The library gained:

- Devices plugged in while the UI runs work at once (`inotify` on `/dev/input`). One plugged in while another console shows is opened only after the return.
- A keyboard pulled out with Shift down no longer leaves Shift stuck.
- `Screen.follow` lets a program wait for one more descriptor in the same loop. `View.tile` is a button with a chosen size.

**Still to do: boot it on a real PC.** Touchscreens, touchpads, card readers and RAID controllers have their drivers on the ISO, but none was tried.

Limits:

- Secure Boot must be off: GRUB is unsigned.
- Memory: half of what is free, at most, and not the part the kernel uses. It is a quick check, no replacement for memtest86+.
- Disks: 256 samples of 1 MiB per disk, read only. It finds disks in a bad state, not every bad sector, and it can't tell wrong data from right.
- The processor test runs one core at a time, so it doesn't test heat or power supply.
- The ISO has no graphics drivers, so the display test covers one output, at the size the firmware chose.
- Not tested: network, sound, battery, sensors.

## Phase 5: fbdev, fast RGB565, turned panels, animation. Done headless and in QEMU, not yet on hardware

- **fbdev** (`fbdev.blood`). `Screen.open` takes `/dev/fb0` when the card it was given is missing or can't show anything, but not when it is busy or forbidden. A path such as `/dev/fb0` asks for it directly.
- **RGB565.** A 1080p frame takes 1.4 ms instead of 5.0, as long as XRGB. Best of 60 full frames into a memfd with the default `blood build`, on a 2.1 GHz Xeon in a cloud VM. The pixels are the same as before.
- **Turned panels** (`turn.blood`). `Screen.open(card, tty, .Some(.Right))`, or `counter --screen CARD TTY SECONDS 90`. Program, layout and cursor stay upright; touch positions turn along, mouse movement doesn't. A 1080p frame takes 3.7 ms.
- **Animation**, with springs from Blood's `motion`. Toggles and progress bars glide if `Ui.show` gets the time, and jump if not, so headless runs and tests are as before. `Ui.is_moving` tells `Screen.next` to come back for the next frame. `counter` and `widgets` use it.

Headless: random boxes in all four orientations, both formats and with gaps beside the rows land where a pixel-by-pixel copy puts them, and nowhere else. Partial repaints in the middle of a glide equal full ones. A glide ends on exactly the picture a jump gives.

In QEMU 8.2, new lanes of `tools/qemu.py`:

- `old_card`: a guest without DRM, on `cirrusfb` at 1024x768 with 16 bits. The UI falls back to `/dev/fb0`, the screen is the dithered headless render, console switches work, and SIGKILL gives the console back.
- `turned`: 90 degrees through DRM, then 180 through virtio-gpu's fbdev emulation, by touch.
- `keys`: a toggle is seen on its way, and the four idle seconds after it still have no wake-up.

Limits:

- fbdev has no vertical sync, so motion can tear. It keeps the mode it finds, and takes only true-colour XRGB8888 and RGB565, not BGR, 24 bits or a palette.
- DRM still always gets XRGB8888.
- Only toggles and progress bars move.

## Phase 6: long text, lists that roll, touchpads, panel orientation. Done headless and in QEMU, not yet on hardware

Not in the first plan; taken from the limits the phases before had listed.

- **Text.** `View.text` wraps at spaces, breaks words that are too long for a line, and pushes down what follows. A `label` without enough room ends in an ellipsis, and gives way to the buttons in its row. Layout now settles all widths before any height. `hwtest` uses it for its questions.
- **Lists** glide to where the wheel or a key sends them. Let go while moving, they roll on, and a press stops them without selecting. The scroll bar can be held, from up to 20 pixels off the edge. Without a time, all of it jumps.
- **Touchpads** with contact slots: one finger moves the pointer, faster when quick; a tap or a press clicks; two fingers scroll; with the pad pressed, a second finger drags.
- **Panel orientation.** Without a `turn`, `Screen.open` takes the kernel's `panel orientation` for the output, so `hwtest` and its ISO should turn, too (only the counter was tried). `video=eDP-1:panel_orientation=left_side_up` on the kernel's command line sets it by hand.

Headless: wrapped lines hold every character of any text, in order. Random events, now with scroll bars, throws and two fingers, still repaint in parts exactly as in full. Random touchpad records with broken clocks neither trap nor lose the pointer.

In QEMU 8.2:

- `tilted`: with the panel's left side up, the UI is turned the same way as the kernel's own console, and taps land.
- `touchpad`: a pad made by the guest's `uhid` and read by the kernel's `hid-multitouch` moves, taps, and rolls a list to its end.
- `widgets`: the scroll bar pulls the list to its start, by a tablet.

Limits:

- Speeds, the tap time and the scroll bar's width are guesses that no hand has tried.
- Touchpads have no right click, tap-and-drag, sideways scroll or palm rejection. Old ones without slots only click.
- Lines break at spaces only, so Chinese or Japanese breaks anywhere, and there is no hyphenation. Buttons and checks don't shorten their text.
- An fbdev doesn't tell its orientation; pass a `turn`.

## Phase 7: pages that scroll. Done headless and in QEMU, not yet on hardware

`View.scroll` is a column that scrolls when its children need more height than it has. Before, what didn't fit on the screen couldn't be reached.

- It moves by finger (rolling on when let go), scroll bar, wheel, two fingers on a touchpad, and by arrows, Page, Home and End when the focused widget has no use for them.
- How fast it rolls comes from the kernel's time stamps of the finger, no longer from frame to frame, so a flick that is over within one frame counts, too.
- A press on a button that turns into a drag scrolls and presses nothing. A slider keeps its drags.
- Tab scrolls the focused widget into view.
- Areas can be nested and hold lists. The wheel goes to the innermost one that can still move that way.
- The bar takes 12 pixels of width, and only while there is something to scroll.

`widgets`, and the main and question pages of `hwtest`, are such pages now.

Headless: random events on lists inside an area inside another one repaint in parts exactly as in full. Tab reaches every button of `hwtest` at 400x240. In QEMU 8.2, the new lane `small` scrolls the widgets at 640x360 by finger and Tab, compared with the headless render.

Limits:

- Only up and down. A row too wide for the screen is still cut off.
- A slider catches a swipe that starts on it.
- While an area scrolls, all of it is painted again each frame.

## Phase 8: on-screen keyboard. Done headless and in QEMU, not yet on hardware

A finger that taps an input opens a keyboard at the bottom of the screen. Before, a device with only a touchscreen had no way to type. Programs change nothing; `Ui.on_screen_keys = false` turns it off.

- US letters, and two pages of digits and signs: all of US ASCII, and `€ £ ° §`. Shift is for one letter, twice for all.
- The page is laid out in what the keyboard leaves, and its scroll areas bring the input into view. A page that doesn't scroll moves up as a whole.
- A mouse or touchpad doesn't open it (`Event.Finger` says that the next press is a finger's). A real keyboard goes on working next to it.
- A key types when the finger lifts, so sliding to the right one corrects a miss, and leaving the keyboard cancels. Keys touch, and the ends of short rows belong to the nearest key.
- Done closes it. So does a tap beside it, which still does what it would do otherwise, and Tab.
- With a finger, an input takes the focus when the finger lifts, no longer at the press. Otherwise the page would move under the press.

Headless: every key is found at each of its corners on four screen sizes and all of US ASCII can be typed; random events with the keyboard open repaint in parts exactly as in full. In QEMU 8.2, the new lane `typing` types on it at 640x360, compared with the headless render.

Limits:

- US layout only. Phase 12 adds letters of other languages.
- It opens for a finger even if a real keyboard is connected.
- It comes and goes at once, without a glide.

## Phase 9: two thumbs, and a delete key that repeats. Done headless and in QEMU, not yet on hardware

- When a finger comes down on the on-screen keyboard while another is still on it, the first one's key is typed at once. So thumbs that overlap lose no letter and swap none. Shift held by one thumb capitalises what the other types.
- Delete repeats after 0.4 s, up to 20 times a second. Other keys don't repeat.
- The second finger has events of its own (`Also`, `AlsoMove`, `AlsoUp`), which only the keyboard uses. Everywhere else it is still ignored.
- The kernel says nothing while a finger rests, so `Screen.next` sends `Held` every 50 ms. It doesn't count as input: a program that ends without input still does.
- `Cancel` ends all presses when a device is pulled out, records are lost, or another console shows. Before, a press could stay stuck; now it could also have gone on deleting.

Headless: overlapping thumbs, holding, sliding off and lost devices, and random events of all these kinds. In QEMU 8.2, the lane `typing` overlaps two fingers over four keys, and holds delete.

Limits:

- A third finger is ignored.
- Programs that call `Screen.wait` instead of `Screen.next` get no `Held`, so delete doesn't repeat there.
- With slow frames delete repeats once per frame.

## Phase 10: pop-ups. Done headless and in QEMU, not yet on hardware

Nothing could be drawn on top of a page before.

- `View.choice` shows one of several items and opens the list of all; `View.menu` does the same for commands. The `Ui` keeps whether it is open, so a program needs no more code than for a list. It opens below its line, or above if there is more room. With keys, nothing is chosen before Enter.
- `View.dialog` is a box in the middle of a dimmed page, declared for as long as it is open. Nothing below it can be tapped, scrolled or reached by Tab. Focus and caret go back to where they were. Dialogs can open further ones, and hold any widget. Too tall ones scroll.
- `View.notice` is a short text at the bottom. It goes after about five seconds, or when tapped. Several stack up.
- Escape closes the topmost pop-up. A program that ends on Escape must ask `Ui.wants_escape` first. So does a tap beside it; with the on-screen keyboard open, the first such tap closes only that.
- Dialogs and notices are declared after the root node, not inside it. An assertion says so.

`widgets` has a drop-down, and asks before it resets everything.

Headless: random events, with dialogs and notices that come and go, repaint in parts exactly as in full. In QEMU 8.2, the new lane `popups` uses all three at 640x480 by finger and keys, compared with the headless render.

Limits:

- Pop-ups come and go at once, without a fade.
- While a notice shows, the program wakes up for every frame, though nothing is painted.
- Without a time in `show`, as in `hwtest`, a notice stays until it is tapped or no longer declared.
- A menu's items are plain lines: no icons, no submenus, none greyed out.

## Phase 11: text sizes and scaling. Done headless and in QEMU, not yet on hardware

All text was 16 pixels high before, which is tiny on a display with many pixels.

- `label` and `text` take a size: `.Small` (12), `.Body` (16, as before) or `.Title` (24).
- `Ui.set_scale` draws everything larger or smaller: 75, 100, 125, 150, 175, 200, 250 or 300 percent. It covers the library's own sizes, those a program gives, how far a finger may slip, the on-screen keyboard, and the mouse cursor and its speed. Programs go on giving sizes as for 100 percent, where not one pixel changed.
- Text isn't stretched. There are eleven fonts, and at each step the body text has one of exactly its size. The new ones, 28 to 72, were made like the four from fbui, with its `make_bitmap_font` from its `Inter-Regular.ttf`. The same run gives those four again byte for byte.
- `Screen.scale` says what suits the display, from its pixels and the millimetres it reports: 100 at 110 dots an inch. A program always keeps room for 800x480. Televisions, and displays that report nothing or nonsense, go by their pixels: 200 percent for 4K. `outputs` prints it.
- Ctrl-plus, Ctrl-minus and Ctrl-0 (`Event.Zoom`) change it while a program runs. Programs do nothing for that. Headless, the word is `zoom:STEPS`.

Headless: at every step each widget is in proportion and takes its taps, and the on-screen keyboard types; random events at random scales, some changed on the way, repaint in parts exactly as in full. In QEMU 8.2, the new lane `dense` gives a 1280x800 display an EDID that says 150x90 mm: the widgets come up at 150 percent, and the keys change that, compared with the headless render.

Limits:

- `.Small` and `.Title` take the nearest smaller font where there is none of just their size, such as 28 for 30.
- The guess about televisions is a guess: nobody has looked at one.
- The change isn't kept: a program starts with the display's scale again.
- For `/dev/fb0` the reported size is used, too, but no driver in QEMU reports one.

## Phase 12: letters of other languages. Done headless and in QEMU, not yet on hardware

The fonts had Latin-1 only, so not even `ă ș ț`, and no keyboard typed anything beyond US ASCII and four signs.

- All eleven fonts have Latin Extended-A and `Ș ș Ț ț` now: Romanian, Polish, Czech, Hungarian, Turkish and more. Made with fbui's `make_bitmap_font` and its `--extra`; the glyphs that were there are the same byte for byte. Together they are 1.2 MB instead of 0.7.
- Holding a letter of the on-screen keyboard for 0.4 s opens a strip of its relatives above it. The finger slides to one and lifts. Back on the key it is the plain letter, and elsewhere nothing. Quotes, `-`, `.`, `!` and `?` have relatives, too.
- On a real keyboard AltGr with a, q, i, s, t types `ă â î ș ț`, and with e `€`, as on a Romanian programmer's keyboard. Before, AltGr typed nothing.
- Headless, `hold:X,Y` and `slide:X,Y` do the same.

Headless: random holding, sliding and second fingers, at several scales, repaint in parts exactly as in full. In QEMU 8.2, the lane `typing` holds a key, slides, and uses AltGr.

Limits:

- Other real layouts, such as QWERTZ or AZERTY, are still read as US.
- Greek, Cyrillic and right-to-left text are missing.
- Like delete, the strip needs `Screen.next`, which sends `Held`.

## Phase 13: password fields and hints. Done headless; hints and dots not looked at in QEMU

- `View.password` is an input that shows a dot for each character. The message has the text.
- `View.input` and `View.password` take a hint, shown dimly while the text is empty.

Limits:

- Nothing wipes the password from memory, and a program that logs its messages logs it. The on-screen keyboard lights the key that is pressed.
- There is no button to show the text.

## Phase 14: select, cut, copy and paste. Done headless and in QEMU, not yet on hardware

- Shift with Left, Right, Home and End selects in an input, a mouse drags over text, and a double click takes a word. Typing, Backspace, Delete and paste replace what is selected.
- Ctrl with A, X, C and V, and Ctrl with Left and Right for whole words. Ctrl with letters did nothing before.
- A finger that rests on an input for 0.4 s selects the word there, and may slide on to select more. When it lifts, the keyboard shows a page with Cut, Copy, Paste, All, arrows that repeat, and Select, which makes them select.
- `Ui.clip` holds what was cut or copied. A program may read it or put text there. Pasted line breaks become spaces.
- A password can be replaced but not copied, and a double click takes all of it, so that its words don't show.
- Long text moves only when the caret would leave the box. Before, it moved with every step of the caret, so a dragged selection would have run away.
- `Seat` finds the double click, by the kernel's clock: 0.4 s and 4 pixels at most. `Ui` still has none.
- New headless words: `double:X,Y`, `select:KEY`, `all`, `cut`, `copy`, `paste`, `wordleft`, `wordright`.

Headless: the random test plays all of these, too, and parts repaint exactly as in full. In QEMU 8.2, the lane `typing` does it by finger and keyboard, and `widgets` by tablet and Ctrl.

Limits:

- The clipboard is the program's own, and gone when it ends.
- No undo. Phase 16 adds it.
- While the mouse button is down beyond an end of the box, text moves on only when the mouse does.
- The keys to edit come only by resting on the input: the other pages have no key for them.
- A press with a mouse on an input no longer scrolls the page around it. A finger's does.

## Phase 15: a text box with several lines. Done headless and in QEMU, not yet on hardware

- `View.area` holds text of several lines. They wrap at spaces, and it scrolls by wheel, finger, bar and two fingers on a touchpad. Everything from Phase 14 works in it, too.
- Enter starts a new line, and Tab goes on to the next widget. Up, Down, Page Up and Page Down keep to their column. Home and End go to the ends of the line, and with Ctrl to those of the text.
- The on-screen keyboard has Enter for it, and Up and Down among the keys to edit.
- With `.Fill` as its height it gives way when the keyboard opens. One of a fixed height moves up, as far as the caret's line stays in view.
- Pasted text keeps its line breaks. In an input they still become spaces.
- `Font.wrap` adds up widths instead of measuring each line again for every letter. A test compares it with the slow way.
- `apps/notes` is a page to write on. It saves nothing until Phase 17.

Headless: the random test uses one half of the time, and a test of its own checks that the caret stays in view whatever is typed. In QEMU 8.2, the lane `writing` types by finger and keyboard, moves a line and scrolls. Mouse in a text box: headless only.

Limits:

- Every change wraps the whole text again, and sends all of it. Typing 2000 letters one by one took 0.8 ms each headless, drawing included; much longer texts weren't tried.
- Enter doesn't repeat while it is held.
- A tab can't be typed, and a pasted one becomes a space.
- No undo. Phase 16 adds it.

## Phase 16: undo and redo. Done headless and in QEMU, not yet on hardware

- Ctrl-Z takes the last edit back, and Ctrl-Y or Ctrl-Shift-Z does it again, in inputs and text boxes. The on-screen keyboard has Undo and Redo among its keys to edit.
- A word typed, or everything deleted in one go, counts as one edit. So does each new line, cut and paste. Moving the caret ends one.
- Undo also brings back what was selected.
- Each input has its own past, as the changed parts only: at most 500 edits, or about 1 MB. It is gone when the input leaves the tree.
- What counts is what the program shows after an edit. If it refuses an edit, there is nothing to undo; if it changes the text further, that is undone along with the edit.
- `skjar/undo.blood` has the past, without knowing about `Ui`.

Headless: after any edits, undoing all gives the first text, and redoing all the last one. In QEMU 8.2, `writing` does it by keyboard and `typing` by finger.

Limits:

- Text that a program changes by itself ends the past: that can't be undone.
- A password has no undo, so that no old one stays in memory for it.

## Phase 17: notes in files. Done headless and in QEMU, not yet on hardware

- `notes` has New, Open and Save instead of Clear. A note is `NAME.txt` in `$HOME/notes`, or in the folder after `--folder`.
- New, Open and Escape ask first if something isn't saved: save it, don't, or stay. While something isn't saved, the time limit without input doesn't end the program.
- Save asks before it replaces a file that another program wrote or changed. A file is written whole or not at all, and is on the disk when Save is done.
- If the display fails, unsaved text goes to a file `Unsaved 1` (or the next free number) in the same folder.
- `View.on_enter` says what Enter sends in an input. Until now it did nothing there.
- The app has three parts: `page.blood` is pure and returns a `Job` for whatever needs a file, `store.blood` does it, and `main.blood` has the loop. It prints what is typed only with `NOTES_LOG` set, as the tests do.

Headless: random taps never lose unsaved text without "Don't save", and the file always holds what the page calls saved. In QEMU 8.2, the lane `filing` saves, opens, declines to save, and meets a file that something else changed. The file for a failed display was tested on its own only, not with a display that fails.

Limits:

- A crash, a kill or a power cut loses what wasn't saved. Phase 18 adds drafts.
- Notes over 1 MB aren't opened. A letter typed into 200 kB took 12 ms headless.
- Tabs, line ends from Windows and letters that the font lacks don't show, but stay in the file.
- No subfolders, and no renaming or deleting. Phase 19 adds the last two.
- No Ctrl-S. Phase 18 adds it.

## Phase 18: Ctrl-S and drafts. Done headless and in QEMU, not yet on hardware

- `Event.Save` is Ctrl-S. Like Escape it is the program's: `Ui` does nothing with it. In `notes` it is the Save button, and in the dialog for the name it accepts that.
- While something isn't saved, `notes --screen` keeps a draft: one second after the last change, and every five seconds while typing goes on. It is dropped once the note is saved or given up.
- If the program ended without being asked to, the next start shows the text again, under its name. Save then asks only if the note's file was changed meanwhile.
- A draft is `.draft-N` in the notes' folder, for its owner only. Each running `notes` locks one of its own.
- If no draft can be written, the page says "Not saved, no draft", and it tries again every five seconds.
- It replaces the file `Unsaved 1` of Phase 17: when the display fails, the draft is written once more.
- `Screen.next` takes `within`, the longest it may wait, so that a program can do something at a given time.

Headless: when drafts are written and dropped, what comes back, and that two programs don't share one. In QEMU 8.2, the lane `drafts` kills the UI and gets the text back, then kills the whole machine and finds note and draft on its ext4 disk.

Limits:

- Up to five seconds of typing can be lost.
- The page waits while the disk writes. On a slow card that may be felt; not measured.
- Not tried on FAT, as on most USB sticks. It has no journal, so a power cut may do more harm there.
- An empty lock file, `..draft-1.lock`, stays in the folder.
- If several programs crashed at once, each start brings back one draft.
- Undo doesn't go back to before a crash.

## Phase 19: renaming and deleting notes. Done headless and in QEMU, not yet on hardware

- The Open dialog has Rename and Delete for the note picked in it. Afterwards it shows the list again.
- Rename begins with the old name, and Enter accepts the new one. It never replaces another note, and says so in the dialog. The open note goes on under its new name, with whatever isn't saved.
- Delete asks first. If the note is open, the page is empty then; changes that weren't saved stay as a new note.
- Of a link, only the link is renamed or deleted.

Headless: the random test renames and deletes, too, and still never loses unsaved text without "Don't save". In QEMU 8.2, the lane `filing` does both by touch and looks at the files.

Limits:

- A deleted note is gone: there is no trash.
- Another program that makes a note of the new name at the very moment of renaming would lose it.
- `notes` running twice doesn't tell the other one. Saving there makes the file anew under its old name.
- With no note picked, Rename, Delete and Open do nothing.

## Phase 20: search within a note. Done headless and in QEMU, not yet on hardware

- `View.marks` points out parts of a text box's text, and one of them stands out. The box scrolls to that one when it changes, unless the box has the focus: then the caret decides.
- `Ui.select` gives an input or text box the focus and selects a part of it in the next `show`. `Ui.selection` says what is selected. `Event.Find` is Ctrl-F, and the program's, like Ctrl-S.
- `notes` has a Find button. A bar with the word, "2 of 9", `<`, `>` and Close takes the place of the title. Enter goes to the next place, and after the last comes the first. Escape or Close goes back to the text, with the place selected.
- Capitals and accents don't matter: `scoala` finds `Școală`. The search starts at the caret, with the selected word if there is one.
- When the on-screen keyboard opens for another input of the page, a text box that fills the rest gives way, too. Before, the page moved up.
- The header's title and state are one above the other now, to make room for the button.

Headless: finding is compared with a second way of doing it on random texts, and the random test sets random marks and selections. In a note of 990 kB each step takes about 25 ms on the development machine, drawing included. In QEMU 8.2, the lane `searching` does it by keyboard and touch.

Limits:

- It finds, but doesn't replace. No whole words only, no "match case".
- Accents are left out for Latin letters up to U+021B. An accent written as a character of its own isn't, nor are Vietnamese letters. `ß` and `æ` match only themselves.
- One note at a time, not the whole folder.

## Phase 21: dim, off, and awake again. Done headless and in QEMU, not yet on hardware

- `rest.blood` says when: `Rest { dim_ns, off_ns }`, with 0 for never. `Rest.usual()` is dim after two minutes and off after five. `SKJAR_DIM` and `SKJAR_OFF` set other times, in seconds. `counter`, `widgets` and `notes` use it; it is an argument of `Patience.new`, without which nothing rests. The hardware test stays lit.
- Dim is a fifth of the backlight's brightness, through `/sys/class/backlight`. Without a backlight, or on a monitor with a cable, the picture is drawn with half of each value instead.
- Off is the connector's DPMS property, or `FBIOBLANK` on an fbdev. While it is off nothing is drawn, and the program sleeps until there is input.
- Any key, button, movement or touch wakes it. While it was dim, that input also does what it always does. While it was off, it does nothing else, until every finger and key is up: nobody presses a button they can't see.
- Input is now whatever a used device reports, also a key that means nothing here. Before, only what caused an event or moved the pointer kept a program going. A laptop's motion sensor doesn't count.
- Switching to another console, and ending, put the light back first. After a crash the parent does it.
- `Patience.extend` starts the limit anew and leaves the screen as it is. `Patience.wake` is for a program with something to show.

In QEMU 8.2: the lane `resting` has a backlight, made of the kernel's `ktz8866` driver on `i2c-stub`. It dims, goes off, wakes by touch and by key, switches consoles in the dark, and is killed in the dark. In four dark seconds the UI used no processor time and woke up not once. `dozing` has no backlight, and does the same on the fbdev that the kernel makes for a DRM card. On `old_card`, a real fbdev, only the picture afterwards is checked: neither QEMU nor the driver tells whether the screen is off. Not tried: a mouse or touchpad waking it, and a real panel.

Limits:

- A touch controller that sleeps with its panel can't wake it. Set `SKJAR_OFF=0` there.
- If several backlights exist, one is chosen by the kernel's order: firmware, platform, raw. It may belong to another panel.
- Many LCDs give no light at DPMS off, but some leave the backlight on. Then the screen is black, not dark.
- The programs still end after 60 seconds without input unless told otherwise, so by default they never rest: use 0 as the number of seconds.
- No lock: whoever touches the screen sees what was there.

## Phase 22: something others can use. Done headless and in QEMU, not yet on hardware

- `blood pkg add` works. Blood refuses `std.Unsafe` in a downloaded package, whatever the user approves ([#3764](https://github.com/anomalyco/blood/issues/3764) asks for a way). Calls into C may be approved, so `memcpy` from the C library now does the copying. The checks of the bounds are the same, and are still Blood's.
- Copying a full HD picture out became faster on the development machine: 0.6 ms instead of at least 1.4 in XRGB8888, 0.8 instead of 1.4 in RGB565, and 1.2 and 1.5 instead of 1.9 and 1.8 when turned.
- `Fonts.inter()` has the fonts inside the program, so it runs from any folder. They add about 360 kB, and unpacking takes less than 10 ms. `Fonts.load` still reads files, for other typefaces.
- `apps/hello` is the smallest program, to copy. The README says how to use skjar in a project.
- Every public function and type has a description.
- GitHub runs the checks, without QEMU, on every push.

Limits:

- When Blood changes its rules for downloaded packages, this may need another look.
- 64-bit Linux only. Built and run on x86-64 only.
- No promise yet that names stay.

## Known limits today

- `Ui.show` rebuilds a map of keys every frame. Fine for hundreds of nodes; measure before changing.
- ABI structs are for 64-bit Linux. Checked on x86-64 only.
