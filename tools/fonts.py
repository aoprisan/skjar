#!/usr/bin/env python3
"""Writes skjar/inter.blood: the fonts of skjar/fonts, packed into code, so that a program needs no files.

    python3 tools/fonts.py            # from the repository root, after changing a font
    python3 tools/fonts.py check      # only says whether it is up to date
"""
import base64, glob, re, sys, zlib

OUT = "skjar/inter.blood"


def text():
    out = ['/// Made by `tools/fonts.py` from `skjar/fonts`: each file by zlib, then base64. Don\'t edit.',
           '/// Inter is under the SIL Open Font License, see `fonts/Inter-LICENSE.txt`.', 'namespace skjar', '']
    sizes = sorted(int(re.search(r"-(\d+)\.fbf", f).group(1)) for f in glob.glob("skjar/fonts/Inter-*.fbf"))
    for px in sizes:
        raw = open(f"skjar/fonts/Inter-{px}.fbf", "rb").read()
        # The level is part of the output, so a check on another machine needs the same zlib.
        out.append(f'priv const INTER_{px}: str = "{base64.b64encode(zlib.compress(raw, 9)).decode()}"')
    out += ['', '/// Each packed file, and how long it is unpacked.', 'fn inter_files() -> Vec<(str, u64)> {',
            '    [' + ", ".join(f"(INTER_{px}, {len(open(f'skjar/fonts/Inter-{px}.fbf', 'rb').read())})" for px in sizes) + ']', '}', '']
    return "\n".join(out)


def packed(source):
    return [zlib.decompress(base64.b64decode(s)) for s in re.findall(r'str = "([^"]+)"', source)]


if sys.argv[1:] == ["check"]:
    ok = packed(open(OUT).read()) == packed(text())
    print("up to date" if ok else f"{OUT} is out of date: run tools/fonts.py")
    sys.exit(not ok)
open(OUT, "w").write(text())
