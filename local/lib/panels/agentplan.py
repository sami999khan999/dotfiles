# agentplan.py — reviewing an agent's plan in the agentmux app: a card over the message box says one is ready
# (PlanCard), and a panel beside the chat (PlanPane) shows it to read, comment on part by part, send back or start.
#
# What a plan is cut into, how two versions compare and the message made of your comments are agentmux/plans.py;
# the window (agentsgui.py) knows which plan waits and sends the answer. The panel's keys:
#   Ctrl+Enter  done with a comment     Esc  closes a comment, then the panel (what you wrote is kept)
import os, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "agentmux"))
from gtkkit import Gdk, GLib, Gtk, Pango, box, button, clear, dropdown, icon, label, scrolled
import agentchat
import plans
import uikit

MODES = [("auto", "Continue in auto mode"), ("acceptEdits", "Edit files without asking"), ("default", "Ask before each edit")]
WIDE = 780   # px: the plan's column at most, for lines that stay readable
GONE_SHOWN = 6   # versions' chips beside each other; more of them are a list


class PlanCard(Gtk.Box):
    """Over the message box, as a question's card: a plan is ready. plan: {"text", "via"}; via "hook" (Claude Code waits for
    the answer), "codex" (an app thread's: the answer is its next turn) or "screen" (its own dialog asks)."""

    def __init__(self, ask, plan, version, on_review, on_start, on_screen):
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
            foot.append(agentchat.keyed("Start working", "Alt+Y", on_start, "primary"))
        self.append(foot)
        self.more(0)

    def say(self, mode):
        """Beside the buttons: what you wrote and haven't sent, else what Start working lets it do."""
        comments, words = plans.draft(self.plan["text"])
        n = len(comments) + bool(words.strip())
        self.note.set_text(f"{n} comment{'s' * (n != 1)} not sent yet" if n else {"hook": {"auto": "It continues in auto mode", "acceptEdits": "It edits files without asking", "default": "It asks before each edit"}[mode], "screen": "It asks on its own screen"}.get(self.plan["via"], ""))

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

    def __init__(self, pane, at, text, sign=" "):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, css_classes=["plan-part", {"+": "plan-new", "-": "plan-gone"}.get(sign, "plan-same")])
        self.pane, self.at, self.area = pane, at, None
        drawn = box(True, 0, *agentchat.markdown(agentchat.reveal(text)), classes=("chat-answer", "plan-text"))
        drawn.set_hexpand(True)
        self.add_button = None
        row = box(False, 6, drawn)
        if sign != " ":
            mark = label("+" if sign == "+" else "\u2212", "mono", "plan-sign")
            mark.set_valign(Gtk.Align.START)
            row.prepend(mark)
        if pane.open_for_words() and at is not None:
            self.add_button = button("", self.write, "flat", "plan-say", tooltip="Comment on this", icon="\U000f0369")
            self.add_button.set_valign(Gtk.Align.START)
            row.append(self.add_button)
        self.append(row)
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
    can be answered (None: it can't, it's only read). answer(allow, text, mode) and closed() are the window's."""

    def __init__(self, answer, on_close, on_fill, on_screen, mode, keep_mode):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, css_classes=["am-plan"])
        self.answer, self.on_close, self.on_fill, self.on_screen, self.keep_mode = answer, on_close, on_fill, on_screen, keep_mode
        self.mode = mode if mode in dict(MODES) else MODES[0][0]
        self.row, self.at, self.via, self.whose = [], 0, None, None
        self.comments, self.words, self.saving = {}, "", 0
        self.changes, self.asking, self.away = False, False, False   # away: your comments went, no new version yet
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
        self.scroll = scrolled(agentchat.Clamp(self.page, WIDE))
        self.page.adj = self.scroll.get_vadjustment()
        self.note = uikit.text_area("", "Anything else to change (optional)", lines=1, most=6)
        self.note.buffer.connect("changed", lambda *_: self.noted())
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", lambda _c, k, _code, _s: k == Gdk.KEY_Escape and (self.take_keys() or True))
        self.note.view.add_controller(keys)
        self.foot = box(True, 8, classes=("plan-foot",))
        self.append(box(False, 0, classes=("am-terms-line",)))
        self.append(box(True, 0, self.strip, self.bar, self.scroll, agentchat.Clamp(self.foot, WIDE)))
        self.set_focusable(True)

    # ---- which plan ------------------------------------------------------------------------------
    def show(self, whose, row, at, via):
        """At a new version: what changed first, when there's one before it."""
        new = whose != self.whose or not self.row or row[at]["text"] != self.plan()
        if new:
            self.keep_now()
            self.comments, self.words = plans.draft(row[at]["text"])
            self.changes = via is not None and at > 0
            self.asking = self.away = False
        elif via == self.via and [(p["text"], p["state"]) for p in row] == [(p["text"], p["state"]) for p in self.row]:
            return   # as it is: made anew it would lose your place
        self.whose, self.row, self.at, self.via = whose, row, at, via
        self.paint(top=new)

    def plan(self):
        return self.row[self.at]["text"] if self.row else ""

    def newest(self):
        return self.at == len(self.row) - 1

    def open_for_words(self):
        """Comments can be written: this is the version it waits with."""
        return self.via in ("hook", "codex") and self.newest() and not self.away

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
        return len(self.comments) + bool(self.words.strip())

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
            plans.keep(self.plan(), self.comments, self.words)

    # ---- drawing ---------------------------------------------------------------------------------
    def paint(self, top=False):
        was = self.scroll.get_vadjustment().get_value()
        self.name.set_text(plans.title(self.plan()))
        state = self.row[self.at]["state"] if self.row else ""
        said = {"approved": "Approved", "changes": "Sent back"}.get(state, "")
        self.state.set_text(said)
        self.state.set_visible(bool(said))
        self.state.set_css_classes(["plan-state", f"plan-{state}"])
        self.paint_bar()
        clear(self.page)
        before = self.row[self.at - 1]["text"] if self.at else ""
        if self.changes and before:
            asked = plans.asked(before)
            if asked:
                self.page.append(box(True, 4, label("You asked for", "plan-asked-head"),
                                     *(self.asked(part, words) for part, words in asked), classes=("plan-asked",)))
            self.differences(before)
        else:
            for at, text in enumerate(plans.parts(self.plan())):
                if at or not text.startswith("# ") or at in self.comments:   # (its title is in the head)
                    self.page.append(Part(self, at, text))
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
                    row.append(Part(self, at, text))
            row.append(button(f"{len(some)} part{'s' * (len(some) != 1)} as before", unfold, "flat", "plan-more", icon="\uf141"))
            row.get_first_child().set_halign(Gtk.Align.START)
            self.page.append(row)
            run.clear()
        for i, (sign, text, at) in enumerate(diff):
            if i not in near and at not in self.comments:
                run.append((at, text))
                continue
            folded()
            self.page.append(Part(self, at, text, sign))
        folded()

    def paint_bar(self):
        """The versions, and the plan or its changes: only when there is more than one."""
        clear(self.bar)
        self.bar.set_visible(len(self.row) > 1)
        if len(self.row) < 2:
            return
        names = [(i, f"Version {i + 1}" if i == self.at or len(self.row) < 4 else str(i + 1)) for i in range(len(self.row))]
        self.bar.append(uikit.segments(names, self.at, self.pick) if len(names) <= GONE_SHOWN else
                        dropdown([(i, f"Version {i + 1}") for i, _ in names], self.at, self.pick))
        gap = box(False, 0)
        gap.set_hexpand(True)
        self.bar.append(gap)
        if self.at:
            self.bar.append(uikit.segments([(True, "Changes"), (False, "Whole plan")], self.changes, self.pick_view))

    def pick(self, at):
        if at != self.at:
            self.keep_now()
            self.at = at
            self.comments, self.words = plans.draft(self.plan()) if self.newest() else ({}, "")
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
        if self.away:
            says("Sent. The new version shows here when it's ready.")
        elif self.via is None or not self.newest():
            if self.via and not self.newest():
                says(f"An older version. Version {len(self.row)} is the one waiting for you.")
                ends(button(f"Go to version {len(self.row)}", lambda: self.pick(len(self.row) - 1), "primary"))
        elif self.via == "screen":
            says("It asks on its own screen now, so the answer has to be given there.")
            ends(button("Open its screen", self.on_screen, "primary"))
        elif self.asking:
            n = self.written()
            says(f"{n} comment{'s' * (n != 1)} not sent yet. Starting now leaves {'them' if n != 1 else 'it'} out.")
            ends(button("Start without them" if n != 1 else "Start without it", lambda: self.go(sure=True), "flat"),
                 button("Send them" if n != 1 else "Send it", self.send_back, "primary"))
        else:
            if self.note.text() != self.words:
                self.note.set_text(self.words)
            self.foot.append(self.note)
            self.modify = button("Modify", self.send_back, "ask-deny", "plan-modify")
            self.start = button("Start working", self.go, "primary", "plan-start")
            row = box(False, 0, self.start, classes=("plan-start-row",))
            if self.via == "hook":   # Codex asks by its own settings
                how = button("", lambda: self.choose_mode(how), "primary", "plan-how", tooltip="How it goes on", icon="\uf078")
                row.append(how)
            self.how = label("", "plan-says", ellipsize=True)
            self.how.set_hexpand(True)
            self.foot.append(box(False, 8, self.how, self.modify, row))
            self.paint_buttons()
        self.foot.set_visible(bool(self.foot.get_first_child()))

    def paint_buttons(self):
        if self.modify:
            n = self.written()
            self.modify.set_label("Modify" + (f" \u00b7 {n} comment{'s' * (n != 1)}" if n else ""))
            self.modify.set_sensitive(bool(n))
            self.modify.set_tooltip_text("Send your comments: it makes a new version" if n else "Comment on a part, or write below, then send it back")
            self.how.set_text(dict(MODES)[self.mode] if self.via == "hook" else "")

    def choose_mode(self, anchor):
        def pick(mode):
            self.mode = mode
            self.keep_mode(mode)
            self.paint_buttons()
        self.menu(anchor, [("Once it starts", None, None)] + [("", text, lambda m=mode: pick(m), mode == self.mode) for mode, text in MODES])

    # ---- the answer ------------------------------------------------------------------------------
    def go(self, sure=False):
        if self.written() and not sure:
            self.asking = True
            return self.paint_foot()
        self.keep_now()
        self.answer(True, "", self.mode)

    def send_back(self):
        text = plans.message(self.plan(), self.comments, self.words)
        if text:
            self.keep_now()
            self.answer(False, text, None)

    def went(self):
        """Your comments reached it: no draft any more, and this waits for the next version."""
        plans.sent(self.plan(), self.comments, self.words)
        self.comments, self.words, self.away, self.asking = {}, "", True, False
        self.note.set_text("")
        self.paint()

    # ---- the window's ----------------------------------------------------------------------------
    def fill(self):
        self.filled = not self.filled
        self.on_fill(self.filled)
        self.fill_btn.set_tooltip_text("Beside the chat again" if self.filled else "Fill the window")

    def close(self):
        self.keep_now()
        self.on_close()

    def take_keys(self):
        """The keyboard is the panel's again (Esc then closes it)."""
        self.grab_focus()
