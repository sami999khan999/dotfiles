#!/usr/bin/env python3
# barfont.py — the Modern style's icon fonts (run: uv run --with fonttools --with skia-pathops .claude/skills/waybar/barfont.py)
# waybar's icons are text, one Nerd Font glyph each. This puts the panels' icons (icons.json and icons/bar.json, whose
# entries win, made by .claude/skills/gtk-panel/solar.py) at those glyphs' code points: named first in the font-family,
# a font turns every icon with nothing else changed, and a glyph it lacks still comes from the Nerd Font. Three fonts:
#   Modern Bar Icons Soft   the bar's: two shades, as in the panels. A colour font (COLR v1) whose shades are the text's
#                           own colour, whole and half see-through, so a chip's CSS colour still decides
#   Modern Bar Icons        a glyph inside a panel's text: Solar's one-shade "Bold" (GTK 4 draws a colour font's glyphs
#                           in one colour, whatever the text's is)
#   Modern Bar Logos        the workspace buttons': the apps' own logos, in their colours (icons/logos.json: glyph → an
#                           Iconify set and icon). By glyph, not by workspace, so a logo follows when they're reordered
# Run it after changing any of these files. An icon is 16 px wide at 13 px text, centred on the height of its digits.
import json, os, re, sys, urllib.request

import pathops
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.cu2quPen import Cu2QuPen
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.svgLib.path import SVGPath
from fontTools.ttLib.tables import otTables as ot

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "gtk-panel"))
import solar

OUT = os.path.join(HERE, "..", "..", "..", "local/share/fonts")   # linked into ~/.local/share/fonts by install.sh
EM, SIZE, BELOW = 1300, 1600, 300   # 100 units a pixel at 13 px: 16 px icons, 3 px of them under the baseline
LOGOS = {"logos": "1.2.21", "material-icon-theme": "1.2.78", "fluent-emoji-flat": "1.2.6"}   # Iconify's sets, pinned
SHAPE = re.compile(r"<(?:path|circle|ellipse|rect)\b[^>]*>")


def layers(svg):
    """[(opacity, a shape's own SVG)], in drawing order. A shape is as see-through as itself and the <g> it's in."""
    found, group = [], [1.0]
    for tag in re.findall(r"<[^>]+>", svg):
        faint = float((re.search(r'(?<![-\w])opacity="([^"]+)"', tag) or [0, 1])[1])
        if tag.startswith("<g"):
            group.append(group[-1] * faint)
        elif tag == "</g>":
            group.pop()
        elif SHAPE.match(tag):
            found.append((group[-1] * faint, tag))
    return found


def path_of(tag):
    path = pathops.Path(fillType=pathops.FillType.EVEN_ODD if "evenodd" in tag else pathops.FillType.WINDING)
    SVGPath.fromstring(f'<svg xmlns="http://www.w3.org/2000/svg">{tag.rstrip("/>")}/></svg>').draw(path.getPen())
    path.simplify(fix_winding=True)
    return path


def outline(tags, side):
    """The shapes as one TrueType glyph: SVG's even-odd holes made into a font's (by direction)."""
    whole = pathops.Path()
    for tag in tags:
        whole = pathops.op(whole, path_of(tag), pathops.PathOp.UNION)
    k, pen = SIZE / side, TTGlyphPen(None)
    whole.draw(TransformPen(Cu2QuPen(pen, 1.0, reverse_direction=False), (k, 0, 0, -k, 0, SIZE - BELOW)))
    return pen.glyph()


def art(name, data, kind):
    """(an icon's SVG, the side of its box)."""
    if name.endswith(solar.PHOSPHOR):
        return open(f"{solar.STYLE}/icons/{name}-symbolic.svg").read(), 256
    return solar.body(data, name, kind) or solar.body(data, name), 24


def make(family, codes, data, kind, shaded):
    glyphs, colour = {".notdef": TTGlyphPen(None).glyph()}, {}
    for name in sorted(set(codes.values())):
        svg, side = art(name, data, kind)
        parts = layers(svg)
        glyphs[name] = outline([tag for _o, tag in parts], side)
        if not shaded:
            continue
        paints = []
        for i, (opacity, tag) in enumerate(parts):
            glyphs[f"{name}.{i}"] = outline([tag], side)
            paints.append({"Format": ot.PaintFormat.PaintGlyph, "Glyph": f"{name}.{i}",
                           "Paint": {"Format": ot.PaintFormat.PaintSolid, "PaletteIndex": 0xFFFF, "Alpha": opacity}})   # 0xFFFF: the text's colour
        colour[name] = stack(paints)
    save(family, codes, glyphs, colour, [(0, 0, 0, 1)])


def stack(paints):
    return {"Format": ot.PaintFormat.PaintColrLayers, "Layers": paints} if len(paints) > 1 else paints[0]


def logo(name):
    """[(#rrggbb, its shape)] of an app's logo, in drawing order. Flat colours only: a gradient (a shine) is left out."""
    kind, icon = name.split(":")
    with urllib.request.urlopen(f"https://cdn.jsdelivr.net/npm/@iconify-json/{kind}@{LOGOS[kind]}/icons.json", timeout=60) as r:
        svg = json.load(r)["icons"][icon]["body"]
    ids = {m[1]: m[0] for m in re.finditer(r'<path id="([^"]+)"[^>]*>', svg)}
    masks = {m[1]: path_of(ids[m[2]]) for m in re.finditer(r'<mask id="([^"]+)"[^>]*><use href="#([^"]+)"/></mask>', svg)}
    parts = []
    for tag in SHAPE.findall(re.sub(r"<defs>.*?</defs>", "", svg)):
        fill = (re.search(r'\bfill="([^"]+)"', tag) or [0, "#000"])[1]
        if fill.startswith("url"):
            continue
        path, mask = path_of(tag), re.search(r'mask="url\(#([^)]+)\)"', tag)
        if mask:
            path = pathops.op(path, masks[mask[1]], pathops.PathOp.INTERSECTION)
        parts.append(("#" + "".join(c * 2 for c in fill[1:]) if len(fill) == 4 else fill, path))
    return parts


def make_logos(family, codes):
    glyphs, colour, palette = {".notdef": TTGlyphPen(None).glyph()}, {}, []
    for name in sorted(set(codes.values())):
        parts, paints = logo(name), []
        boxes = [path.bounds for _c, path in parts]
        x0, y0, x1, y1 = (f(b[i] for b in boxes) for i, f in enumerate((min, min, max, max)))
        k = SIZE * .94 / max(x1 - x0, y1 - y0)   # each as big as the next, whatever room its own box leaves
        place = (k, 0, 0, -k, SIZE / 2 - k * (x0 + x1) / 2, SIZE / 2 - BELOW + k * (y0 + y1) / 2)
        name = name.replace(":", ".")
        whole = pathops.Path()
        for i, (fill, path) in enumerate(parts):
            pen = TTGlyphPen(None)
            path.draw(TransformPen(Cu2QuPen(pen, 1.0), place))
            glyphs[f"{name}.{i}"] = pen.glyph()
            rgb = (*(int(fill[j:j + 2], 16) / 255 for j in (1, 3, 5)), 1)
            if rgb not in palette:
                palette.append(rgb)
            paints.append({"Format": ot.PaintFormat.PaintGlyph, "Glyph": f"{name}.{i}",
                           "Paint": {"Format": ot.PaintFormat.PaintSolid, "PaletteIndex": palette.index(rgb), "Alpha": 1}})
            whole = pathops.op(whole, path, pathops.PathOp.UNION)
        pen = TTGlyphPen(None)
        whole.draw(TransformPen(Cu2QuPen(pen, 1.0), place))
        glyphs[name], colour[name] = pen.glyph(), stack(paints)
    save(family, {code: name.replace(":", ".") for code, name in codes.items()}, glyphs, colour, palette)


def save(family, codes, glyphs, colour, palette):
    font = FontBuilder(EM, isTTF=True)
    font.setupGlyphOrder(list(glyphs))
    font.setupCharacterMap({int(code, 16): name for code, name in codes.items()})
    font.setupGlyf(glyphs)
    font.setupHorizontalMetrics({g: (SIZE, getattr(shape, "xMin", 0)) for g, shape in glyphs.items()})
    font.setupHorizontalHeader(ascent=SIZE - BELOW, descent=-BELOW)
    font.setupNameTable({"familyName": family, "styleName": "Regular", "uniqueFontIdentifier": family, "fullName": family,
                         "psName": family.replace(" ", ""),
                         "licenseDescription": "Icons from Solar by 480 Design, CC BY 4.0; a few from Phosphor, MIT License; logos belong to their owners"})
    font.setupOS2(sTypoAscender=SIZE - BELOW, sTypoDescender=-BELOW, sTypoLineGap=0, usWinAscent=SIZE - BELOW, usWinDescent=BELOW)
    font.setupPost()
    if colour:
        font.setupCOLR(colour, version=1)
        font.setupCPAL([palette])
    out = os.path.join(OUT, family.replace(" ", "") + ".ttf")
    font.save(out)
    print(f"{os.path.basename(out)}: {len(codes)} glyphs, {os.path.getsize(out) / 1024:.0f} KB")


def main():
    panels = json.load(open(f"{solar.STYLE}/icons.json"))
    data, codes = solar.solar(), panels | json.load(open(f"{solar.STYLE}/icons/bar.json"))
    make("Modern Bar Icons", panels, data, "bold", False)
    make("Modern Bar Icons Soft", codes, data, "bold-duotone", True)
    make_logos("Modern Bar Logos", json.load(open(f"{solar.STYLE}/icons/logos.json")))


if __name__ == "__main__":
    main()
