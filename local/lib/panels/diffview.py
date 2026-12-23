# diffview.py — a git diff drawn readably, shared by Commit (commitgui.py) and agentmux's diff panel
# (agentdiffgui.py): a TextView whose lines carry their numbers, added / removed ones tinted, a header per
# hunk saying where it starts; a long line wraps under its text, not under the numbers (a very long one is
# cut). And the letter + colour class for a file's git status (porcelain XY).
import re

from gtkkit import Gdk, Gtk, recolor

DIFF_MAX = 4000         # lines of a diff shown at most
LINE_MAX = 1000         # characters of a line shown at most: wrapping a bundle's one-line source map (MBs) froze it
CSS = """
textview.commit-diff, textview.commit-diff text { background: #16161e; color: #a9b1d6; }
textview.commit-diff { font-family: "JetBrainsMono Nerd Font"; font-size: 9.5pt; padding: 8px 10px; }
.diff-box { border: 1px solid alpha(#3b4261, .7); }
.st { min-width: 18px; font-weight: 700; }
.st-mod { color: #e0af68; }
.st-new { color: #9ece6a; }
.st-del { color: #f7768e; }
.st-ren { color: #7aa2f7; }
.adds { color: #9ece6a; font-size: 9pt; }
.dels { color: #f7768e; font-size: 9pt; }
"""
# the letter shown for a status, and its colour class
KINDS = {"M": ("M", "st-mod"), "A": ("A", "st-new"), "?": ("+", "st-new"), "D": ("D", "st-del"),
         "R": ("R", "st-ren"), "C": ("C", "st-ren"), "U": ("!", "st-del"), "T": ("T", "st-mod")}


def kind(xy):
    """(letter, class) for a porcelain XY: a conflict wins, then what the work tree did, then the index."""
    if "U" in xy or xy in ("AA", "DD"):
        return KINDS["U"]
    for c in (xy[1], xy[0]):
        if c in KINDS:
            return KINDS[c]
    return xy.strip() or "?", "st-mod"


def make():
    """The diff's TextView (long lines wrap: on a small screen its column is ~400 px), its tags made."""
    view = Gtk.TextView(editable=False, cursor_visible=False, monospace=True, hexpand=True, vexpand=True,
                        wrap_mode=Gtk.WrapMode.WORD_CHAR)
    view.add_css_class("commit-diff")
    buf = view.get_buffer()

    def tint(colour, alpha):
        rgba = Gdk.RGBA()
        rgba.parse(recolor(colour))
        rgba.alpha = alpha
        return rgba
    buf.create_tag("add", foreground=recolor("#9ece6a"), paragraph_background_rgba=tint("#9ece6a", .08))
    buf.create_tag("del", foreground=recolor("#f7768e"), paragraph_background_rgba=tint("#f7768e", .08))
    buf.create_tag("hunk", foreground=recolor("#7aa2f7"), paragraph_background_rgba=tint("#292e42", .9),
                   pixels_above_lines=10, pixels_below_lines=4)
    buf.create_tag("meta", foreground=recolor("#565f89"))
    buf.create_tag("num", foreground=recolor("#444b6a"))   # made after add / del, so it wins over them
    buf.create_tag("line")   # the hanging indent: its width is set when a diff is painted
    return view


def paint(view, text, empty="(no changes in the text: a mode change, or empty)"):
    """The diff, readable: no git header (a title above names the file), a line per hunk saying where it
    starts, then each line with its number (the new file's; the old one's for a removed line)."""
    lines = text.splitlines()
    more = len(lines) - DIFF_MAX
    buf = view.get_buffer()
    buf.set_text("")
    it = buf.get_end_iter()
    width = view.create_pango_layout("0" * 6).get_pixel_size()[0]   # "1234 +": the gutter
    buf.get_tag_table().lookup("line").set_property("indent", -width)   # Pango's negative indent: the lines after the first
    old = new = 1
    for l in lines[:DIFF_MAX]:
        if l.startswith(("diff --git", "index ", "--- ", "+++ ")):
            continue
        hunk = re.match(r"@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@ ?(.*)", l)
        if hunk:
            old, new, where = int(hunk[1]), int(hunk[2]), hunk[3].strip()
            buf.insert_with_tags_by_name(it, f"line {new}" + (f" · {where}" if where else "") + "\n",
                                         "hunk", "line")
            continue
        sign = l[:1]
        if sign not in ("+", "-", " "):   # new file mode, rename …, \ No newline at end of file
            buf.insert_with_tags_by_name(it, l + "\n", "meta", "line")
            continue
        tag = {"+": "add", "-": "del"}.get(sign)
        num = old if sign == "-" else new
        old, new = old + (sign != "+"), new + (sign != "-")
        buf.insert_with_tags_by_name(it, f"{num:>4} ", "num", "line", *([tag] if tag else []))
        cut = len(l) - LINE_MAX
        buf.insert_with_tags_by_name(it, l[:LINE_MAX] + ("" if cut > 0 else "\n"), "line", *([tag] if tag else []))
        if cut > 0:
            buf.insert_with_tags_by_name(it, f" … {cut:,} more characters\n", "meta", "line")
    if more > 0:
        buf.insert_with_tags_by_name(it, f"… {more} more lines", "meta")
    if not lines:
        buf.insert_with_tags_by_name(it, empty, "meta")
    view.scroll_to_iter(buf.get_start_iter(), 0, False, 0, 0)
