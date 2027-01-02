#!/usr/bin/env python3
# solar.py — the Modern style's icons: makes config/themes/styles/modern/icons/ hold what icons.json names
# icons.json says which Solar icon (https://icon-sets.iconify.design/solar, "Bold Duotone") a Nerd Font glyph stands
# for: panels keep naming icons by their glyph. Two shades of the text's own colour: the lighter part is half see-through,
# so an icon is grey, white or red with the text beside it. In the files each shape says which shade it is by a class GTK
# colours on its own (-gtk-icon-palette, gtk.css): "warning" the body, "success" what's drawn on it. The bar's own choices are in icons/bar.json.
# The carets, the magnifier, the empty square, the i and agentmux's Stop stay Phosphor's ("caret-down-bold"): a line reads better there; their
# files are kept.
# In a panel an icon has a colour of its own by what it is: hues.json (none for what does something, an arrow, a cross).
# To add one: name it there, run this, then .claude/skills/waybar/barfont.py (the same icons as fonts, for the bar and
# for a glyph inside a text).
import glob, json, os, re, urllib.request

URL = "https://cdn.jsdelivr.net/npm/@iconify-json/solar@1.2.18/icons.json"
STYLE = os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "..", "config/themes/styles/modern")
PHOSPHOR = ("-bold", "-fill")   # how a kept Phosphor icon's name ends
KEPT = {"pin"}   # drawn by hand on 16 px: Solar's leans, and was a smudge in a list. Its file is kept
FAINT = ".64"   # the lighter shade: Solar's .5 is dim at 16 px on a dark window
LINES = {"minus", "add", "close", "check", "arrow-up", "arrow-down", "arrow-left", "arrow-right"}   # one shade: half of a cross looks broken
# drawn here, as Solar has none: a terminal, its code-square with >_ in it (its "command" stood for one: that's the \u2318 key)
SQUARE = "M2 12C2 7.28595 2 4.92893 3.46447 3.46447C4.92893 2 7.28595 2 12 2C16.714 2 19.0711 2 20.5355 3.46447C22 4.92893 22 7.28595 22 12C22 16.714 22 19.0711 20.5355 20.5355C19.0711 22 16.714 22 12 22C7.28595 22 4.92893 22 3.46447 20.5355C2 19.0711 2 16.714 2 12Z"
PROMPT = ("M6.4 7.4A1 1 0 0 1 7.8 7.4L11.7 11.3A1 1 0 0 1 11.7 12.7L7.8 16.6A1 1 0 0 1 6.4 15.2L9.6 12L6.4 8.8A1 1 0 0 1 6.4 7.4Z",
          "M13 14.9H17A1 1 0 0 1 17 16.9H13A1 1 0 0 1 13 14.9Z")
OWN = {"terminal-square": {"bold-duotone": f'<path fill="#000" opacity="{FAINT}" d="{SQUARE}"/>' + "".join(f'<path fill="#000" d="{d}"/>' for d in PROMPT),
                           "bold": f'<path fill="#000" fill-rule="evenodd" d="{SQUARE}{"".join(PROMPT)}"/>'}}   # (one shade: the words cut out)
FRAME = "M6.5 3H17.5A4.5 4.5 0 0 1 22 7.5V16.5A4.5 4.5 0 0 1 17.5 21H6.5A4.5 4.5 0 0 1 2 16.5V7.5A4.5 4.5 0 0 1 6.5 3Z"
for side, hole in (("left", "M13.5 4.8H17.5A2.7 2.7 0 0 1 20.2 7.5V16.5A2.7 2.7 0 0 1 17.5 19.2H13.5Z"),   # the file beside the folders, and the folders
                   ("right", "M10.5 4.8H6.5A2.7 2.7 0 0 0 3.8 7.5V16.5A2.7 2.7 0 0 0 6.5 19.2H10.5Z")):
    OWN[f"part-{side}"] = dict.fromkeys(("bold-duotone", "bold"), f'<path fill="#000" fill-rule="evenodd" d="{FRAME}{hole}"/>')
ARCS = {"wifi-none": 0, "wifi-low": 1, "wifi-medium": 2, "wifi-high": 3}   # Solar draws a weak signal as a lone dot


def solar():
    with urllib.request.urlopen(URL, timeout=60) as r:
        return json.load(r)


def body(data, name, kind="bold-duotone"):
    """An icon's shapes, in a 24 x 24 box; None: Solar has no such icon."""
    if name in OWN:
        return OWN[name][kind]
    if name in ARCS:
        return wifi(body(data, "wi-fi"), ARCS[name])
    name = f"{name}-{kind}"
    while name in data["aliases"]:
        name = data["aliases"][name]["parent"]
    icon = data["icons"].get(name)
    return icon and icon["body"].replace("currentColor", "#000").replace(' opacity=".5"', "" if name.startswith(tuple(f"{x}-b" for x in LINES)) else f' opacity="{FAINT}"')


def wifi(full, arcs):
    """All three arcs, always: those past the signal's strength are faint."""
    start, end = full.index("<g"), full.index("</g>") + 4
    paths = full[start:end].split("<path")[1:]
    shades = "".join(f'<path{" fill=" + chr(34) + "#000" + chr(34)}{"" if i < arcs else " opacity=" + chr(34) + ".3" + chr(34)}{p.replace("</g>", "")}'
                     for i, p in enumerate(paths))
    return full[:start] + shades + full[end:]


def shades(svg):
    """Each shape with its shade as a class; an icon of one shade has none (it's the text's colour)."""
    if f'opacity="{FAINT}"' not in svg:
        return svg
    out, group = [], [""]
    for tag in re.findall(r"<[^>]+>", svg):
        faint = f'opacity="{FAINT}"' in tag
        if tag.startswith("<g"):
            group.append(group[-1] or ("warning" if faint else ""))
        elif tag == "</g>":
            group.pop()
        else:
            kind = group[-1] or ("warning" if faint else "success")
            tag = tag if "fill=" in tag else re.sub(r"^<(\w+)", r'<\1 fill="#000"', tag)
            out.append(re.sub(r"^<(\w+)", rf'<\1 class="{kind}"', tag.replace(f' opacity="{FAINT}"', "")))
    return "".join(sorted(out, key=lambda tag: 'class="success"' in tag))   # the body first: a whole colour would cover the rest


def names():
    return {*json.load(open(f"{STYLE}/icons.json")).values(), *json.load(open(f"{STYLE}/icons/bar.json")).values()}


def main():
    want, data = names(), solar()
    for path in glob.glob(f"{STYLE}/icons/*-symbolic.svg"):
        if os.path.basename(path).removesuffix("-symbolic.svg") not in want:
            os.remove(path)
    for name in sorted(want):
        out = f"{STYLE}/icons/{name}-symbolic.svg"
        shapes = None if name.endswith(PHOSPHOR) or name in KEPT else body(data, name)
        if shapes:
            with open(out, "w") as f:
                f.write(f'<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24">{shades(shapes)}</svg>\n')
        elif not os.path.exists(out):
            print(f"solar.py: no icon '{name}'")


if __name__ == "__main__":
    main()
