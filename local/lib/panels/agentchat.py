# agentchat.py — the agentmux app's conversation widgets (agentsgui.py): an agent's chat items (chat.py)
# drawn as GTK widgets, the same for every agent, in both styles (their looks are agentsgui's css: Terminal
# in the view's css, Modern in styles/modern/panels/agentsgui.css).
#
#   item_widget(item)   your prompt, an answer (Markdown), a folded thought, a tool call (folded; an edit as a
#                       diff), a divider. update_tool(widget, item) when a call gets its result.
#   AskCard(ask, on_answer)   an agent's question: a permission (Allow / Deny / In the terminal) or its own
#                       multiple-choice question (a button per option)
#   markdown(text)      Markdown as widgets: Pango-marked paragraphs, code blocks in monospace
import difflib, json, re

import gi
gi.require_version("Graphene", "1.0")
gi.require_version("Gsk", "4.0")
from gi.repository import Graphene, Gsk

from gtkkit import GLib, Gtk, Pango, box, button, label, recolor

TOOL_LINES = 40     # a tool's input / result shown at most this many lines (the rest: "… n more lines")
GLYPH = {"Patch": "\uf044", "Bash": "\uf120", "Read": "\uf15c", "Edit": "\uf044", "MultiEdit": "\uf044", "Write": "\uf0c7",
         "Grep": "\uf002", "Glob": "\uf07c", "WebFetch": "\uf0ac", "WebSearch": "\uf0ac", "Task": "\U000f06a9",
         "Agent": "\U000f06a9", "TodoWrite": "\uf0ae", "AskUserQuestion": "\uf128", "ExitPlanMode": "\uf0cb"}


# ---- Markdown ---------------------------------------------------------------------------------------
def inline(text):
    """One line of Markdown as Pango markup: `code`, **bold**, *italic*, [links](url). Code spans are put
    aside first (nothing inside them is Markdown), so bold or a link can hold one; their place is kept by
    U+E000 marks (GLib's escaping stops at a NUL)."""
    codes = []
    def aside(m):
        codes.append(f'<span font_family="JetBrainsMono Nerd Font" foreground="{recolor("#bb9af7")}">'
                     f'{GLib.markup_escape_text(m.group(1))}</span>')
        return f"\ue000{len(codes) - 1}\ue000"
    t = GLib.markup_escape_text(re.sub(r"`([^`]+)`", aside, text.replace("\ue000", "")))
    t = re.sub(r"\[([^\]]+)\]\(([a-z][\w+.-]*:[^)\s]+)\)",
               lambda m: f'<a href="{m.group(2)}">{m.group(1)}</a>', t)
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
    t = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<i>\1</i>", t)
    return re.sub("\ue000(\\d+)\ue000", lambda m: codes[int(m.group(1))], t)


def markdown(text):
    """Blocks of Markdown, each a widget: paragraphs, headings, lists and quotes as wrapped labels; fenced
    code and tables in monospace (a table's columns line up as written)."""
    blocks, para, lines, i = [], [], text.split("\n"), 0

    def flush():
        if para:
            blocks.append(md_label("\n".join(para)))
            para.clear()
    while i < len(lines):
        line = lines[i]
        fence = re.match(r"^\s*```", line)
        if fence:
            flush()
            code = []
            i += 1
            while i < len(lines) and not re.match(r"^\s*```", lines[i]):
                code.append(lines[i])
                i += 1
            blocks.append(code_block("\n".join(code)))
        elif line.lstrip().startswith("|"):
            flush()
            table = []
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                if not re.match(r"^\s*\|[\s:|-]+\|\s*$", lines[i]):   # the |---| line under the head
                    table.append(lines[i].strip())
                i += 1
            blocks.append(code_block("\n".join(table), "md-table"))
            continue
        elif not line.strip():
            flush()
        else:
            h = re.match(r"^(#{1,6})\s+(.*)", line)
            item = re.match(r"^(\s*)([-*+]|\d+[.)])\s+(.*)", line)
            if h:
                flush()
                size = {1: "x-large", 2: "large"}.get(len(h.group(1)), "medium")
                blocks.append(md_label(f'<span size="{size}" weight="bold">{inline(h.group(2))}</span>', raw=True,
                                       extra="md-heading"))
            elif item:
                bullet = "•" if item.group(2) in "-*+" else item.group(2)
                para.append("  " * (len(item.group(1)) // 2) + f"{bullet} " + item.group(3))
            elif line.startswith(">"):
                para.append(f'<span foreground="{recolor("#a9b1d6")}">▎ </span>' + line.lstrip("> "))
            else:
                para.append(line)
        i += 1
    flush()
    return blocks


def md_label(text, raw=False, extra=""):
    markup = text if raw else "\n".join(inline(x) if not x.startswith("<span") else x.split("</span>", 1)[0]
                                         + "</span>" + inline(x.split("</span>", 1)[1]) for x in text.split("\n"))
    w = label("", "md", *([extra] if extra else []), wrap=True)
    w.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
    w.set_selectable(True)
    try:
        w.set_markup(markup)
    except GLib.Error:
        w.set_text(text)
    return w


def code_block(text, cls="md-code"):
    w = label(text, "mono", wrap=True)
    w.set_wrap_mode(Pango.WrapMode.CHAR)
    w.set_selectable(True)
    return box(True, 0, w, classes=(cls,))


# ---- items ------------------------------------------------------------------------------------------
def item_widget(item):
    kind = item["kind"]
    if kind == "user":
        text = item["text"] + (f"\n[{item['images']} image{'s' * (item['images'] > 1)}]" if item.get("images") else "")
        bubble = box(True, 4, *markdown(text), classes=("chat-user",))
        row = box(False, 0, bubble, classes=("chat-row", "chat-row-user"))
        bubble.set_halign(Gtk.Align.END)
        bubble.set_hexpand(True)
        return row
    if kind == "text":
        return box(True, 6, *markdown(item["text"]), classes=("chat-row", "chat-answer"))
    if kind == "thinking":
        w = label("Thought" + ("" if item.get("text") else ""), "chat-thought")
        if item.get("text"):
            return fold(box(False, 6, label("\uf0eb", "chat-thought"), w), [md_label(item["text"])], "chat-row")
        return box(False, 6, label("\uf0eb", "chat-thought"), w, classes=("chat-row",))
    if kind == "divider":
        line = lambda: box(False, 0, classes=("chat-rule",))
        a, b = line(), line()
        a.set_hexpand(True)
        b.set_hexpand(True)
        a.set_valign(Gtk.Align.CENTER)
        b.set_valign(Gtk.Align.CENTER)
        words = label(item["text"], "chat-divider", *(("chat-divider-error",) if item.get("error") else ()), wrap=True)
        return box(False, 10, a, words, b, classes=("chat-row", "chat-row-divider"))
    if kind == "tool":
        return tool_widget(item)
    return box(False, 0)


def summary(item):
    """A tool call in a few words: its command, file, pattern or address."""
    i, name = item.get("input") or {}, item.get("name", "")
    for key in ("command", "file_path", "path", "pattern", "url", "query", "description", "prompt"):
        if isinstance(i.get(key), str) and i[key].strip():
            v = i[key].strip().split("\n")[0]
            return v.replace(GLib.get_home_dir(), "~") if key in ("file_path", "path") else v
    if name == "Patch":
        paths = [c.get("path", "").replace(GLib.get_home_dir(), "~") for c in i.get("changes") or []]
        return ", ".join(paths[:3]) + (f" +{len(paths) - 3}" if len(paths) > 3 else "")
    if name == "TodoWrite":
        return f"{len(i.get('todos') or [])} to-dos"
    return ""


def edit_diff(item):
    """An edit tool's change as diff lines [(sign, text)]: Edit / MultiEdit / Write."""
    i, name = item.get("input") or {}, item.get("name")
    if name == "Patch":   # Codex's: a unified diff per file
        out = []
        for c in i.get("changes") or []:
            out.append(("@", c.get("path", "").replace(GLib.get_home_dir(), "~")))
            for line in (c.get("diff") or "").split("\n"):
                if line.startswith(("+++", "---")):
                    continue
                out.append(("@", "…") if line.startswith("@@") else (line[:1], line[1:]) if line[:1] in "+-" else (" ", line[1:]))
        return out
    pairs = [(e.get("old_string", ""), e.get("new_string", "")) for e in i.get("edits") or []] if name == "MultiEdit" \
        else [("", i.get("content", ""))] if name == "Write" else [(i.get("old_string", ""), i.get("new_string", ""))]
    out = []
    for old, new in pairs:
        for line in list(difflib.unified_diff(old.split("\n"), new.split("\n"), lineterm="", n=2))[2:]:
            out.append((line[:1], line[1:]) if line[:1] in "+-" else ("@", "…") if line.startswith("@@") else (" ", line[1:]))
    return out


def diff_widget(lines, most=TOOL_LINES):
    shown = lines[:most]
    colour = {"+": "#9ece6a", "-": "#f7768e", "@": "#565f89", " ": "#a9b1d6"}
    markup = "\n".join(f'<span foreground="{recolor(colour[s])}">{GLib.markup_escape_text((s if s in "+-" else " ") + " " + t)}</span>'
                       for s, t in shown)
    if len(lines) > len(shown):
        markup += f'\n<span foreground="{recolor("#565f89")}">… {len(lines) - len(shown)} more lines</span>'
    w = label("", "mono", markup=False)
    w.set_markup(markup)
    w.set_selectable(True)
    w.set_wrap(True)
    w.set_wrap_mode(Pango.WrapMode.CHAR)
    return box(True, 0, w, classes=("md-code", "chat-diff"))


def clip(text, n=TOOL_LINES):
    lines = (text or "").rstrip("\n").split("\n")
    return "\n".join(lines[:n]) + (f"\n… {len(lines) - n} more lines" if len(lines) > n else "")


def tool_widget(item):
    """A tool call as one line (its icon, name, what it was given, how it went); a click opens what it was
    given and what came back. An edit shows its diff open."""
    head = box(False, 8)
    head.append(label(GLYPH.get(item["name"], "\uf0ad"), "chat-tool-icon"))
    head.append(label(item["name"], "chat-tool-name"))
    what = label(summary(item), "chat-tool-what", ellipsize=True)
    head.append(what)
    status = label("", "chat-tool-status")
    head.append(status)
    body = box(True, 6)
    w = fold(head, [body], "chat-tool", opened=False)
    w.item_status, w.item_body = status, body
    update_tool(w, item)
    if item["name"] in ("Edit", "MultiEdit", "Write", "Patch") and item.get("result") is not None and not item.get("error"):
        w.open(True)
    return w


def update_tool(w, item):
    """A tool call's widget, again for its result."""
    st = w.item_status
    for c in ("running", "failed", "ok"):
        st.remove_css_class(c)
    if item.get("result") is None:
        st.set_text("running…")
        st.add_css_class("running")
    elif item.get("error"):
        st.set_text("failed")
        st.add_css_class("failed")
    else:
        st.set_text("")
    body = w.item_body
    while body.get_first_child():
        body.remove(body.get_first_child())
    edit = item["name"] in ("Edit", "MultiEdit", "Write", "Patch")
    if edit:
        body.append(diff_widget(edit_diff(item), 16))
    else:
        text = given_text(item)
        if text:
            body.append(code_block(clip(text, 12)))
    if item.get("result") and (item.get("error") or not edit):   # an edit's "done" says nothing its diff doesn't
        body.append(code_block(clip(item["result"]), "md-code" + (" chat-error" if item.get("error") else "")))


def given_text(item):
    """What a tool was given, as you'd read it: a command whole (unless the head already shows all of it),
    plain fields as "name: value" lines, anything nested as JSON."""
    given = item.get("input") or {}
    if isinstance(given.get("command"), str):
        cmd = given["command"]
        return "" if "\n" not in cmd and len(cmd) <= 90 else cmd
    if all(isinstance(v, (str, int, float, bool)) and "\n" not in str(v) for v in given.values()):
        return "\n".join(f"{k}: {v}" for k, v in given.items())
    return json.dumps(given, indent=2, ensure_ascii=False)


def fold(head, children, cls, opened=False):
    """A head that opens and closes what's under it (a click on it)."""
    caret = label("\uf054", "chat-caret")
    row = box(False, 6, caret, head, classes=("chat-fold-head",))
    head.set_hexpand(True)
    # hidden, not a Revealer: a closed Revealer still took its child's height (a folded plan was 3000 px)
    body = box(True, 6, *children, classes=("chat-fold-body",))
    outer = box(True, 4, row, body, classes=("chat-row", cls))

    def open_(on):
        body.set_visible(on)
        caret.set_text("\uf078" if on else "\uf054")
    outer.open = open_
    click = Gtk.GestureClick()
    click.connect("released", lambda *_: open_(not body.get_visible()))
    row.add_controller(click)
    row.set_cursor_from_name("pointer")
    open_(opened)
    return outer


class Clamp(Gtk.Widget):
    """Its child at most `most` px wide, centred in whatever room it has (T3 Code's reading column): long
    lines stay readable on a wide screen. One child; Adwaita's AdwClamp without loading Adwaita."""

    def __init__(self, child, most):
        super().__init__(hexpand=True, vexpand=child.get_vexpand())
        self.child, self.most = child, most
        child.set_parent(self)
        self.set_visible(child.get_visible())   # hidden with its child (the composer on the real screen)
        child.connect("notify::visible", lambda c, _p: self.set_visible(c.get_visible()))

    def do_measure(self, orientation, for_size):
        if orientation == Gtk.Orientation.HORIZONTAL:
            low, nat, _, _ = self.child.measure(orientation, -1)
            return low, max(low, min(nat, self.most)), -1, -1
        width = min(for_size, self.most) if for_size >= 0 else -1
        low, nat, _, _ = self.child.measure(orientation, width)
        return low, nat, -1, -1

    def do_size_allocate(self, width, height, baseline):
        w = max(min(width, self.most), self.child.measure(Gtk.Orientation.HORIZONTAL, -1)[0])
        at = Graphene.Point()
        at.x, at.y = (width - w) // 2, 0
        self.child.allocate(w, height, baseline, Gsk.Transform.new().translate(at))

    def do_get_request_mode(self):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def do_dispose(self):
        if self.child:
            self.child.unparent()
            self.child = None


class Steps(Gtk.Box):
    """A run of the agent's steps between two things it said (tool calls, thoughts) as one folded line:
    "6 steps · Bash, Edit, Read", its newest step at the right while it works. A click opens them."""

    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=4, css_classes=["chat-row", "chat-steps"])
        self.count, self.names = 0, []
        self.caret, self.what, self.latest = label("\uf054", "chat-caret"), label("", "chat-steps-what"), \
            label("", "chat-tool-what", ellipsize=True)
        head = box(False, 8, self.caret, self.what, self.latest, classes=("chat-fold-head",))
        self.body = box(True, 6, classes=("chat-fold-body",))
        self.body.set_visible(False)
        self.append(head)
        self.append(self.body)
        click = Gtk.GestureClick()
        click.connect("released", lambda *_: self.open(not self.body.get_visible()))
        head.add_controller(click)
        head.set_cursor_from_name("pointer")

    def open(self, on):
        self.body.set_visible(on)
        self.caret.set_text("\uf078" if on else "\uf054")

    def add(self, item, widget):
        self.body.append(widget)
        if item["kind"] == "tool":
            self.count += 1
            if item["name"] not in self.names:
                self.names.append(item["name"])
            self.latest.set_text(summary(item))
        kinds = ", ".join(self.names[:4]) + (" …" if len(self.names) > 4 else "")
        self.what.set_text(f"{self.count} step{'s' * (self.count != 1)}" + (f" · {kinds}" if kinds else "") if self.count
                           else "Thinking")


# ---- an agent's question ----------------------------------------------------------------------------
class AskCard(Gtk.Box):
    """A permission (Allow / Deny / In the terminal) or the agent's own question (a button per option).
    on_answer(answer) with the answer for the daemon: {"allow": bool} / {"answers": {question: label}} / None."""

    def __init__(self, ask, on_answer):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=10, css_classes=["ask-card"])
        self.ask, self.on_answer = ask, on_answer
        if ask["kind"] == "question":
            self.question()
        else:
            self.permission()

    def permission(self):
        item = {"name": self.ask.get("tool", ""), "input": self.ask.get("input") or {}}
        self.append(box(False, 8, label("\uf071", "ask-icon"), label(f"Allow {item['name']}?", "ask-title")))
        if item["name"] in ("Edit", "MultiEdit", "Write", "Patch"):
            self.append(diff_widget(edit_diff(item)))
        else:
            text = summary(item) or json.dumps(item["input"], ensure_ascii=False)
            self.append(code_block(clip(text, 16)))
        self.append(box(False, 8, button("Allow", lambda: self.on_answer({"allow": True}), "primary"),
                        button("Deny", lambda: self.on_answer({"allow": False}), "flat", "danger"),
                        *self.terminal_button()))

    def terminal_button(self):
        """Answer it on the agent's own screen instead (not for an app thread: it has none)."""
        return [] if self.ask.get("terminal") is False else \
            [button("Answer in the terminal", lambda: self.on_answer(None), "flat")]

    def question(self):
        self.picked = {}
        qs = (self.ask.get("input") or {}).get("questions") or []
        for q in qs:
            self.append(box(False, 8, label("\uf128", "ask-icon"), label(q.get("question", ""), "ask-title", wrap=True)))
            opts = box(True, 6)
            for o in q.get("options") or []:
                b = Gtk.ToggleButton(css_classes=["ask-option"])
                b.set_child(box(True, 2, label(o.get("label", ""), "ask-option-label"),
                                *([label(o["description"], "ask-option-sub", wrap=True)] if o.get("description") else [])))
                b.connect("toggled", self.toggled, q, o.get("label", ""), opts)
                opts.append(b)
            self.append(opts)
        # one question, one choice: a click on it answers (no Answer button to press as well)
        self.at_once = len(qs) == 1 and not qs[0].get("multiSelect")
        self.send = button("Answer", self.answer, "primary")
        self.send.set_sensitive(False)
        self.send.set_visible(not self.at_once)
        self.append(box(False, 8, self.send, *self.terminal_button()))

    def toggled(self, b, q, choice, opts):
        text = q.get("question", "")
        chosen = set(filter(None, self.picked.get(text, "").split(", ")))
        if b.get_active():
            if not q.get("multiSelect"):   # one choice: the others let go
                child = opts.get_first_child()
                while child:
                    if child is not b and child.get_active():
                        child.set_active(False)
                    child = child.get_next_sibling()
                chosen = set()
            chosen.add(choice)
        else:
            chosen.discard(choice)
        self.picked[text] = ", ".join(sorted(chosen))
        qs = (self.ask.get("input") or {}).get("questions") or []
        ready = all(self.picked.get(q.get("question", "")) for q in qs)
        self.send.set_sensitive(ready)
        if ready and self.at_once:
            self.answer()

    def answer(self):
        self.on_answer({"answers": dict(self.picked)})
