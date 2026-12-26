"""bartip.py — make a bar module's rich card: the tooltip bartips draws as blocks (config/waybar/bartips/cards.c).

    from bartip import card, size, level
    tooltip = card([{"type": "head", "icon": "…", "title": "Memory"}, {"type": "meter", "value": 58}, …])

    chip(ICON, "58%", 3)     the module's text on the bar: its icon and value, as the style shows them

Used by the stats' scripts (config/hypr/scripts/storage.py, memory.py, gpu.py). The JSON's "<", ">" and "&"
are written as \\u003c… so GTK takes the whole thing as a plain tooltip (it's markup otherwise).
"""
import html, json, os, sys

sys.path.insert(0, os.path.expanduser("~/.local/lib/theme"))
try:
    import themelib
    MODERN = themelib.style() == "modern"
except ImportError:
    MODERN = False


def card(blocks):
    """The tooltip text for these blocks (cards.c lists the kinds)."""
    text = json.dumps({"bartip": 1, "blocks": blocks}, ensure_ascii=False)
    return text.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")


def steady(value, width):
    """A number on the bar (markup), always as wide: faint zeros in the places of the width characters it may
    take that it doesn't fill ("7%" of "100%": 007%), so the bar keeps still as it changes."""
    empty = width - len(value)
    if empty <= 0:
        return value
    return f"<span alpha='25%'>{'0' * empty}</span>{value}" if value[:1].isdigit() else value + "\u2007" * empty


def chip(icon, value, width):
    """A stat on the bar: icon and value, always as wide (width: characters the value may take), so the bar
    keeps still as it changes. Modern: the icon quieter than its value and close to it."""
    if not MODERN:
        return f"{icon}{value:>{width}}"
    return f"<span alpha='60%'>{icon}</span> {steady(value, width)}"


def cut(text, width):
    """text in at most width characters: "a long na…"; in Modern it fades out instead (markup)."""
    if len(text) <= width:
        return html.escape(text) if MODERN else text
    if not MODERN:
        return text[:width - 1] + "…"
    head, tail = text[:width - 4], text[width - 4:width]
    return html.escape(head) + "".join(f"<span alpha='{a}%'>{html.escape(c)}</span>" for a, c in zip((80, 55, 32, 14), tail))


def size(n, unit="B"):
    """Bytes as people read them: 512 B, 1.2 GB, 3.6 TB (powers of 1000, as drives are sold)."""
    for u in ("", "K", "M", "G", "T", "P"):
        if abs(n) < 1000 or u == "P":
            return f"{n:.0f} {u}{unit}" if u == "" or n >= 100 else f"{n:.1f} {u}{unit}"
        n /= 1000
    return ""


def gib(n):
    """Bytes in binary units, as memory is: 15.6 GiB."""
    for u in ("B", "KiB", "MiB", "GiB", "TiB"):
        if abs(n) < 1024 or u == "TiB":
            return f"{n:.0f} {u}" if u == "B" or n >= 100 else f"{n:.1f} {u}"
        n /= 1024
    return ""


def level(v, warn=70, bad=90):
    """A value's colour: fine, getting there, too much."""
    return "green" if v < warn else "amber" if v < bad else "alert"


def temp_colour(c, warn=50, bad=60):
    return None if c is None else level(c, warn, bad)
