#!/usr/bin/env python3
# phosphor.py — the Modern style's icons: makes config/themes/styles/modern/icons/ hold what icons.json names
# icons.json says which Phosphor icon (https://phosphoricons.com) a Nerd Font glyph stands for: panels keep naming
# icons by their glyph. "-fill" for most (thin outlines are faint at 16 px), "-bold" for symbols made of lines.
# To add one: name it there, run this, then .claude/skills/waybar/barfont.py (the same icons as a font, for glyphs
# inside a text and for the bar).
import glob, io, json, os, tarfile, urllib.request

URL = "https://registry.npmjs.org/@phosphor-icons/core/-/core-2.1.1.tgz"
STYLE = os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "..", "config/themes/styles/modern")


def main():
    names = set(json.load(open(f"{STYLE}/icons.json")).values())
    have = {os.path.basename(p).removesuffix("-symbolic.svg") for p in glob.glob(f"{STYLE}/icons/*-symbolic.svg")}
    for name in have - names:
        os.remove(f"{STYLE}/icons/{name}-symbolic.svg")
    if names <= have:
        return
    with urllib.request.urlopen(URL, timeout=60) as r:
        tar = tarfile.open(fileobj=io.BytesIO(r.read()))
    with open(f"{STYLE}/icons/LICENSE", "wb") as f:
        f.write(tar.extractfile("package/LICENSE").read())
    for name in sorted(names - have):
        try:
            svg = tar.extractfile(f"package/assets/{name.rsplit('-', 1)[-1]}/{name}.svg").read()
        except KeyError:
            print(f"phosphor.py: no icon '{name}'")
            continue
        with open(f"{STYLE}/icons/{name}-symbolic.svg", "wb") as f:
            f.write(svg)


if __name__ == "__main__":
    main()
