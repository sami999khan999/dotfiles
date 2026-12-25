#!/usr/bin/env python3
# themelib.py — colour themes: what every program that draws with the desktop's colours asks.
#
# A theme is config/themes/<id>/theme.json: a name and one colour for each role Tokyo Night uses
# (config/themes/tokyo-night/theme.json is the reference: every file in this repo is written in its
# colours). The active theme's id is config/themes/active. recolor(text) swaps each Tokyo Night colour
# in text for the active theme's colour of the same role, so code only ever writes Tokyo Night hex:
#
#     css = recolor(CSS)          # a GTK panel's stylesheet
#     r, g, b = rgbf("#6b8fe0")   # a colour for cairo
#
# With Tokyo Night active, recolor() returns its text untouched (no map, no work): the original look
# is the same bytes it was before themes existed. The files other programs read (kitty, waybar, swaync…)
# are made from the same map by `theme apply` into config/themes/current/ (local/bin/theme).
#
# The style (shapes, font, spacing) is a second choice beside the colours: "terminal", the look the files
# are written in, or a folder of config/themes/styles/ ("modern": style.json, gtk.css for the panels, and a
# file per app named like its generated one), whose id is in styles/active. Any style goes with any theme:
# a style's files are written in Tokyo Night's colours too. style() is the active one, style_text() its files.
import json, os, re

REPO = os.path.realpath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", ".."))
THEMES = os.path.join(REPO, "config", "themes")
CURRENT = os.path.join(THEMES, "current")   # generated, gitignored
BASE = "tokyo-night"                        # the reference palette, and the fallback
STYLES = os.path.join(THEMES, "styles")
TERMINAL = "terminal"                       # the style everything is written in, and the fallback: no folder


def ids():
    """Every theme's id, the reference first."""
    found = sorted(d for d in os.listdir(THEMES) if os.path.isfile(os.path.join(THEMES, d, "theme.json")))
    return [BASE] + [d for d in found if d != BASE] if BASE in found else found


def load(tid):
    with open(os.path.join(THEMES, tid, "theme.json")) as f:
        data = json.load(f)
    data["id"] = tid
    return data


def active():
    """The active theme's id (config/themes/active); the reference if that's missing or unknown.
    DOTFILES_THEME=<id> in the environment wins (to try a theme in one program: previews, tests)."""
    forced = os.environ.get("DOTFILES_THEME")
    if forced in ids():
        return forced
    try:
        with open(os.path.join(THEMES, "active")) as f:
            tid = f.read().strip()
    except OSError:
        return BASE
    return tid if tid in ids() else BASE


def styles():
    """Every style's id, Terminal first; a folder without its style.json or gtk.css isn't one."""
    try:
        found = sorted(d for d in os.listdir(STYLES)
                       if all(os.path.isfile(os.path.join(STYLES, d, f)) for f in ("style.json", "gtk.css")))
    except OSError:   # the login screen's copy has none
        found = []
    return [TERMINAL] + found


def style():
    """The active style's id (styles/active); Terminal if that's missing or unknown. DOTFILES_STYLE=<id> in
    the environment wins, like DOTFILES_THEME. Read once per process, as the theme is."""
    global _style
    if _style is None:
        sid = os.environ.get("DOTFILES_STYLE")
        if sid not in styles():
            try:
                with open(os.path.join(STYLES, "active")) as f:
                    sid = f.read().strip()
            except OSError:
                sid = TERMINAL
        _style = sid if sid in styles() else TERMINAL
    return _style


LAID = os.path.join(STYLES, "modern")   # the stylesheets of the one layout, which Terminal squares (squared())


def panel_css(name, sid=None):
    """A stylesheet of the panels' one layout (gtk.css, panels/<module>.css), in the style's look: Modern's as it is
    written, Terminal's the same with square corners and its own font, then terminal/<name> over it."""
    if (sid or style()) != TERMINAL:
        return style_text(name, sid)
    text = ""
    for path, dress in ((os.path.join(LAID, name), squared), (os.path.join(STYLES, TERMINAL, name), str)):
        try:
            with open(path) as f:
                text += dress(f.read()) + "\n"
        except OSError:
            pass
    return text


def squared(css):
    """Terminal's look of a stylesheet: no round corners, and the monospaced font. That one is wider: a step smaller."""
    css = re.sub(r"(border(?:-(?:top|bottom)-(?:left|right))?-radius|--r(?:-small|-card)?): [^;]+;", r"\1: 0;", css)
    css = re.sub(r"font-size: ([\d.]+)px", lambda m: f"font-size: {max(float(m[1]) * .93, 8):.3g}px", css)
    return re.sub(r'font-family: "(?:Geist|Adwaita Sans)"[^;]*;', 'font-family: "JetBrainsMono Nerd Font";', css)


def style_text(name, sid=None):
    """A file of a style (the active one), "" when it has none: Terminal never has any."""
    sid = sid or style()
    if sid == TERMINAL:
        return ""
    try:
        with open(os.path.join(STYLES, sid, name)) as f:
            return f.read()
    except OSError:
        return ""


def style_info(sid=None):
    """The style's style.json: name, description, fonts ({} for Terminal)."""
    try:
        return json.loads(style_text("style.json", sid) or "{}")
    except ValueError:
        return {}


def style_files(sid=None):
    """What a style depends on (absolute): the choice, its folders (a file added or gone) and its files."""
    out = [os.path.join(STYLES, "active")]
    sid = sid or style()
    for one in dict.fromkeys(("modern", sid)):   # Terminal's stylesheets are made from Modern's
        for folder, _dirs, names in sorted(os.walk(os.path.join(STYLES, one))):
            out += [folder] + [os.path.join(folder, n) for n in sorted(names)]
    return out


def mapping(tid):
    """{Tokyo Night hex: this theme's hex} (6 digits, lower case, no #), for the colours that differ."""
    try:
        base, new = load(BASE)["colors"], load(tid)["colors"]
        if tid == BASE:   # the files are written in its colours; "shown": those it shows otherwise
            new = {**new, **load(BASE).get("shown", {})}
    except (OSError, ValueError, KeyError):
        return {}
    return {base[r].lower(): new[r].lower() for r in base if r in new and base[r].lower() != new[r].lower()}


# #rrggbb or #rrggbbaa · rgb(rrggbb) / rgba(rrggbbaa) (Hyprland) · rgb(r, g, b) with decimals (hyprlock, CSS)
_HEX = re.compile(r"(?<![0-9A-Za-z_])#([0-9A-Fa-f]{6})([0-9A-Fa-f]{2})?(?![0-9A-Za-z_])")
_FN = re.compile(r"(rgba?\()([0-9A-Fa-f]{6})([0-9A-Fa-f]{2})?(\))")
_DEC = re.compile(r"(rgba?\(\s*)(\d{1,3})(\s*,\s*)(\d{1,3})(\s*,\s*)(\d{1,3})")

_cache = {}
_active = None
_style = None


def refresh():
    """Read the active theme and style again (a process lives on across a switch only when it asks to)."""
    global _active, _style
    _active = _style = None
    _cache.clear()


def _map(tid):
    if tid not in _cache:
        _cache[tid] = mapping(tid)
    return _cache[tid]


def _same_case(old, new):
    return new.upper() if old.isupper() else new


def recolor(text, tid=None):
    """text with Tokyo Night's colours swapped for theme tid's (the active one by default)."""
    global _active
    if tid is None:
        if _active is None:   # once per process: `theme apply` restarts what's long-running
            _active = active()
        tid = _active
    table = _map(tid)
    if not table:
        return text

    def hexa(m):
        new = table.get(m[1].lower())
        return m[0] if new is None else "#" + _same_case(m[1], new) + (m[2] or "")

    def fn(m):
        new = table.get(m[2].lower())
        return m[0] if new is None else m[1] + _same_case(m[2], new) + (m[3] or "") + m[4]

    def dec(m):
        new = table.get("%02x%02x%02x" % tuple(min(int(m[i]), 255) for i in (2, 4, 6)))
        if new is None:
            return m[0]
        r, g, b = (int(new[i:i + 2], 16) for i in (0, 2, 4))
        return f"{m[1]}{r}{m[3]}{g}{m[5]}{b}"

    return _DEC.sub(dec, _FN.sub(fn, _HEX.sub(hexa, text)))


def rgbf(colour):
    """A "#rrggbb" colour (Tokyo Night's) as the active theme's (r, g, b) floats, for cairo."""
    h = recolor(colour).lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
