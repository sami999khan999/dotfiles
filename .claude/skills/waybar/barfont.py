#!/usr/bin/env python3
# barfont.py — the Modern bar's icon font (needs fontTools: uv run --with fonttools .claude/skills/waybar/barfont.py)
# waybar's icons are text, one Nerd Font glyph each. This takes Lucide's own font (the npm package lucide.py uses)
# and keeps only the icons that stand for those glyphs, each at the glyph's code point: named first in the bar's
# font-family (styles/modern/waybar.css), it turns every icon Lucide with nothing else changed, and a glyph it
# lacks still comes from the Nerd Font. Which icon a glyph is: the panels' icons.json, then icons/bar.json, whose
# entries win (the bar's CPU chip is a glyph the panels use for memory). Run it after changing either.
# An icon is 16 px wide at the bar's 13 px text, centred on the height of its digits.
import io, json, os, tarfile, urllib.request

from fontTools.fontBuilder import FontBuilder
from fontTools.ttLib import TTFont
from fontTools.pens.recordingPen import DecomposingRecordingPen
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.ttGlyphPen import TTGlyphPen

VERSION = "1.96.0"   # as lucide.py's
URL = f"https://registry.npmjs.org/lucide-static/-/lucide-static-{VERSION}.tgz"
REPO = os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "..")
STYLE = os.path.join(REPO, "config/themes/styles/modern")
OUT = os.path.join(REPO, "local/share/fonts/ModernBarIcons.ttf")   # linked into ~/.local/share/fonts by install.sh
NAME = "Modern Bar Icons"
EM, SIZE, BELOW = 1300, 1600, 300   # 100 units a pixel at 13 px: 16 px icons, 3 px of them under the baseline


def main():
    names = json.load(open(f"{STYLE}/icons.json")) | json.load(open(f"{STYLE}/icons/bar.json"))
    with urllib.request.urlopen(URL, timeout=60) as r:
        tar = tarfile.open(fileobj=io.BytesIO(r.read()))
    get = lambda path: tar.extractfile(f"package/{path}").read()
    points = json.loads(get("font/codepoints.json"))
    missing = sorted({n for n in names.values() if n not in points})
    if missing:
        raise SystemExit("barfont.py: Lucide has no " + ", ".join(missing))
    lucide = TTFont(io.BytesIO(get("font/lucide.ttf")))
    shapes, where = lucide.getGlyphSet(), lucide.getBestCmap()
    k, low = SIZE / lucide["head"].unitsPerEm, lucide["hhea"].descent   # an icon goes from the descent up, one em high
    glyphs = {".notdef": TTGlyphPen(None).glyph()}
    for name in sorted(set(names.values())):
        pen, flat = TTGlyphPen(None), DecomposingRecordingPen(shapes)
        shapes[where[points[name]]].draw(flat)
        flat.replay(TransformPen(pen, (k, 0, 0, k, 0, -low * k - BELOW)))
        glyphs[name] = pen.glyph()
    font = FontBuilder(EM, isTTF=True)
    font.setupGlyphOrder(list(glyphs))
    font.setupCharacterMap({int(code, 16): name for code, name in names.items()})
    font.setupGlyf(glyphs)
    font.setupHorizontalMetrics({g: (SIZE, getattr(shape, "xMin", 0)) for g, shape in glyphs.items()})
    font.setupHorizontalHeader(ascent=SIZE - BELOW, descent=-BELOW)
    font.setupNameTable({"familyName": NAME, "styleName": "Regular", "uniqueFontIdentifier": NAME, "fullName": NAME,
                         "psName": NAME.replace(" ", ""), "licenseDescription": "Icons from Lucide (lucide.dev), ISC License"})
    font.setupOS2(sTypoAscender=SIZE - BELOW, sTypoDescender=-BELOW, sTypoLineGap=0, usWinAscent=SIZE - BELOW, usWinDescent=BELOW)
    font.setupPost()
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    font.save(OUT)
    print(f"{OUT}: {len(names)} glyphs, {os.path.getsize(OUT) / 1024:.0f} KB")


if __name__ == "__main__":
    main()
