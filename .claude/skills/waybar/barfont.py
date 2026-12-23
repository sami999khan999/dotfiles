#!/usr/bin/env python3
# barfont.py — the Modern bar's icon font (needs fontTools: uv run --with fonttools .claude/skills/waybar/barfont.py)
# waybar's icons are text, one Nerd Font glyph each. This takes Phosphor's fonts (npm) and keeps only the icons that
# stand for those glyphs, each at the glyph's code point: named first in the font-family (styles/modern/waybar.css,
# and gtk.css for a glyph inside a panel's text), it turns every icon with nothing else changed, and a glyph it lacks
# still comes from the Nerd Font. Which icon a glyph is: the panels' icons.json, then icons/bar.json, whose entries win
# (the bar's CPU chip is a glyph the panels use for memory). Icons are solid ("cpu-fill"), as thin outlines are faint at 16 px; symbols
# made of lines are bold ("power-bold"). Run it after changing either.
# An icon is 16 px wide at the bar's 13 px text, centred on the height of its digits.
import io, json, os, tarfile, urllib.request

from fontTools.fontBuilder import FontBuilder
from fontTools.ttLib import TTFont
from fontTools.pens.recordingPen import DecomposingRecordingPen
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.ttGlyphPen import TTGlyphPen

URL = "https://registry.npmjs.org/@phosphor-icons/web/-/web-2.1.2.tgz"
REPO = os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "..")
OUT = os.path.join(REPO, "local/share/fonts/ModernBarIcons.ttf")   # linked into ~/.local/share/fonts by install.sh
NAME = "Modern Bar Icons"
EM, SIZE, BELOW = 1300, 1600, 300   # 100 units a pixel at 13 px: 16 px icons, 3 px of them under the baseline


def main():
    style = f"{REPO}/config/themes/styles/modern"
    names = json.load(open(f"{style}/icons.json")) | json.load(open(f"{style}/icons/bar.json"))
    with urllib.request.urlopen(URL, timeout=60) as r:
        tar = tarfile.open(fileobj=io.BytesIO(r.read()))
    get = lambda path: tar.extractfile(f"package/src/{path}").read()
    glyphs = {".notdef": TTGlyphPen(None).glyph()}
    for style in ("fill", "bold"):
        font = TTFont(io.BytesIO(get(f"{style}/Phosphor-{style.capitalize()}.ttf")))
        shapes, where = font.getGlyphSet(), font.getBestCmap()
        points = {n.strip().removesuffix(f"-{style}"): i["properties"]["code"]   # an icon may have two names
                  for i in json.loads(get(f"{style}/selection.json"))["icons"] for n in i["properties"]["name"].split(",")}
        k, low = SIZE / font["head"].unitsPerEm, font["hhea"].descent   # an icon goes from the descent up, one em high
        for name in sorted({n for n in names.values() if n.endswith(f"-{style}")}):
            icon = name.removesuffix(f"-{style}")
            if icon not in points:
                raise SystemExit(f"barfont.py: Phosphor has no {name}")
            pen, flat = TTGlyphPen(None), DecomposingRecordingPen(shapes)
            shapes[where[points[icon]]].draw(flat)
            flat.replay(TransformPen(pen, (k, 0, 0, k, 0, -low * k - BELOW)))
            glyphs[name] = pen.glyph()
    font = FontBuilder(EM, isTTF=True)
    font.setupGlyphOrder(list(glyphs))
    font.setupCharacterMap({int(code, 16): name for code, name in names.items()})
    font.setupGlyf(glyphs)
    font.setupHorizontalMetrics({g: (SIZE, getattr(shape, "xMin", 0)) for g, shape in glyphs.items()})
    font.setupHorizontalHeader(ascent=SIZE - BELOW, descent=-BELOW)
    font.setupNameTable({"familyName": NAME, "styleName": "Regular", "uniqueFontIdentifier": NAME, "fullName": NAME,
                         "psName": NAME.replace(" ", ""), "licenseDescription": "Icons from Phosphor (phosphoricons.com), MIT License"})
    font.setupOS2(sTypoAscender=SIZE - BELOW, sTypoDescender=-BELOW, sTypoLineGap=0, usWinAscent=SIZE - BELOW, usWinDescent=BELOW)
    font.setupPost()
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    font.save(OUT)
    print(f"{OUT}: {len(names)} glyphs, {os.path.getsize(OUT) / 1024:.0f} KB")


if __name__ == "__main__":
    main()
