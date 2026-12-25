#!/usr/bin/env panel
# commitgui.py — Commit, a popup like every other panel (the screen blurred behind it; Esc or a click
# outside closes it). The Projects panel opens it (c, or Commit…; a click on a file in its Changes tab opens it
# on that file):  commitgui.py <project, under ~/code> [file]
#   left   the message (subject, then a body if it needs one; the subject's length beside it; Write it for
#          me: a free model through opencode, picked in the dropdown beside it and kept for next time),
#          the changed files (all ticked: untick what stays out; a filter, All / None for what it shows,
#          each file's +/- lines); at the bottom Sync (GitHub's side down: pj.sync, as the Projects panel's) and
#          Push (the commits not on GitHub yet), then Commit (stays open on what's left) and Commit & push
#   right  the selected file's diff (a click on a file, or ↑↓ in the list): in its syntax colours, added / removed
#          lines tinted (diffview.py); the arrow opens it in a window of its own beside the project's folders (codegui.py); Discard… above it (out of the way of Commit) asks first, then throws away
#          that file's changes or every ticked file's — into a git stash, so git stash pop undoes it
# A normal git commit, so the project's hooks run; the Projects panel sees the result by itself (its live
# look at git).
import os, re, sys, threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gtkkit import (Gdk, GLib, Gtk, Pango, View, backdrop_setting, box, button, clear, dropdown, label, recolor, run,
                    scrolled, themelib, window_blur)
import projectsgui as pg
import diffview
import fileicons
import uiframe
from diffview import kind
from uikit import empty_row

pj = pg.pj
MODERN = True   # one layout in every style
SUBJECT_MAX = 72        # past it the subject's count turns amber (git log's one-line view cuts it)
CSS = diffview.CSS + """
.commit-files { background: transparent; border: none; }
.commit-filed { background: #16161e; border: 1px solid alpha(#3b4261, .7); }
.commit-files > row { padding: 2px 8px; }
.commit-files > row:selected { background: #292e42; }
textview.commit-message, textview.commit-message text { background: #16161e; color: #c0caf5; }
textview.commit-message { padding: 6px 8px; }
/* the message's box: a fixed height, a long message scrolls inside it */
.commit-message-box { border: 1px solid alpha(#3b4261, .7); background: #16161e; }
.count-over { color: #e0af68; }
.commit-name { color: #c0caf5; } .commit-where { color: #565f89; font-size: 9pt; } .commit-title { color: #c0caf5; font-weight: 700; }
.commit-files-head { padding: 3px 4px 3px 8px; border-bottom: 1px solid alpha(#3b4261, .7); }
.commit-files-head entry { background: transparent; border-color: transparent; box-shadow: none; min-height: 26px; }
.commit-tools { padding: 3px 9px 3px 3px; border-top: 1px solid alpha(#3b4261, .4); }
.commit-tools dropdown > button { background: transparent; border-color: transparent; box-shadow: none; color: #a9b1d6; font-weight: normal; }
.commit-tools dropdown > button:hover { background: #292e42; }
 .commit-asks { margin: 8px 9px; }
button.small { padding: 2px 10px; min-height: 0; }
dropdown.model > button { min-width: 0; padding: 3px 10px; }
/* Discard's question: a card over the dimmed panel, as the Projects panel's popups */
.dialog { background: #1a1b26; border: 1px solid alpha(#3b4261, .7); padding: 20px 22px; }
.dialog-title { font-weight: 700; font-size: 12pt; }
button.danger-fill { background: alpha(#f7768e, .16); color: #f7768e; }
button.danger-fill:hover { background: alpha(#f7768e, .26); }
"""
class Commit(View):
    framed = False   # Modern: the message and the files are on the window, the diff on its page (uiframe.split)
    icon = ""   # as the Projects panel
    interval = 0
    css = CSS
    hints = [("Ctrl+Enter", "commit & push"), ("+Shift", "commit only"), ("↑↓", "files"), ("Space", "tick"), ("Esc", "cancel")]

    def __init__(self, rel, pick=None):
        super().__init__()
        self.rel = rel.strip("/")
        self.pick = pick   # the file whose diff shows first (else the first one)
        self.path = f"{pj.ROOT}/{self.rel}"
        self.branch = pj.current_branch(self.path) or "HEAD"
        self.title, self.subtitle = f"Commit to {self.branch}", os.path.basename(self.rel)
        self.shown = None   # the file whose diff is on the right

    def build(self):
        changed = pg.status_lines(self.path)
        self.message = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, accepts_tab=False, hexpand=True)
        self.message.add_css_class("commit-message")
        self.buf = self.message.get_buffer()
        self.buf.connect("changed", lambda *_: self.update())
        keys = Gtk.EventControllerKey()   # Ctrl+Enter in the message: commit & push; Ctrl+Shift+Enter: commit
        keys.connect("key-pressed", lambda _c, k, _code, st: (k in (Gdk.KEY_Return, Gdk.KEY_KP_Enter)
                                                               and bool(st & Gdk.ModifierType.CONTROL_MASK)
                                                               and (self.commit(not st & Gdk.ModifierType.SHIFT_MASK)
                                                                    or True)))
        self.message.add_controller(keys)
        self.write = button("Write it for me", self.ai, "flat", "small", icon="\U000f0674",
                            tooltip="the model picked beside it writes it from the ticked files' changes "
                                    "(through opencode: the diff is sent to it)")
        self.write_words = self.write.get_child().get_last_child()   # (set_label would take the icon with it)
        # the model: the one kept until opencode's list is in (asking it takes a moment)
        self.model = pj.ai_model()
        self.models = box(False, 0)
        self.painted = None
        self.paint_models(pj.ai_models_cached())   # last time's list, then opencode's own
        threading.Thread(target=lambda: GLib.idle_add(self.paint_models, pj.ai_models()), daemon=True).start()
        self.counter = label("", "dim", xalign=1.0)
        self.counter.set_tooltip_text(f"the subject line's length: keep it under {SUBJECT_MAX}")

        # the files: ticked by default; the selected one's diff is on the right
        self.files = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.files.add_css_class("commit-files")
        self.files.connect("row-selected", lambda _l, row: row and self.show_diff(row))
        self.files.set_filter_func(self.visible)
        self.rows = []
        for l in changed:
            xy, shown = l[:2], l[3:]
            path = shown.split(" -> ")[-1]
            tick = Gtk.CheckButton(active=True)
            tick.connect("toggled", lambda *_: self.update())
            tick.set_focusable(False)   # Space on the row ticks it (key), ↑↓ stay in the list
            letter, cls = kind(xy)
            folder, name = os.path.split(path)
            text, where = label(name, "commit-name", ellipsize=True), label(folder, "commit-where", ellipsize=True)
            text.set_hexpand(False)
            text.set_width_chars(min(len(name), 20))   # the folder gives way first
            text.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
            where.set_ellipsize(Pango.EllipsizeMode.START)
            where.set_hexpand(True)
            picture, drawn = Gtk.Image(pixel_size=16), fileicons.gicon(path)
            picture.set_visible(drawn is not None)
            if drawn:
                picture.set_from_gicon(drawn)
            adds, dels = label("", "adds"), label("", "dels")
            row = Gtk.ListBoxRow(child=box(False, 7, tick, picture, text, where, adds, dels, label(letter, "st", cls, xalign=.5)), tooltip_text=shown)
            row.tick, row.path, row.shown, row.xy, row.adds, row.dels = tick, path, shown, xy, adds, dels
            self.files.append(row)
            self.rows.append(row)
        if not changed:
            self.files.append(empty_row("\uf058", "Nothing to commit", "The working tree is clean"))
        space = Gtk.EventControllerKey()   # Space in the list: tick / untick the selected file
        space.connect("key-pressed", self.list_key)
        self.files.add_controller(space)
        threading.Thread(target=self.count_lines, daemon=True).start()

        self.filter = Gtk.SearchEntry(placeholder_text="Filter files", hexpand=True)
        self.filter.connect("search-changed", lambda *_: (self.files.invalidate_filter(), self.update()))
        self.ticked = label("", "dim")
        self.every = Gtk.CheckButton(tooltip_text="Tick or untick every file shown")   # one box for all of them, as their column's head
        self.every.connect("toggled", lambda b: self.painting or self.tick_shown(b.get_active()))
        self.every.set_focusable(False)
        self.painting = False
        files_head = box(False, 7, self.every, self.ticked, self.filter, classes=("commit-files-head",))

        self.sync = button("Sync", self.sync_now, "flat",
                           tooltip="bring GitHub's side down: fetch, fast-forward the branches only behind "
                                   "(never merges or pushes)")
        self.push = button("Push", self.push_now, "flat")
        self.ahead = None   # commits not on GitHub yet: None while unknown, -1 when the branch has no upstream
        self.just_commit = button("Commit", lambda: self.commit(False), tooltip="Ctrl+Shift+Enter")
        self.go = button("Commit & push", lambda: self.commit(True), "primary", tooltip="Ctrl+Enter")
        self.go.set_sensitive(False)
        self.just_commit.set_sensitive(False)
        self.count_ahead()
        self.asks = label("What changed, in a line\nCtrl+Enter commits and pushes", "dim", "commit-asks", xalign=0.0)   # until something's typed
        self.asks.set_can_target(False)
        self.asks.set_halign(Gtk.Align.START)
        self.asks.set_valign(Gtk.Align.START)
        typed = Gtk.Overlay(child=scrolled(self.message, vexpand=False))
        typed.add_overlay(self.asks)
        typed.set_size_request(-1, 84)
        # one box to write in: what helps writing is at its foot
        message = box(True, 0, typed, box(False, 2, self.write, self.models, self.counter, classes=("commit-tools",)))
        self.buf.connect("changed", lambda b: self.asks.set_visible(b.get_char_count() == 0))
        message.add_css_class("commit-message-box")
        self.counter.set_hexpand(True)
        self.go.set_hexpand(True)
        # from the top down as it's done: say it, commit it; under that what goes in, and GitHub's side at the foot
        self.on_github = label("", "dim", ellipsize=True)
        self.on_github.set_hexpand(True)
        file_list = scrolled(self.files)
        filed = box(True, 0, files_head, file_list, classes=("files-frame", "commit-filed"))   # the list, under its head: one box
        commits = box(False, 8, self.go, self.just_commit)
        commits.set_margin_bottom(8)   # (what's committed, then what goes in it)
        left = box(True, 10, message, commits, filed, box(False, 6, self.on_github, self.sync, self.push))
        left.set_size_request(380, -1)   # (the diff gets the rest)
        left.set_hexpand(False)

        # the diff
        self.diff = diffview.make()
        self.diff_title, self.diff_where = label("", "commit-title", ellipsize=True, xalign=0.0), label("", "commit-where", ellipsize=True)
        self.diff_title.set_hexpand(False)
        self.diff_where.set_ellipsize(Pango.EllipsizeMode.START)
        self.diff_where.set_hexpand(True)
        self.hops = box(False, 0, button("", lambda: diffview.hop(self.diff, -1), "flat", "small", tooltip="Previous change", icon="\uf062"),
                        button("", lambda: diffview.hop(self.diff, 1), "flat", "small", tooltip="Next change", icon="\uf063"))
        self.discard = button("Discard…", self.ask_discard, "flat", "small", "danger",
                              tooltip="throw away changes (asks first: this file, or every ticked one)")
        self.discard.set_sensitive(bool(self.rows))
        self.whole = button("", self.open_code, "flat", "small", tooltip="Open in a window: the code beside the project's folders", icon="\U000f03cc")
        self.whole.set_sensitive(bool(self.rows))
        right = box(True, 10, box(False, 8, self.diff_title, self.diff_where, self.hops, self.discard, self.whole),
                    box(True, 0, diffview.framed(self.diff), classes=("diff-box",)))
        right.set_hexpand(True)
        if MODERN:
            for w, edges in ((left, (16, 14, 4, 10)), (right, (16, 16, 14, 16))):
                for edge, px in zip(("start", "end", "top", "bottom"), edges):
                    getattr(w, f"set_margin_{edge}")(px)
            page = uiframe.split(left, box(True, 0, right))
        else:
            page = box(False, 18, left, right)
            for edge in ("start", "end", "top", "bottom"):
                getattr(page, f"set_margin_{edge}")(18)
        self.update()
        if self.rows:
            self.files.select_row(next((r for r in self.rows if r.path == self.pick), self.rows[0]))
        GLib.idle_add(lambda: self.message.grab_focus() and False)

        # Discard's question: a card over the dimmed, blurred page (a window of its own would be tiled)
        self.card = box(True, 10, classes=("dialog",))
        self.card.set_halign(Gtk.Align.CENTER)
        self.card.set_valign(Gtk.Align.CENTER)
        self.card.set_vexpand(True)
        self.card.set_size_request(520, -1)
        self.dim = box(True, 0, self.card, classes=("dialog-dim",))
        self.dim.set_visible(False)
        esc = Gtk.EventControllerKey()   # Esc closes the question, not the panel
        esc.connect("key-pressed", lambda _c, k, _code, _st: k == Gdk.KEY_Escape and (self.close_dialog() or True))
        self.dim.add_controller(esc)
        self.page = page
        overlay = Gtk.Overlay(child=page)
        overlay.add_overlay(self.dim)
        on, dark = backdrop_setting()
        blur = window_blur()
        css = Gtk.CssProvider()
        css.load_from_string(recolor(f".blurred {{ filter: blur({max(blur // 2, 1) if on and blur else 0}px); }}\n"
                                     f".dialog-dim {{ background: alpha(#16161e, {min(dark + 0.3, 0.9) if on else 0.72}); }}"))
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_USER + 2)
        return overlay

    def paint_models(self, models):
        if self.model not in models:
            models = [self.model] + models
        if models == self.painted:   # the same list: the dropdown stays (one that's open isn't swapped away)
            return False
        self.painted = models
        dd = dropdown([(m, m.split("/")[-1].removesuffix("-free")) for m in models], self.model, self.pick_model)
        dd.add_css_class("model")
        dd.set_tooltip_text("the model that writes the message (free, through opencode); kept for next time")
        while self.models.get_first_child():
            self.models.remove(self.models.get_first_child())
        self.models.append(dd)
        return False

    def pick_model(self, model):
        self.model = model

        def save():
            problem = pj.set_ai_model(model)
            if problem:
                GLib.idle_add(lambda: self.say(f"model not kept: {problem}", "bad") and False)
        threading.Thread(target=save, daemon=True).start()

    # ---- the files ---------------------------------------------------------------------------------
    def visible(self, row):
        q = self.filter.get_text().strip().lower() if hasattr(self, "filter") else ""
        return not q or not hasattr(row, "path") or q in row.shown.lower()

    def tick_shown(self, on):
        for row in self.rows:
            if self.visible(row):
                row.tick.set_active(on)

    def list_key(self, _ctrl, keyval, _code, _state):
        row = self.files.get_selected_row()
        if keyval == Gdk.KEY_space and row is not None and hasattr(row, "tick"):
            row.tick.set_active(not row.tick.get_active())
            return True
        return False

    def count_lines(self):
        """Each file's added / removed lines (git diff --numstat; a new file's lines), shown as they come."""
        ok, out = pj.git(self.path, "diff", "HEAD", "--numstat", "-M", "--")
        stats = {}
        for l in (out.splitlines() if ok else []):
            parts = l.split("\t")
            if len(parts) >= 3:
                path = parts[-1]
                if " => " in path:   # a rename: a/{old => new}/b or old => new
                    path = path.replace("{", "").replace("}", "")
                    pre, _, post = path.partition(" => ")
                    path = post if "/" not in pre else pre.rsplit("/", 1)[0] + "/" + post.split("/")[-1]
                stats[path] = (parts[0], parts[1])
        for row in self.rows:
            if row.path not in stats and row.xy == "??":
                try:
                    with open(os.path.join(self.path, row.path), "rb") as f:
                        data = f.read(2_000_000)
                    stats[row.path] = ("-", "-") if b"\0" in data[:8000] else (str(data.count(b"\n")), "0")
                except OSError:
                    pass

        def show():
            for row in self.rows:
                a, d = stats.get(row.path, ("", ""))
                binary = a == "-"
                row.adds.set_text("bin" if binary else f"+{a}" if a not in ("", "0") else "")
                row.dels.set_text("" if binary else f"−{d}" if d not in ("", "0") else "")
            return False
        GLib.idle_add(show)

    def show_diff(self, row):
        if not hasattr(row, "path") or self.shown == row.path:
            return
        self.shown = row.path
        folder, name = os.path.split(row.path)
        self.diff_title.set_text(name)
        self.diff_where.set_text(f"was {row.shown.split(' -> ')[0]}" if " -> " in row.shown else folder)

        def go():
            if row.xy == "??":   # not in git yet: the whole file is new
                try:
                    with open(os.path.join(self.path, row.path), "rb") as f:
                        data = f.read(400_000)
                    text = ("(a binary file)" if b"\0" in data[:8000] else "@@ -0,0 +1 @@\n" +
                            "\n".join("+" + l for l in data.decode(errors="replace").splitlines()))
                except OSError as e:
                    text = f"can't read it: {e.strerror}"
            else:
                old = row.shown.split(" -> ")[0] if " -> " in row.shown else None
                ok, text = pj.git(self.path, "diff", "HEAD", diffview.context(os.path.join(self.path, row.path)), "-M", "--no-color", "--no-ext-diff", "--",
                                  *([old] if old else []), row.path)
                text = text if ok else f"git diff failed: {text}"
            if row.path == self.shown:
                GLib.idle_add(lambda: self.paint_diff(text) and False, priority=GLib.PRIORITY_DEFAULT)
        threading.Thread(target=go, daemon=True).start()

    def paint_diff(self, text):
        diffview.paint(self.diff, text, path=self.shown or "")

    def open_code(self):
        """The file in the Code window (codegui.py). Commit stays, with the message in it."""
        import subprocess
        subprocess.Popen([os.path.join(os.path.dirname(os.path.abspath(__file__)), "codegui.py"), self.path, *([self.shown] if self.shown else [])],
                         start_new_session=True)

    # ---- discard ----------------------------------------------------------------------------------------
    def ask_discard(self):
        """Which changes go: the file on the right, or every ticked one. Cancel has the focus, so an Enter
        doesn't throw anything away."""
        row = self.files.get_selected_row()
        one = row if row is not None and hasattr(row, "path") else None
        ticked = [r for r in self.rows if r.tick.get_active()]
        if not one and not ticked:
            return
        clear(self.card)
        self.card.append(label("Discard changes?", "dialog-title"))
        self.card.append(pg.para("The file goes back to how the last commit has it (a new file is removed). "
                              "Kept in a git stash: git stash pop in the project brings it back.", "dim"))
        cancel = button("Cancel", self.close_dialog, "flat", tooltip="Esc")
        acts = box(False, 8, label(""), cancel)
        acts.get_first_child().set_hexpand(True)
        acts.set_margin_top(10)
        if one:
            acts.append(button(f"Discard {os.path.basename(one.path)}", lambda: self.discard_rows([one]),
                               "danger-fill", tooltip=one.shown))
        if ticked and ticked != [one]:
            n = len(ticked)
            acts.append(button(f"Discard {n} ticked file{'s' * (n != 1)}", lambda: self.discard_rows(ticked),
                               "danger-fill"))
        self.card.append(acts)
        self.page.add_css_class("blurred")
        self.dim.set_visible(True)
        GLib.idle_add(lambda: cancel.grab_focus() and False)

    def close_dialog(self):
        self.dim.set_visible(False)
        self.page.remove_css_class("blurred")
        self.files.grab_focus()

    def discard_rows(self, rows):
        self.close_dialog()
        self.discard.set_sensitive(False)
        self.say("discarding…", seconds=60)

        def go():
            ok, msg = pj.discard_changes(self.rel, [r.shown for r in rows])
            GLib.idle_add(lambda: self.discarded(rows, ok, msg) and False)
        threading.Thread(target=go, daemon=True).start()

    def discarded(self, rows, ok, msg):
        self.say(msg, "ok" if ok else "bad", seconds=8)
        if ok:
            self.drop_rows(rows)
        self.update()

    def drop_rows(self, rows):
        """Take files out of the list (discarded, or committed), the next one selected."""
        if rows:
            at = self.rows.index(rows[0])
            for r in rows:
                self.files.remove(r)
                self.rows.remove(r)
            self.shown = None
            if self.rows:
                self.files.select_row(self.rows[min(at, len(self.rows) - 1)])
            else:
                self.files.append(empty_row("\uf058", "Nothing to commit", "The working tree is clean"))
                self.diff.get_buffer().set_text("")
                self.diff_title.set_text("")
                self.diff_where.set_text("")
        self.discard.set_sensitive(bool(self.rows))
        self.whole.set_sensitive(bool(self.rows))

    # ---- the message, the commit ----------------------------------------------------------------------
    def text(self):
        return self.buf.get_text(self.buf.get_start_iter(), self.buf.get_end_iter(), False).strip()

    def chosen(self):
        """The ticked files, or None for all of them (git commit -a's way, new files too)."""
        picked = [row.path for row in self.rows if row.tick.get_active()]
        return None if len(picked) == len(self.rows) else picked

    def update(self):
        n = sum(row.tick.get_active() for row in self.rows)
        shown = sum(self.visible(row) for row in self.rows)
        self.ticked.set_text(f"{n} of {len(self.rows)}" + (f" · {shown} shown" if shown != len(self.rows) else ""))
        on = [row.tick.get_active() for row in self.rows if self.visible(row)]
        self.painting = True
        self.every.set_active(bool(on) and all(on))
        self.every.set_inconsistent(any(on) and not all(on))
        self.every.set_sensitive(bool(on))
        self.painting = False
        subject = self.text().split("\n", 1)[0]
        self.counter.set_text(f"{len(subject)}/{SUBJECT_MAX}" if subject else "")
        (self.counter.add_css_class if len(subject) > SUBJECT_MAX else self.counter.remove_css_class)("count-over")
        files = f" {n} file{'s' * (n != 1)}" if n else ""
        self.go.set_label("Commit & push" + files)
        self.go.set_tooltip_text("Ctrl+Enter" + ("" if self.ahead != -1 else " · publishes the branch on GitHub"))
        self.on_github.set_text("Not on GitHub yet" if self.ahead == -1 else f"{self.ahead:,} to push" if self.ahead else "GitHub has it all" if self.ahead == 0 else "")
        ready = bool(self.text()) and n > 0
        self.go.set_sensitive(ready)
        self.just_commit.set_sensitive(ready)
        a = self.ahead
        self.push.set_label("Publish" if a == -1 else "Push")
        self.push.set_tooltip_text("put the branch on GitHub (it isn't there yet)" if a == -1 else
                                   f"push the {a} commit{'s' * (a != 1)} not on GitHub yet" if a else
                                   "nothing to push: GitHub has every commit")
        self.push.set_sensitive(bool(a))

    # ---- GitHub: what's not pushed yet, Push, Sync ----------------------------------------------------
    def count_ahead(self):
        def go():
            ok, n = pj.git(self.path, "rev-list", "--count", "@{u}..HEAD")
            a = int(n) if ok and n.strip().isdigit() else -1
            GLib.idle_add(lambda: (setattr(self, "ahead", a), self.update()) and False)
        threading.Thread(target=go, daemon=True).start()

    def push_now(self):
        self.push.set_sensitive(False)
        self.say(f"pushing {self.branch}…", seconds=300)

        def go():
            ok, msg = pj.push(self.path)
            GLib.idle_add(lambda: (self.say(msg, "ok" if ok else "bad", seconds=8), self.count_ahead()) and False)
        threading.Thread(target=go, daemon=True).start()

    def sync_now(self):
        self.sync.set_sensitive(False)
        self.say("syncing…", seconds=300)

        def go():
            rep = pj.sync(self.rel)
            GLib.idle_add(lambda: (self.say(pg.sync_summary([rep]), "bad" if rep["error"] else "ok", seconds=12),
                                   self.sync.set_sensitive(True), self.count_ahead()) and False)
        threading.Thread(target=go, daemon=True).start()

    def ai(self):
        files = self.chosen()
        self.write.set_sensitive(False)
        self.write_words.set_text("Writing…")

        def go():
            ok, msg = pj.ai_message(self.rel, files, self.model)
            GLib.idle_add(lambda: self.written(ok, msg) and False)
        threading.Thread(target=go, daemon=True).start()

    def written(self, ok, msg):
        self.write.set_sensitive(True)
        self.write_words.set_text("Write it again" if ok else "Write it for me")
        if ok:
            self.buf.set_text(msg)
        else:
            self.say(f"no message: {msg}", "bad", seconds=8)

    def commit(self, push):
        if not self.go.get_sensitive():
            return
        files, message = self.chosen(), self.text()
        rows = [row for row in self.rows if row.tick.get_active()]
        self.go.set_sensitive(False)
        self.just_commit.set_sensitive(False)
        self.say("committing…", seconds=300)

        def go():
            ok, msg = pj.commit_changes(self.rel, message, files, push)
            GLib.idle_add(lambda: self.committed(ok, msg, push, rows) and False)
        threading.Thread(target=go, daemon=True).start()

    def committed(self, ok, msg, push, rows):
        self.say(msg, "ok" if ok else "bad", seconds=8)
        if ok and push:
            GLib.timeout_add(900, lambda: self.close() or False)   # long enough to read "committed …"
            return
        if ok or msg.startswith("committed"):   # committed (the push may have failed): the rest stays to commit
            self.buf.set_text("")
            self.drop_rows(rows)
            self.count_ahead()
        self.update()


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("commitgui.py <project, under ~/code> [file]")
    run(Commit(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None), "panels.commit", (1500, 900))
