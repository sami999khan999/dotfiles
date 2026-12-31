# folds.py — what a click folds or opens slides, in every panel: the rows come out from under their heading, what's below
# moves along, the arrow turns.
#
#   fold(head, lambda: self.paint(), key)   head: the widget the rows are under; the change repaints the list as before
#   fold(more, …, key, above=True)          "3 more" / "Show less": the rows come before the button
#   caret(key, on)                          the heading's arrow, turned while its rows show
#
# The panels make their lists again at a change, so nothing is resized row by row: the list has its new place at once, and
# only how it's drawn moves there, in three parts (the heading and over it, the rows, what's below). GTK keeps each row's
# drawing, so a frame costs next to nothing however long the list is. It needs scrolled() around it (FadeViewport draws
# through `drawn`), or a FoldList. Off with Settings → Animations.
from gi.repository import Graphene, Gtk

FOLD_MS = 220
_made = None   # the arrows made during a change: [(key, widget)]
_was = {}      # key → the way its arrow points


def caret(key, on, *classes, size=11):
    """A heading's arrow: right, turned down while its rows show. One that fold() changes turns there."""
    import gtkkit
    w = gtkkit.icon("\uf054", "fold-caret", *classes, size=size)
    turned = _made is not None and _was.get(key, on) != on
    _was[key] = on
    if turned:
        _made.append((w, on))
    if on != turned:   # (one that turns starts as it was)
        w.add_css_class("open")
    return w


def fold(head, change, key, above=False):
    """change() with what it folds or opens under head sliding."""
    global _made
    import gtkkit
    view = head and head.get_ancestor(gtkkit.FadeViewport)
    if not view or not view.get_mapped() or not gtkkit.animations_on():
        return change()
    slide = Slide(view, head, key, above)
    _made = slide.arrows
    try:
        change()
    finally:
        _made = None
    slide.start()


class Slide:
    def __init__(self, view, head, key, above=False):
        self.view, self.key, self.above, self.grown = view, key, above, 0
        self.listed = isinstance(view, FoldList)   # makes only the rows in view: what leaves it is drawn from the picture before
        self.what = view if self.listed else view.get_child()
        self.v = view.get_vadjustment().get_value()
        ok, p = self.what.compute_point(view, Graphene.Point())
        self.inset = (0, 0) if self.listed or not ok else (p.x, p.y + self.v)   # (a page's margins)
        if self.listed:
            self.edge = 0   # (FoldList.fold says)
        else:
            ok, b = head.compute_bounds(self.what)
            self.edge = (b.get_y() if above else b.get_y() + b.get_height()) if ok else 0
            self.tall = self.height()
        before = getattr(view, "slide", None)
        self.back = before if before and before.key == key and before.full else None   # turned round halfway
        ok, b = self.what.compute_bounds(self.what)
        self.at, self.size = (b.get_x(), b.get_y()), (b.get_width(), b.get_height())
        if self.listed:   # drawn here: what GTK keeps of it is gone once a click changed a line, and the slide showed nothing under the folder
            picture = Gtk.Snapshot()
            Gtk.ListView.do_snapshot(view, picture)
            self.old = picture.to_node()
        else:
            self.old = Gtk.WidgetPaintable.new(self.what).get_current_image()
        self.arrows, self.part, self.then, self.gone, self.full, self.tick = [], 0.0, None, 0, 0, 0

    def height(self):
        return self.what.measure(Gtk.Orientation.VERTICAL, self.view.get_width())[1]

    def start(self):
        if self.back:
            self.back.stop()
        elif (other := getattr(self.view, "slide", None)):
            other.stop()
        self.view.slide = self
        self.tick = self.view.add_tick_callback(self.step)
        self.view.queue_draw()

    def stop(self):
        if self.tick:
            self.view.remove_tick_callback(self.tick)
        self.tick, self.view.slide = 0, None
        self.turn()

    def turn(self):
        for w, on in self.arrows:
            (w.add_css_class if on else w.remove_css_class)("open")
        self.arrows = []

    def step(self, _w, clock):
        now = clock.get_frame_time() / 1000
        if self.then is None:   # its first frame: as it was
            self.then = now
            return True
        self.turn()
        # (the first frame, with the new rows made, is a slow one: its time isn't the slide's, or that began a third of the way in)
        self.gone += min(now - self.then, 34 if self.gone else 17)
        self.then = now
        self.part = min(1, self.gone / FOLD_MS)
        if self.part == 1:
            self.tick, self.view.slide = 0, None
        self.view.queue_draw()
        return self.part < 1

    def measure(self):
        """At the first drawing, with the new list in its place: how much came or went."""
        more = self.grown if self.listed else self.height() - self.tall
        self.opens, self.full = more > 0, abs(more)
        if self.above and not self.opens:
            self.edge -= self.full
        page = self.view.get_height()
        room = max(0, min(self.full, page - (self.inset[1] + self.edge - self.v)))   # (out of view the rest needs no time)
        self.start_at = min(self.back.shown, self.full) if self.back else 0 if self.opens else room
        self.end_at = room if self.opens else 0
        # folded near the list's end, the view has less to scroll: it goes there too, not at once
        self.jump = 0 if self.opens else self.view.get_vadjustment().get_value() - self.v
        if abs(self.jump) > self.full:   # (scrolled by something else)
            self.jump = 0

    def drawn(self, live, snap):
        """live(snapshot) draws the list as it is now."""
        if self.old is None:
            return live(snap)
        if not self.full:
            self.measure()
            if not self.full:
                self.old = None
                return live(snap)
        p = self.part * self.part * (3 - 2 * self.part)
        self.shown = e = round(self.start_at + (self.end_at - self.start_at) * p)
        shift = round(self.jump * (1 - p))
        top = shift + self.inset[1] - self.view.get_vadjustment().get_value()   # where the list begins, in the view
        w, h = self.view.get_width(), self.view.get_height()

        def band(y, to, draw, by):
            y, to = max(0, y), min(h, to)
            if to > y:
                snap.push_clip(Graphene.Rect().init(0, y, w, to - y))
                snap.save()
                snap.translate(Graphene.Point().init(0, by))   # (live draws from the view's top, old from the list's)
                draw(snap)
                snap.restore()
                snap.pop()

        def old(s):
            if self.listed:
                return s.append_node(self.old)
            s.translate(Graphene.Point().init(self.inset[0] + self.at[0], self.at[1]))
            self.old.snapshot(s, *self.size)
        was = top + (self.v if self.listed else 0)   # the picture before: a FoldList's is of the view, not of the whole list
        edge = top + self.edge
        band(0, edge, live, shift)
        band(edge, edge + e, *((live, shift) if self.opens else (old, was)))
        band(edge + e, h, *((old, was + e - self.start_at) if self.opens and self.listed else
                            (live, shift + e - (self.full if self.opens else 0))))


class FoldList(Gtk.ListView):
    __gtype_name__ = "FoldList"

    def fold(self, i, change, key):
        """The same for the line at i. Its lines are all as tall as each other."""
        import gtkkit
        tall = next((r.get_height() for r in self if r.get_mapped() and r.get_height()), 0)
        if not tall or not self.get_mapped() or not gtkkit.animations_on():
            return change()
        slide, n = Slide(self, None, key), self.get_model().get_n_items()
        change()
        slide.edge, slide.grown = (i + 1) * tall, (self.get_model().get_n_items() - n) * tall
        slide.start()

    def do_snapshot(self, snap):
        live = lambda s: Gtk.ListView.do_snapshot(self, s)
        slide = getattr(self, "slide", None)
        slide.drawn(live, snap) if slide else live(snap)
