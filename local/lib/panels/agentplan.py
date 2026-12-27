# agentplan.py — reviewing an agent's plan in the agentmux app: a card over the message box says one is ready
# (PlanCard), and a panel beside the chat (PlanPane) shows it to read, comment on part by part, send back or start.
#
# What a plan is cut into, how two versions compare and the message made of your comments are agentmux/plans.py;
# the window (agentsgui.py) knows which plan waits and sends the answer. The panel's keys:
#   Enter  sends, in the box of a plan that waits for no answer (Shift+Enter: a new line)
#   Ctrl+Enter  done with a comment     Esc  closes a comment, then the panel (what you wrote is kept)
# The plan is written in as one text: a click puts the caret there (Writing, the chat's own box, Esc goes back to reading);
# its tables stay tables there, their cells written in where they are (agenttable.py).
# Claude Code starts with the plan as you left it; Codex gets what changed, with your comments. A plan that waits for no
# answer (approved, say) takes both too: they go as an ordinary message, and your changes stay in it (plans.told).
import os, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "agentmux"))
from gtkkit import Gdk, GLib, Gtk, Pango, box, button, clear, dropdown, icon, label, scrolled
import agentchat
import agenttable
import plans
import uikit

MODES = [("auto", "Continue in auto mode"), ("acceptEdits", "Edit files without asking"), ("default", "Ask before each edit")]
WIDE = 780   # px: the plan's column at most, for lines that stay readable
AGAIN = ("again", "codex-again")   # sent back or asked about, and still planning: it can be started all the same (the second: Codex)
LEAST = 340   # px: what's in it may ask for this much and no more (a wide one made the window wider than the screen)


def start_row(start, via, on_mode):
    """Start working, and joined to it the arrow that says how it goes on. on_mode(the arrow)."""
    row = box(False, 0, start, classes=("plan-start-row",))
    if via in ("hook", "again"):   # Codex asks by its own settings
        how = button("", lambda: on_mode(how), "primary", "plan-how", tooltip="How it goes on", icon="\uf078")
        row.append(how)
    return row


class PlanCard(Gtk.Box):
    """Over the message box, as a question's card: a plan is ready. plan: {"text", "via"}; via "hook" (Claude Code waits for
    the answer), "codex" (an app thread's: the answer is its next turn) or "screen" (its own dialog asks)."""

    def __init__(self, ask, plan, version, on_review, on_start, on_screen, on_mode):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, css_classes=["ask-card", "ask-plan"])
        self.ask, self.waits = ask, False
        self.since = GLib.get_monotonic_time()   # nothing for its first half second, as any question's card
        self.set_can_target(False)
        GLib.timeout_add(agentchat.READ_MS, lambda: self.set_can_target(True) or False)
        self.plan, self.version = plan, version
        name = agentchat.readable(label(plans.title(plan["text"]), "ask-title", ellipsize=True))
        self.count = agentchat.readable(label("", "ask-count", ellipsize=True))
        self.inner = agentchat.Texts(2, ("plan-words",))
        for w in (name, self.count):
            self.inner.append(w)
        about = plans.summary(plan["text"])
        if about:
            said = agentchat.marked_lines(agentchat.reveal(about), 2, "plan-about")
            agentchat.readable_all(said)
            said.set_margin_top(4)   # (its own: a margin of the words would come off its last line)
            self.inner.append(said)
        self.inner.set_hexpand(True)
        tile = box(False, 0, icon("\uf15c", "ask-icon", size=18), classes=("plan-tile",))
        tile.get_first_child().set_hexpand(True)
        tile.set_hexpand(False)   # (its icon's wish ends here)
        top = box(False, 12, tile, self.inner, classes=("plan-top",))
        if plan["via"] == "hook":   # (Codex's has no screen; one that asks on its screen has the button below)
            top.append(button("", on_screen, "flat", "ask-screen", tooltip="Answer on its screen", icon="\uea85"))
        for w in (tile, top.get_last_child()):
            w.set_valign(Gtk.Align.START)
        self.append(top)
        self.note = label("", "plan-says", ellipsize=True)
        self.note.set_hexpand(True)
        self.keys = {"1": on_review}
        foot = box(False, 8, self.note, agentchat.keyed("Review", "Alt+1", on_review, "ask-deny"), classes=("ask-foot", "plan-card-foot"))
        if plan["via"] == "screen":
            foot.append(button("Open its screen", on_screen, "primary"))
        else:
            self.keys["y"] = on_start
            foot.append(start_row(agentchat.keyed("Start working", "Alt+Y", on_start, "primary", "plan-start"), plan["via"], on_mode))
        self.append(foot)
        self.more(0)

    def say(self, mode):
        """Beside the buttons: what Start working lets it do, and what you wrote and haven't sent."""
        comments, words = plans.draft(self.plan["text"])
        n, mine = len(comments) + bool(words.strip()), plans.count(self.plan["text"])
        self.note.set_text(" \u00b7 ".join(x for x in (
            {"hook": dict(MODES)[mode], "screen": "It asks on its own screen"}.get(self.plan["via"], ""),
            f"{n} comment{'s' * (n != 1)} not sent yet" if n else f"{mine} change{'s' * (mine != 1)} of yours in it" if mine else "") if x))

    def more(self, n):
        self.count.set_text(" \u00b7 ".join(x for x in ("Plan ready", f"version {self.version}" if self.version > 1 else "", f"{n} more waiting" if n else "") if x))

    def stop_going(self):
        pass

    def key(self, keyval):
        fn = self.keys.get(chr(keyval).lower() if 0 < keyval < 128 else "")
        if fn and GLib.get_monotonic_time() - self.since > agentchat.READ_MS * 1000:
            fn()
        return bool(fn)


class Part(Gtk.Box):
    """A piece of the plan: as it reads, a button to comment on it (while you point at it), your comment under it."""

    def __init__(self, pane, at, text, sign=" ", place=None, look="", says=""):
        """at: its place in the agent's plan (what a comment is kept by), None for one it doesn't have. place: its place in
        the text as you see it, where a click starts writing (None: it isn't in it). says: what became of it, under it."""
        super().__init__(orientation=Gtk.Orientation.VERTICAL, css_classes=["plan-part", {"+": "plan-new", "-": "plan-gone"}.get(sign, "plan-same"), *([look] if look else [])])
        self.pane, self.at, self.area, self.place, self.add_button = pane, at, None, place, None
        self.drawn = box(True, 0, *agentchat.markdown(agentchat.reveal(plans.flow(text))), classes=("chat-answer", "plan-text"))
        self.drawn.set_hexpand(True)
        row = box(False, 2, self.drawn)
        if sign != " ":
            mark = label("+" if sign == "+" else "\u2212", "mono", "plan-sign")
            mark.set_valign(Gtk.Align.START)
            mark.set_margin_end(4)
            row.prepend(mark)
        if at is not None and pane.open_for_words():
            self.add_button = button("", self.write, "flat", "plan-say", tooltip="Comment on this", icon="\U000f0369")
            self.add_button.set_valign(Gtk.Align.START)
            row.append(self.add_button)
        self.append(row)
        if says:
            self.append(label(says, "plan-says", "plan-mine"))
        self.said = box(True, 0)
        self.append(self.said)
        self.paint()

    def paint(self):
        """Its comment, as text (a click changes it) or not there."""
        clear(self.said)
        self.area = None
        words = self.pane.comments.get(self.at, "") if self.at is not None else ""
        (self.add_css_class if words else self.remove_css_class)("commented")
        if self.add_button:
            self.add_button.set_visible(not words)
        if not words:
            return
        text = agentchat.readable(label(words, "plan-comment-text", wrap=True))
        text.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        text.set_hexpand(True)
        row = box(False, 4, text, classes=("plan-comment",))
        if self.pane.open_for_words():
            row.append(button("", self.write, "flat", "plan-do", tooltip="Change it", icon="\uf044"))
            row.append(button("", self.remove, "flat", "plan-do", tooltip="Remove it", icon="\uf014"))
            for b in agentchat.children_of(row):
                b.set_valign(Gtk.Align.START)
        self.said.append(row)

    def write(self):
        """The comment's box; what's in it counts as it's typed, so nothing written is lost."""
        if self.area:
            return self.area.view.grab_focus()
        words = self.pane.comments.get(self.at, "")
        clear(self.said)
        if self.add_button:
            self.add_button.set_visible(False)
        self.add_css_class("commented")
        self.area = uikit.text_area(words, "What should change here?", lines=2, most=10)
        self.area.buffer.connect("changed", lambda *_: self.pane.comment(self.at, self.area.text()))
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self.key)
        self.area.view.add_controller(keys)
        done = agentchat.keyed("Done", "Ctrl+Enter", self.done, "flat")
        off = button("Remove", self.remove, "flat")
        foot = box(False, 6, off, done)
        foot.set_halign(Gtk.Align.END)
        self.said.append(box(True, 6, self.area, foot, classes=("plan-writing",)))
        GLib.idle_add(lambda: self.area and self.area.view.grab_focus() and False)

    def key(self, _c, keyval, _code, state):
        if keyval == Gdk.KEY_Escape or keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and state & Gdk.ModifierType.CONTROL_MASK:
            self.done()
            return True
        return False

    def done(self):
        self.pane.comment(self.at, self.pane.comments.get(self.at, "").strip())
        self.paint()
        self.pane.take_keys()

    def remove(self):
        self.pane.comment(self.at, "")
        self.paint()
        self.pane.take_keys()


class PlanPane(Gtk.Box):
    """The panel. show(row, at, via): the plan's versions ({"text", "state"}, the oldest first), the one to show, and how it
    can be answered (None: it can't, it's only read). answer(allow, text, mode) and closed() are the window's; on_note(text, changed) sends notes on a plan that doesn't wait (can_note:
    whether that thread takes a message)."""
    on_note, can_note = staticmethod(lambda text, changed: None), staticmethod(lambda: False)
    on_again = staticmethod(lambda text, mode, done: None)   # start one that no longer waits: done() once it's sent
    can_start = staticmethod(lambda: True)   # (not while it works on its answer)

    def __init__(self, answer, on_close, on_fill, on_screen, mode, keep_mode):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, css_classes=["am-plan"])
        self.answer, self.on_close, self.on_fill, self.on_screen, self.keep_mode = answer, on_close, on_fill, on_screen, keep_mode
        self.mode = mode if mode in dict(MODES) else MODES[0][0]
        self.row, self.at, self.via, self.whose = [], 0, None, None
        self.comments, self.words, self.saving = {}, "", 0
        self.mine, self.told, self.n = None, None, 0   # the plan as you changed it; with the changes the agent has; how many parts of yours
        self.writing, self.dirty, self.was, self.shown = False, False, "", ""   # in the text; not taken over yet; it before you wrote, and as shown then
        self.changes, self.asking = False, False
        self.filled = False
        self.menu = None   # the window's small menu (anchor, items)
        self.name = agentchat.readable(label("", "am-title", ellipsize=True))
        self.name.set_hexpand(True)
        self.state = label("", "plan-state")
        self.fill_btn = button("", self.fill, "flat", "am-tool", tooltip="Fill the window", icon="\uf2d0")
        self.strip = box(False, 10, icon("\uf15c", "plan-icon", size=15), self.name, self.state, self.fill_btn,
                         button("", self.close, "flat", "am-tool", tooltip="Close (Esc): your comments are kept", icon="\uf00d"),
                         classes=("am-head", "plan-head"))
        self.bar = box(False, 8, classes=("plan-bar",))
        self.page = agentchat.Texts(0, ("plan-page",))
        self.scroll = scrolled(agentchat.Clamp(self.page, WIDE, LEAST))
        self.page.adj = self.scroll.get_vadjustment()
        self.pressed, self.due = None, 0
        press = Gtk.EventControllerLegacy(propagation_phase=Gtk.PropagationPhase.CAPTURE)   # (a gesture would be denied by the texts)
        press.connect("event", self.press)
        self.page.add_controller(press)
        self.text = agenttable.TableWriting(wrap_mode=Gtk.WrapMode.WORD_CHAR, css_classes=["plan-write"], bottom_margin=40)
        self.text.edited = self.wrote   # (a cell of a table: the buffer's own "changed" is the rest)
        self.text.set_pixels_inside_wrap(6)
        self.text.get_buffer().connect("changed", lambda *_: self.wrote())
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self.text_key)
        self.text.add_controller(keys)
        focus = Gtk.EventControllerFocus()
        focus.connect("leave", lambda *_: GLib.idle_add(self.left))
        self.text.add_controller(focus)
        self.write_scroll = scrolled(self.text)
        self.write_scroll.add_css_class("plan-write-page")
        self.writer = agentchat.Clamp(self.write_scroll, WIDE, LEAST)
        self.writer.set_visible(False)
        self.marks = box(False, 6, classes=("plan-marks",))
        self.note = uikit.text_area("", lines=1, most=6, pad=12)
        self.tell = button("", self.send_notes, "primary", "am-send", icon="\uf062")   # in the box, as the chat's own
        self.tell.set_halign(Gtk.Align.END)
        self.tell.set_valign(Gtk.Align.END)
        self.tell.set_margin_end(6)
        self.tell.set_margin_bottom(6)
        self.note.add_overlay(self.tell)
        self.note.buffer.connect("changed", lambda *_: self.noted())
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)   # (before the Enter becomes a line)
        keys.connect("key-pressed", self.note_key)
        self.note.view.add_controller(keys)
        self.foot = box(True, 8, classes=("plan-foot",))
        self.append(box(False, 0, classes=("am-terms-line",)))
        self.append(box(True, 0, self.strip, self.bar, self.marks, self.scroll, self.writer, agentchat.Clamp(self.foot, WIDE, LEAST)))
        self.set_focusable(True)

    def note_key(self, _c, keyval, _code, state):
        if keyval == Gdk.KEY_Escape:
            self.take_keys()
            return True
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and not state & Gdk.ModifierType.SHIFT_MASK:
            (self.send_notes if self.notes_only() else self.send_back)()
            return True
        return False

    def put_note(self, tells):
        """The box to write in. tells: it sends by itself (else the buttons under it do)."""
        if self.note.text() != self.words:
            self.note.set_text(self.words)
        self.note.hint.set_text("Ask about it, or say what to change")
        self.note.hint.set_margin_end(48 if tells else 11)
        self.note.view.set_right_margin(48 if tells else 11)
        self.tell.set_visible(tells)
        self.foot.append(self.note)

    # ---- which plan ------------------------------------------------------------------------------
    def show(self, whose, row, at, via):
        """At a new version: what changed first, when there's one before it."""
        new = whose != self.whose or not self.row or row[at]["text"] != self.plan()
        if new:
            self.keep_now()
            self.stop_writing()
            self.changes = False   # (whole, to write in; what's new has a line beside it)
            self.asking = False
        elif via == self.via and [(p["text"], p["state"]) for p in row] == [(p["text"], p["state"]) for p in self.row]:
            return   # as it is: made anew it would lose your place
        again = via != self.via   # (answered meanwhile: what you had changed may have gone with it)
        if again and not new:
            self.keep_now()
        self.whose, self.row, self.at, self.via = whose, row, at, via
        if new or again:
            self.load()
        self.paint(top=new)

    def load(self):
        """What you wrote on this version, and your changes the agent has; an older one is only read."""
        self.comments, self.words = plans.draft(self.plan()) if self.newest() else ({}, "")
        self.mine, self.told = plans.edited(self.plan()), plans.told(self.plan())   # (an older one's too: nothing you wrote is out of sight)
        if self.via == "hook" and self.told:   # handed in again as it was, without the changes you had sent: they're yours to start with
            if self.mine is None:
                self.mine = self.told
                plans.keep(self.plan(), self.comments, self.words, self.mine)
            self.told = None
        self.counted()

    def plan(self):
        return self.row[self.at]["text"] if self.row else ""

    def newest(self):
        return self.at == len(self.row) - 1

    def open_for_words(self):
        """Comments can be written: this is the version it waits with, or one to say something about."""
        return self.newest() and (self.via in ("hook", "codex") or self.notes_only())

    def text_now(self):
        """The plan as you see it: with your changes, else with those the agent has."""
        return self.mine if self.mine is not None else self.told or self.plan()

    def counted(self):
        self.n = 0 if self.mine is None else sum(what != "same" for what, _i, _j in plans.changes(self.told or self.plan(), self.mine))

    def notes_only(self):
        """It waits for no answer: what you write is a message about it."""
        return self.via in (None, *AGAIN) and self.newest() and self.can_note()

    # ---- what you write --------------------------------------------------------------------------
    def comment(self, at, words):
        if words.strip():
            self.comments[at] = words
        else:
            self.comments.pop(at, None)
        self.keep_soon()

    def noted(self):
        self.words = self.note.text()
        self.keep_soon()

    def written(self):
        """What Start working would leave out (only Claude Code can be handed a changed plan)."""
        return len(self.comments) + bool(self.words.strip()) + (self.n if self.via not in ("hook", *AGAIN) else 0)

    def keep_soon(self):
        """What's written is on disk a moment after you stop, and the buttons follow at once."""
        if self.asking:
            self.asking = False
            self.paint_foot()
        self.paint_buttons()
        if self.saving:
            GLib.source_remove(self.saving)
        self.saving = GLib.timeout_add(600, lambda: self.keep_now() or False)

    def keep_now(self):
        if self.saving:
            GLib.source_remove(self.saving)
            self.saving = 0
            self.take()
            plans.keep(self.plan(), self.comments, self.words, self.mine)

    # ---- writing in the plan ---------------------------------------------------------------------
    def press(self, c, _e):
        """A click on the plan starts writing there. A drag, a double click, a click with Shift and a link do
        what they always do; what was selected is let go of."""
        e = c.get_current_event()   # (PyGObject hands the signal's own over as None)
        kind = e.get_event_type() if e else None
        if kind not in (Gdk.EventType.BUTTON_PRESS, Gdk.EventType.BUTTON_RELEASE) or e.get_button() != 1:
            return False
        at, sweep = e.get_position()[1:], self.page.sweep
        if kind == Gdk.EventType.BUTTON_PRESS:
            self.pressed = None
            if self.due:   # the second of a double click
                GLib.source_remove(self.due)
                self.due = 0
                return False
            if not self.open_for_words() or e.get_modifier_state() & Gdk.ModifierType.SHIFT_MASK:
                return False
            sweep.at = at
            w = self.page.pick(*sweep.here(), Gtk.PickFlags.DEFAULT)
            while w and w is not self.page:
                if isinstance(w, (Gtk.Button, Gtk.TextView, Gtk.Scrollbar)) or isinstance(w, Gtk.Label) and w.get_current_uri():
                    return False
                w = w.get_parent()
            self.pressed = at
        elif self.pressed and abs(at[0] - self.pressed[0]) + abs(at[1] - self.pressed[1]) < 6:
            def go():
                self.due = 0
                sweep.clear()
                sweep.at = at
                self.write_there(*sweep.here())
                return False
            self.due = GLib.timeout_add(Gtk.Settings.get_default().props.gtk_double_click_time // 2, go)
        return False

    def write_there(self, x, y):
        """The caret where that point of the page is, which stays where it was on the screen."""
        spot, sweep = self.page.sweep.spot(x, y), self.page.sweep
        part = spot and spot[0].get_ancestor(Part)
        if not part:
            return self.write_at(0, 0, True, 0)
        before = ""
        for w in sweep.texts(part.drawn):
            if w is spot[0]:
                before += w.get_layout().get_text().encode()[:spot[1]].decode(errors="ignore")
                break
            before += w.get_layout().get_text() + "\n"
        adj = self.scroll.get_vadjustment()
        place = part.place
        if place is None:   # (one that's gone: where it was)
            after = part.get_next_sibling()
            while after and getattr(after, "place", None) is None:
                after = after.get_next_sibling()
            place, before = after.place if after else -1, ""
        self.write_at(place, sum(c.isalnum() for c in before), before[-1:].isalnum(), (y - adj.get_value()) / max(1, adj.get_page_size()))

    def write_at(self, place, letters, after, high):
        """place: the part (-1: the last), letters: how many of its letters are before the caret; high: how far down the
        view it's to be (0 the top, 1 the bottom)."""
        self.was = self.text_now()
        self.shown = plans.flowed(self.was)
        at, every = 0, plans.places(self.shown)
        if every:
            a, b = every[place if place < len(every) else -1]
            at = a + plans.reach(self.shown[a:b], letters, after)
        in_text = self.text.load(self.shown, at)
        self.writing, self.dirty = True, False
        self.scroll.set_visible(False)
        self.writer.set_visible(True)
        self.paint_bar()
        self.paint_buttons()
        if in_text:   # (else a table's cell has the keys)
            self.text.grab_focus()
        buf = self.text.get_buffer()
        self.text.scroll_to_mark(buf.get_insert(), 0, True, 0, min(.9, max(.05, high)))

    def wrote(self):
        if self.writing:
            self.dirty = True
            self.keep_soon()

    def take(self):
        """What's in the text becomes your version of the plan (None: as it was)."""
        if self.writing and self.dirty:
            self.dirty = False
            new = plans.gather(self.was, self.shown, self.text.source())
            self.mine = None if new == (self.told or self.plan()) else new
            self.counted()
            self.paint_buttons()

    def stop_writing(self):
        """Back to the page, which the caller paints. The place the caret was at, or None: (part, how far down the view)."""
        if not self.writing:
            return None
        self.take()
        buf = self.text.get_buffer()
        it = buf.get_iter_at_mark(buf.get_insert())
        at, box_ = self.text.caret_source(), self.text.get_iter_location(it)
        high = self.text.buffer_to_window_coords(Gtk.TextWindowType.WIDGET, 0, box_.y)[1]
        now = plans.places(self.text.source())
        self.writing = False
        self.writer.set_visible(False)
        self.scroll.set_visible(True)
        return max((i for i, (a, _b) in enumerate(now) if a <= at), default=0), high

    def left(self):
        """The keys went to something beside the panel (the chat's box, a thread): reading again. Another window, or the
        panel's own buttons and box, change nothing."""
        root = self.get_root()
        now = root.get_focus() if root and root.is_active() else None
        if self.writing and now and now is not self.text and not now.is_ancestor(self):   # (a table's cell is inside it)
            self.done(False)
        return False

    def done(self, keys=True):
        """Reading again, at the same place."""
        spot = self.stop_writing()
        if not spot:
            return
        self.keep_now()
        self.paint()
        def there():
            part = next((w for w in agentchat.children_of(self.page) if getattr(w, "place", None) == spot[0]), None)
            ok, b = part.compute_bounds(self.page) if part else (False, None)
            if ok:
                self.scroll.get_vadjustment().set_value(b.get_y() - max(0, min(spot[1], self.scroll.get_height() - 60)))
            return False
        GLib.timeout_add(40, there)   # (once it's laid out)
        if keys:
            self.take_keys()

    def text_key(self, _c, keyval, _code, state):
        enter, held = keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter), state & Gdk.ModifierType.CONTROL_MASK
        if keyval == Gdk.KEY_Escape or enter and held:
            self.done()
            return True
        if self.text.in_cell():   # (the cell's own keys: agenttable)
            return False
        if keyval in (Gdk.KEY_BackSpace, Gdk.KEY_Delete) and self.text.into(keyval == Gdk.KEY_Delete):
            return True
        if held and keyval in (Gdk.KEY_b, Gdk.KEY_i):
            self.text.style("**" if keyval == Gdk.KEY_b else "*")
            return True
        if enter and not state & Gdk.ModifierType.SHIFT_MASK:
            return self.text.new_line()
        if keyval in (Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab) and not held:
            self.text.shift(keyval == Gdk.KEY_ISO_Left_Tab)
            return True
        return keyval == Gdk.KEY_BackSpace and self.text.back()

    def undo_mine(self):
        """The plan as the agent has it; your comments stay."""
        self.stop_writing()
        self.mine = None
        self.counted()
        self.keep_soon()
        self.keep_now()
        self.paint()
        self.take_keys()

    def paint_marks(self):
        """That you're writing, or that the plan has changes of yours: with the way back."""
        some = self.n or self.dirty
        now = (self.writing, bool(some), self.n, self.open_for_words())
        if now == getattr(self, "marked", None):
            return
        self.marked = now
        clear(self.marks)
        self.marks.set_visible(bool(self.writing or some))
        words = label(f"{self.n} change{'s' * (self.n != 1)} of yours" if self.n else "Writing in the plan", "plan-says", ellipsize=True)
        words.set_hexpand(True)
        self.marks.append(words)
        if some and self.open_for_words():
            self.marks.append(button("Undo my changes", self.undo_mine, "flat", "plan-more", tooltip="The plan as the agent wrote it" if not self.told else "The plan as the agent has it"))
        if self.writing:
            self.marks.append(agentchat.keyed("Done", "Esc", self.done, "flat"))

    # ---- drawing ---------------------------------------------------------------------------------
    def paint(self, top=False):
        was = self.scroll.get_vadjustment().get_value()
        self.name.set_text(plans.title(self.plan()))
        state = self.row[self.at]["state"] if self.row else ""
        said = {"approved": "Approved", "changes": "Sent back"}.get(state, "")
        self.state.set_text(said)
        self.state.set_visible(bool(said))
        self.state.set_css_classes(["plan-state", f"plan-{state}"])
        if self.writing and not self.open_for_words():   # (answered meanwhile)
            self.stop_writing()
        self.paint_bar()
        if self.writing:   # (what you write in stays as it is)
            return self.paint_foot()
        self.paint_marks()
        clear(self.page)
        before = self.row[self.at - 1]["text"] if self.at else ""
        if self.changes and before:
            asked = plans.asked(before)
            if asked:
                self.page.append(box(True, 4, label("You asked for", "plan-asked-head"),
                                     *(self.asked(part, words) for part, words in asked), classes=("plan-asked",)))
            self.differences(before)
        else:
            old, new, know = plans.parts(self.plan()), plans.parts(self.text_now()), set()
            if before:   # what this version brought
                know = {j for what, _i, j in plans.changes(before, self.plan()) if what in ("changed", "added")}
            for what, at, place in plans.changes(self.plan(), self.text_now()):
                if not place and what == "same" and old[at].startswith("# ") and at not in self.comments:
                    continue   # (its title is in the head)
                self.page.append(Part(self, at, old[at] if what == "gone" else new[place], place=place,
                                      look={"same": "plan-fresh" if at in know else "", "gone": "plan-out"}.get(what, "plan-edited"),
                                      says={"changed": "Changed by you", "added": "Added by you", "gone": "Taken out by you"}.get(what, "")))
        self.paint_foot()
        if top:
            self.scroll.get_vadjustment().set_value(0)
        else:
            GLib.idle_add(lambda: self.scroll.get_vadjustment().set_value(was) or False)

    @staticmethod
    def asked(part, words):
        said = agentchat.readable(label(words, "plan-asked-text", wrap=True))
        said.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        return box(True, 0, *([label(part, "plan-asked-part", ellipsize=True)] if part else []), said)

    def differences(self, before):
        """The parts that changed with the one before and after them; the rest in a line that opens."""
        diff = plans.compare(before, self.plan())
        spot = {i: j for _w, i, j in plans.changes(self.plan(), self.text_now()) if i is not None}   # (where a click writes)
        near = {i + d for i, (sign, _p, _at) in enumerate(diff) if sign != " " for d in (-1, 0, 1)}
        if not near:
            self.page.append(label("Nothing changed in the text", "dim"))
        run = []

        def folded():
            if not run:
                return
            some, row = list(run), box(True, 0)
            def unfold():
                clear(row)
                for at, text in some:
                    row.append(Part(self, at, text, place=spot.get(at)))
            row.append(button(f"{len(some)} part{'s' * (len(some) != 1)} as before", unfold, "flat", "plan-more", icon="\uf141"))
            row.get_first_child().set_halign(Gtk.Align.START)
            self.page.append(row)
            run.clear()
        for i, (sign, text, at) in enumerate(diff):
            if i not in near and at not in self.comments:
                run.append((at, text))
                continue
            folded()
            self.page.append(Part(self, at, text, sign, place=spot.get(at)))
        folded()

    def paint_bar(self):
        """The versions, and the plan or its changes: only when there is more than one."""
        clear(self.bar)
        self.bar.set_visible(len(self.row) > 1 and not self.writing)
        if len(self.row) < 2 or self.writing:
            return
        last = len(self.row) - 1   # (the newest first: it's the one you mostly want back)
        self.bar.append(dropdown([(i, f"Version {i + 1}" + ("\tLatest" if i == last else "")) for i in range(last, -1, -1)], self.at, self.pick))
        gap = box(False, 0)
        gap.set_hexpand(True)
        self.bar.append(gap)
        if self.at:
            self.bar.append(uikit.segments([(False, "Whole plan"), (True, "Changes")], self.changes, self.pick_view))

    def pick(self, at):
        if at != self.at:
            self.keep_now()
            self.at = at
            self.load()
            self.changes = self.changes and at > 0
            self.asking = False
            GLib.idle_add(lambda: self.paint(top=True) or False)   # (not while the switch pressed is still in its click)

    def pick_view(self, changes):
        if changes != self.changes:
            self.changes = changes
            GLib.idle_add(lambda: self.paint(top=True) or False)

    def paint_foot(self):
        if self.note.get_parent():
            self.note.get_parent().remove(self.note)
        clear(self.foot)
        self.modify = self.start = None
        says = lambda text: self.foot.append(label(text, "plan-says", wrap=True))
        ends = lambda *w: (lambda b: (b.set_halign(Gtk.Align.END), self.foot.append(b)))(box(False, 8, *w))
        if self.via is None or not self.newest():
            if self.via and not self.newest():
                says(f"An older version. Version {len(self.row)} is {'the newest' if self.via in AGAIN else 'the one waiting for you'}.")
                ends(button(f"Go to version {len(self.row)}", lambda: self.pick(len(self.row) - 1), "primary"))
            elif self.notes_only():
                self.how = label("", "plan-says", ellipsize=True)
                self.foot.append(self.how)
                self.put_note(True)
                self.paint_buttons()
        elif self.via == "screen":
            says("It asks on its own screen now, so the answer has to be given there.")
            ends(button("Open its screen", self.on_screen, "primary"))
        elif self.asking:
            send = self.send_notes if self.via in AGAIN else self.send_back
            n = self.written()
            says(f"{n} comment{'s' * (n != 1)} not sent yet. Starting now leaves {'them' if n != 1 else 'it'} out.")
            ends(button("Start without them" if n != 1 else "Start without it", lambda: self.go(sure=True), "flat"),
                 button("Send them" if n != 1 else "Send it", send, "primary"))
        else:
            self.put_note(False)
            self.modify = button("Send", self.send_notes if self.via in AGAIN else self.send_back, "ask-deny", "plan-modify")
            self.start = button("Start working", self.go, "primary", "plan-start")
            self.how = label("", "plan-says", ellipsize=True)
            self.how.set_hexpand(True)
            self.foot.append(box(False, 8, self.how, self.modify, start_row(self.start, self.via, self.choose_mode)))
            self.paint_buttons()
        self.foot.set_visible(bool(self.foot.get_first_child()))

    def paint_buttons(self):
        self.paint_marks()
        mine = self.n or self.dirty
        if self.modify:
            n = self.written()
            self.modify.set_label("Send" + (f" \u00b7 {n} comment{'s' * (n != 1)}" if n else ""))
            self.modify.set_sensitive(bool(n or mine))
            self.modify.set_tooltip_text("To the agent, which answers, or makes a new version (Enter)" if n or mine else "Write a question or a change, or comment on a part")
            ready = self.can_start()
            self.start.get_parent().set_sensitive(ready)
            self.start.set_tooltip_text("With the plan as you changed it" if mine and self.via in ("hook", *AGAIN) else None)
            self.how.set_text("It's answering\u2026" if not ready else dict(MODES)[self.mode] if self.via in ("hook", "again") else "")
        elif self.notes_only():
            some = " and ".join(f"{n} {what}{'s' * (n != 1)}" for n, what in ((self.n, "change"), (len(self.comments), "comment")) if n)
            self.tell.set_sensitive(bool(self.written() or mine))
            self.tell.set_tooltip_text(f"Send your {'changes' if mine else 'notes'} to the agent (Enter)" if self.written() or mine else "Nothing to send yet")
            self.how.set_text(f"{some} not sent yet" if some else "")
            self.how.set_visible(bool(some))   # (nothing marked in the plan: the box is all there is)

    def choose_mode(self, anchor, then=None):
        def pick(mode):
            self.mode = mode
            self.keep_mode(mode)
            if then:   # (from the card over the box)
                return then(mode)
            self.paint_buttons()
        self.menu(anchor, [("Once it starts", None, None)] + [("", text, lambda m=mode: pick(m), mode == self.mode) for mode, text in MODES])

    # ---- the answer ------------------------------------------------------------------------------
    def go(self, sure=False):
        self.take()
        if self.written() and not sure:
            self.asking = True
            return self.paint_foot()
        self.keep_now()
        self.leave()
        if self.via in AGAIN:
            text, mine = self.plan(), self.mine
            more = plans.message(text, {}, "", mine, self.told)
            return self.on_again(plans.START + ("\n\n" + more if more else ""), self.mode, lambda: plans.sent(text, {}, "", mine))
        self.answer(True, "", self.mode)

    def send_back(self):
        self.take()
        text = plans.message(self.plan(), self.comments, self.words, self.mine, self.told)
        if text:
            self.keep_now()
            self.leave()
            self.answer(False, text, None)

    def leave(self):
        if self.stop_writing():
            self.paint()

    def send_notes(self):
        self.take()
        text = plans.message(self.plan(), self.comments, self.words, self.mine, self.told)
        if text:
            self.keep_now()
            self.stop_writing()
            self.asking = False
            self.on_note(text, bool(self.n))
            plans.sent(self.plan(), self.comments, self.words, self.mine)
            self.load()
            self.note.set_text("")
            self.paint()

    def went(self):
        """Your words reached it: no draft any more. It answers in the chat, or a new version comes here."""
        plans.sent(self.plan(), self.comments, self.words, self.mine)
        self.asking = False
        self.load()
        self.note.set_text("")
        self.paint()

    # ---- the window's ----------------------------------------------------------------------------
    def fill(self):
        self.filled = not self.filled
        self.on_fill(self.filled)
        self.fill_btn.set_tooltip_text("Beside the chat again" if self.filled else "Fill the window")

    def close(self):
        self.keep_now()
        self.leave()
        self.on_close()

    def take_keys(self):
        """The keyboard is the panel's again (Esc then closes it)."""
        self.grab_focus()
