# gtkkit.py — the shared look and plumbing of the GUI panels (GTK 4, Tokyo Night).
#
# A panel is a View (build() returns its content, refresh() runs every `interval` s while it's
# shown). run(view, app_id) puts it in its own window; controlcenter.py shows several in one.
# Popups (app id "panels.<name>"): running one again while it's open closes it (GTK's single-
# instance D-Bus app: the second launch just activates the first), so one bind toggles it; Esc
# closes it too; Hyprland floats, sizes and centres every "panels.*" window (modules/windowrules.lua).
# Style: the Control Center cards' look everywhere (icon + title, blue underline, blue rule headings,
# amber keys / classes, green-amber-red levels, key hints) on translucent #16161e. That is the Terminal style,
# CSS below; another style (config/themes/styles/<id>/, `theme style`) has its own gtk.css in its place, a
# panels/<module>.css for a panel that needs more, and a view's build_modern() for one laid out differently.
import functools, gc, math, os, signal, subprocess
# Hyprland blocks SIGTERM, and what it starts has that from it: a panel opened by a key couldn't be asked to quit, and kept the old
# look at a theme change
signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGTERM})
# GTK's default Vulkan renderer runs on Mesa's hasvk here (Haswell iGPU), which drew flickering white
# dots over re-filled text (the shortcut search). The GL renderer draws it cleanly. Must be set
# before GTK starts; an explicit GSK_RENDERER in the environment still wins.
os.environ.setdefault("GSK_RENDERER", "gl")
# and without Vulkan beside it, which the first picture GTK makes of a window would start (popups.soft): 1 s, 45 MB
if os.environ["GSK_RENDERER"] != "vulkan" and "vulkan" not in os.environ.get("GDK_DISABLE", ""):
    os.environ["GDK_DISABLE"] = ",".join(filter(None, [os.environ.get("GDK_DISABLE"), "vulkan"]))

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Graphene", "1.0")
gi.require_version("Gsk", "4.0")
gi.require_version("GdkWayland", "4.0")   # before any window: a surface met earlier has no set_application_id
from gi.repository import Gdk, GdkWayland, Gio, GLib, Graphene, Gsk, Gtk, Pango

# The colour theme (local/bin/theme): everything here is written in Tokyo Night's colours and goes
# through recolor() (CSS, markup, cairo colours via rgbf), which does nothing while Tokyo Night is active.
import re
import sys
# beside this file, not ~/.local/lib: a git worktree's panels use the worktree's own
LIB = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, os.path.join(LIB, "theme"))
import themelib
import popups
import tips
from themelib import recolor, rgbf

# Ctrl+Insert copies from a text to write in, but GTK gives its labels only Ctrl+C: what asks an app for its selection by
# that key (Audio Cursor, as Ctrl+C would interrupt a terminal) got nothing
Gtk.Label.add_shortcut(Gtk.Shortcut.new(Gtk.ShortcutTrigger.parse_string("<Control>Insert"), Gtk.NamedAction.new("clipboard.copy")))

if True:
    _AMBER = "#e0af68"   # needs a look, softly: most themes' own is a loud yellow. Here, so charts and dots have it too

    def calm():
        """The theme's amber leaning to its red, softened with a neutral grey: the more, the louder that amber is (a theme's
        own grey can be blue, and blue with amber is pink)."""
        amber, red, grey = (themelib.rgbf(c) for c in (_AMBER, "#f7768e", "#a9b1d6"))
        loud, grey = 1 - min(amber) / max(amber), sum(grey) / 3
        lean, soft = .4 * loud, .6 * loud
        return "#" + "".join(f"{round(255 * ((a * (1 - lean) + r * lean) * (1 - soft) + grey * soft)):02x}" for a, r in zip(amber, red))

    _CALM = calm()

    def recolor(text, tid=None):
        return themelib.recolor(text.replace(_AMBER, _CALM), tid)

    def rgbf(colour):
        return themelib.rgbf(_CALM if colour == _AMBER else colour)

CSS = """
/* Tokens. bg: VS Code's Tokyo Night #16161e, 85 % opaque like kitty, so Hyprland blurs the wallpaper
   behind. text #c0caf5 · secondary #a9b1d6 · muted #565f89 · hairline alpha(#c0caf5, .07) ·
   accent #6b8fe0 · alert #f7768e. One typeface; hierarchy comes from size, weight and spacing,
   never from boxes or icons. Section labels are small spaced capitals; key numbers are large and light. */
window.panel { background: alpha(#16161e, .85); color: #c0caf5; font-family: "JetBrainsMono Nerd Font"; font-size: 10pt; }
window.panel * { border-radius: 0; }
/* no fades: GTK's theme eases every hover / focus over 200–300 ms, so the highlight trailed the pointer, and
   each hover was ~15 frames to composite instead of one, every one re-blurring what's behind the panel
   (on this PC's Intel GPU, shared with Chrome, enough to halve the frame rate) */
window.panel, window.panel * { transition: none; }
window.backdrop { background: transparent; }   /* behind a popup: Backdrop draws it */
/* Hyprland's blur behind every panel window (and a backdrop without its picture: Backdrop). GTK 4.24 takes
   part in the Wayland blur protocol (ext-background-effect) and asks for no blur unless the window has a
   backdrop-filter: without this, what's behind showed through sharp. The strength is Hyprland's
   (Appearance → Blur), not this px */
window.panel, window.backdrop { backdrop-filter: blur(10px); }
/* a backdrop showing its still picture: opaque, so Hyprland neither blurs nor draws what's under it */
window.backdrop.frozen { background: #000000; backdrop-filter: none; }
/* a popup over another popup: the one below's backdrop already blurs the screen, this one only takes the
   clicks (a second blurred picture showed the popup below, blurred twice) */
window.backdrop.clear { background: transparent; backdrop-filter: none; }
/* a popup over its backdrop asks for none: the backdrop under it is already blurred, and a second blur
   on top (the popup's, redone on each of its redraws over the backdrop's) halved the frame rate on this
   PC's Intel GPU while a panel was open. Through its .85 background the backdrop's blur shows the same */
window.panel.over-backdrop { backdrop-filter: none; }

/* every window has the Control Center card's chrome: icon + bold title, details on the right,
   an underline that's blue under the title, key hints on the last line */
.head { padding: 14px 20px 0 20px; }
.head .title { font-weight: 700; }
.head-icon { color: #6b8fe0; }
.head-line-lead { min-height: 2px; background: #6b8fe0; }
.head-line { min-height: 2px; background: #292e42; }
.foot { padding: 8px 20px 10px 20px; color: #565f89; min-height: 16px; border-top: 1px solid alpha(#3b4261, .7); }
.foot.bad { color: #f7768e; }
.toast { background: #1f2233; color: #c0caf5; border: 1px solid #3b4261; padding: 8px 14px; }
.toast .icon { color: #9ece6a; }
.toast.bad .icon { color: #f7768e; }

.dim { color: #565f89; }
.sub { color: #a9b1d6; }
.accent { color: #6b8fe0; }
.bold { font-weight: 700; }
.red { color: #f7768e; }
.amber, .yellow { color: #e0af68; }
.green { color: #9ece6a; }
.cyan { color: #7dcfff; }
.magenta { color: #bb9af7; }
/* a card section heading: blue title, a thin rule to the right */
.rule-title { color: #6b8fe0; font-weight: 700; }
.rule { min-height: 1px; background: alpha(#3b4261, .9); }
.heading { font-weight: 700; font-size: 13pt; }
/* section headings: blue and bold, as on the Control Center cards */
.section { color: #6b8fe0; font-weight: 700; margin: 18px 0 6px 0; }
.section.flush { margin: 0; }   /* a label that starts its block: no gap above or below */
.rule-head.spaced { margin: 18px 0 6px 0; }
/* the numbers that matter: a size up */
.readout { font-size: 15pt; font-weight: 700; }
.readout-small { font-size: 12pt; font-weight: 700; }

.side { border-right: 1px solid alpha(#c0caf5, .07); }
.hairline { border-top: 1px solid alpha(#c0caf5, .07); }
list { background: transparent; color: #c0caf5; }
list > row { padding: 4px 12px; margin-bottom: 2px; }   /* the selected row and the one pointed at don't touch */
list > row:hover { background: alpha(#292e42, .45); }
list > row:selected { background: #292e42; color: #c0caf5; }
list > row:focus { outline: none; }
list.moving > row:hover:not(:selected), list > row.lifted { background: none; }   /* a row being dragged (uikit.Reorder): it lies on */
.notice { padding: 28px 24px; }   /* uikit.empty, loading, failed */
.notice-icon { color: #565f89; margin-bottom: 8px; }
.lift-card { background: #292e42; box-shadow: inset 0 0 0 1px #6b8fe0; }               /* this, and the others aren't pointed at */

/* text fields (and the number box): a sunken square box with a thin frame that turns blue while it
   has the keyboard; Adwaita's rounded corners, inner focus ring and shadows taken off */
entry, spinbutton { background: #16161e; color: #c0caf5; border: 1px solid alpha(#3b4261, .7); border-radius: 0;
                    box-shadow: none; outline: none; caret-color: #6b8fe0; min-height: 24px; }
entry { padding: 4px 10px; }
entry:hover, spinbutton:hover { border-color: #3b4261; }
entry:focus-within, spinbutton:focus-within { border-color: #6b8fe0; background: #16161e; outline: none;
                                              box-shadow: inset 0 -1px #6b8fe0; }
entry > text, spinbutton > text { background: transparent; outline: none; box-shadow: none; }
entry placeholder, entry > text > placeholder { color: #565f89; }
entry selection, spinbutton selection { background: alpha(#6b8fe0, .35); color: #c0caf5; }
entry > image { color: #565f89; margin: 0 2px; }   /* the search glass, the clear button */
entry > image:hover { color: #c0caf5; }
entry:focus-within > image:first-child { color: #6b8fe0; }
entry:disabled, spinbutton:disabled { background: alpha(#16161e, .5); color: #565f89; border-color: alpha(#3b4261, .4); }

/* quiet tinted text buttons; blue only for the one main action */
button { background: alpha(#c0caf5, .06); color: #c0caf5; border: none; padding: 5px 14px;
         box-shadow: none; text-shadow: none; min-height: 22px; }
button:hover { background: alpha(#c0caf5, .11); }
button:active { background: alpha(#c0caf5, .16); }
button:focus-visible { outline: 1px solid #6b8fe0; outline-offset: -1px; }
button.primary { background: #6b8fe0; color: #16161e; font-weight: 700; }
button.primary:hover { background: #7f9fe8; }
button.danger { color: #f7768e; }
button.armed { background: #f7768e; color: #16161e; font-weight: 700; }
button.flat { background: transparent; color: #a9b1d6; padding: 3px 10px; }
button.flat:hover { background: alpha(#c0caf5, .08); color: #c0caf5; }
button.flat.danger, button.flat.danger:hover { color: #f7768e; }   /* a flat destructive action stays red */
button.flat.armed, button.flat.armed:hover { background: #f7768e; color: #16161e; }   /* asked once: red, flat or not */
button:disabled { background: alpha(#c0caf5, .03); color: #565f89; }
button.small { min-height: 18px; padding: 2px 10px; }
button.icon-only { min-width: 22px; padding: 5px; }

menubutton arrow { -gtk-icon-source: none; min-width: 0; min-height: 0; margin: 0; }
/* text tabs (Docker, System): the current one bright and underlined in blue */
.tabs { border-bottom: 1px solid alpha(#c0caf5, .07); padding: 0 14px; }
.tab { background: transparent; border-bottom: 2px solid transparent; color: #565f89; padding: 8px 12px; font-weight: 700; }
.tab:hover { background: transparent; color: #a9b1d6; }
.tab.on { color: #c0caf5; border-bottom-color: #6b8fe0; }

/* settings controls (Settings panel, any panel): switch, dropdown, number box, slider */
switch { background: #292e42; border: none; min-width: 36px; min-height: 18px; padding: 0; box-shadow: none; }
switch:checked { background: #6b8fe0; }
switch slider { background: #c0caf5; min-width: 14px; min-height: 14px; margin: 2px; border: none; box-shadow: none; }
switch:checked slider { background: #16161e; }
switch image { -gtk-icon-source: none; }
/* a check box (System's "Show all", Docker's "as root"): square, the theme's colours, not Adwaita's white */
checkbutton check { background: #1a1b26; border: 1px solid alpha(#3b4261, .7); border-radius: 0; min-width: 14px;
                    min-height: 14px; margin-right: 6px; box-shadow: none; -gtk-icon-source: none; }
checkbutton check:checked { background: #6b8fe0; border-color: #6b8fe0; color: #16161e;
                            -gtk-icon-source: -gtk-icontheme("object-select-symbolic"); }
dropdown > button { padding: 4px 10px; min-width: 120px; }
dropdown arrow, spinbutton button { color: #565f89; }
/* a dropdown's list is a window of its own, where GTK's theme starts again with its font and its text colour
   (black, on a desktop that isn't set to dark) */
popover { font-family: "JetBrainsMono Nerd Font"; font-size: 10pt; }
dropdown popover listview, dropdown popover listview > row { background: transparent; color: #c0caf5; }
dropdown popover .dropdown-searchbar { border-color: alpha(#3b4261, .7); }
dropdown popover listview > row { padding: 4px 10px; }
dropdown popover listview > row:selected { background: #292e42; }
spinbutton > text { padding: 4px 8px; min-width: 40px; }
spinbutton button { background: transparent; border: none; border-left: 1px solid alpha(#3b4261, .7); border-radius: 0; padding: 2px 8px; }
spinbutton button:hover { background: alpha(#c0caf5, .08); color: #c0caf5; }
/* uikit's fields */
entry.readonly { background: transparent; border-style: dashed; color: #a9b1d6; }
.area { background: #16161e; border: 1px solid alpha(#3b4261, .7); }
.area:focus-within { border-color: #6b8fe0; }
.area-hint { color: #565f89; opacity: .5; }   /* as GTK's own placeholders */
.area textview, .area textview > text { background: transparent; color: #c0caf5; caret-color: #6b8fe0; }
.area textview selection { background: alpha(#6b8fe0, .35); color: #c0caf5; }
entry.invalid, spinbutton.invalid, .area.invalid, dropdown.invalid > button { border-color: #f7768e; }
.setting-sub.red { color: #f7768e; }
.segments { border: 1px solid alpha(#3b4261, .7); }
.segments button { background: transparent; color: #565f89; }
.segments button:hover { color: #c0caf5; }
.segments button:checked { background: #292e42; color: #c0caf5; }
checkbutton check:indeterminate { background: #6b8fe0; border-color: #6b8fe0; color: #16161e;
                                  -gtk-icon-source: -gtk-icontheme("list-remove-symbolic"); }
scale trough { background: #292e42; border: none; min-height: 4px; padding: 0; }
scale highlight { background: #6b8fe0; border: none; min-height: 4px; margin: 0; }
scale slider { background: #c0caf5; border: none; min-width: 12px; min-height: 12px; margin: -5px; box-shadow: none; }
scale:disabled highlight { background: #565f89; }
.setting { padding: 7px 0; border-bottom: 1px solid alpha(#c0caf5, .04); }
.setting-title { color: #c0caf5; }
.display { font-size: 15pt; font-weight: 700; }
.caption, .micro { color: #565f89; font-size: 9pt; }
.setting.off .setting-title { color: #565f89; }
.setting-sub { color: #565f89; font-size: 9pt; }

popover > contents { background: #16161e; color: #c0caf5; border: 1px solid alpha(#c0caf5, .1); padding: 6px; }
/* scrollbars: a thin bar, no track, no arrow buttons */
scrollbar, scrollbar trough { background: transparent; border: none; box-shadow: none; }
scrollbar button { min-width: 0; min-height: 0; padding: 0; -gtk-icon-source: none; border: none; }
scrollbar slider { background: alpha(#565f89, .45); border: none; min-width: 3px; min-height: 3px; margin: 0 2px; }
scrollbar slider:hover, scrollbar.dragging slider { background: #565f89; }
"""


def hint_markup(pairs):
    """Key hints as markup: keys bright, what they do dim, " · " between."""
    esc = GLib.markup_escape_text
    return recolor("<span foreground='#3b4261'> · </span>".join(
        f"<span foreground='#c0caf5'>{esc(k)}</span> <span foreground='#737aa2'>{esc(v)}</span>" for k, v in pairs))


def level(pct):
    """The colour class of a load or fill percentage. In a style colour is kept for what needs a look: most of a
    working PC sits between 60 and 80 %."""
    amber, red = 80, 92
    return "green" if pct < amber else "yellow" if pct < red else "red"


class Stays(str):
    """A line that says how something is now (a state, a path, a count), not what it's for: it stays in view in a style
    of its own, where an explanation is only the tooltip (hushed)."""


def hushed(text):
    return bool(text) and not isinstance(text, Stays)


def tip(w, text):
    """text in w's tooltip, after what it already says."""
    w.set_tooltip_text("\n".join(x for x in (w.get_tooltip_text(), text) if x))
    return w


def note(page, text):
    """A paragraph about what was last added to page: under it in Terminal, its tooltip in a style of its own."""
    if hushed(text):
        tip(page.get_last_child(), text)
    else:
        page.append(label(text, "setting-sub", wrap=True))


def rule_heading(title, right="", spaced=False):
    """A section heading: blue title, a thin rule, dim text at the end. spaced: with the gap above
    and below a heading needs between blocks of a window (a card's own spacing does without)."""
    line = Gtk.Box(hexpand=True, valign=Gtk.Align.CENTER, css_classes=["rule"])
    head = box(False, 8, label(title, "rule-title"), line, classes=("rule-head", "spaced") if spaced else ("rule-head",))
    if right:
        head.append(label(right, "dim"))
    return head


def push_fade(snap, area, shown, gone):
    """What's drawn next, inside area only, goes from whole at the point `shown` to nothing at `gone`. Two pops end it.
    A mask: right on any background, see-through ones too, but its area is drawn apart first, so keep that small."""
    stops = []
    for at, alpha in ((0, 1), (1, 0)):
        stop = Gsk.ColorStop()
        stop.offset, stop.color = at, Gdk.RGBA(0, 0, 0, alpha)
        stops.append(stop)
    snap.push_mask(Gsk.MaskMode.ALPHA)
    snap.append_linear_gradient(area, Graphene.Point().init(*shown), Graphene.Point().init(*gone), stops)
    snap.pop()
    snap.push_clip(area)


class _CutLayout(Gtk.LayoutManager):
    """One label at its full width in whatever room there is: at the start of it, or (keep_end) at its end."""

    def do_measure(self, w, orientation, for_size):
        least, full, base, base_full = w.text.measure(orientation, -1)
        if orientation == Gtk.Orientation.VERTICAL:
            return least, full, base, base_full
        full = min(full, w.chars(w.most)) if w.most > 0 else full
        least = min(full, w.chars(max(w.least, 3)))   # as an ellipsized label: it gives way down to 3 letters
        return least, max(full, w.chars(w.least)), -1, -1

    def do_allocate(self, w, width, height, baseline):
        full = w.text.measure(Gtk.Orientation.HORIZONTAL, -1)[1]
        w.cut = full > width
        rect = Gdk.Rectangle()
        rect.x = width - full if w.cut and w.keep_end else 0
        rect.width, rect.height = max(full, width), height
        w.text.size_allocate(rect, baseline)


class CutLabel(Gtk.Box):
    """A one-line label that fades out where it's cut, where Gtk.Label can only write "…" (a style's; Terminal keeps
    the "…"). It stands in for a Gtk.Label: what it doesn't have itself is asked of the one inside. Cut, its tooltip
    is the whole text, unless it was given one. set_ellipsize START or MIDDLE: the end stays in view, the start fades.
    The fade is a mask, so it's right on any background; it's only drawn while something is cut."""
    __gtype_name__ = "CutLabel"
    FADE = 40   # px: 2.5rem, as in the ui-design skill

    def __init__(self, xalign=0.0):
        super().__init__(css_name="cut")
        self.text = Gtk.Label(xalign=xalign)
        self.cut, self.keep_end, self.least, self.most = False, False, -1, -1
        self.append(self.text)
        self.set_layout_manager(_CutLayout())
        # GTK redraws a changed text a hair too small: the dots of an i or a j stayed behind when a shorter text
        # took its place. A clear rectangle that differs each time has the label's whole area drawn again.
        self.turn = 0
        self.text.connect("notify::label", self._changed)

    def _changed(self, *_):
        self.turn ^= 1
        self.queue_draw()

    def __getattr__(self, name):   # set_text, set_markup, get_label, set_xalign…
        if name == "text" or name.startswith("do_"):   # before __init__ made it
            raise AttributeError(name)
        return getattr(self.text, name)

    def tip_at(self, _x, _y):   # tips.py
        return self.get_tooltip_text() or (self.text.get_text() if self.cut else None)

    widths = {}   # (font, dpi) -> a letter's usual width in it: Pango works it out anew each time it's asked (1 ms and more),
    # and every one of these asks twice whenever the window is laid out

    def chars(self, n):
        if n <= 0:
            return 0
        about = self.text.get_pango_context()
        key = about.get_font_description().to_string(), self.text.get_settings().props.gtk_xft_dpi
        wide = CutLabel.widths.get(key)
        if wide is None:
            wide = CutLabel.widths[key] = about.get_metrics(None, None).get_approximate_char_width()
        return int(n * wide / Pango.SCALE)

    def set_ellipsize(self, mode):
        self.keep_end = mode in (Pango.EllipsizeMode.START, Pango.EllipsizeMode.MIDDLE)
        self.queue_allocate()

    def set_max_width_chars(self, n):
        self.most = n
        self.queue_resize()

    def set_width_chars(self, n):
        self.least = n
        self.queue_resize()

    def do_snapshot(self, snap):
        clear_ = Gdk.RGBA()
        clear_.alpha = self.turn / 1000
        snap.append_color(clear_, Graphene.Rect().init(0, 0, self.get_width(), self.get_height()))
        if not self.cut:
            self.snapshot_child(self.text, snap)
            return
        w, h = self.get_width(), self.get_height()
        fade = min(self.FADE, w / 2)
        shown, gone = (fade, 0) if self.keep_end else (w - fade, w)
        push_fade(snap, Graphene.Rect().init(0, 0, w, h), (shown, 0), (gone, 0))
        self.snapshot_child(self.text, snap)
        snap.pop()
        snap.pop()


class _LinesLayout(Gtk.LayoutManager):
    """A wrapped label, no taller than its box's number of lines."""

    def do_get_request_mode(self, _w):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def do_measure(self, w, orientation, for_size):
        least, full, *_ = w.text.measure(orientation, for_size)
        if orientation == Gtk.Orientation.VERTICAL:
            least = full = min(full, w.line() * w.lines)
        return least, full, -1, -1

    def do_allocate(self, w, width, height, _baseline):
        full = w.text.measure(Gtk.Orientation.VERTICAL, width)[1]
        w.cut = full > height
        w.text.allocate(width, max(full, height), -1, None)


class CutLines(Gtk.Box):
    """Text of several lines whose last one fades out when there's more (fading_lines)."""
    __gtype_name__ = "CutLines"
    FADE = 80   # px: 5rem, as in the ui-design skill

    def __init__(self, text, lines):
        super().__init__(css_name="cut")
        self.text, self.lines, self.cut = text, lines, False
        text.set_attributes(Pango.AttrList.from_string("0 -1 insert-hyphens false"))   # a broken URL has none of its own
        self.append(text)
        self.set_layout_manager(_LinesLayout())

    def line(self):
        return self.text.create_pango_layout("A").get_pixel_size()[1]

    def do_snapshot(self, snap):
        if not self.cut:
            self.snapshot_child(self.text, snap)
            return
        w, h, line = self.get_width(), self.get_height(), self.line()
        snap.push_clip(Graphene.Rect().init(0, 0, w, h - line))
        self.snapshot_child(self.text, snap)
        snap.pop()
        push_fade(snap, Graphene.Rect().init(0, h - line, w, line), (max(w - self.FADE, 0), 0), (w, 0))
        self.snapshot_child(self.text, snap)
        snap.pop()
        snap.pop()


def fading_lines(text, lines, *classes):
    """Text of at most so many lines. What doesn't fit ends in "…" in Terminal, and fades out in a style."""
    w = label(text, *classes, wrap=True)
    w.set_wrap_mode(Pango.WrapMode.WORD_CHAR)   # a path or URL has no spaces to wrap at: break inside it
    return CutLines(w, lines)


def label(text="", *classes, xalign=0.0, ellipsize=False, wrap=False, markup=False):
    fades = ellipsize and not wrap
    w = CutLabel(xalign=xalign) if fades else Gtk.Label(xalign=xalign)
    w.set_markup(text) if markup else w.set_text(text)
    for c in classes:
        w.add_css_class(c)
    if ellipsize:
        w.set_ellipsize(Pango.EllipsizeMode.END)
        w.set_hexpand(True)
    if wrap:
        w.set_wrap(True)
    return w


_icons = _hues = None


def icon_name(glyph):
    """The style's own drawing of a glyph; None: it has none."""
    global _icons, _hues
    if _icons is None:
        import json
        _icons = json.loads(themelib.style_text("icons.json") or "{}")
        _hues = {n: f"hue-{hue}" for hue, names in json.loads(themelib.style_text("hues.json") or "{}").items() for n in names.split()}
    return _icons.get(f"{ord(glyph):x}") if len(glyph) == 1 else None


def draw_icon(image, glyph):
    """A Gtk.Image shows the style's drawing of a glyph, in its colour (hues.json, by what it is). False: it has none."""
    name = icon_name(glyph)
    if not name:
        return False
    if getattr(image, "drawn", None) != name:
        old = _hues.get(getattr(image, "drawn", None))
        if old:
            image.remove_css_class(old)
        image.drawn = name
        if name in _hues:
            image.add_css_class(_hues[name])
        image.set_from_gicon(_icon_file(name))
    return True


@functools.lru_cache(None)
def _icon_file(name):
    return Gio.FileIcon.new(Gio.File.new_for_path(os.path.join(themelib.STYLES, themelib.style(), "icons", f"{name}-symbolic.svg")))


def icon(glyph, *classes, size=16):
    """An icon, named by its Nerd Font glyph (icons.json). Terminal draws the glyph; a
    style with icons of its own (styles/<id>/icons.json: glyph → file in icons/) draws that, in the text's colour."""
    if not icon_name(glyph):
        w = label(glyph, "icon", *classes, xalign=0.5)
        w.set_size_request(size, -1)   # a glyph is as wide as it's drawn: the words after it line up
        if size > 16:
            attrs = Pango.AttrList()
            attrs.insert(Pango.attr_size_new_absolute(size * Pango.SCALE))
            # the font where a glyph is as wide as it looks: in the text's own it takes one letter and hangs out to the right
            attrs.insert(Pango.attr_family_new("JetBrainsMono Nerd Font Propo"))
            w.set_attributes(attrs)
        return w
    w = Gtk.Image(pixel_size=size, css_classes=["icon", *classes])
    draw_icon(w, glyph)
    return w


def show_icon(slot, glyph, *classes, size=16):
    """The icon in a box that holds one, changed only when it's another one."""
    if getattr(slot, "glyph", None) != glyph:
        slot.glyph = glyph
        clear(slot)
        slot.append(icon(glyph, *classes, size=size))


ARROWS = {"↑": "\uf062", "↓": "\uf063", "×": "\uf00d"}


def button(text, on_click, *classes, tooltip=None, icon=None):
    """A button. Its kind is a class: "primary" (the one main action), none (the others), "flat" (quiet), and
    "danger" with either; "small" for one in a row. icon: a glyph before the text; with no text, a square button
    (give it a tooltip: that's its name)."""
    if text in ARROWS:   # an arrow written as a letter: a style has it drawn
        text, icon = "", ARROWS[text]
    if icon and not text:
        b = Gtk.Button(child=_glyph(icon), css_classes=["icon-only"])
        b.update_property([Gtk.AccessibleProperty.LABEL], [tooltip or ""])
    elif icon:
        b = Gtk.Button(child=box(False, 8, _glyph(icon), label(text), classes=("button-content",)))
    else:
        b = Gtk.Button(label=text)
    for c in classes:
        b.add_css_class(c)
    if tooltip:
        b.set_tooltip_text(tooltip)
    b.connect("clicked", lambda *_: on_click())
    return b


_glyph = icon   # button()'s own icon= hides the name


def styled(value):
    """value in a style of its own, None in Terminal: what only a style's button has (its icon=)."""
    return value


class Slides(Gtk.Box):
    """A row of choices (.chips, .segments) in a style of its own: what marks the chosen one is drawn here, under the
    buttons, in the row's CSS `color`, and slides to the next one chosen."""
    __gtype_name__ = "DotSlides"
    TIME, RADIUS = 220_000, 0 if themelib.style() == themelib.TERMINAL else 6   # µs; --r-small

    def __init__(self, **kw):
        super().__init__(**kw)
        self.add_css_class("slides")
        self.at = self.start = self.goal = None   # (x, y, width, height)
        self.chosen, self.tick, self.spent, self.last = None, 0, 0, None
        self.connect("unmap", lambda *_: self.rest())

    def rest(self):
        if self.tick:
            self.remove_tick_callback(self.tick)
        self.tick, self.at = 0, None

    def choice(self):
        """(which one, where it is), or None."""
        child, i = self.get_first_child(), 0
        while child:
            if child.has_css_class("on") or (isinstance(child, Gtk.ToggleButton) and child.get_active()):
                ok, r = child.compute_bounds(self)
                return (i, (r.get_x(), r.get_y(), r.get_width(), r.get_height())) if ok and r.get_width() else None
            child, i = child.get_next_sibling(), i + 1

    def step(self, _w, clock):
        now = clock.get_frame_time()
        # a slow frame (the list being filled again) holds it up, rather than making it jump
        self.spent += min(now - self.last, 24_000) if self.last else 0
        self.last = now
        t = min(1, self.spent / self.TIME)
        e = 1 - (1 - t) ** 3
        self.at = tuple(a + (b - a) * e for a, b in zip(self.start, self.goal))
        self.queue_draw()
        if t == 1:
            self.tick = 0
        return t < 1

    def do_snapshot(self, snap):
        now = self.choice()
        if not now:
            self.rest()
        else:
            i, goal = now
            root = self.get_root()
            moves = self.at and i != self.chosen and root and root.has_css_class("motion") and animations_on()
            if moves:
                self.start, self.spent, self.last = self.at, 0, None
                self.tick = self.tick or self.add_tick_callback(self.step)
            elif not self.tick:
                self.at = goal   # first shown, or its size changed
            self.chosen, self.goal = i, goal
            shape = Gsk.RoundedRect()
            shape.init_from_rect(Graphene.Rect().init(*self.at), self.RADIUS)
            snap.push_rounded_clip(shape)
            snap.append_color(self.get_color(), shape.bounds)
            snap.pop()
        Gtk.Box.do_snapshot(self, snap)


def box(vertical=False, spacing=0, *children, classes=()):
    kind = Slides if {"chips", "segments"} & set(classes) else Gtk.Box
    b = kind(orientation=Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL, spacing=spacing)
    for c in classes:
        b.add_css_class(c)
    for child in children:
        b.append(child)
    return b


def setting_row(title, sub, *controls):
    """A settings line: title with a dim explanation under it, the control(s) at the right."""
    name = label(title, "setting-title", wrap=True)   # a long one wraps: on one line it made the whole window wider
    name.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
    text = box(True, 1, name, classes=())
    about = sub if hushed(sub) else None
    if sub and not about:
        text.append(label(sub, "setting-sub", wrap=True))
    else:   # one line: level with a taller control
        text.set_valign(Gtk.Align.CENTER)
    text.set_hexpand(True)
    row = box(False, 14, text, classes=("setting",))
    if about:
        tip(row, about)
    for c in controls:
        c.set_valign(Gtk.Align.CENTER)
        row.append(c)
    return row


def debounced(fn, ms=250):
    """fn(value), called once the value has stopped changing for ms (sliders, number boxes)."""
    pending = {"id": 0}

    def call(value):
        if pending["id"]:
            GLib.source_remove(pending["id"])

        def fire():
            pending["id"] = 0
            fn(value)
            return False
        pending["id"] = GLib.timeout_add(ms, fire)
    return call


def switch(active, on_change):
    """A Gtk.Switch; on_change(bool) when the user flips it (not when set from code via .quiet())."""
    sw = Gtk.Switch(active=bool(active))
    sw.quiet = False

    def flipped(w, _p):
        if not w.quiet:
            on_change(w.get_active())
    sw.connect("notify::active", flipped)
    return sw


def dropdown(options, current, on_change, search=False):
    """options: [(value, text)]. on_change(value) when the user picks one. "name\tcount": the count at the row's end."""
    values = [v for v, _ in options]
    dd = Gtk.DropDown.new_from_strings([t for _, t in options])
    if current in values:
        dd.set_selected(values.index(current))
    search = search or len(options) > 7
    if search:   # long lists (time zones, keyboard layouts): type to filter
        dd.set_enable_search(True)
        dd.set_expression(Gtk.PropertyExpression.new(Gtk.StringObject, None, "string"))
        dd.set_search_match_mode(Gtk.StringFilterMatchMode.SUBSTRING)
    _dress_dropdown(dd)   # after the search: setting its expression puts GTK's own rows back

    def picked(w, _p):
        i = w.get_selected()
        if 0 <= i < len(values):
            on_change(values[i])
    dd.connect("notify::selected", picked)
    return dd


def _dress_dropdown(dd):
    """A style's dropdown: long names fade out (whole in their tooltip), not stretching the list, the tick at the
    end of its row, the list arriving with the style's animation."""
    def cut(_f, item):
        item.set_child(label("", ellipsize=True))

    def name(_f, item):
        item.get_child().set_text(item.get_item().get_string().replace("\t", "  "))
    face = Gtk.SignalListItemFactory()
    face.connect("setup", cut)
    face.connect("bind", name)
    dd.set_factory(face)

    def tick(item, *_):
        item.get_child().get_last_child().set_opacity(1 if dd.get_selected_item() == item.get_item() else 0)

    def row(_f, item):
        text = label("", ellipsize=True)
        text.set_max_width_chars(36)
        text.set_hexpand(True)
        item.set_child(box(False, 12, text, label("", "count"), icon("\uf00c", "tick", size=14)))

    def fill(_f, item):
        text = item.get_child().get_first_child()
        name, _, count = item.get_item().get_string().partition("\t")
        text.set_text(name)
        text.get_next_sibling().set_text(count)
        text.get_next_sibling().set_visible(bool(count))
        tick(item)
        item.watch = dd.connect("notify::selected-item", lambda *_: tick(item))

    def drop(_f, item):
        dd.disconnect(item.watch)
    rows = Gtk.SignalListItemFactory()
    for signal, fn in (("setup", row), ("bind", fill), ("unbind", drop)):
        rows.connect(signal, fn)
    dd.set_list_factory(rows)
    pop = dd.get_last_child()
    while pop and not isinstance(pop, Gtk.Popover):
        pop = pop.get_prev_sibling()
    if pop:
        arriving(pop)
        inner = [pop]   # as wide as its longest name, not as its button
        while inner:
            w = inner.pop()
            if isinstance(w, Gtk.ScrolledWindow):
                w.set_propagate_natural_width(True)
                gliding(w)
            inner += list(w)


def arriving(pop):
    """A popover that comes in with the style's animation every time: CSS plays one when a class arrives, not
    when a window is shown again."""
    pop.connect("map", lambda w: w.add_css_class("arrive"))
    pop.connect("unmap", lambda w: w.remove_css_class("arrive"))


def wheel_scrolls_page(widget):
    """The mouse wheel over a slider or number box scrolls the page it's on instead of changing the
    value: scrolling down a settings page kept changing whatever passed under the pointer. The +/−
    buttons, dragging, typing and the arrow keys still change it."""
    def scroll(ctl, dx, dy):
        view = widget.get_ancestor(Gtk.ScrolledWindow)
        if view is not None:
            gliding(view).glide.by(dy, ctl.get_unit())
        return True
    ctl = Gtk.EventControllerScroll.new(Gtk.EventControllerScrollFlags.BOTH_AXES)
    ctl.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)   # before the widget's own handler
    ctl.connect("scroll", scroll)
    widget.add_controller(ctl)
    return widget


def spin(lo, hi, step, value, on_change, digits=0):
    """A number box; on_change(number) shortly after the user stops changing it."""
    sp = Gtk.SpinButton.new_with_range(lo, hi, step)
    sp.set_digits(digits)
    sp.set_value(value if value is not None else lo)
    later = debounced(on_change, 400)
    sp.connect("value-changed", lambda w: later(round(w.get_value(), digits) if digits else int(w.get_value())))
    return wheel_scrolls_page(sp)


def slider(lo, hi, step, value, on_change, fmt="{:.2f}", width=200):
    """A slider with its value at the right; on_change(number) once it stops moving."""
    sc = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, lo, hi, step)
    sc.set_draw_value(False)
    sc.set_size_request(width, -1)
    sc.set_value(value if value is not None else lo)
    wheel_scrolls_page(sc)
    shown = label(fmt.format(sc.get_value()), "sub", xalign=1.0)
    shown.set_width_chars(len(fmt.format(hi)) + 1)
    later = debounced(on_change)

    def moved(w):
        shown.set_text(fmt.format(w.get_value()))
        later(round(w.get_value(), 2))
    sc.connect("value-changed", moved)
    return box(False, 8, sc, shown)


class WrapLayout(Gtk.LayoutManager):
    """Children at their own width, left to right, wrapping onto the next line when the width runs out
    (FlowBox lines its children up in columns spread across the width; chips should sit together)."""

    def __init__(self, spacing=8, line_spacing=6):
        super().__init__()
        self.spacing, self.line_spacing = spacing, line_spacing

    def do_get_request_mode(self, widget):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def lines(self, widget, width):
        """The children by line: [(child, w, h)] each, w their natural width (cut to the line's)."""
        out, line, x = [], [], 0
        child = widget.get_first_child()
        while child:
            if child.should_layout():
                _, nat, _, _ = child.measure(Gtk.Orientation.HORIZONTAL, -1)
                w = min(nat, width) if width >= 0 else nat
                if line and x + self.spacing + w > width >= 0:
                    out.append(line)
                    line, x = [], 0
                h = child.measure(Gtk.Orientation.VERTICAL, w)[1]
                x += (self.spacing if line else 0) + w
                line.append((child, w, h))
            child = child.get_next_sibling()
        return out + [line] if line else out

    def do_measure(self, widget, orientation, for_size):
        if orientation == Gtk.Orientation.HORIZONTAL:   # at least the widest child, at best all on one line
            sizes = [w for line in self.lines(widget, -1) for _, w, _ in line]
            mins = [c.measure(orientation, -1)[0] for line in self.lines(widget, -1) for c, _, _ in line]
            nat = sum(sizes) + self.spacing * max(len(sizes) - 1, 0)
            return max(mins, default=0), nat, -1, -1
        lines = self.lines(widget, for_size)
        h = sum(max(h for _, _, h in line) for line in lines) + self.line_spacing * max(len(lines) - 1, 0)
        return h, h, -1, -1

    def do_allocate(self, widget, width, height, baseline):
        y = 0
        for line in self.lines(widget, width):
            x, tall = 0, max(h for _, _, h in line)
            for child, w, _ in line:
                rect = Gdk.Rectangle()
                rect.x, rect.y, rect.width, rect.height = x, y, w, tall
                child.size_allocate(rect, -1)
                x += w + self.spacing
            y += tall + self.line_spacing


def wrap_box(spacing=8, line_spacing=6):
    """A box whose children wrap onto more lines rather than widen it (append / clear as usual)."""
    b = Gtk.Box()
    b.set_layout_manager(WrapLayout(spacing, line_spacing))
    return b


def clear(container):
    while (child := container.get_first_child()) is not None:
        container.remove(child)


class FadeViewport(Gtk.Viewport):
    """What scrolls fades over the last 24 px of each edge that has more behind it (a style's; Terminal cuts straight).
    The scrollbar is outside of this, so it stays sharp. Only the two strips are masked: a mask over all of it
    would draw the whole area twice in every frame of a scroll."""
    __gtype_name__ = "FadeViewport"

    def do_snapshot(self, snap):
        child, adj = self.get_child(), self.get_vadjustment()
        if child is None:
            return
        above = adj.get_value() - adj.get_lower()
        below = adj.get_upper() - adj.get_page_size() - adj.get_value()
        live = lambda s: self.snapshot_child(child, s)
        slide = getattr(self, "slide", None)   # something in it folds or opens (folds.py)
        snapshot_fading(self, snap, (lambda s: slide.drawn(live, s)) if slide else live, above, below)


def snapshot_fading(widget, snap, draw, above, below, edge=24, head=0):
    """draw(snapshot), faded at the widget's top and bottom edge where that many pixels are out of view.
    The first head pixels (a table's titles) stay as they are: the top fade starts under them."""
    w, h = widget.get_width(), widget.get_height()
    # the first pixels scrolled bring the fade in little by little
    top, bottom = (int(min(edge, max(more, 0), h / 3)) for more in (above, below))
    if not top and not bottom:
        draw(snap)
        return
    once = Gtk.Snapshot()
    draw(once)
    node = once.to_node()   # drawn in three parts, but made once
    if node is None:
        return
    rect = lambda y, tall: Graphene.Rect().init(0, y, w, tall)
    if head and top:
        snap.push_clip(rect(0, head))
        snap.append_node(node)
        snap.pop()
    start = head + top if top else 0
    snap.push_clip(rect(start, h - start - bottom))
    snap.append_node(node)
    snap.pop()
    for tall, y, shown, gone in ((top, head, head + top, head), (bottom, h - bottom, h - bottom, h)):
        if tall:
            push_fade(snap, rect(y, tall), (0, shown), (0, gone))
            snap.append_node(node)
            snap.pop()
            snap.pop()


class FadeTable(Gtk.ScrolledWindow):
    """A table scrolls itself, under titles that stay sharp: its rows fade below them and at its foot. A grid: with no titles."""
    __gtype_name__ = "FadeTable"

    def do_snapshot(self, snap):
        adj = self.get_vadjustment()
        below = adj.get_upper() - adj.get_page_size() - adj.get_value()
        above = adj.get_value() - adj.get_lower()
        titles = self.get_child().get_first_child() if isinstance(self.get_child(), Gtk.ColumnView) else None   # its header
        head = 0
        if titles and titles.get_visible():
            ok, area = titles.compute_bounds(self)   # with its line: get_height() leaves the border out
            head = math.ceil(area.get_y() + area.get_height()) if ok else 0
        rows = lambda s: snapshot_fading(self, s, lambda s: Gtk.ScrolledWindow.do_snapshot(self, s), above, below, head=head)
        side = self.get_hadjustment()
        w, h = self.get_width(), self.get_height()
        right = int(min(24, max(side.get_upper() - side.get_page_size() - side.get_value(), 0), w / 3))
        if not right:
            return rows(snap)
        once = Gtk.Snapshot()   # columns further to the right: that edge fades too
        rows(once)
        node = once.to_node()
        if node is None:
            return
        snap.push_clip(Graphene.Rect().init(0, 0, w - right, h))
        snap.append_node(node)
        snap.pop()
        push_fade(snap, Graphene.Rect().init(w - right, 0, right, h), (w - right, 0), (w, 0))
        snap.append_node(node)
        snap.pop()
        snap.pop()
        if (bar := self.get_vscrollbar()).get_mapped():   # the scrollbar is on that edge: sharp
            self.snapshot_child(bar, snap)


def scrolled(child, vexpand=True):
    """What every panel scrolls in: it fades at its edges, and the wheel glides."""
    table = isinstance(child, (Gtk.ColumnView, Gtk.GridView))
    s = (FadeTable if table else Gtk.ScrolledWindow)(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=vexpand)
    if not isinstance(child, Gtk.Scrollable):
        child = FadeViewport(child=child)   # GTK would put a plain one around it
    s.set_child(child)
    return gliding(s)


class Glide:
    """A wheel's clicks as a movement: GTK jumps a step at each. More clicks go further, not again. A touchpad has
    its own (kinetic), left as it is, and so is everything with Settings → Animations off. It hears the wheel after
    what's inside it (a list in a page, a long text in a list) and before GTK's own jump."""
    PULL = 24   # 1/s: how hard it's drawn to where it goes (there in 0.2 s). It starts and stops softly, and the next click
    # joins in: each used to start with its largest jump, half a row of the threads list, where a column of the same logo blinks

    def __init__(self, scroller):
        self.scroller, self.adj = scroller.weak_ref(), scroller.get_vadjustment()   # (weak: its own controller holds this, it would never go)
        self.target, self.speed, self.tick, self.on = 0, 0, 0, animations_on()
        ctl = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.VERTICAL)
        ctl.connect("scroll", self.wheel)
        scroller.add_controller(ctl)

    def end(self):
        return self.adj.get_upper() - self.adj.get_page_size()

    def going(self):
        """Where the view is, or will be."""
        return self.target if self.tick else self.adj.get_value()

    def wheel(self, ctl, _dx, dy):
        if not dy or not self.on or ctl.get_unit() != Gdk.ScrollUnit.WHEEL or self.end() <= 0:   # (all in view: the page around it scrolls)
            return False
        if ctl.get_current_event_state() & Gdk.ModifierType.SHIFT_MASK:   # sideways, GTK's own
            return False
        if ctl.get_current_event().get_surface() != ctl.get_widget().get_native().get_surface():
            return False   # over a menu opened from in here: that one's to scroll
        self.by(dy)
        return True

    def by(self, dy, unit=Gdk.ScrollUnit.WHEEL):
        """Clicks of a wheel, each as far as GTK's own (page ^ 2/3), or a touchpad's pixels."""
        if unit == Gdk.ScrollUnit.WHEEL:
            self.to(self.going() + dy * self.adj.get_page_size() ** (2 / 3))
        else:
            self.adj.set_value(self.adj.get_value() + dy)

    def shift(self, by):
        """What's in view moved by this (older messages over it): a glide under way goes on from there."""
        if self.tick:
            self.at, self.target = self.at + by, self.target + by

    def to(self, y):
        self.target = min(max(y, 0), self.end())
        page = self.adj.get_page_size()
        at = self.adj.get_value()
        if not self.on or abs(self.target - at) < 1:
            return self.adj.set_value(self.target)
        if abs(self.target - at) > 2 * page:   # from far: the last two pages of the way
            self.adj.set_value(self.target + (2 * page if at > self.target else -2 * page))
        self.at = self.adj.get_value()
        if not self.tick:
            self.then = self.speed = 0
            self.tick = self.scroller().add_tick_callback(self.step)

    def step(self, _w, clock):
        now = clock.get_frame_time() / 1e6
        passed, self.then = min(now - self.then, .05) if self.then else 1 / 60, now
        if abs(self.adj.get_value() - self.at) > 4:   # moved by something else (a new message, the scrollbar): that wins
            # (less is a table's own: it stands on whole pixels)
            self.tick = 0
            return False
        off = self.at - self.target   # a spring that doesn't swing (critically damped)
        push, fade = (self.speed + self.PULL * off) * passed, math.exp(-self.PULL * passed)
        self.at, self.speed = self.target + (off + push) * fade, (self.speed - self.PULL * push) * fade
        if abs(self.target - self.at) < 1 or (self.at - self.target) * off < 0:   # (there, or past it: turned round on the way)
            self.at, self.tick = self.target, 0
        self.adj.set_value(self.at)
        return bool(self.tick)


def gliding(scroller):
    """The scroller, its wheel a movement (scrolled() has it already): scroller.glide."""
    if not hasattr(scroller, "glide"):
        scroller.glide = Glide(scroller)
    return scroller


popups.install(scrolled)   # menus and questions stay inside the window


def qr(text, px=190):
    """A QR code as a picture (qrencode): dark on light, which every phone camera reads."""
    png = subprocess.run(["qrencode", "-t", "PNG", "-s", "8", "-m", "2", "-o", "-",
                          "--foreground=" + recolor("#1a1b26").lstrip("#"),
                          "--background=" + recolor("#c0caf5").lstrip("#"), text], capture_output=True).stdout
    pic = Gtk.Picture.new_for_paintable(Gdk.Texture.new_from_bytes(GLib.Bytes.new(png)))
    pic.set_size_request(px, px)
    pic.set_can_shrink(True)
    pic.set_valign(Gtk.Align.START)
    return pic


def panel_module(view):
    """The file a view (or its class) is written in, without .py: "settingsgui", also when that file was run."""
    cls = view if isinstance(view, type) else type(view)
    path = getattr(sys.modules.get(cls.__module__), "__file__", None) or ""
    return os.path.splitext(os.path.basename(path))[0]


def stylesheet(extra="", panel=""):
    """The CSS of a panel in the active style and theme: the style's base, the panel's own (extra), then what
    the style changes in that panel (panels/<panel>.css). One text, parsed once."""
    base = themelib.panel_css("gtk.css")
    extra = re.sub(r"(?<![-\w])color: #565f89", "color: #737aa2", extra)   # words: that grey is too dark to read in some themes
    if themelib.style() == themelib.TERMINAL:   # the panel's own corners too
        extra = re.sub(r"(border(?:-(?:top|bottom)-(?:left|right))?-radius): [^;]+;", r"\1: 0;", extra)
    return recolor(base + extra + (themelib.panel_css(f"panels/{panel}.css") if panel else ""))


def install_css(extra="", panel=""):
    """Style this process's windows; returns the provider (uipreview loads it again when a file changes)."""
    provider = Gtk.CssProvider()
    provider.load_from_string(stylesheet(extra, panel))
    # above USER priority: ~/.config/gtk-4.0/gtk.css (the Noctalia/GTK theme) mustn't restyle panels
    Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), provider,
                                              Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)
    # a steady caret: GTK 4 fades a blinking one in and out, redrawing the whole window every frame for
    # 10 s after each key or click (60 fps; the System agent's large window over its blurred backdrop
    # kept the GPU ~50 % busy and the desktop stuttered)
    Gtk.Settings.get_default().set_property("gtk-cursor-blink", False)
    return provider


class View:
    """A panel's content. The same view runs on its own (run()) or as a section of the Control
    Center; either way its host gives it a header, a status line and a refresh timer."""
    title, subtitle = "Panel", ""
    interval = 2.0           # seconds between refresh() calls while shown; 0 = never
    hints = []               # [(key, what)] shown on the status line when there's no message
    css = ""                 # extra CSS this view needs (added to CSS above)
    header = True            # False: no title row (the Control Center's tiles have their own)
    compact = False          # set by the Control Center before build(): a simplified tile
    popup = ""               # command for the full panel (Edit / Open from its Control Center card)
    icon = ""                # the Control Center card's header glyph
    footer = True            # False: the window shows no hint line (the Control Center's cards have their own); messages lie over it
    toast_in = None          # with no hint line: the Gtk.Overlay whose lower end messages lie over (None: the window)
    backdrop = True          # False: no blurred / dimmed backdrop behind the popup (the session-end panel)
    floats = True            # Modern: a window to move, resize and minimize, over a desktop that stays in use (ViewHost.
                             # windowed). False for what's picked from and gone: the launcher, the power menu…
    framed = True            # False: its build() draws its own surface instead of getting the window's card
    edge = False             # True: what's on that card goes up to its edges (a viewer); "clip": cut at its round corners
                             # too (a picture, never what scrolls: clipping makes that slow)
    fits = 0                 # Modern: this wide, and as tall as what it shows (a question: ViewHost.fit), not the size rule's
    on_change = None         # set by the Control Center: call after updating without refresh() (its card's header)

    @property
    def tile_info(self):
        """Dim text at the right of the card's header."""
        return self.subtitle

    @property
    def tile_footer(self):
        """The card's last line: its key hints (Pango markup)."""
        return hint_markup([h for h in self.hints if h[0] != "Esc"])

    def __init__(self):
        self.host = None

    # -- override --
    def build(self):
        """The content between the header and the status line. Called once."""
        return Gtk.Box()

    build_modern = None      # the same for the Modern style, when a restyled build() isn't enough

    def header_extra(self):
        """Widgets at the right end of the header (e.g. a global action button)."""
        return []

    def refresh(self):
        pass

    def hidden_refresh(self):
        """Instead of refresh() while the window's workspace isn't on a screen (workspace apps only):
        nothing by default; a view whose graph keeps a history samples here, without drawing."""

    @property
    def hidden_interval(self):
        """Seconds between hidden_refresh() calls while hidden: the view's interval if it has a
        hidden_refresh() of its own, else 0, and the window's timer stops altogether."""
        return self.interval if type(self).hidden_refresh is not View.hidden_refresh else 0

    def shown_changed(self, shown):
        """The window's workspace came on a screen (or went): by default refresh at once, so the first
        frame shown is current."""
        if shown:
            self.refresh()

    def key(self, keyval, state):
        """A key the focused widget didn't use. Return True if handled."""
        return False

    def leave_text(self):
        """A click outside the text field that has the keyboard (the search…): where the focus goes
        instead. By default nowhere, so the panel's keys work again; a view with a list can focus it."""
        self.window.set_focus(None)

    # -- provided by the host --
    def say(self, msg, kind="ok", seconds=4):
        """A message on the status line, or over a window without one; kind "bad" shows it in red. It clears itself after seconds."""
        self.host.say(msg, kind, seconds)

    def wait_for(self, *what):
        """In build(): the page isn't shown until ready() was called for each of these names (ViewHost.cover). For what
        would move or swap the page a moment after it opened (a list read in a thread), not for what only fills in."""
        self.host.wait_for(*what)

    def ready(self, what):
        """What wait_for() named is on the page (or won't come). Any number of times."""
        self.host.ready(what)

    def typing(self):
        """True while a text field has the keyboard (so letter shortcuts stay off)."""
        return self.host.typing()

    def set_subtitle(self, text):
        """Change the line next to the title (only in the panel's own window; tiles have none)."""
        if self.host and self.host.view is self:
            self.host.subtitle_label.set_text("" if self.host.title_tip(text) else text)

    def close(self):
        """Done with the panel (after "go to workspace", focusing a window…): closes a popup,
        does nothing inside the Control Center."""
        self.host.close_view()

    @property
    def window(self):
        return self.host.win


HYPR_SETTINGS = os.path.expanduser("~/.config/hypr/settings.json")


def panels_settings():
    """System Settings → Appearance → Panels, as settings.json keeps it."""
    import json
    try:
        return json.load(open(HYPR_SETTINGS)).get("panels", {})
    except (OSError, ValueError):
        return {}


def backdrop_setting():
    """What goes behind a popup, from System Settings → Appearance → Panels: (on, darken 0-1). Its blur is
    the windows' (Hyprland's, Appearance → Blur): the backdrop is a see-through window Hyprland blurs."""
    p = panels_settings()
    on = p.get("backdrop", True) not in (False, "off")
    return on, max(0.0, min(float(p.get("darken", 0.25)), 0.9))


def animations_on():
    """Settings → Appearance → Animations: with Hyprland's off, a style's own small ones are too."""
    import json
    try:
        return json.load(open(HYPR_SETTINGS)).get("hypr", {}).get("animations:enabled", True) not in (False, "false", 0)
    except (OSError, ValueError):
        return True


def blur_settings():
    """Hyprland's window blur (enabled, size, passes, brightness, contrast): settings.json's values over
    modules/decorations.lua's."""
    import json
    blur = {"enabled": True, "size": 6, "passes": 3, "brightness": 0.60, "contrast": 0.75}   # decorations.lua
    try:
        h = json.load(open(HYPR_SETTINGS)).get("hypr", {})
        blur.update({k.split(":")[-1]: v for k, v in h.items() if k.startswith("decoration:blur:")})
    except (OSError, ValueError):
        pass
    blur["enabled"] = blur["enabled"] not in (False, "false", 0)
    return blur


def window_blur():
    """Hyprland's window blur as a radius in px (0 when off), for blurs GTK draws itself (a dialog over
    a panel's own content): size × passes, which looks about as soft as Hyprland's at the usual settings."""
    blur = blur_settings()
    return int(blur["size"]) * int(blur["passes"]) if blur["enabled"] else 0


sys.path.insert(0, os.path.join(LIB, "hypr"))
from hyprsock import request as hypr_socket   # one request ("j/clients", "dispatch …"), its reply as text
from hyprsock import query as hypr_query       # one question ("clients"), its answer parsed


DOCK = os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "panels-dock")   # a minimized window's icon, by its address
DOCK_SPACE = "special:panels"   # where they wait; windock.py lists what's on it


def undock(address):
    """A window out of the dock, onto the workspace in view, and to the front (also when it wasn't docked)."""
    here = next((m["activeWorkspace"] for m in (hypr_query("monitors") or []) if m["focused"]), None)
    if here:
        place = str(here["id"]) if here["id"] > 0 else "name:" + here["name"]
        hypr_socket(f'dispatch hl.dsp.window.move({{ workspace = "{place}", follow = false, window = "address:{address}" }})')
    hypr_socket(f'dispatch hl.dsp.focus({{ window = "address:{address}" }})')
    hypr_socket("dispatch hl.dsp.window.bring_to_top()")   # the one just focused


def hypr_events(win, wanted, on_event):
    """Follow Hyprland's event socket while win is open: on_event(line) on the main thread for each
    event line starting with one of wanted (bytes). The thread ends when the window closes."""
    import socket, threading
    path = f"{os.environ.get('XDG_RUNTIME_DIR', '/tmp')}/hypr/{os.environ.get('HYPRLAND_INSTANCE_SIGNATURE', '')}/.socket2.sock"
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        sock.connect(path)
    except OSError:
        sock.close()
        return False
    alive = [True]

    def stop(*_):
        # left running, every closed file dialog kept its thread, its widgets and its handler
        alive[0] = False
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
    win.connect("unrealize", stop)   # closed (destroy waits for the last Python reference)

    def watch():
        with sock:
            try:
                buf = b""
                while chunk := sock.recv(4096):
                    buf += chunk
                    *events, buf = buf.split(b"\n")
                    for e in events:
                        if e.startswith(wanted):
                            GLib.idle_add(lambda e=e: alive[0] and on_event(e) and False)
            except OSError:
                pass
    threading.Thread(target=watch, daemon=True).start()
    return True


class Backdrop(Gtk.Widget):
    """Behind a popup: the screen as it was when the popup opened, blurred and darkened. A still picture
    (grim), blurred once by GTK: Hyprland blurring the live screen under a see-through
    backdrop redid a full-screen blur on every frame anything behind drew (a web page), and the GT 1030
    dropped frames. Without a picture (grim failed) it's that see-through window, Hyprland blurring it.
    The bar is in it too: it's on the bottom layer (config/waybar/config.jsonc), under windows."""

    def __init__(self, darken):
        super().__init__(hexpand=True, vexpand=True)
        self.darken = self.usual = darken
        self.picture = None

    def set_picture(self, texture):
        """The screen behind, as a texture; its blur and colour are Hyprland's (Appearance → Blur)."""
        blur = blur_settings()
        if not blur["enabled"]:
            return False
        self.picture = texture
        # Hyprland's dual-Kawase blur spreads about size × 2^passes px; GTK's radius is twice that to look
        # as soft (at size 1 × 4 passes, half that left the text behind readable)
        self.radius = int(blur["size"]) * 2 ** int(blur["passes"]) * 2
        # and its colour: contrast around mid-grey, then the brightness (Hyprland's blur shaders)
        k, c = float(blur["brightness"]), float(blur["contrast"])
        self.matrix = Graphene.Matrix().init_from_float([k * c, 0, 0, 0, 0, k * c, 0, 0, 0, 0, k * c, 0, 0, 0, 0, 1])
        self.offset = Graphene.Vec4().init(k * 0.5 * (1 - c), k * 0.5 * (1 - c), k * 0.5 * (1 - c), 0)
        self.queue_draw()
        return True

    def set_opaque(self, on):
        """Nothing behind shows (Setups while it opens windows), or back to the usual see-through."""
        self.darken = 1 if on else self.usual
        self.queue_draw()

    def do_snapshot(self, snap):
        w, h = self.get_width(), self.get_height()
        if self.picture:   # drawn past the edges by the radius, so the blur there takes real pixels, not black
            r = self.radius * 2
            snap.push_clip(Graphene.Rect().init(0, 0, w, h))
            snap.push_color_matrix(self.matrix, self.offset)
            snap.push_blur(self.radius)
            snap.append_scaled_texture(self.picture, Gsk.ScalingFilter.LINEAR,
                                       Graphene.Rect().init(-r, -r, w + 2 * r, h + 2 * r))
            snap.pop()
            snap.pop()
            snap.pop()
        dark = Gdk.RGBA()
        dark.parse(recolor(f"rgba(22, 22, 30, {self.darken})"))
        snap.append_color(dark, Graphene.Rect().init(0, 0, w, h))


class ViewHost:
    """What hosts a view: its window (the header with the title, the view, the status line with its hints),
    a popup's backdrop, the keys, say() and typing(). PanelApp is one (a panel, one per process); the file
    picker (pickergui.py) makes one per dialog. app: the Gtk.Application the windows belong to. toggle: Esc
    and Close close the window."""
    toggle = True
    status_timer = 0
    backdrop = None

    COVER_MS = 500     # the longest a page waits for what it named (View.wait_for): then it shows as far as it is
    SIZE_MS = 120      # …and for the window's own size (cover)
    awaited = frozenset()
    covered = None     # the widget held back meanwhile
    layouts = 0        # the sizes Hyprland gave the window since it opened

    windowed = False   # a floating window (View.floats): set by PanelApp, a dialog or a workspace app isn't one
    filled = False     # a workspace app in a style: the same frame, filling its workspace (nothing to minimize or close)

    def title_tip(self, text):
        """True when text is what the panel is for (its class's own subtitle), not how things are now: the title's tooltip."""
        return hushed(text) and text == getattr(type(self.view), "subtitle", None)

    def window_bar(self, extra):
        """A floating window's title bar, after DevFlow's: drag it to move the window, double-click it to fill
        the screen. Hyprland does the moving, and the resizing at the edges (resize_on_border)."""
        name = label(self.view.title, "win-title")
        name.set_hexpand(False)
        name.set_tooltip_text(self.view.subtitle if self.title_tip(self.view.subtitle) else None)
        self.subtitle_label.set_xalign(0)
        self.subtitle_label.set_hexpand(True)
        tools = box(False, 2, button("", self.minimize, "flat", icon="\uf068", tooltip="Minimize (Ctrl+M)"),
                    button("", self.win.close, "flat", icon="\uf00d", tooltip="Close (Esc)"), classes=("win-tools",))
        tools.set_visible(not self.filled)
        bar = box(False, 10, *([icon(self.view.icon, "head-icon")] if self.view.icon else []), name, self.subtitle_label, *extra, tools,
                  classes=("win-bar",))
        for w in list(bar) + list(tools):
            w.set_valign(Gtk.Align.CENTER)
            if isinstance(w, Gtk.Button):
                w.set_focusable(False)   # as in the other header (build_window)
        return bar if self.filled else Gtk.WindowHandle(child=bar)

    def minimize(self):
        """Into the dock (windock.py): the window waits, as it is, on a hidden workspace of Hyprland's, so it
        comes back at its place and size. Its timers rest meanwhile (watch_shown)."""
        me = self.popup_client()
        if not me:
            return
        os.makedirs(DOCK, exist_ok=True)
        with open(os.path.join(DOCK, me["address"]), "w") as f:   # what the dock can't ask Hyprland
            f.write(self.view.icon or "\uf2d0")
        hypr_socket(f'dispatch hl.dsp.window.move({{ workspace = "{DOCK_SPACE}", follow = false, window = "address:{me["address"]}" }})')
        subprocess.Popen([sys.executable, os.path.join(LIB, "panels", "windock.py")], start_new_session=True,
                         env={**os.environ, "LD_PRELOAD": "/usr/lib/libgtk4-layer-shell.so",
                              # a small bar that hardly changes: drawn without the graphics card, whose driver
                              # takes most of a window's memory
                              "GSK_RENDERER": "cairo", "GDK_DISABLE": "vulkan,gl"})   # ends at once if it's up

    def bring_back(self):
        """Its shortcut again: out of the dock, or to the front."""
        me = self.popup_client()
        if me:
            undock(me["address"])

    def dress(self):
        """What only Hyprland can give a window, once it has it: DevFlow's corners, larger than the other
        windows' (Terminal: square), and solid (windowrules.lua makes every window a little see-through; text showed through text)."""
        me = self.popup_client()
        for prop, value in (("rounding", 0 if themelib.style() == themelib.TERMINAL else 16), ("opaque", 1)) if me else ():
            hypr_socket(f'dispatch hl.dsp.window.set_prop({{ window = "address:{me["address"]}", prop = "{prop}", value = "{value}" }})')
        self.dress_tries = getattr(self, "dress_tries", 0) + 1
        return not me and self.dress_tries < 100

    # ---- the first picture: the page as it stays ---------------------------------------------------
    # A window drew what it had, then its page again as the threads answered: Databases every group unfolded, then
    # folded; Projects "No project chosen", then the project. So what a view waits for holds its page back (see-through:
    # the window itself is there at once), and it shows whole, in place.
    def wait_for(self, *what):
        if self.covered is None and not self.win.get_mapped():   # only as it opens: a page on show stays on show
            self.awaited = self.awaited | set(what)

    def ready(self, what):
        self.awaited = self.awaited - {what}
        if self.covered is not None and not self.awaited:
            self.uncover()

    def cover(self, *_):
        """The window is being mapped. A workspace app also waits for its size: Hyprland asks a new tiled window for its
        place without the border taken off, then again 2 px smaller, and everything moved by those."""
        if "Wayland" not in type(self.win.get_display()).__name__:   # a snapshot, off-screen
            self.awaited = frozenset()
            return
        if self.filled and self.layouts < 2:
            self.awaited = self.awaited | {"size"}
            GLib.timeout_add(self.SIZE_MS, lambda: self.ready("size") or False)   # one size only: it was right
        if self.awaited:
            self.covered = self.outer if self.filled else self.page_body
            self.covered.set_opacity(0)
            self.covered.set_can_target(False)   # no click on what isn't seen
            GLib.timeout_add(self.COVER_MS, lambda: self.uncover() or False)

    def uncover(self):
        self.awaited = frozenset()
        if self.covered is not None:
            self.covered.set_opacity(1)
            self.covered.set_can_target(True)
            self.covered = None

    def sized(self, *_):
        self.layouts += 1
        if self.layouts >= 2:
            self.ready("size")

    def watch_size(self, *_):
        self.layouts = 0
        self.win.get_surface().connect("layout", self.sized)

    def build_window(self, application, size):
        self.win = Gtk.ApplicationWindow(application=application, title=self.view.title, decorated=False)
        self.win.add_css_class("panel")
        modern = True
        if themelib.style() != themelib.TERMINAL and animations_on():
            self.win.add_css_class("motion")   # the only windows a style may animate anything in
        self.win.set_default_size(*self.first_size(size))

        lead = box(False, 10, *([icon(self.view.icon, "head-icon")] if self.view.icon else []),
                   label(self.view.title, "title"))
        about = self.view.subtitle if self.title_tip(self.view.subtitle) else ""
        self.subtitle_label = label("" if about else self.view.subtitle, "dim", xalign=1.0, ellipsize=True)
        extra = self.view.header_extra()
        close = button("Close", self.win.close, "flat", tooltip="Esc")
        # the header's buttons never take the focus: GTK gives a new window's focus to its first focusable
        # widget, and Enter would then press Close (or Tidy, Wiremix…) instead of reaching the panel
        # (Network's "Manage connections", the theme picker). They're clicked, or have their own key.
        for b in [close] + extra:
            if isinstance(b, Gtk.Button):
                b.set_focusable(False)
        framed = self.windowed or self.filled and self.view.header   # the Control Center: its cards are its frame
        if framed:
            self.win.add_css_class("windowed")
            head = self.window_bar(extra)
        else:
            head = self.panel_head(lead, extra, close)

        # the hints (or a message) shorten with … at the window's width: a long line of hints set the window's
        # minimum width, wider than a 1366 px screen, and the panel's right edge was cut off
        self.status = label("", "foot", ellipsize=True)
        self.status.set_visible(self.view.footer)
        body = self.view.build_modern() if modern and self.view.build_modern else self.view.build()
        body.set_vexpand(True)
        if modern and self.view.framed and (framed or self.view.header):   # a popup's too: the same page in every window
            body = box(True, 0, body, classes=("win-card", *(("edge",) if self.view.edge else ())))
            if self.view.edge == "clip":
                body.set_overflow(Gtk.Overflow.HIDDEN)
        self.show_hints()
        self.page_body = body
        self.win.connect("realize", self.watch_size)
        self.win.connect("map", self.cover)
        self.outer = box(True, 0, *([head] if self.view.header or framed else []), body, self.status)
        self.over = over = Gtk.Overlay(child=self.outer)
        self.win.set_child(over)
        self.win.panel_host = self   # popups.Ask draws in it
        self.toast_words = label("", wrap=True)
        self.toast_words.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        self.toast_icon = Gtk.Box(valign=Gtk.Align.CENTER)
        self.toast = box(False, 10, self.toast_icon, self.toast_words, classes=("toast",))
        self.toast.set_halign(Gtk.Align.CENTER)
        self.toast.set_valign(Gtk.Align.END)
        self.toast.set_margin_bottom(12)
        self.toast.set_can_target(False)   # what's under it stays usable
        self.toast.set_visible(False)
        over.add_overlay(self.toast)
        self.tips = tips.Tips(self.win, over)

        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._on_key)
        self.win.add_controller(keys)
        # a click anywhere outside the focused text field leaves it, as in a browser: GTK only moves the
        # focus to what takes it, so a click on a label, a gap or the page left the keys going into the search
        click = Gtk.GestureClick(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        click.connect("pressed", self._on_click)
        self.win.add_controller(click)
        self.timer, self.timer_every = 0, 0
        self.arm_timer()
        return self.win

    def first_size(self, size):
        """The size of the window's first frame, in px: a share of the screen (0.75, 0.82) worked out as its rule in
        windowrules.lua does. Hyprland shows a new window as it comes and then resizes it to the rule: another size here
        is a jump just after it opens."""
        if max(size) > 1:
            return size
        w, h, _ = self.focused_monitor() or (1366, 768, "")
        return int(w * size[0] + 0.5), int(h * size[1] + 0.5)

    def panel_head(self, lead, extra, close):
        """The other panels' header: the title, and a line under it that is blue below the title."""
        top = box(False, 12, lead, self.subtitle_label, *extra, *([close] if self.toggle else []))
        under_lead = Gtk.Box(css_classes=["head-line-lead"])
        group = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)   # blue exactly under icon + title
        group.add_widget(lead)
        group.add_widget(under_lead)
        underline = box(False, 0, under_lead, Gtk.Box(hexpand=True, css_classes=["head-line"]))
        underline.set_margin_top(8)
        return box(True, 0, top, underline, classes=("head",))

    TALLEST = 660

    def fit(self):
        """The window as tall as its view (View.fits). Hyprland sizes every panel by a rule, so the rule says it: a
        named one, each time in place of the last. Called again when what's shown changes while it's open."""
        if not self.view.fits:
            return
        w = self.view.fits
        h = min(self.outer.measure(Gtk.Orientation.VERTICAL, w)[1], self.TALLEST)
        self.win.set_default_size(w, h)
        if "Wayland" not in type(self.win.get_display()).__name__:   # a snapshot, off-screen
            return
        name = self.win.get_application().get_application_id()
        hypr_socket(f"eval hl.window_rule({{ name = '{name}-fit', match = {{ tag = 'floating-window', "
                    f"class = '^({name.replace('.', '[.]')})$', title = 'negative:^(panels-backdrop)$' }}, size = {{ {w}, {h} }} }})")
        me = self.win.get_mapped() and self.popup_client()
        if me:
            at = f'window = "address:{me["address"]}"'
            hypr_socket(f"dispatch hl.dsp.window.resize({{ x = {w}, y = {h}, {at} }})")
            hypr_socket(f"dispatch hl.dsp.window.center({{ {at} }})")

    def present(self):
        """Show the window: a popup over its backdrop (the screen blurred and darkened, a click on it
        closes the popup), pinned above it; without a backdrop, just the window."""
        self.fit()
        if self.backdrop:   # the popup goes up once the backdrop is there, so it's the one on top
            self.win.add_css_class("over-backdrop")
            self.take_picture()
            self.win.connect("close-request", lambda *_: self.backdrop.destroy() or False)
            self.backdrop.connect("map", lambda *_: GLib.idle_add(lambda: self.win.present() or False))
            self.win.connect("map", lambda *_: GLib.timeout_add(30, self.pin_over_backdrop))
            self.backdrop.present()
        else:
            self.win.present()

    def make_backdrop(self):
        """A window over the whole screen, under the popup: the screen's picture blurred and darkened
        (Backdrop). Titled "panels-backdrop": modules/windowrules.lua sizes it. A click on it closes the
        popup. The picture is taken now, in the background, while the popup's window is built; present()
        collects it."""
        on, darken = backdrop_setting()
        if not on:
            return None
        win = Gtk.ApplicationWindow(application=self.app, title="panels-backdrop", decorated=False)
        win.add_css_class("backdrop")
        mon = self.focused_monitor()
        self.grim = None
        if mon and self.backdrop_shown(mon[2]):   # over another popup: its backdrop shows through this one,
            win.set_default_size(*mon[:2])        # and that popup hides meanwhile (hide_under)
            win.add_css_class("clear")
            darken = 0
        elif mon:   # full size from its first frame: Hyprland stretches a smaller first frame to the rule's
            win.set_default_size(*mon[:2])   # size (a zoomed-in corner)
            try:   # no cursor (grim's default); full size and uncompressed: grim's own scaling to a quarter
                # took 100-300 ms, the whole picture 20-40
                self.grim = subprocess.Popen(["grim", "-o", mon[2], "-t", "ppm", "-"],
                                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            except OSError:
                pass
        win.set_child(Backdrop(darken))
        click = Gtk.GestureClick()
        click.connect("pressed", lambda *_: self.close_from_backdrop())
        win.add_controller(click)
        keys = Gtk.EventControllerKey()   # focused for a moment by that click: Esc there closes too
        keys.connect("key-pressed", self._on_key)
        win.add_controller(keys)
        return win

    def backdrop_shown(self, monitor):
        """Is another popup's backdrop up on this monitor's workspace (any process: the file picker is one)?"""
        try:
            ws = next(m["activeWorkspace"]["id"] for m in (hypr_query("monitors") or [])
                      if m["name"] == monitor)
            return any(c["title"] == "panels-backdrop" and c["workspace"]["id"] == ws
                       for c in (hypr_query("clients") or []))
        except (ValueError, StopIteration, KeyError):
            return False

    def hide_under(self):
        """While a popup opened after this one is up, this one is hidden (unmapped): it's pinned, so it stayed
        above the newer popup's backdrop and showed through that popup (an opacity didn't do: Hyprland's
        applies to the focused window only, GTK's toplevel one not at all). The backdrops opened after this
        popup are the ones over it (a newer popup's own is clear: make_backdrop); it's back, pinned again
        (pin_over_backdrop on map), when they're all gone. Hyprland reuses a closed window's address."""
        try:
            older = {c["address"][2:] for c in (hypr_query("clients") or [])
                     if c["title"] == "panels-backdrop"}
        except (ValueError, KeyError):
            older = set()
        over = set()

        def changed(e):
            kind, _, rest = e.decode(errors="replace").partition(">>")
            addr = rest.split(",", 1)[0]
            if kind == "openwindow" and rest.endswith(",panels-backdrop") and addr not in older:
                over.add(addr)
                self.win.set_visible(False)
            elif kind == "closewindow" and addr in over:
                over.discard(addr)
                if not over:
                    self.win.present()
            elif kind == "closewindow":
                older.discard(addr)
        hypr_events(self.win, (b"openwindow>>", b"closewindow>>"), changed)

    def focused_monitor(self):
        """The focused monitor's size in layout px and its name (width, height, name), or None."""
        try:
            m = next(m for m in (hypr_query("monitors") or []) if m["focused"])
            return round(m["width"] / m["scale"]), round(m["height"] / m["scale"]), m["name"]
        except (ValueError, StopIteration, KeyError, ZeroDivisionError):
            return None

    def take_picture(self):
        """The backdrop's picture from make_backdrop's grim. Without one (grim missing or failed, blur off)
        the backdrop stays see-through and Hyprland blurs it live, as before."""
        grim, self.grim = getattr(self, "grim", None), None
        if grim is None:
            return
        try:
            ppm = grim.communicate(timeout=1)[0]
            texture = None
            if grim.returncode == 0 and ppm:   # "P6\nwidth height\n255\n", then the pixels
                _p6, dims, _max, pixels = ppm.split(b"\n", 3)
                w, h = map(int, dims.split())
                texture = Gdk.MemoryTexture.new(w, h, Gdk.MemoryFormat.R8G8B8, GLib.Bytes.new(pixels), w * 3)
        except (subprocess.TimeoutExpired, ValueError):
            grim.kill()
            texture = None
        if texture and self.backdrop.get_child().set_picture(texture):
            self.backdrop.add_css_class("frozen")

    def popup_client(self):
        try:
            return next(c for c in (hypr_query("clients") or [])
                        if c["pid"] == os.getpid() and c["title"] == self.win.get_title() and c["floating"])
        except (ValueError, StopIteration):
            return None

    def pin_over_backdrop(self):
        """Pin the popup once Hyprland has it: a click on the backdrop focuses and raises the backdrop,
        and a pinned window stays above it (no frame of the popup hidden, as the click closes it). Pinned
        also means it would follow a workspace switch without its backdrop, so it's unpinned while
        another workspace shows (watch_workspace)."""
        me = self.popup_client()
        if me:
            self.address, self.home = me["address"], me["workspace"]["name"]
            self.pin_tries = 0
            self.set_pinned(True)
            if not getattr(self, "watching", False):   # mapped again after hide_under: watched already
                self.watching = True
                self.watch_workspace()
                self.hide_under()
            return False
        self.pin_tries = getattr(self, "pin_tries", 0) + 1
        return self.pin_tries < 30   # Hyprland lists a new window within a few tries of 30 ms

    def set_pinned(self, on):
        """Pin / unpin the popup (Hyprland's pin toggles: its state is read first). Unpinned, it goes back
        to the workspace it opened on: a pinned window moves along to every workspace shown."""
        me = self.popup_client()
        if not me or me["pinned"] == on:
            return
        hypr_socket(f'dispatch hl.dsp.window.pin({{ window = "address:{self.address}" }})')
        if not on:
            hypr_socket(f'dispatch hl.dsp.window.move({{ workspace = "{self.home}", follow = false, '
                        f'window = "address:{self.address}" }})')

    def watch_workspace(self):
        """The popup stays on its workspace with its backdrop: another workspace shown unpins it there,
        its own shown again pins it back above the backdrop."""
        def moved(e):
            if not getattr(self, "full", False):   # fullscreen, it stays unpinned (set_fullscreen)
                self.set_pinned(e[len(b"workspace>>"):].decode(errors="replace") == self.home)
        hypr_events(self.win, (b"workspace>>",), moved)

    def watch_shown(self):
        """A workspace app (the Control Center, Projects, Docker…) stays open on its workspace: while
        that isn't on a screen, refresh() pauses (hidden_refresh() instead) and nobody sees the work.
        Nor while another window is in front of it on a monocle workspace (Docker and Dokploy share 9)."""
        self.shown, self.check_queued = True, False
        self.me = None   # this window as Hyprland lists it: its address, workspace, pinned
        self.monocle = False   # it's tiled on a monocle workspace: a focus change may hide or show it

        def changed(e):
            if e.startswith(b"activewindowv2>>") and not self.monocle:
                return   # only decides which window of a monocle workspace shows
            if e.startswith((b"movewindowv2>>", b"pin>>", b"openwindow>>", b"closewindow>>",
                             b"changefloatingmode>>")):
                addr = "0x" + e.split(b">>", 1)[1].split(b",", 1)[0].decode(errors="replace")
                if self.me is not None and addr != self.me["address"]:
                    return   # another window: where this one is didn't change
                self.me = None   # this one moved (or isn't known yet): look it up again
            if not self.check_queued:   # one check for a burst of events
                self.check_queued = True
                GLib.idle_add(self.check_shown)
        hypr_events(self.win, (b"workspace", b"focusedmon", b"activespecial", b"movewindowv2>>",
                               b"openwindow>>", b"closewindow>>", b"pin>>", b"changefloatingmode>>",
                               b"activewindowv2>>"), changed)

    def check_shown(self):
        self.check_queued = False
        if not self.win:   # closed since it was queued (AppWindow)
            return False
        try:
            mons = hypr_query("monitors") or []
            if self.me is None:   # the client list only when this window moved: a workspace switch
                self.me = next((c for c in (hypr_query("clients") or [])   # needs monitors only
                                if c["pid"] == os.getpid() and c["title"] == self.win.get_title()), None)
            me = self.me
            on = {m["activeWorkspace"]["id"] for m in mons} | {m["specialWorkspace"]["id"] for m in mons}
            shown = me is None or me["pinned"] or me["workspace"]["id"] in on   # unknown: as before
            ws = shown and me and not me["floating"] and next(
                (w for w in (hypr_query("workspaces") or []) if w["id"] == me["workspace"]["id"]), None)
            self.monocle = bool(ws) and ws.get("tiledLayout") == "monocle"
            if self.monocle and ws["lastwindow"] != me["address"]:
                shown = False   # behind the workspace's front window
        except (ValueError, KeyError, TypeError):
            shown = True
        if shown != self.shown:
            self.shown = shown
            self.arm_timer()
            self.view.shown_changed(shown)
        return False

    def set_backdrop_opaque(self, on):
        """The backdrop hides the screen behind the popup completely (on) or as usual."""
        if self.backdrop:
            self.backdrop.get_child().set_opaque(on)

    def close_from_backdrop(self):
        """A click on the backdrop. The popup is pinned (pin_over_backdrop), so it stays above the
        backdrop that click raised; both close, the popup fading out over the backdrop as with Esc."""
        self.win.close()

    def arm_timer(self):
        """The refresh timer at the view's pace: its interval while shown; hidden, its hidden_interval
        (none at all for most views: an idle panel on another workspace doesn't wake up)."""
        every = self.view.interval if getattr(self, "shown", True) else self.view.hidden_interval
        if every == self.timer_every:
            return
        if self.timer:
            GLib.source_remove(self.timer)
        self.timer = GLib.timeout_add(int(every * 1000), self._tick) if every else 0
        self.timer_every = every

    def _tick(self):
        if not self.win:
            self.timer, self.timer_every = 0, 0
            return False
        (self.view.refresh if getattr(self, "shown", True) else self.view.hidden_refresh)()
        return True

    def set_fullscreen(self, on):
        """The window over the whole screen, or back. Hyprland won't make a pinned window fullscreen
        (a popup over its backdrop is pinned: pin_over_backdrop), so it's unpinned for the while."""
        self.full = on
        if on and self.backdrop:
            self.set_pinned(False)
        (self.win.fullscreen if on else self.win.unfullscreen)()
        if not on and self.backdrop:
            GLib.timeout_add(150, lambda: self.set_pinned(True) or False)   # once it's floating again

    def _on_key(self, _ctrl, keyval, _code, state):
        if keyval == Gdk.KEY_Escape and getattr(self, "full", False):   # Esc leaves fullscreen first
            self.set_fullscreen(False)
            return True
        if keyval == Gdk.KEY_Escape and self.toggle and not self.typing():
            self.win.close()
            return True
        if self.view.key(keyval, state):
            return True
        if self.windowed and keyval == Gdk.KEY_m and state & Gdk.ModifierType.CONTROL_MASK:
            self.minimize()
            return True
        if keyval == Gdk.KEY_F11:   # any panel: F11 fullscreen (a viewer's own f / F11 hides its chrome too)
            self.set_fullscreen(not getattr(self, "full", False))
            return True
        return False

    def _on_click(self, _gesture, _n, x, y):
        # the outermost text field around the focus: an entry's own Gtk.Text is one too, and its icons
        # (the search glass, the clear button) are inside the entry but not inside its text
        field, w = None, self.win.get_focus()
        while w is not None:
            if isinstance(w, Gtk.Editable):
                field = w
            w = w.get_parent()
        hit = self.win.pick(x, y, Gtk.PickFlags.DEFAULT)
        if field is not None and not (hit is not None and (hit is field or hit.is_ancestor(field))):
            self.view.leave_text()

    def close_view(self):
        if self.toggle:
            self.win.close()

    def say(self, msg, kind="ok", seconds=4):
        if not self.view.footer:   # a line that comes and goes would push everything up
            return self.show_toast(msg, kind, seconds)
        self.status.set_text(msg)
        self.status.remove_css_class("bad")
        if kind == "bad":
            self.status.add_css_class("bad")
        if self.status_timer:
            GLib.source_remove(self.status_timer)

        def clear_msg():
            self.status_timer = 0
            self.show_hints()
            return False
        self.status_timer = GLib.timeout_add(seconds * 1000, clear_msg)

    def show_toast(self, msg, kind, seconds):
        if self.status_timer:
            GLib.source_remove(self.status_timer)
            self.status_timer = 0
        if not msg:
            return self.end_toast()
        while self.toast_icon.get_first_child():
            self.toast_icon.remove(self.toast_icon.get_first_child())
        self.toast_icon.append(icon("\uf071" if kind == "bad" else "\uf058", size=16))
        (self.toast.add_css_class if kind == "bad" else self.toast.remove_css_class)("bad")
        within = self.view.toast_in
        over = within if within and within.get_mapped() else self.over
        if self.toast.get_parent() is not over:
            self.toast.get_parent().remove_overlay(self.toast)
            over.add_overlay(self.toast)
        self.toast.set_visible(True)
        tips.snug(self.toast_words, msg, 56)
        GLib.idle_add(lambda: (self.status_timer and self.toast.add_css_class("shown")) and False)
        self.status_timer = GLib.timeout_add(seconds * 1000, self.end_toast)

    def end_toast(self):
        """It fades, then goes, unless another came meanwhile."""
        self.status_timer = 0
        self.toast.remove_css_class("shown")
        GLib.timeout_add(160, lambda: (self.status_timer or self.toast.set_visible(False)) and False)
        return False

    def show_hints(self):
        self.status.remove_css_class("bad")
        self.status.set_visible(self.view.footer)
        self.status.set_markup(hint_markup(self.view.hints))

    def typing(self):
        w = self.win.get_focus() if self.win else None
        while w is not None:
            if isinstance(w, Gtk.Editable):
                return True
            w = w.get_parent()
        return False


class PanelApp(ViewHost, Gtk.Application):
    """A window hosting one view. toggle=True (popups): running the panel again while it's open
    closes it, and Esc closes it. toggle=False (the Docker panel and Control Center, which are
    their workspace's app): running it again just brings it up."""

    def __init__(self, view, app_id, size=(900, 560), toggle=True):
        super().__init__(application_id=app_id, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.view, self.size, self.toggle = view, size, toggle
        self.app = self
        view.host = self
        self.win = None
        self.status_timer = 0

    def do_activate(self):
        if self.win:
            if self.windowed and not self.win.is_active():
                self.bring_back()
            else:
                self.win.close() if self.toggle else self.win.present()
            return
        self.windowed, self.filled = self.toggle and self.view.floats, not self.toggle
        install_css(self.view.css, panel_module(self.view))
        self.backdrop = self.make_backdrop() if self.toggle and self.view.backdrop and not self.windowed else None
        self.build_window(self, self.size)
        self.present()
        if self.windowed:
            GLib.timeout_add(20, self.dress)
        if not self.toggle or self.windowed:
            self.watch_shown()


_libc = None


def collect():
    """The garbage collector, then glibc gives what's free back to the system: it keeps freed memory for
    reuse, so a panel stayed as big as its busiest moment (a big folder, a dialog since closed). True,
    for a GLib timer."""
    global _libc
    if _libc is None:
        import ctypes
        _libc = ctypes.CDLL("libc.so.6")
    gc.collect()
    _libc.malloc_trim(0)
    return True


class AppWindow(ViewHost):
    """One of a WindowsApp's windows: a workspace app's (toggle=False), with its own window class. Closed
    while another of the app's is open, it's only hidden, its view paused, and shown again as it was (a
    view's model runs threads for good: a new one per reopen would leave the old ones running)."""
    toggle = False

    def __init__(self, app, make, app_id, size):
        self.app, self.make, self.app_id, self.size = app, make, app_id, size
        self.win = self.view = None
        self.hidden = False

    def open(self, first=False):   # first: as the app starts, with others (WindowsApp.front)
        if self.win and self.hidden:   # back as it was
            self.hidden = False
            self.win.present()
            if self.unrealized:   # that ended its event watch (hypr_events): a new one
                self.watch_shown()
            # the view resumes once Hyprland lists the window again (check_shown: shown, paused here)
            self.unrealized, self.shown, self.me = False, False, None
            GLib.timeout_add(150, self.check_shown)
            return
        if self.win:
            self.win.present()
            return
        self.view = self.make()
        self.view.host = self
        self.filled = True
        self.build_window(self.app, self.size)
        if first:
            self.wait_for("front")
        # its own class (window rules, workspaces.conf), though one process: the toplevel's app id, set on
        # map too, as GTK sets the application's again then (on realize alone it stayed sami.docker)
        self.win.connect("realize", self.set_app_id)
        self.win.connect("map", self.set_app_id)
        self.win.connect("close-request", self.closed)
        self.unrealized = False
        self.win.connect("unrealize", lambda *_: setattr(self, "unrealized", True))
        self.win.present()
        self.watch_shown()

    def set_app_id(self, win):
        surface = win.get_surface()
        if isinstance(surface, GdkWayland.WaylandToplevel):
            surface.set_application_id(self.app_id)

    def closed(self, win):
        if not any(w.win and not w.hidden for w in self.app.windows.values() if w is not self):
            self.app.quit()   # the last one: the process ends
            return False
        self.hidden = True
        win.set_visible(False)
        self.shown = False
        self.arm_timer()
        self.view.shown_changed(False)
        return True

    def check_shown(self):
        if self.hidden:   # not in Hyprland's list at all: stays paused
            self.check_queued = False
            return False
        return super().check_shown()


class WindowsApp(Gtk.Application):
    """Several workspace apps in one process (Docker and Dokploy: one Python and GTK instead of two).
    windows: {flag: (make, app id, size)}; the first run opens them all, a later `<file> --flag` brings up
    (or reopens) that one, `<file>` alone the first. The process ends with its last window."""

    def __init__(self, windows):
        first = next(iter(windows.values()))
        super().__init__(application_id=first[1], flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.windows = {flag: AppWindow(self, *w) for flag, w in windows.items()}
        self.started = False

    def front(self, first, tries=0):
        """The first window in front of the others once they're all open, before any of their pages shows: each came to
        the front as it opened (a monocle workspace shows the newest), so it was Docker, then Dokploy a moment later.
        Only while one of them has the keyboard: opened out of sight, or left meanwhile, the screen stays where it is."""
        mine = [c for c in (hypr_query("clients") or []) if c["pid"] == os.getpid()]
        if len(mine) < len(self.windows) and tries < 15:
            GLib.timeout_add(20, lambda: self.front(first, tries + 1))
            return False
        me = next((c for c in mine if c["class"] == first.app_id), None)
        if me and (hypr_query("activewindow") or {}).get("pid") == os.getpid():
            hypr_socket(f'dispatch hl.dsp.focus({{ window = "address:{me["address"]}" }})')
        for w in self.windows.values():
            if w.win:
                w.ready("front")
        return False

    def do_command_line(self, cmdline):
        if not self.started:
            self.started = True
            first = next(iter(self.windows.values())).make
            install_css(first.css, panel_module(first))
            # in their order, one after the other, so the workspace lists them in it
            self.hold()   # no window yet: the app would end before the first opens
            wins = list(self.windows.values())

            def start(i=0):
                wins[i].open(first=len(wins) > 1)
                if i + 1 < len(wins):
                    GLib.idle_add(start, i + 1)
                else:
                    self.release()
                    self.front(wins[0])
                return False
            GLib.idle_add(start)
            return 0
        args = cmdline.get_arguments()[1:]
        flag = next((a for a in args if a in self.windows), next(iter(self.windows)))
        self.windows[flag].open()
        return 0


def main_loop_gc():
    # Python's cyclic garbage collector runs on whichever thread happens to allocate, and the panels do
    # their slow work (git, docker, nvidia-smi) in threads: a closed popup's widgets (a cycle through
    # their own signal handlers) were once collected on a git thread, and GTK, which is main-thread
    # only, crashed (the Projects panel, SIGSEGV in gtk_list_box_remove_all). So the collector runs
    # only here, on the main loop, every half minute (a full pass over the heap: every few seconds kept
    # idle panels busy); plain reference counting still frees the rest.
    gc.disable()
    GLib.timeout_add_seconds(30, collect)


def run(view, app_id, size=(900, 560), toggle=True):
    main_loop_gc()
    PanelApp(view, app_id, size, toggle).run([])


def run_windows(windows):
    """WindowsApp: {flag: (make, app id, size)}, e.g. {"": (Docker, "sami.docker", …), "--dokploy": …}."""
    main_loop_gc()
    WindowsApp(windows).run(sys.argv)
