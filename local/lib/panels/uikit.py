# uikit.py — the reusable components built from gtkkit's controls: what panels otherwise each made themselves.
# Every one is on its page of the gallery (gallerygui.py, `uipreview`), in every state, and works in both styles.
#
#   busy(button, True)            working: the button keeps its width, shows a spinner, takes no clicks
#   confirm(text, ask, fn, …)     a button that asks once: press, then press again within 3 s
#   actions(cancel, …, save)      the buttons under a form or a dialog, on the right, the main one last
from gtkkit import GLib, Gtk, box, button

BUSY_AFTER = 500   # ms: anything quicker shows no spinner (it would only flash)


def busy(b, on):
    """While a button's work runs. The spinner is the one thing that may turn: it goes when the work ends."""
    if on == getattr(b, "is_busy", False):
        return
    b.is_busy = on
    if on:
        b.idle_child = b.get_child()
        b.set_size_request(b.get_width() or b.measure(Gtk.Orientation.HORIZONTAL, -1)[1], -1)
        b.set_can_target(False)
        b.add_css_class("busy")

        def show():
            b.busy_timer = 0
            b.set_child(Gtk.Spinner(spinning=True, halign=Gtk.Align.CENTER))
            return False
        b.busy_timer = GLib.timeout_add(BUSY_AFTER, show)
    else:
        if b.busy_timer:
            GLib.source_remove(b.busy_timer)
        b.set_child(b.idle_child)
        b.set_size_request(-1, -1)
        b.set_can_target(True)
        b.remove_css_class("busy")


def confirm(text, ask, fn, *classes, icon=None, seconds=3):
    """Asks before what can't be undone, on the button itself: the first press turns it red and says `ask`, a
    second one within `seconds` does it. It never gets narrower than either text, so nothing beside it moves."""
    pages = Gtk.Stack(hhomogeneous=True, transition_type=Gtk.StackTransitionType.NONE)
    for name, t in (("idle", text), ("ask", ask)):
        made = button(t, lambda: None, icon=icon)
        face = made.get_child()
        made.set_child(None)
        face.set_halign(Gtk.Align.CENTER)
        pages.add_named(face, name)
    timer = [0]

    def calm():
        if timer[0]:
            GLib.source_remove(timer[0])
            timer[0] = 0
        pages.set_visible_child_name("idle")
        b.remove_css_class("armed")

    def late():
        timer[0] = 0
        calm()
        return False

    def press():
        if timer[0]:
            calm()
            fn()
        else:
            b.add_css_class("armed")
            pages.set_visible_child_name("ask")
            timer[0] = GLib.timeout_add(int(seconds * 1000), late)
    b = button("", press, *(classes or ("danger",)))
    b.set_child(pages)
    b.connect("unrealize", lambda *_: calm())   # closed while asking: no timer left behind
    return b


def actions(*buttons):
    row = box(False, 8, *buttons, classes=("actions",))
    row.set_halign(Gtk.Align.END)
    return row
