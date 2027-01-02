# codeedit.py — writing in the files column (codepane.py), after VS Code: Code is made of these two.
#   Editor   the open file's text can be written in, each file with its own undo; Ctrl+S saves. Unsaved, its tab has a dot, and the
#            text is kept (codefiles.keep), so closing the app, or its restart, loses nothing. An agent may write to the same file
#            meanwhile: then a line over the text says so, and saving asks before it writes over that.
#   Files    the folders' menu (a right click, or the menu key) and its keys: new file and folder, rename (F2), delete (to the
#            Trash), cut, copy, paste, duplicate, a drag into another folder; Ctrl+Z on the folders takes the last one back.
# What's done to the disk is in codefiles.py; nothing of it is done without your click or key.
import os, subprocess, sys, threading

from gi.repository import GObject

from gtkkit import Gdk, Gio, GLib, Graphene, Gtk, box, button, icon, label
import codefiles
import diffview

ALT = Gdk.ModifierType.ALT_MASK
CTRL = Gdk.ModifierType.CONTROL_MASK
SHIFT = Gdk.ModifierType.SHIFT_MASK
HERE = os.path.dirname(os.path.realpath(__file__))
KEEP_AFTER = 500   # ms after the last key that what isn't saved is kept
NEW = "\0new"      # the path of the line a new one's name is typed in


def ask(widget, words, detail, buttons, main, done, glyph=""):
    """A question in the window: done(which button), Cancel being the first and never told."""
    d = Gtk.AlertDialog(message=words, detail=detail, buttons=buttons, cancel_button=0, default_button=main, icon=glyph)

    def answered(dlg, res):
        try:
            n = dlg.choose_finish(res)
        except GLib.Error:
            return
        if n > 0:
            done(n)
    d.choose(widget.get_root(), None, answered)


class Doc:
    """An open file's text: its buffer, and the bytes on disk it began from (raw; None: it isn't there any more)."""

    def __init__(self, path, raw, changed):
        self.path, self.raw, self.theirs = path, raw, None   # theirs: what something else wrote there while this was being edited
        self.kind = codefiles.Text(raw or b"")
        self.buf = diffview.editing(path)
        self.buf.begin_irreversible_action()
        self.buf.set_text(self.kind.text)
        self.buf.end_irreversible_action()
        self.buf.set_modified(False)
        self.buf.place_cursor(self.buf.get_start_iter())
        self.marked, self.saved, self.signs = False, [], [""] * self.buf.get_line_count()   # marked: lines that change are to be marked
        self.top, self.late, self.dotted = 0, 0, False
        self.changed, self.cut, self.taking = changed, None, False
        self.buf.connect("insert-text", self.comes)
        self.buf.connect_after("insert-text", self.came)
        self.buf.connect("delete-range", self.goes)
        self.buf.connect_after("delete-range", self.went)
        self.buf.connect("changed", lambda *_: changed(self))
        self.buf.connect("modified-changed", self.turned)

    @property
    def dirty(self):
        return self.buf.get_modified()

    def text(self):
        return self.buf.get_text(self.buf.get_start_iter(), self.buf.get_end_iter(), True)

    def bytes(self):
        return self.kind.bytes(self.text())

    # the marks at the left follow what's typed, until a save has git look again
    def comes(self, _b, at, text, _n):
        self.cut = at.get_line(), at.starts_line() and text.endswith("\n")

    def came(self, *_):
        line, whole = self.cut
        self.put(line, 0, self.buf.get_line_count() - len(self.signs), whole)

    def goes(self, _b, a, b):
        self.cut = a.get_line(), a.starts_line() and b.starts_line() and a.get_line() != b.get_line()

    def went(self, *_):
        line, whole = self.cut
        self.put(line, len(self.signs) - self.buf.get_line_count(), 0, whole)

    def put(self, line, gone, more, whole):
        sign = "+" if self.marked else ""
        if gone > 0:
            del self.signs[line + (not whole):line + (not whole) + gone]
        if more > 0:
            at = line + (not whole)
            self.signs[at:at] = [sign] * more
        if self.marked and not whole and line < len(self.signs) and not self.signs[line]:
            self.signs[line] = "\u258e"

    def turned(self, *_):
        if not self.dirty and len(self.saved) == len(self.signs):   # (undone back to what's saved)
            self.signs = list(self.saved)
        self.changed(self)

    def sign(self, marks):
        """What git says of its lines: {line: sign}; None: nothing to compare with."""
        self.marked = marks is not None
        self.saved = [(marks or {}).get(i, "") for i in range(1, self.buf.get_line_count() + 1)]
        self.signs = list(self.saved)

    def take(self, raw):
        """What's on disk now, in place of this: only what differs is replaced, so the place in it and the undo stay."""
        self.raw, self.theirs, self.kind = raw, None, codefiles.Text(raw)
        self.replace(self.kind.text)
        self.buf.set_modified(False)

    def replace(self, new):
        old = self.text()
        if old == new:
            return
        a, most = 0, min(len(old), len(new))
        while a < most and old[a:a + 4096] == new[a:a + 4096]:
            a += 4096
        a = min(a, most)
        while a < most and old[a] == new[a]:
            a += 1
        b = 0
        while b < most - a and old[len(old) - 1 - b] == new[len(new) - 1 - b]:
            b += 1
        self.buf.begin_user_action()
        self.buf.delete(self.buf.get_iter_at_offset(a), self.buf.get_iter_at_offset(len(old) - b))
        self.buf.insert(self.buf.get_iter_at_offset(a), new[a:len(new) - b])
        self.buf.end_user_action()


class Editor:
    """The open file, written in. docs: {its whole path: Doc}, of the files opened as text, in any project."""

    def start_editor(self):
        self.docs, self.revived = {}, set()
        self.plain = self.code.get_buffer()   # the view's own: a diff, or a file that can't be written in
        self.code.set_auto_indent(True)
        self.code.set_indent_on_tab(True)
        self.code.set_smart_backspace(True)
        self.doc = None
        self.code.connect("notify::has-focus", lambda *_: self.code.set_highlight_current_line(bool(self.doc) and self.code.has_focus()))
        # what's over the text when something else wrote to the file too
        self.clash_said = label("", "code-clash-said", wrap=True)
        self.clash_said.set_hexpand(True)
        self.clash = box(True, 4, box(False, 8, icon("\uf071", "amber"), self.clash_said),
                         box(False, 4, button("Use the new one", self.take_theirs, "flat", tooltip="What's on disk now, in place of what you wrote"),
                             button("Keep yours", self.keep_mine, "flat", tooltip="Go on writing: saving puts yours over it")), classes=("code-clash",))
        self.clash.set_visible(False)

    def doc_of(self, path):
        return self.docs.get(os.path.join(self.root, path)) if path else None

    def is_dirty(self, path):
        doc = self.doc_of(path)
        return bool(doc and doc.dirty)

    def writing(self):
        """The text has the keyboard, and can be written in."""
        return self.doc is not None and self.code.has_focus()

    def use(self, doc):
        """The view shows that file's own buffer, where you were in it; None: the plain one, only to read."""
        if doc is self.doc:
            return
        if self.doc:
            self.doc.top = self.top_line()
        self.doc = doc
        self.seeker.set_highlight(False)
        self.code.set_buffer(doc.buf if doc else self.plain)
        self.code.set_editable(doc is not None)
        self.code.set_cursor_visible(doc is not None)
        self.code.set_highlight_current_line(bool(doc) and self.code.has_focus())
        self.seek_in(self.code.get_buffer())
        if doc:
            self.indents(doc)
            GLib.idle_add(lambda: self.doc is doc and self.to_top(doc.top) and False)

    def top_line(self):
        return self.code.get_line_at_y(int(self.code.get_visible_rect().y))[0].get_line()

    def to_top(self, line):
        self.code.scroll_to_iter(self.code.get_buffer().get_iter_at_line(line)[1], 0, True, 0, 0)

    def indents(self, doc):
        """Tab writes what the file itself is indented with."""
        steps = {}
        was = 0
        for line in doc.kind.text.split("\n")[:2000]:
            if line.startswith("\t"):
                steps["\t"] = steps.get("\t", 0) + 1
            elif line.strip():
                deep = len(line) - len(line.lstrip(" "))
                if deep - was in (2, 3, 4, 8):
                    steps[deep - was] = steps.get(deep - was, 0) + 1
                was = deep
        most = max(steps, key=steps.get, default=4)
        self.code.set_insert_spaces_instead_of_tabs(most != "\t" and not os.path.basename(doc.path).lower().startswith("makefile"))
        self.code.set_tab_width(4 if most == "\t" else most)

    def edit(self, path, raw, marks):
        """That file's text in the view, to write in. False: it can only be read (why: self.locked). raw None: it isn't there any more."""
        full = os.path.join(self.root, path)
        doc = self.docs.get(full)
        kind = codefiles.Text(raw) if raw is not None else None
        self.locked = (kind.why if kind else "") or ("" if raw is None or os.access(full, os.W_OK) else "you can't write to it")
        if self.locked and not (doc and doc.dirty):
            self.docs.pop(full, None)
            return False
        if doc is None:
            doc = self.docs[full] = Doc(full, raw, self.typed)
        elif raw != doc.raw:
            if not doc.dirty and raw is not None:
                self.quietly(doc, lambda: doc.take(raw))
            elif raw == doc.bytes():   # (the same was written there)
                self.saved_as(doc, raw)
            else:
                doc.theirs = raw
        else:
            doc.theirs = None
        self.use(doc)
        if not doc.dirty:
            doc.sign(marks)
            diffview.dress(self.code, doc.signs)
        self.numbered()
        self.tell_clash()
        return True

    def quietly(self, doc, fn):
        doc.taking = True
        try:
            fn()
        finally:
            doc.taking = False

    def numbered(self):
        diffview.number(self.code, self.doc.signs)
        for b in (self.up, self.down):
            b.set_sensitive(bool(self.code.changes))

    def typed(self, doc):
        """Something in it changed: its tab's dot, its marks, and what isn't saved is kept."""
        if doc.taking:
            return
        if doc is self.doc:
            self.numbered()
        if doc.dirty != doc.dotted:
            doc.dotted = doc.dirty
            if self.glance and self.doc_of(self.glance) is doc:   # (a file you write in keeps its tab)
                self.glance = None
            self.paint_tabs()
        if doc.late:
            GLib.source_remove(doc.late)
        doc.late = GLib.timeout_add(KEEP_AFTER, self.keep_now, doc)

    def keep_now(self, doc):
        doc.late = 0
        try:
            codefiles.keep(doc.path, doc.text(), doc.raw) if doc.dirty else codefiles.forget(doc.path)
        except OSError as e:
            self.say(f"What isn't saved couldn't be kept: {e.strerror}", "bad", 8)
        return False

    def keep_all(self):
        """Now, not in a moment: the window is going."""
        for doc in list(self.docs.values()):
            if doc.late:
                GLib.source_remove(doc.late)
                self.keep_now(doc)

    def revive(self):
        """The first time a folder is opened: its files that weren't saved, in tabs, as they were written."""
        if self.root in self.revived:
            return
        self.revived.add(self.root)
        for full, text, was in codefiles.kept(self.root):
            try:
                raw = codefiles.read(full)
            except OSError:
                continue
            if full in self.docs:
                continue
            doc = self.docs[full] = Doc(full, raw, self.typed)
            self.quietly(doc, lambda: doc.replace(text))
            if not doc.dirty:   # (it was saved after all)
                codefiles.forget(full)
                continue
            doc.dotted = True
            if codefiles.mark(raw) != was:
                doc.theirs, doc.raw = raw, None   # (saving asks first)
            path = os.path.relpath(full, self.root)
            if path not in self.tabs:
                self.tabs.append(path)

    # ---- written by something else too ----------------------------------------------------------------
    def clashes(self, doc):
        return doc.dirty and doc.theirs is not None

    def tell_clash(self):
        on = bool(self.doc and self.clashes(self.doc))
        self.clash.set_visible(on)
        if on:
            self.clash_said.set_text("This file changed on disk while you were writing in it")

    def take_theirs(self):
        doc = self.doc
        if doc and doc.theirs is not None:
            self.quietly(doc, lambda: doc.take(doc.theirs))
            self.typed(doc)
            self.tell_clash()
            self.last = None
            self.load()
            self.say("The new one is shown. Ctrl+Z brings yours back", seconds=6)

    def keep_mine(self):
        doc = self.doc
        if doc and doc.theirs is not None:
            doc.raw, doc.theirs = doc.theirs, None
            self.keep_now(doc)
            self.tell_clash()

    # ---- saving ---------------------------------------------------------------------------------------
    def save(self, path=None, then=None, sure=False):
        """Ctrl+S. then(): once it's saved. Asks first when the file isn't what it was as you began."""
        path = path or self.shown
        doc = self.doc_of(path)
        if not doc or not doc.dirty:
            return then and then()
        name = os.path.basename(doc.path)
        try:
            now = codefiles.read(doc.path)
            data = doc.bytes()
            if not sure and now is not None and now != doc.raw and now != data:
                return ask(self, f"{name} changed on disk", "Something else wrote to it while you were writing in it. Saving puts yours over that.",
                           ["Cancel", "Save over it"], 0, lambda _n: self.save(path, then, True), "\uf071")
            codefiles.write(doc.path, data)
        except (OSError, UnicodeEncodeError) as e:
            return self.say(f"{name} isn't saved: {getattr(e, 'strerror', None) or e}", "bad", 10)
        self.saved_as(doc, data)
        if now is None:
            self.say(f"{name} was gone: it's there again")
        self.load()
        if then:
            then()

    def saved_as(self, doc, data):
        doc.raw, doc.theirs = data, None
        doc.kind = codefiles.Text(data)
        doc.saved = list(doc.signs)
        doc.buf.set_modified(False)
        if doc.late:
            GLib.source_remove(doc.late)
        self.keep_now(doc)
        self.tell_clash()

    def unsaved(self):
        return [t for t in self.tabs if self.is_dirty(t)]

    def save_all(self):
        for path in self.unsaved():
            self.save(path)

    def revert(self):
        """What's saved, again (and Ctrl+Z goes back)."""
        doc = self.doc
        if doc and doc.dirty and (raw := codefiles.read(doc.path)) is not None:
            self.quietly(doc, lambda: doc.take(raw))
            self.typed(doc)
            self.tell_clash()
            self.last = None
            self.load()

    def may_shut(self, path, go):
        """go() once what isn't saved in that tab is saved, or needn't be."""
        doc = self.doc_of(path)
        if not doc or not doc.dirty:
            self.let_go(path)
            return go()

        def done(n):
            if n == 1:
                self.let_go(path)
                go()
            else:
                self.save(path, lambda: (self.let_go(path), go()))
        ask(self, f"Save your changes to {os.path.basename(path)}?", "They are lost if you don't.", ["Cancel", "Don't save", "Save"], 2, done, "\uf0c7")

    def let_go(self, path):
        """Its tab closed: its text and its undo go."""
        doc = self.docs.pop(os.path.join(self.root, path), None)
        if doc:
            if doc.late:
                GLib.source_remove(doc.late)
                doc.late = 0
            codefiles.forget(doc.path)
            if doc is self.doc:
                self.use(None)
                self.clash.set_visible(False)

    # ---- its keys, VS Code's --------------------------------------------------------------------------
    def edit_key(self, keyval, state):
        """The keys GtkSourceView hasn't itself, while the text is written in."""
        ctrl, shift, alt = bool(state & CTRL), bool(state & SHIFT), bool(state & ALT)
        low, buf = Gdk.keyval_to_lower(keyval), self.doc.buf
        if alt and not ctrl and keyval in (Gdk.KEY_Up, Gdk.KEY_Down):
            self.copy_lines(keyval == Gdk.KEY_Down) if shift else self.code.emit("move-lines", keyval == Gdk.KEY_Down)
        elif ctrl and not alt and not shift and keyval == Gdk.KEY_slash:
            self.comment()
        elif ctrl and not alt and shift and low == Gdk.KEY_k:
            a, b = self.line_span()
            if not b.ends_line() or not b.forward_line():   # (the last one: the line end before it goes)
                b = buf.get_end_iter()
                a.backward_char()
            buf.begin_user_action()
            buf.delete(a, b)
            buf.end_user_action()
        elif ctrl and not alt and keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):   # a line under this one (Shift: over it)
            at = buf.get_iter_at_mark(buf.get_insert())
            line = buf.get_iter_at_line(at.get_line())[1]
            end = line.copy()
            if not end.ends_line():
                end.forward_to_line_end()
            words = buf.get_text(line, end, True)
            lead = words[:len(words) - len(words.lstrip())]
            buf.begin_user_action()
            if shift:
                n = line.get_line()
                buf.insert(line, lead + "\n")
                buf.place_cursor(buf.get_iter_at_line_offset(n, len(lead))[1])
            else:
                buf.insert(end, "\n" + lead)
                buf.place_cursor(end)
            buf.end_user_action()
            self.code.scroll_mark_onscreen(buf.get_insert())
        else:
            return False
        return True

    def line_span(self):
        """The whole lines the selection is on: where they start, and the end of the last."""
        buf = self.doc.buf
        a, b = buf.get_selection_bounds() or (buf.get_iter_at_mark(buf.get_insert()),) * 2
        a, b = a.copy(), b.copy()
        if b.starts_line() and b.get_line() > a.get_line():   # (selected up to the next line's start: not that one)
            b.backward_char()
        a.set_line_offset(0)
        if not b.ends_line():
            b.forward_to_line_end()
        return a, b

    def copy_lines(self, down):
        buf = self.doc.buf
        a, b = self.line_span()
        words, at = buf.get_text(a, b, True), buf.create_mark(None, buf.get_iter_at_mark(buf.get_insert()), not down)
        line, off = buf.get_iter_at_mark(at).get_line(), buf.get_iter_at_mark(at).get_line_offset()
        n = b.get_line() - a.get_line() + 1
        buf.begin_user_action()
        buf.insert(b, "\n" + words)
        buf.end_user_action()
        buf.delete_mark(at)
        buf.place_cursor(buf.get_iter_at_line_offset(line + n * down, off)[1])

    def comment(self):
        """Ctrl+/: the lines commented, or not any more."""
        buf = self.doc.buf
        language = buf.get_language()
        mark = language and language.get_metadata("line-comment-start")
        end = ""
        if not mark and language:
            mark, end = language.get_metadata("block-comment-start"), language.get_metadata("block-comment-end") or ""
        if not mark:
            return self.say("This kind of file has no comments", "bad", 3)
        a, b = self.line_span()
        first, last = a.get_line(), b.get_line()
        lines = buf.get_text(a, b, True).split("\n")
        some = [l for l in lines if l.strip()] or lines
        off = all(l.lstrip().startswith(mark) for l in some)
        deep = min(len(l) - len(l.lstrip()) for l in some)
        buf.begin_user_action()
        for n in range(last, first - 1, -1):
            l = lines[n - first]
            if not l.strip() and len(some) != len(lines):
                continue
            at = lambda c, n=n: buf.get_iter_at_line_offset(n, c)[1]
            if off:
                c = len(l) - len(l.lstrip())
                if end and l.rstrip().endswith(end):
                    k = len(l.rstrip()) - len(end)
                    k2 = k - (l[:k].endswith(" ") and k - 1 > c + len(mark))
                    buf.delete(at(k2), at(len(l.rstrip())))
                buf.delete(at(c), at(c + len(mark) + (l[c + len(mark):c + len(mark) + 1] == " ")))
            else:
                if end:
                    buf.insert(at(len(l)), f" {end}")
                buf.insert(at(deep), f"{mark} ")
        buf.end_user_action()


class Files:
    """The folders' own doings. Every path here is from the root, a folder's ends in "/", "" is the root itself."""

    def start_files(self):
        self.naming, self.refill = None, False   # naming: {"base", "row", "was", "folder"} while a name is typed in the list
        self.undone = []                         # [(what it was, what takes it back)]
        self.clip, self.marked, self.folders = None, "", []   # clip: (cut?, [whole paths]); marked: the line picked that isn't the open file
        self.namer = Gtk.Text(hexpand=True, css_classes=["code-namer"])
        self.namer.connect("changed", lambda *_: self.name_typed())
        self.namer.connect("activate", lambda *_: self.name_done(True))
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", lambda _c, k, *_: k == Gdk.KEY_Escape and (self.name_done(False) or True))
        self.namer.add_controller(keys)
        focus = Gtk.EventControllerFocus()
        focus.connect("leave", lambda *_: GLib.idle_add(self.name_left))
        self.namer.add_controller(focus)
        self.wrong = label("", "code-wrong", wrap=True)
        self.wrong.set_visible(False)
        self.wrong.set_can_target(False)
        press = Gtk.GestureClick(button=3, propagation_phase=Gtk.PropagationPhase.CAPTURE)
        press.connect("pressed", self.right_click)
        self.list.add_controller(press)
        self.drags()

    # ---- which line -----------------------------------------------------------------------------------
    def line_at(self, x, y):
        """(its node, its widget) under that place of the list, or (None, None)."""
        w = self.list.pick(x, y, Gtk.PickFlags.DEFAULT)
        while w is not None and w is not self.list:
            row = w if hasattr(w, "parts") else w.get_first_child()
            if hasattr(row, "parts"):
                return row.node, row
            w = w.get_parent()
        return None, None

    def picked(self):
        node = self.pick.get_selected_item()
        return node if node and not node.head else None

    @staticmethod
    def folder_for(node):
        """Where what's made or pasted there goes."""
        return "" if node is None or node.head else node.path if node.folder else node.path.rpartition("/")[0] + "/" * ("/" in node.path)

    # ---- the menu -------------------------------------------------------------------------------------
    def right_click(self, gesture, _n, x, y):
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        if self.naming:
            self.name_done(False)
        node, row = self.line_at(x, y)
        self.node_menu(node, row, (x, y))

    def node_menu(self, node, row=None, at=None):
        if node and node.head:
            return
        line = row and row.get_parent()   # the one it's about, drawn so while the menu is open
        pop = self.menu_at(self.list, self.node_items(node), at)
        if line and pop:
            line.add_css_class("aimed")
            pop.connect("closed", lambda *_: line.remove_css_class("aimed"))

    def menu_at(self, w, items, at):
        """At that place of w, but the column's own: a list doesn't lay a menu out, and a tab may be made again under it."""
        ok, p = w.compute_point(self, Graphene.Point().init(*at))
        return self.menu(self, items, at=(p.x, p.y) if ok else (0, 0))

    def node_items(self, node):
        base, rule = self.folder_for(node), ("", None, None)
        items = [("\uea7f", "New file\u2026", lambda: self.new(base)), ("\U000f0257", "New folder\u2026", lambda: self.new(base, True))]
        if node is None:
            return [*items, rule, ("\U000f0a38", ("Paste", "Files copied here, or in any other app", "Ctrl+V"), lambda: self.paste("")), rule,
                    ("\uf021", ("Read it all again", None, "F5"), self.load), ("\ueac5", "Fold every folder", self.shut_all)]
        path, there = node.path, os.path.lexists(os.path.join(self.root, node.path.rstrip("/")))
        if not there:   # (only git still has it)
            return [("\uf0c5", "Copy its path", lambda: self.copy_words(path))]
        items += [rule]
        if not node.folder:
            items += [("\uf07c", "Open with its own app", lambda: self.run("xdg-open", os.path.join(self.root, path)))]
        items += [("\uf121", "Open in VS Code", lambda: self.run("uwsm", "app", "--", "code", self.root, *([] if node.folder else [os.path.join(self.root, path)]))),
                  ("\uf07b", "Show in Files", lambda: self.run("uwsm", "app", "--", sys.executable, os.path.join(HERE, "filesgui.py"), os.path.join(self.root, base))),
                  ("\uf120", "Open a terminal here", lambda: self.run("uwsm", "app", "--", "kitty", "--directory", os.path.join(self.root, base))),
                  rule,
                  ("\uf0c4", ("Cut", None, "Ctrl+X"), lambda: self.to_clip(path, True)), ("\uf0c5", ("Copy", None, "Ctrl+C"), lambda: self.to_clip(path)),
                  ("\U000f0a38", ("Paste", "Into this folder" if node.folder else "Beside this file", "Ctrl+V"), lambda: self.paste(base)),
                  ("\uf24d", "Duplicate", lambda: self.put([os.path.join(self.root, path.rstrip("/"))], path.rstrip("/").rpartition("/")[0], False)),
                  rule,
                  ("\uf0c5", "Copy its path", lambda: self.copy_words(os.path.join(self.root, path.rstrip("/")))),
                  ("\uf0c5", "Copy its relative path", lambda: self.copy_words(path.rstrip("/"))), rule,
                  ("\uf044", ("Rename\u2026", None, "F2"), lambda: self.rename(path)), ("\uf1f8", ("Delete", "To the Trash", "Del"), lambda: self.delete(path))]
        return items

    def copy_words(self, text):
        self.get_clipboard().set(text)
        self.say("Path copied")

    def file_key(self, keyval, state):
        """The folders' keys, while they have the keyboard."""
        ctrl, low, node = bool(state & CTRL), Gdk.keyval_to_lower(keyval), self.picked()
        if state & ALT or ctrl and state & SHIFT:
            return False
        if ctrl and low == Gdk.KEY_z:
            self.undo()
        elif ctrl and low == Gdk.KEY_v:
            self.paste(self.folder_for(node))
        elif keyval == Gdk.KEY_Menu or state & SHIFT and keyval == Gdk.KEY_F10:
            row = node and self.bound.get(node.path)
            row = row and row.get_child()
            ok, r = row.compute_bounds(self.list) if row else (False, None)
            self.node_menu(node, row, (r.get_x() + 24, r.get_y() + r.get_height()) if ok else (24, 12))
        elif not node or not os.path.lexists(os.path.join(self.root, node.path.rstrip("/"))):
            return False
        elif keyval == Gdk.KEY_F2:
            self.rename(node.path)
        elif keyval in (Gdk.KEY_Delete, Gdk.KEY_KP_Delete):
            self.delete(node.path)
        elif ctrl and low in (Gdk.KEY_c, Gdk.KEY_x):
            self.to_clip(node.path, low == Gdk.KEY_x)
        else:
            return False
        return True

    # ---- a name, typed in the list ---------------------------------------------------------------------
    def new(self, base=None, folder=False):
        """A line for its name, in that folder (None: where you are in the list)."""
        if base is None:
            base = self.folder_for(self.picked()) if self.only == "all" else ""
        self.name_in({"base": base, "row": base + NEW, "was": "", "folder": folder})

    def rename(self, path):
        whole = path.rstrip("/")
        base, _, name = whole.rpartition("/")
        self.name_in({"base": base + "/" * bool(base), "row": path, "was": name, "folder": path.endswith("/")})

    def name_in(self, naming):
        if self.naming:
            self.name_done(False)
        if not self.side.get_visible():
            self.toggle_tree()
        if self.only != "all" and not (naming["was"] and self.only == "changed"):
            self.look_in("all")
        if self.find.get_text() and not naming["was"]:
            self.find.set_text("")
        up = naming["base"]
        while up:
            self.open_dirs.add(up)
            up = up[:-1].rpartition("/")[0] + "/" if "/" in up[:-1] else ""
        self.keep_dirs()
        self.naming, self.refill = naming, False
        self.fill(naming["row"])
        self.namer.set_text(naming["was"])
        naming["ready"] = GLib.get_monotonic_time()

        def there():   # (once the menu it came from is away: that hands the keyboard back)
            if self.naming is not naming:
                return False
            if not self.namer.get_root():
                self.name_done(False)
                return False
            self.namer.grab_focus()
            stem = naming["was"].rpartition(".")[0] if not naming["folder"] else ""
            self.namer.select_region(0, len(stem) or -1)
            naming["ready"] = GLib.get_monotonic_time()
            naming["on"] = True
            return False
        GLib.timeout_add(90, there)

    def name_typed(self):
        if not self.naming:
            return
        text = self.namer.get_text()
        item = self.bound.get(self.naming["row"])
        if item:
            self.pictured(item.get_child().parts[2], (text.strip() or "new") + "/" * self.naming["folder"])
        why = self.name_wrong() if text.strip() else ""
        self.tell_wrong(why)

    def name_wrong(self):
        text, n = self.namer.get_text(), self.naming
        if text.strip().endswith("/") and not n["folder"]:
            return "A file's name can't end with a slash"
        return codefiles.wrong_name(os.path.join(self.root, n["base"]), text, n["was"])

    def tell_wrong(self, why):
        (self.namer.add_css_class if why else self.namer.remove_css_class)("wrong")
        self.wrong.set_text(why)
        self.wrong.set_visible(bool(why))

    def wrong_at(self, over, w, at):
        """What's wrong with a name, right under it (over it, at the list's end)."""
        ok, r = self.namer.compute_bounds(over) if self.namer.get_root() else (False, None)
        if w is not self.wrong or not ok:
            return False
        wide = over.get_width()
        at.x = max(0, min(round(r.get_x()), wide - 150))
        at.width = wide - at.x
        at.height = w.measure(Gtk.Orientation.VERTICAL, at.width)[1]
        under = round(r.get_y() + r.get_height()) + 3
        at.y = under if under + at.height <= over.get_height() else round(r.get_y()) - at.height - 3
        return True

    def name_left(self):
        """Somewhere else was clicked: a good name counts, as in VS Code. (Not when the whole window lost the keyboard.)"""
        n, root = self.naming, self.get_root()
        if not n or not n.get("on") or not root or not root.is_active() or self.namer.has_focus():
            return False
        if GLib.get_monotonic_time() - n["ready"] < 250_000:   # (the menu's own going)
            self.namer.grab_focus()
            return False
        self.name_done(bool(self.namer.get_text().strip()) and not self.name_wrong(), stay=False)
        return False

    def name_done(self, ok, stay=True):
        """Enter (ok), or Esc. stay: the keyboard goes back to the folders."""
        n = self.naming
        if not n:
            return
        if ok and (why := self.name_wrong()):
            return self.tell_wrong(why)
        name = self.namer.get_text().strip().rstrip("/")
        self.naming = None
        self.tell_wrong("")
        if row := self.namer.get_parent():
            row.remove(self.namer)
            row.words.set_visible(True)
        if stay:
            self.list.grab_focus()
        if ok and name != n["was"]:
            self.change(n["base"] + n["was"] + "/" * n["folder"], n["base"] + name + "/" * n["folder"]) if n["was"] else self.made(n["base"] + name, n["folder"])
        else:
            self.fill()

    # ---- done to the disk ------------------------------------------------------------------------------
    def tried(self, what, fn):
        """Whether fn() did it; said when it didn't."""
        try:
            fn()
            return True
        except OSError as e:
            self.say(f"{what}: {e.strerror or e}", "bad", 8)
            self.fill()
            return False

    def made(self, path, folder):
        full, new = os.path.join(self.root, path), []
        if not self.tried("It couldn't be made", lambda: new.extend(codefiles.make(full, folder))):
            return
        self.undone.append((f"{os.path.basename(path)} is in the Trash", lambda: self.gone([new[0]])))
        up = path
        while "/" in up:
            up = up.rpartition("/")[0]
            self.open_dirs.add(up + "/")
        if folder:
            self.folders.append(path + "/")
            self.grow()
            self.marked = path + "/"
            self.fill()
            return self.load()
        self.files = sorted({*self.files, path})
        self.grow()
        self.open_page()
        self.to_write = path   # (once it's shown, the keyboard goes to it)
        self.show(path, keep=True, mode="file")
        self.fill()
        self.load()
        if self.root and os.path.exists(os.path.join(self.root, ".git")) and \
                subprocess.run(["git", "-C", self.root, "check-ignore", "-q", "--", path]).returncode == 0:
            self.say(f"{os.path.basename(path)} is made. .gitignore names it, so the folders leave it out", seconds=8)

    def change(self, old, new, undoing=False):
        """A file or folder renamed or moved within the project, and all that's open of it with it."""
        a, b = (os.path.join(self.root, p.rstrip("/")) for p in (old, new))
        if not self.tried("It couldn't be renamed" if os.path.dirname(a) == os.path.dirname(b) else "It couldn't be moved", lambda: codefiles.move(a, b)):
            return False
        if not undoing:
            self.undone.append((f"{os.path.basename(a)} is back", lambda: self.change(new, old, True)))
        self.moved(old, new)
        return True

    def moved(self, old, new):
        to = lambda p: new + p[len(old):] if p == old or old.endswith("/") and p.startswith(old) else p
        self.tabs = list(dict.fromkeys(to(t) for t in self.tabs))
        self.glance = self.glance and to(self.glance)
        self.files, self.folders = sorted({to(f) for f in self.files}), [to(f) for f in self.folders]
        self.open_dirs = {to(d) for d in self.open_dirs}
        self.keep_dirs()
        was, self.marked = self.shown, to(self.marked) if self.marked else ""
        for full, doc in list(self.docs.items()):
            path = os.path.relpath(full, self.root)
            if codefiles.within(full, self.root) and to(path) != path:
                codefiles.forget(full)
                doc.path = os.path.join(self.root, to(path))
                self.docs[doc.path] = self.docs.pop(full)
                diffview.speak(doc.buf, doc.path)
                self.keep_now(doc) if not doc.late else None
        self.state = {to(k): v for k, v in self.state.items()}
        self.grow()
        if was and to(was) != was:
            self.shown, self.last = to(was), None
            self.watched(os.path.join(self.root, self.shown))
            self.show(self.shown, again=True)
        else:
            self.paint_tabs()
            self.marked = self.marked or new
        self.fill()
        self.load()

    def delete(self, path):
        full, name, folder = os.path.join(self.root, path.rstrip("/")), os.path.basename(path.rstrip("/")), path.endswith("/")
        n = codefiles.count(full) if folder and not os.path.islink(full) else 0
        what = f"The folder and {'its' if n == 1 else 'the'} {'1,000 or more' if n >= 1000 else n} file{'s' * (n != 1)} in it go" if n else "It goes"
        lost = [t for t in self.unsaved() if t == path or folder and t.startswith(path)]
        ask(self, f"Delete {name}?", f"{what} to the Trash; Ctrl+Z in the folders brings it back."
            + (f" What you haven't saved in {os.path.basename(lost[0])}{' and others' * (len(lost) > 1)} is lost." if lost else ""),
            ["Cancel", "Delete"], 1, lambda _n: self.gone([full], told=True), "\uf1f8")

    def gone(self, fulls, told=False):
        """To the Trash, their tabs closed. told: say so, and Ctrl+Z takes it back."""
        for full in fulls:
            try:
                codefiles.trash(full)
            except OSError:
                return ask(self, f"{os.path.basename(full)} can't go to the Trash here", "It can only be deleted for good: that can't be undone.",
                           ["Cancel", "Delete for good"], 0,
                           lambda _n: self.tried("It couldn't be deleted", lambda: codefiles.delete(full)) and self.forgotten(full), "\uf1f8")
            if told:
                self.undone.append((f"{os.path.basename(full)} is back", lambda full=full: self.tried("It can't come back", lambda: codefiles.untrash(full)) and (self.load() or True)))
                self.say(f"{os.path.basename(full)} is in the Trash")
            self.forgotten(full)
        return True

    def forgotten(self, full):
        path = os.path.relpath(full, self.root)
        under = lambda p: p == path or p.startswith(path + "/")
        at = self.tabs.index(self.shown) if self.shown in self.tabs else 0
        for t in [t for t in self.tabs if under(t)]:
            self.let_go(t)
            self.tabs.remove(t)
        self.files, self.folders = [f for f in self.files if not under(f)], [f for f in self.folders if not under(f)]
        up = path.rpartition("/")[0]
        if up and not any(f.startswith(up + "/") for f in (*self.files, *self.folders)):   # (its folder stays, empty)
            self.folders.append(up + "/")
        self.open_dirs = {d for d in self.open_dirs if not under(d)}
        self.keep_dirs()
        self.marked = up + "/" if up else ""
        self.grow()
        if self.shown and under(self.shown):
            self.shown = self.last = None
            if self.tabs:
                self.show(self.tabs[min(at, len(self.tabs) - 1)])
            else:
                self.none_open()
        else:
            self.paint_tabs()
        self.fill()
        self.load()

    def undo(self):
        """Ctrl+Z on the folders: the last thing done to files here, taken back."""
        if not self.undone:
            return self.say("Nothing to undo in the folders", seconds=3)
        words, back = self.undone.pop()
        if back():
            self.say(words)

    # ---- cut, copy, paste, drag ------------------------------------------------------------------------
    def to_clip(self, path, cut=False):
        """On the clipboard as files: the chat's box, Files and any other app can paste them too."""
        full = os.path.join(self.root, path.rstrip("/"))
        self.clip = cut, [full]
        gnome = ("cut" if cut else "copy") + "\n" + Gio.File.new_for_path(full).get_uri()
        self.get_clipboard().set_content(Gdk.ContentProvider.new_union([
            Gdk.ContentProvider.new_for_bytes("x-special/gnome-copied-files", GLib.Bytes.new(gnome.encode())), self.as_files([full])]))
        self.refresh_rows()
        self.say(f"{os.path.basename(full)} {'cut: paste it where it should go' if cut else 'copied'}")

    @staticmethod
    def as_files(fulls):
        value = GObject.Value(Gdk.FileList, Gdk.FileList.new_from_list([Gio.File.new_for_path(f) for f in fulls]))
        return Gdk.ContentProvider.new_for_value(value)

    def is_cut(self, path):
        return bool(self.clip and self.clip[0] and os.path.join(self.root, path.rstrip("/")) in self.clip[1])

    def refresh_rows(self):
        for item in list(self.bound.values()):
            if item.get_item():
                self.row_filled(None, item)

    def paste(self, base):
        clip = self.get_clipboard()
        if clip.is_local() and self.clip:
            cut, fulls = self.clip
            if cut:
                self.clip = None
                clip.set_content(None)
            return self.put(fulls, base, cut)
        self.clip = None

        def got(_c, res):
            try:
                files = clip.read_value_finish(res)
                fulls = [f.get_path() for f in files.get_files() if f.get_path()]
            except GLib.Error:
                fulls = []
            self.put(fulls, base, False) if fulls else self.say("No files on the clipboard", "bad", 4)
        clip.read_value_async(Gdk.FileList, GLib.PRIORITY_DEFAULT, None, got)

    def put(self, fulls, base, cut):
        """Files into a folder of the project: moved there, or copied (a name that's taken: "a copy.py")."""
        root, base = self.root, base.strip("/") + "/" * bool(base.strip("/"))
        into = os.path.join(root, base).rstrip("/")
        if cut and all(codefiles.within(f, root) for f in fulls):   # within the project: what's open of it goes along
            done = [self.change(rel, base + os.path.basename(f) + "/" * rel.endswith("/")) for f in fulls
                    if os.path.dirname(f) != into and (rel := os.path.relpath(f, root) + "/" * (os.path.isdir(f) and not os.path.islink(f)))]
            return self.fill() if not done else None

        def go():
            made, bad = [], ""
            for f in fulls:
                try:
                    to = os.path.join(into, os.path.basename(f) if cut else codefiles.copy_name(into, os.path.basename(f)))
                    codefiles.move(f, to) if cut else codefiles.copy(f, to)
                    made.append(to)
                except (OSError, subprocess.SubprocessError) as e:   # (shutil.Error is an OSError, with a list in it)
                    bad = f"{os.path.basename(f)}: {e.strerror or 'not all of it could be copied'}"
            GLib.idle_add(over, made, bad)

        def over(made, bad):
            if bad:
                self.say(bad, "bad", 8)
            if made and root == self.root:
                if not cut:
                    self.undone.append((f"{os.path.basename(made[0])}{' and the others are' if len(made) > 1 else ' is'} in the Trash", lambda: self.gone(made)))
                if base:
                    self.open_dirs.add(base)
                rel = os.path.relpath(made[-1], root)
                folder = os.path.isdir(made[-1])
                (self.folders if folder else self.files).append(rel + "/" * folder)
                self.grow()
                self.marked = rel + "/" * folder
                self.fill()
                self.load()
            return False
        threading.Thread(target=go, daemon=True).start()

    def drags(self):
        """A line dragged onto a folder moves there (Ctrl: a copy); files dropped from elsewhere are copied in. Out of the
        list it's a file for whatever takes one: the chat's box attaches it."""
        drag = Gtk.DragSource(actions=Gdk.DragAction.COPY | Gdk.DragAction.MOVE)

        def prepare(_s, x, y):
            node, row = self.line_at(x, y)
            full = node and not node.head and os.path.join(self.root, node.path.rstrip("/"))
            if not full or self.naming or not os.path.lexists(full):
                return None
            drag.full = full
            drag.set_icon(Gtk.WidgetPaintable.new(row.parts[2]), -12, -8)
            return self.as_files([full])
        drag.full = None
        drag.connect("prepare", prepare)
        drag.connect("drag-end", lambda *_: setattr(drag, "full", None))
        self.list.add_controller(drag)
        drop = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY | Gdk.DragAction.MOVE)
        over = [None]

        def light(node, row):
            line = row.get_parent() if row and node and node.folder else None
            if line is not over[0]:
                if over[0]:
                    over[0].remove_css_class("aimed")
                over[0] = line
                if line:
                    line.add_css_class("aimed")

        def motion(_t, x, y):
            node, row = self.line_at(x, y)
            light(node, row)
            held = self.list.get_display().get_default_seat().get_keyboard()
            copying = not drag.full or bool(held and held.get_modifier_state() & CTRL)
            return Gdk.DragAction.COPY if copying else Gdk.DragAction.MOVE

        def dropped(t, files, x, y):
            node, _row = self.line_at(x, y)
            light(None, None)
            fulls = [f.get_path() for f in files.get_files() if f.get_path()]
            cut = motion(t, x, y) == Gdk.DragAction.MOVE
            light(None, None)
            self.put(fulls, self.folder_for(node), cut)
            return True
        drop.connect("motion", motion)
        drop.connect("leave", lambda *_: light(None, None))
        drop.connect("drop", dropped)
        self.list.add_controller(drop)
