# agentpen.py — writing in a plan as it's drawn (agentplan.py's page): a click only puts a caret there, and nothing on the
# page changes but what you write. There is no text box: the page's own labels stay, the plan's Markdown is what's
# changed, and the part you wrote in is drawn again by the same code (agentchat.markdown).
#
# leaves() reads a part as agentchat.markdown does and says, for each letter a label shows, where that letter is in the
# Markdown. The two must agree (a label that says something else is matched as well as it goes): change them together.
# Pen holds the text, the caret and what's selected (drawn by the page's Sweep), and has the keys.
import bisect, difflib, re, textwrap, unicodedata
from urllib.parse import unquote

from gtkkit import Gdk, GLib, Graphene, Gtk, Pango, recolor
import agentchat
import plans

HERE = "\u200b"   # drawn where the caret is when nothing would show the place: an empty line, a space at a line's end
LOCAL = re.compile(r"\[([^\]\n]+)\]\((file:///[^)\s]+|(?![a-zA-Z][\w+.-]*:(?!\d))(?=[^)\s]*[/.])[^)\s]+)\)")   # (as agentchat.inline)
MARKS = re.compile(r"(\s*)([-*+]|\d+[.)])(\s+)(\[[ xX]\]\s+)?")
WORDS = ("para", "item", "head")   # what flows: two of these can be joined


class Leaf:
    """One label's text. at: the place in the Markdown of each letter of s, and of its end."""

    def __init__(self, kind, s, at, plain=False):
        self.kind, self.label, self.part = kind, None, None
        self.start, self.end = at[0], at[-1]
        self.said, self.src, self.spans = (s, at[:-1], []) if plain else shown(s, at)

    def fit(self, w):
        """Its label, which may say it otherwise (Markdown that Pango couldn't read, say)."""
        self.label, said = w, w.get_text()
        if said != self.said:
            src, last = [], self.start
            same = {}
            for i, j, n in difflib.SequenceMatcher(None, self.said, said, autojunk=False).get_matching_blocks():
                same.update((j + x, self.src[i + x]) for x in range(n))
            for j in range(len(said)):
                last = same.get(j, last)
                src.append(last)
            self.said, self.src = said, src

    def place(self, k):
        """The place in the Markdown of the caret before letter k: what's written goes with the letter at its left."""
        if not self.src:
            return self.start
        if k <= 0:
            return self.src[0]
        if self.said[k - 1] == "\n" and k < len(self.src):
            return self.src[k]
        return self.src[min(k, len(self.src)) - 1] + 1

    def letter(self, place):
        return bisect.bisect_left(self.src, place)


def shown(s, at):
    """What agentchat.inline shows of a paragraph: (its words, the place of each letter, [(a mark's from, to, and the closing
    one's)])."""
    work, real, src, spans = list(s), list(s), list(at[:-1]), []   # work: what's looked in, code blanked

    def each(pattern, fn):
        """fn(match) -> [(from, to)] to leave out, from the last one on so that places stay right."""
        for m in reversed(list(re.finditer(pattern, "".join(work)))):
            for a, b in sorted(fn(m) or (), reverse=True):
                del work[a:b], real[a:b], src[a:b]

    def paired(m, n):
        a, b = m.span()
        spans.append((src[a], src[a + n - 1] + 1, src[b - n], src[b - 1] + 1))
        return [(a, a + n), (b - n, b)]

    def code(m):
        work[m.start() + 1:m.end() - 1] = "\ue001" * (len(m[0]) - 2)
        return paired(m, 1)

    def image(m):
        work[m.start():m.end()] = "\ue001" * len(m[0])
        real[m.start(1) - 1] = "\u00a0"
        return [(m.start(), m.start() + 1), (m.end() - 1, m.end())]

    def link(m, tail):
        """Its words; tail: its address as shown after them."""
        a, b = m.span(1)
        if tail is None:
            spans.append((src[m.start()], src[m.start()] + 1, src[b], src[m.end() - 1] + 1))
            return [(m.start(), a), (b, m.end())]
        said = f" ({tail})"
        work[b:m.end()], real[b:m.end()], src[b:m.end()] = list(said), list(said), [src[b]] * len(said)
        return [(m.start(), a)]

    def local(m):
        words, path = m[1], unquote(m[2].removeprefix("file://"))
        base = re.split(r"[#:]", path)[0].rsplit("/", 1)[-1]
        if words.startswith("\ue001") or words in path or base in words:
            if not words.startswith("\ue001"):
                work[m.start(1):m.end(1)] = "\ue001" * len(words)
            return link(m, None)
        return link(m, path.replace(GLib.get_home_dir(), "~", 1))
    each(r"`([^`\n]+)`", code)
    each(agentchat.MARK, image)
    each(LOCAL, local)
    each(r"\[([^\]]+)\]\(([a-zA-Z][\w+.-]*:[^)\s]+)\)", lambda m: link(m, None if re.match(r"(?:https?://|mailto:)", m[2], re.I) else m[2]))
    each(r"\*\*(.+?)\*\*", lambda m: paired(m, 2))
    each(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", lambda m: paired(m, 1))
    return "".join(real), src, spans


def leaves(s, at):
    """The texts agentchat.markdown makes of s, in its order. at: the place of each letter of s, and of its end."""
    lines, n, out, para, i = [], 0, [], [], 0
    for x in s.split("\n"):
        lines.append((x, at[n:n + len(x) + 1]))
        n += len(x) + 1

    def cut(line, a, b):
        return line[0][a:b], line[1][a:b + 1]

    def bare(line):
        x = line[0]
        a = len(x) - len(x.lstrip())
        return cut(line, a, max(a, len(x.rstrip())))

    def joined(some, ends):
        """Lines as one text. ends: where each really ends, for its line break."""
        said, where = "\n".join(x for x, _ in some), []
        for (_x, a), end in zip(some, ends):
            where += a[:-1] + [end]
        where[-1] = some[-1][1][-1]
        return said, where

    def flush():
        if para:
            out.append(Leaf("para", *joined([bare(x) for x in para], [x[1][-1] for x in para])))
            para.clear()

    def run(more):
        nonlocal i
        start = i
        while i < len(lines) and more(lines[i][0]):
            i += 1
        return lines[start:i]

    def code(some, after):
        if not some:
            leaf = Leaf("code", "", [after], True)
            leaf.none = True   # (no line of its own yet)
            return leaf
        flat = textwrap.dedent("\n".join(x for x, _ in some)).split("\n")
        return Leaf("code", *joined([cut(x, len(x[0]) - len(f), len(x[0])) for x, f in zip(some, flat)], [x[1][-1] for x in some]), True)

    def cells(line):
        line = bare(line)
        x, a = line[0], 0
        b = len(x)
        if x.startswith("|"):
            a = 1
        if b > a and re.search(r"(?<!\\)\|$", x):
            b -= 1
        found = []
        for to in [*[a + m.start() for m in re.finditer(r"(?<!\\)\|", x[a:b])], b]:
            c = cut(line, a, to)
            c = bare(c) if c[0].strip() else cut(c, min(1, len(c[0])), min(1, len(c[0])))
            keep = [k for k in range(len(c[0])) if c[0][k:k + 2] != "\\|"]
            found.append(("".join(c[0][k] for k in keep), [c[1][k] for k in keep] + [c[1][-1]]))
            a = to + 1
        return found

    while i < len(lines):
        line = lines[i]
        x = line[0]
        fence = agentchat.FENCE.match(x)
        if fence:
            flush()
            i += 1
            some = run(lambda y: not y.strip().startswith(fence[1]))
            out.append(code(some, lines[i][1][0] if i < len(lines) else at[-1]))
            i += 1
        elif x.lstrip().startswith("|"):
            flush()
            rows = run(lambda y: y.lstrip().startswith("|"))
            if len(rows) > 1 and agentchat.UNDER.match(rows[1][0]):
                body = [cells(r) for r in (rows[0], *rows[2:])]
                wide = max([len(r) for r in body] + [1])
                for r in body:
                    for n in range(wide):
                        out.append(Leaf("cell", *(r[n] if n < len(r) else ("", [r[-1][1][-1]]))))
                        out[-1].wide = wide
            else:
                out.append(Leaf("code", *joined([bare(r) for r in rows], [r[1][-1] for r in rows]), True))
        elif x.startswith(">"):
            flush()
            some = [cut(y, re.match(r"> ?", y[0]).end(), len(y[0])) for y in run(lambda y: y.startswith(">"))]
            for leaf in leaves(*joined(some, [y[1][-1] for y in some])):
                leaf.kind = "quote" if leaf.kind in WORDS else leaf.kind
                out.append(leaf)
        elif agentchat.RULE.match(x):
            flush()
            i += 1
        elif h := agentchat.HEADING.match(x):
            flush()
            out.append(Leaf("head", *cut(line, h.start(2), h.end(2))))
            i += 1
        elif agentchat.ITEM.match(x):
            flush()
            items, end = agentchat.list_items([y for y, _ in lines], i)
            at_line, found = i, []
            while at_line < end:   # (the lines list_items took, an item's first and those that go on with it)
                y = lines[at_line]
                m = agentchat.ITEM.match(y[0])
                if m and not agentchat.RULE.match(y[0]):
                    found.append([(cut(y, m.start(3), len(y[0])), y[1][-1])])
                elif y[0].strip():
                    found[-1].append((bare(y), y[1][-1]))
                at_line += 1
            for some in found:
                said, where = joined([a for a, _ in some], [b for _, b in some])
                todo = re.match(r"\[([ xX])\]\s+(.*)", said, re.S)
                if todo:
                    said, where = said[todo.start(2):], where[todo.start(2):]
                out.append(Leaf("item", said, where))
            i = end
        else:
            if x.strip():
                para.append(line)
            else:
                flush()
            i += 1
    flush()
    return out


def labels(w):
    """The labels leaves() speaks of, in the same order, the empty ones too."""
    if isinstance(w, Gtk.Label):
        return [w] if w.get_selectable() else []
    return [] if isinstance(w, Gtk.Button) else [x for c in agentchat.children_of(w) for x in labels(c)]


class Pen:
    """pane: the PlanPane (page, scroll, wrote()). start(text) with the page's Parts drawn from it; then text is what you made of it."""
    BLINK = 600   # ms

    def __init__(self, pane):
        self.pane, self.page = pane, pane.page
        self.on = False
        self.im = Gtk.IMMulticontext()
        self.im.set_use_preedit(False)   # (a letter being put together shows in the input method's own window)
        self.im.set_client_widget(pane)
        self.im.connect("commit", lambda _i, words: self.type(words))
        self.tick, self.lit, self.follow = 0, True, False
        self.laid, self.later = True, []   # the page is laid out as it's written; the keys that wait until it is
        self.page.over = self.draw

    # ---- the text --------------------------------------------------------------------------------
    def start(self, text):
        self.text, self.at, self.anchor, self.goal, self.fresh = text, 0, None, None, False
        self.gap = False   # HERE is drawn at the caret
        self.was, self.next = [], []   # undone and done again: (text, caret)
        self.kind = None   # of the last change, for one undo of a word typed
        self.parts = {p.place: p for p in self.shown_parts()}   # place -> its Part (some aren't on the page: the title)
        self.read = {}
        self.said, self.spots = self.cut()
        for n, p in self.parts.items():   # (among the changes a part is as the agent has it: yours is what you write in)
            if p.words != self.tracked(n)[0]:
                p.draw(self.tracked(n)[0])
        self.touched = False
        self.on = True

    def stop(self):
        if self.on:
            self.leave()
            self.on, self.later = False, []
            self.select(None)
            if self.tick:
                GLib.source_remove(self.tick)
                self.tick = 0
            self.im.focus_out()
            self.im.reset()

    def shown_parts(self):
        out, todo = [], list(agentchat.children_of(self.page))
        while todo:
            w = todo.pop(0)
            if hasattr(w, "drawn"):
                out += [w] * (w.place is not None)
            elif isinstance(w, Gtk.Box):
                todo = [*agentchat.children_of(w), *todo]
        return out

    def add(self, part):
        """One that's drawn only now (the parts as before, folded)."""
        if self.on:
            self.parts[part.place] = part

    def cut(self):
        """Its parts as they're drawn, HERE in them, and where each begins and ends in the text."""
        full = self.text[:self.at] + HERE + self.text[self.at:] if self.gap else self.text
        spots = plans.places(full)
        less = lambda i: i - (self.gap and i > self.at)
        return [full[a:b] for a, b in spots], [(less(a), less(b), a) for a, b in spots]

    def tracked(self, n):
        """(the part's words as drawn, the place of each letter): what can't be seen is spelt out, as when it's read."""
        a, s, out, at = self.spots[n][2], self.said[n], [], []
        for i, c in enumerate(s):
            real = a + i - (self.gap and a + i > self.at)
            for x in c if c == HERE and self.gap and a + i == self.at else agentchat.reveal(c):
                out.append(x)
                at.append(real)
        return "".join(out), at + [self.spots[n][1]]

    def leaves(self, n):
        """The texts of the part at that place, with their labels; places are the text's own."""
        part = self.parts.get(n)
        if part is None or not 0 <= n < len(self.said):
            return []
        key = self.read.get(n)
        if key is None or key[0] != (self.spots[n], self.gap and self.at, part):
            found = [x for x in zip(leaves(*self.tracked(n)), part.texts)]
            for leaf, w in found:
                leaf.fit(w)
                leaf.part = n
            self.read[n] = key = (self.spots[n], self.gap and self.at, part), [leaf for leaf, _ in found]
        return key[1]

    def find(self, place):
        """(the text the caret is in there, before which of its letters), None on a page with nothing to write in."""
        order = sorted(self.parts)
        n = max(0, bisect.bisect_right([self.spots[p][0] for p in order], place) - 1)
        for p in [*reversed(order[:n + 1]), *order[n + 1:]]:
            some = self.leaves(p)
            if some:
                leaf = next((x for x in reversed(some) if x.start <= place), some[0])
                return leaf, leaf.letter(place)
        return None

    def beside(self, leaf, by):
        """The text before (-1) or after (1) that one."""
        some = self.leaves(leaf.part)
        i = some.index(leaf) + by
        if 0 <= i < len(some):
            return some[i]
        order = sorted(self.parts)
        i = order.index(leaf.part) + by
        while 0 <= i < len(order):
            some = self.leaves(order[i])
            if some:
                return some[0 if by > 0 else -1]
            i += by
        return None

    def change(self, a, b, new, at=None, kind=None):
        """text[a:b] becomes new, the caret at `at` (the end of new). kind: changes of one kind in a row are undone as one."""
        if not kind or kind != self.kind or not self.was:
            self.was.append((self.text, self.at))
            del self.was[:-300]
        self.next, self.kind = [], kind
        self.text = self.text[:a] + new + self.text[b:]
        self.at, self.anchor, self.goal = a + len(new) if at is None else at, None, None
        self.changed()

    def changed(self):
        left, right = self.text[self.at - 1:self.at], self.text[self.at:self.at + 1]
        self.gap = (left in ("", " ", "\t", "\n", "|") and right in ("", " ", "\t", "\n", "|")) or left == right and left in ("*", "`")
        self.redraw()
        self.select(None)
        self.seen()
        self.pane.wrote()

    def redraw(self):
        """Only the parts that changed are drawn again; one more or less moves the rest."""
        was, (now, spots) = self.said, self.cut()
        a = b = 0
        while a < min(len(was), len(now)) and was[a] == now[a]:
            a += 1
        while b < min(len(was), len(now)) - a and was[-1 - b] == now[-1 - b]:
            b += 1
        self.said, self.spots, more = now, spots, len(now) - len(was)
        self.read = {}
        if a == len(was) == len(now):
            return
        self.touched, self.laid = True, False
        if self.active() and not self.pane.is_focus():   # (a label the pointer selected in has the keys, and may go now)
            self.pane.grab_focus()
        end, parts = len(was) - b, {}
        for n, p in self.parts.items():
            if n < a:
                parts[n] = p
            elif n >= end:
                parts[n + more] = p
            elif n < len(now) - b:
                parts[n] = p
                p.place = n
            else:
                p.get_parent().remove(p)
        for n, p in parts.items():
            p.place = n
        self.parts = parts
        for n in range(a, len(now) - b):
            words = self.tracked(n)[0]
            if n < end:
                if n in parts:
                    parts[n].draw(words)
                continue
            near = parts.get(n - 1) or parts.get(n + 1)
            if near is None:
                continue
            p = parts[n] = self.pane.new_part(words, n)
            holder = near.get_parent()
            holder.insert_child_after(p, near if n - 1 in parts else near.get_prev_sibling())

    def leave(self):
        """The caret goes elsewhere: an empty line it was on, a mark with nothing after it, aren't kept. How the places after it moved: fn."""
        same = lambda i: i
        if not self.gap:
            return same
        text, at = self.text, self.at
        a, b = text.rfind("\n", 0, at) + 1, (text.find("\n", at) if "\n" in text[at:] else len(text))
        line = text[a:b]
        if line.strip() and not re.fullmatch(r"\s*(?:([-*+]|\d+[.)])(\s+\[[ xX]\])?|#{1,6}|>)\s*", line):
            a = b = at
            while a and text[a - 1:a] == text[b:b + 1] and text[b:b + 1] in ("*", "`"):   # (a mark with nothing in it)
                a, b = a - 1, b + 1
        elif line.strip():
            a, b = (a, b + 1) if b < len(text) else (max(0, a - 1), b)
        else:
            while a > 1 and text[a - 2:a] == "\n\n":
                a -= 1
            while text[b:b + 1] == "\n" and text[b + 1:b + 2] == "\n":
                b += 1
        cut = b - a
        self.gap = False
        self.text = text[:a] + text[b:]
        self.at = min(at, a)
        self.redraw()
        if cut:
            self.pane.wrote()
        return lambda i: i if i <= a else max(a, i - cut)

    def clean(self):
        """The text as it's kept, while you're still at it."""
        if not self.gap:
            return self.text
        a, b = self.text.rfind("\n", 0, self.at) + 1, (self.text + "\n").find("\n", self.at)
        if re.fullmatch(r"\s*(?:([-*+]|\d+[.)])(\s+\[[ xX]\])?|#{1,6}|>)\s*", self.text[a:b]):
            return self.text[:a] + self.text[b + 1:]
        return self.text

    def back(self, one, other):
        if not one:
            return
        other.append((self.text, self.at))
        self.text, self.at = one.pop()
        self.anchor = self.goal = self.kind = None
        self.changed()

    # ---- the caret and what's selected -----------------------------------------------------------
    def go(self, place, select=False, goal=None, still=False):
        """The caret there; select: from where it was. still: the page doesn't follow (a click: you see the place)."""
        had = self.anchor if self.anchor is not None else self.at
        moved = self.leave()
        self.at, self.goal, self.kind, self.fresh = moved(place), goal, None, False
        if not select:
            self.anchor = None
        else:
            self.anchor = moved(had)
        self.select(self.anchor)
        self.seen()
        self.follow = not still

    def seen(self):
        """It shows at once, and the page follows it."""
        self.follow = self.lit = True
        self.blink()
        self.page.queue_draw()

    def select(self, anchor):
        self.anchor = anchor
        for w in (x for p in self.parts.values() for x in p.texts):
            if w.get_selection_bounds()[0]:
                w.select_region(0, 0)
        self.page.sweep.clear()
        if anchor is not None and anchor != self.at:
            a, b = sorted((anchor, self.at))
            self.page.sweep.parts = [(leaf.label, len(leaf.said[:i].encode()), len(leaf.said[:j].encode())) for leaf, i, j in self.between(a, b)]
        self.page.queue_draw()

    def between(self, a, b):
        """[(text, from, to)] of what lies between two places."""
        (one, i), (two, j) = self.find(a), self.find(b)
        out, leaf = [], one
        while leaf:
            out.append((leaf, i if leaf is one else 0, j if leaf is two else len(leaf.said)))
            if leaf is two:
                break
            leaf = self.beside(leaf, 1)
        return out

    def kept(self):
        """The pointer begins to select: what the keys had selected isn't any more."""
        if self.on:
            self.anchor = None

    def taken(self):
        """What's selected, by the keys or the pointer: (from, to), or None."""
        if self.anchor is not None:
            return tuple(sorted((self.anchor, self.at))) if self.anchor != self.at else None
        some = [(w, a, b) for w, a, b in self.page.sweep.parts if a != b]
        if not some:
            for p in self.parts.values():
                for w in p.texts:
                    on, a, b = w.get_selection_bounds()
                    if on:
                        text = w.get_text()
                        some = [(w, len(text[:a].encode()), len(text[:b].encode()))]
        if not some:
            return None
        every = {leaf.label: leaf for n in self.parts for leaf in self.leaves(n)}
        some = [(every[w], a, b) for w, a, b in some if w in every]
        if not some:
            return None
        k = lambda leaf, byte: len(leaf.said.encode()[:byte].decode(errors="ignore"))
        (one, a, _), (two, _, b) = some[0], some[-1]
        a = k(one, a)
        return one.src[a] if a < len(one.src) else one.place(a), two.place(k(two, b))

    def words(self):
        """What's selected, to copy."""
        some = self.taken()
        if some and not self.page.sweep.parts:
            self.at, self.anchor = some[1], some[0]
            self.select(self.anchor)
        return self.page.sweep.text() if some else ""

    # ---- where things are on the page ------------------------------------------------------------
    def corner(self, w):
        ok, at = w.compute_point(self.page, Graphene.Point())
        left, top = w.get_layout_offsets()
        return (at.x + left, at.y + top) if ok else (left, top)

    def rect(self, leaf, k):
        """(x, top, height) of the caret there, as tall as the letters and not as the line."""
        w, layout = leaf.label, leaf.label.get_layout()
        x0, y0 = self.corner(w)
        n = len(leaf.said[:k].encode())
        strong, _weak = layout.get_cursor_pos(n)
        font = w.get_pango_context().get_font_description()
        size = font.get_size() / Pango.SCALE * (1 if font.get_size_is_absolute() else 96 / 72)
        it = layout.get_iter()
        while not (it.get_line_readonly().start_index <= n <= it.get_line_readonly().start_index + it.get_line_readonly().length
                   and it.get_line_extents()[1].y <= strong.y < it.get_line_extents()[1].y + it.get_line_extents()[1].height) and it.next_line():
            pass
        base = it.get_baseline() / Pango.SCALE
        return x0 + strong.x / Pango.SCALE, y0 + base - size * 1.02, size * 1.35

    def bounds(self, w):
        return self.page.sweep.bounds(w)

    def hit(self, x, y):
        """The place nearest to that point of the page, None without any."""
        far = lambda w: (lambda b: (max(b[1] - y, 0, y - b[3]), max(b[0] - x, 0, x - b[2])))(self.bounds(w))
        for n in sorted((n for n in self.parts if self.parts[n].get_mapped()), key=lambda n: far(self.parts[n]))[:4]:
            some = self.leaves(n)
            if some:
                leaf = min(some, key=lambda leaf: far(leaf.label))
                return leaf.place(self.letter(leaf, x, y))
        return None

    def letter(self, leaf, x, y):
        layout = leaf.label.get_layout()
        x0, y0 = self.corner(leaf.label)
        high = layout.get_pixel_size()[1]
        _in, i, after = layout.xy_to_index(int((x - x0) * Pango.SCALE), int(max(0, min(y - y0, high - 1)) * Pango.SCALE))
        return len(leaf.said.encode()[:i].decode(errors="ignore")) + after

    def line(self, by):
        """The place a line up or down, at the same height across; past the last text its end."""
        leaf, k = self.find(self.at)
        x, y, high = self.rect(leaf, k)
        goal = x if self.goal is None else self.goal
        layout = leaf.label.get_layout()
        x0, y0 = self.corner(leaf.label)
        tops, it = [], layout.get_iter()
        while True:
            log = it.get_line_extents()[1]
            tops.append((y0 + log.y / Pango.SCALE, y0 + (log.y + log.height) / Pango.SCALE))
            if not it.next_line():
                break
        mid = y + high / 2
        n = next((i for i, (a, b) in enumerate(tops) if a <= mid < b), 0) + by
        if 0 <= n < len(tops):
            return leaf.place(self.letter(leaf, goal, sum(tops[n]) / 2)), goal
        edge = self.bounds(leaf.label)
        near, other = [], self.beside(leaf, by)
        while other and len(near) < 40:   # (a table's row is several side by side)
            b = self.bounds(other.label)
            if (b[1] >= edge[3] - 3) if by > 0 else (b[3] <= edge[1] + 3):
                if near and ((b[1] > near[0][1][3] - 3) if by > 0 else (b[3] < near[0][1][1] + 3)):
                    break
                near.append((other, b))
            other = self.beside(other, by)
        if not near:
            return leaf.place(len(leaf.said) if by > 0 else 0), goal
        other, b = min(near, key=lambda n: max(n[1][0] - goal, 0, goal - n[1][2]))
        return other.place(self.letter(other, goal, b[1] if by > 0 and other.kind != "cell" else b[3] if by < 0 else b[1])), goal

    def beyond(self, by, word=False):
        """The place a letter (or a word) to the left or right."""
        leaf, k = self.find(self.at)
        s = leaf.said
        if not 0 <= k + by <= len(s) or s[k:].strip(HERE) == "" and by > 0:
            other = self.beside(leaf, by)
            return self.at if other is None else other.place(0 if by > 0 else len(other.said))
        if word:
            if by > 0:
                return leaf.place(k + re.match(r"\W*\w*", s[k:]).end())
            return leaf.place(k - re.match(r"\W*\w*", s[:k][::-1]).end())
        k += by
        while 0 < k < len(s) and unicodedata.category(s[k])[0] == "M":   # (a sign that's part of the letter before it)
            k += by
        return leaf.place(k)

    def ends(self, by):
        """The place where the line on the screen begins or ends."""
        leaf, k = self.find(self.at)
        _x, y, high = self.rect(leaf, k)
        b = self.bounds(leaf.label)
        return leaf.place(self.letter(leaf, b[2] + 9 if by > 0 else b[0] - 9, y + high / 2))

    # ---- drawing ---------------------------------------------------------------------------------
    def active(self):
        """The keys are the plan's: not a comment's, a button's or another box's."""
        root = self.pane.get_root()
        now = root.get_focus() if self.on and root else None
        return bool(now) and (now is self.pane or now is self.page or isinstance(now, Gtk.Label) and now.is_ancestor(self.page))

    def blink(self):
        if self.tick:
            GLib.source_remove(self.tick)
        left = [16]   # (it stops after ten seconds, lit, as GTK's own)

        def turn():
            left[0] -= 1
            self.lit = not self.lit or not left[0]
            self.page.queue_draw()
            if left[0] and self.on and self.page.get_mapped():
                return True
            self.tick = 0
            return False
        self.tick = GLib.timeout_add(self.BLINK, turn) if Gtk.Settings.get_default().props.gtk_cursor_blink else 0

    def draw(self, snap):
        self.laid = True
        if self.later:
            GLib.idle_add(self.catch_up, priority=GLib.PRIORITY_HIGH_IDLE)
        spot = self.find(self.at) if self.on else None
        if not spot:
            return
        x, y, high = self.rect(*spot)
        if self.follow:
            self.follow = False
            GLib.idle_add(self.show, x, y, high, spot[0])
        if self.lit and self.active() and not self.taken():
            tint = Gdk.RGBA()
            tint.parse(recolor("#c0caf5"))
            snap.append_color(tint, Graphene.Rect().init(round(x), round(y), 1.5, round(high)))
        where = Gdk.Rectangle()
        ok, at = self.page.compute_point(self.pane, Graphene.Point().init(x, y))
        if ok:
            where.x, where.y, where.width, where.height = int(at.x), int(at.y), 1, int(high)
            self.im.set_cursor_location(where)

    def catch_up(self):
        """The keys pressed before the page was laid out, in their order."""
        while self.later and self.laid and self.on:
            fn, args = self.later.pop(0)
            fn(*args, True)
        return False

    def show(self, x, y, high, leaf):
        """The page scrolls no more than the caret needs, and a table too wide for it as well."""
        adj = self.page.adj
        adj.clamp_page(y - 12, y + high + 12)
        grid = leaf.label.get_parent()
        if isinstance(grid, agentchat.Table):
            left = x - self.bounds(grid)[0] + grid.adj.get_value()
            grid.adj.clamp_page(left - 12, left + 12)
        return False

    # ---- writing ---------------------------------------------------------------------------------
    def type(self, words, now=False):
        """What's typed or pasted. now: nothing waits before it."""
        if self.later and not now:
            return self.later.append((self.type, (words,)))
        words = words.replace("\r\n", "\n").replace("\r", "\n").replace(HERE, "")
        if self.taken():
            self.cut_out(*self.taken())
        spot = self.find(self.at)
        if not words or not spot:
            return
        leaf, a = spot[0], self.at
        if leaf.kind == "cell":
            words = re.sub(r"(?<!\\)\|", r"\\|", " ".join(words.split("\n")) if "\n" in words else words)
        elif leaf.kind == "quote":
            words = words.replace("\n", "\n> ")
        elif leaf.kind != "code" and "\n" in words:
            words = plans.flow(words.strip("\n"))
        if leaf.kind == "code" and getattr(leaf, "none", False):
            return self.change(a, a, words + "\n", a + len(words))
        if words[0] in " .,;:!?)" and len(words) == 1:   # (the end of `code` or **bold** is behind you, unless you're writing it)
            for _o1, _o2, c1, c2 in sorted(leaf.spans, key=lambda s: -s[0]):
                if a == c1 and (not self.fresh or words == " " and self.text[c1:c2] == "`"):
                    a = c2
        self.fresh = a == self.at
        one = len(words) == 1
        fresh = self.fresh
        if one and words.isspace():
            self.kind = None   # (an undo takes a word)
        self.change(a, a, words, kind="type" if one else None)
        self.fresh = fresh

    def without(self, a, b, spans):
        """text[a:b] taken out: (from, to, what stays of it). Marks stay in pairs, and go with the last of what was in them."""
        lo, hi, keep = a, b, []
        for o1, o2, c1, c2 in spans:
            if a <= o2 and b >= c1:
                lo, hi = min(lo, o1), max(hi, c2)
        for o1, o2, c1, c2 in spans:
            if not (lo <= o1 and c2 <= hi):
                keep += [(x, y) for x, y in ((o1, o2), (c1, c2)) if a <= x and y <= b]
        return lo, hi, "".join(self.text[x:y] for x, y in sorted(keep))

    def cut_out(self, a, b, kind=None):
        """What's between the two is gone."""
        some = self.between(a, b)
        first, last = some[0][0], some[-1][0]
        spans = [s for leaf, _i, _j in some for s in leaf.spans]
        if first is last or first.kind in WORDS and last.kind in WORDS:
            lo, hi, new = self.without(a, b, spans)
            return self.change(lo, hi, new, lo, kind)
        # a table or code at an end: its cells stay, emptied; what's selected whole goes
        text, whole = self.text, {}
        for leaf, i, j in some:
            whole.setdefault(leaf.part, []).append((leaf, i, j))
        for n in sorted(whole, reverse=True):
            if len(whole[n]) == len(self.leaves(n)) and all(i == 0 and j == len(leaf.said) for leaf, i, j in whole[n]):
                text = text[:self.spots[n][0]] + text[self.spots[n][1]:]
                continue
            for leaf, i, j in reversed(whole[n]):
                if i < j:
                    lo, hi, new = self.without(leaf.src[i], leaf.place(j), leaf.spans)
                    text = text[:lo] + new + text[hi:]
        self.change(0, len(self.text), text, min(a, len(text)))

    def erase(self, by, word=False):
        """Backspace (-1) and Delete (1)."""
        if self.taken():
            return self.cut_out(*self.taken())
        spot = self.find(self.at)
        if not spot:
            return
        leaf, k = spot
        s = leaf.said.replace(HERE, "") if self.gap else leaf.said
        if 0 <= k + by <= len(s):
            n = k + by if not word else k - re.match(r"\W*\w*", s[:k][::-1]).end() if by < 0 else k + re.match(r"\W*\w*", s[k:]).end()
            if by > 0 and not word:   # (whole letters forwards, sign by sign back, as everywhere)
                while n < len(s) and unicodedata.category(s[n])[0] == "M":
                    n += 1
            i, j = min(k, n), max(k, n)
            lo, hi, new = self.without(leaf.src[i], leaf.src[j - 1] + 1, leaf.spans)
            if leaf.src[i] and leaf.kind == "cell" and self.text[leaf.src[i] - 1:leaf.src[i] + 1] == "\\|":
                lo -= 1
            return self.change(lo, hi, new, lo, "erase")
        other = self.beside(leaf, by)
        if leaf.kind == "code" and not s and by < 0:   # an empty block of code goes whole
            a, b = self.spots[leaf.part][:2]
            return self.change(a, b, "") if len(self.leaves(leaf.part)) == 1 else None
        if other is None:
            return
        one, two = (other, leaf) if by < 0 else (leaf, other)
        line = self.text[self.text.rfind("\n", 0, leaf.start) + 1:leaf.start]
        if by < 0 and leaf.kind == "item" and line[:1].isspace():
            return self.shift(True)
        if one.kind in WORDS and two.kind in WORDS:
            a = one.end + (self.text[one.end:one.end + 1] == " ")   # (the space between two words)
            self.change(a, two.start, "", a)
        elif by < 0 and not s and leaf.kind in WORDS:
            self.go(other.place(len(other.said)))   # (the empty line isn't kept)

    def new_line(self, soft=False):
        if self.taken():
            self.cut_out(*self.taken())
        spot = self.find(self.at)
        if not spot:
            return
        leaf, k = spot
        a, text = self.at, self.text
        s = leaf.said.replace(HERE, "")
        start = text.rfind("\n", 0, leaf.start) + 1
        if leaf.kind == "code":
            line = text[text.rfind("\n", 0, a) + 1:a]
            return self.change(a, a, "\n" + line[:len(line) - len(line.lstrip())])
        if leaf.kind == "cell":
            return self.cell(down=True)
        if leaf.kind == "quote":
            if s.strip():
                return self.change(a, a, "\n> ")
            b = (text + "\n").find("\n", a)
            return self.change(start, b, "\n\n" if text[b + 1:b + 2] not in ("", "\n") else "\n", start + 1)
        open_ = [t for t in leaf.spans if t[1] <= a <= t[2]]
        inside = sorted((t for t in open_ if t[1] < a < t[2]), key=lambda t: t[0])
        for t in open_:   # (at an end of a mark: outside it)
            if t not in inside:
                a = max(a, t[3]) if a == t[2] else min(a, t[0])
        shut, again = "".join(text[t[2]:t[3]] for t in reversed(inside)), "".join(text[t[0]:t[1]] for t in inside)
        m = MARKS.match(text, start) if leaf.kind == "item" else None
        if soft:
            return self.change(a, a, shut + "  \n" + (" " * (m.end(3) - start) if m else "") + again)
        if m and not s.strip():   # an empty item: out a level, then out of the list
            if m[1]:
                return self.shift(True)
            b = (text + "\n").find("\n", a)
            return self.change(start, b, "\n" + "\n" * (text[b + 1:b + 2] not in ("", "\n")), start + 1)
        if m:
            n = re.match(r"\d+", m[2])
            new = f"{shut}\n{m[1]}{int(n[0]) + 1 if n else ''}{m[2][-1]}{m[3]}{'[ ] ' if m[4] else ''}"
            tail = text[a:]
            skip = len(tail) - len(tail.lstrip(" "))
            rest = self.numbered(again + tail[skip:], m[1], int(n[0]) + 1) if n else again + tail[skip:]
            return self.change(a, len(text), new + rest, a + len(new) + len(again))
        end, after = leaf.end, ""
        if text[end:end + 1] == "\n" and text[end + 1:end + 2] not in ("", "\n"):
            after = "\n"   # (what follows right under it stays by itself)
        self.change(a, end, f"{shut}\n\n{again}{text[a:end].lstrip(' ')}{after}", a + len(shut) + 2 + len(again))

    @staticmethod
    def numbered(text, indent, n):
        """The steps after a new one, each a number further. text begins in the new step n."""
        lines = text.split("\n")
        for i in range(1, len(lines)):
            x = lines[i]
            m = re.match(r"(\s*)(\d+)([.)]\s)", x)
            deep = len(x) - len(x.lstrip())
            if m and m[1] == indent:
                n += 1
                lines[i] = f"{indent}{n}{x[m.end(2):]}"
            elif x.strip() and deep <= len(indent):
                break
        return "\n".join(lines)

    def shift(self, back=False):
        """An item a level in, or out again, with what's under it."""
        leaf, _k = self.find(self.at)
        if leaf.kind != "item":
            return False
        text = self.text
        start = text.rfind("\n", 0, leaf.start) + 1
        deep = len(re.match(r"[ \t]*", text[start:])[0])
        above = self.beside(leaf, -1)
        if back and not deep or not back and not (above and above.kind == "item"):
            return True
        if back or above:   # to the level of the one it's put under, or of that one's parent
            lines = text[:start].split("\n")[:-1]
            levels = [(len(m[1]), len(m[1]) + len(m[2]) + 1) for m in map(MARKS.match, lines[-60:]) if m]
            if back:
                to = next((d for d, _ in reversed(levels) if d < deep), 0)
            else:
                d, inner = next(((d, w) for d, w in reversed(levels) if d <= deep), (0, 2))
                if d < deep:   # (it's the first under its parent already)
                    return True
                to = inner
        end = start
        while True:   # its own lines and its children's
            nl = text.find("\n", end)
            end = len(text) if nl < 0 else nl + 1
            x = text[end:].split("\n", 1)[0]
            if nl < 0 or not x.strip() or len(x) - len(x.lstrip()) <= deep:
                break
        some = text[start:end].split("\n")
        moved = "\n".join(" " * max(0, len(x) - len(x.lstrip()) + to - deep) + x.lstrip() if x.strip() else x for x in some)
        self.change(start, end, moved, max(start + to, self.at + to - deep))
        return True

    def cell(self, by=1, down=False):
        """Tab and Enter in a table: the next cell, or the one below; after the last a new row."""
        leaf, _k = self.find(self.at)
        if leaf.kind != "cell":
            return False
        some = self.leaves(leaf.part)
        i = some.index(leaf)
        to = i + (leaf.wide if down else by)
        if to < 0:
            return True
        if to < len(some) and some[to].kind == "cell":
            self.go(some[to].place(len(some[to].said)))
            return True
        b = (self.text + "\n").find("\n", leaf.end)
        self.change(b, b, "\n|" + "  |" * leaf.wide, b + 3 + 3 * (i % leaf.wide if down else 0))
        return True

    def style(self, mark):
        """What's selected in **bold** or *italic*, or as before; nothing selected: what you write next."""
        some = self.taken()
        if not some:
            leaf, _k = self.find(self.at)
            if leaf.kind != "code":
                self.change(self.at, self.at, mark * 2, self.at + len(mark))
                self.fresh = True
            return
        for leaf, i, j in reversed(self.between(*some)):
            if leaf.kind == "code" or i >= j:
                continue
            a, b = leaf.src[i], leaf.src[j - 1] + 1
            on = next((s for s in leaf.spans if s[1] <= a and b <= s[2] and self.text[s[0]:s[1]] == mark), None)
            if on:   # (the whole of it: which part of a bold sentence isn't, few would say)
                self.change(on[0], on[3], self.text[on[1]:on[2]])
                continue
            for s in leaf.spans:   # (round a mark it covers, not through it)
                if a >= s[1] and b <= s[2] and (a, b) == (s[1], s[2]):
                    a, b = s[0], s[3]
                elif a == s[1] and b > s[2]:
                    a = s[0]
                elif b == s[2] and a < s[1]:
                    b = s[3]
            self.change(a, b, mark + self.text[a:b] + mark)

    # ---- the keys --------------------------------------------------------------------------------
    MOVES = {getattr(Gdk, f"KEY_{k}") for k in ("Up", "Down", "Page_Up", "Page_Down", "Home", "End")}   # by what's where on the page

    def key(self, keyval, state, now=False):
        """A key that isn't a letter. True: it was the plan's."""
        ctrl, shift = bool(state & Gdk.ModifierType.CONTROL_MASK), bool(state & Gdk.ModifierType.SHIFT_MASK)
        if state & (Gdk.ModifierType.ALT_MASK | Gdk.ModifierType.SUPER_MASK) or not self.find(self.at):
            return False
        k = {Gdk.KEY_KP_Enter: Gdk.KEY_Return, Gdk.KEY_ISO_Left_Tab: Gdk.KEY_Tab}.get(keyval, keyval)
        if not now and (self.later or k in self.MOVES and not self.laid):
            self.later.append((self.key, (keyval, state)))
            return True
        some = self.taken()
        if k in (Gdk.KEY_Left, Gdk.KEY_Right):
            by = 1 if k == Gdk.KEY_Right else -1
            self.take_over(some, by)
            self.go(some[by > 0] if some and not shift else self.beyond(by, ctrl), shift)
        elif k in (Gdk.KEY_Up, Gdk.KEY_Down) and not ctrl:
            by = 1 if k == Gdk.KEY_Down else -1
            self.take_over(some, by)
            place, goal = self.line(by)
            self.go(place, shift, goal)
        elif k in (Gdk.KEY_Page_Up, Gdk.KEY_Page_Down):
            by = 1 if k == Gdk.KEY_Page_Down else -1
            self.take_over(some, by)
            x, y, _h = self.rect(*self.find(self.at))
            goal = x if self.goal is None else self.goal
            place = self.hit(goal, y + by * self.page.adj.get_page_size() * .9)
            self.go(self.at if place is None else place, shift, goal)
        elif k in (Gdk.KEY_Home, Gdk.KEY_End):
            by = 1 if k == Gdk.KEY_End else -1
            self.take_over(some, by)
            every = [n for n in sorted(self.parts) if self.leaves(n)]
            last = self.leaves(every[-1])[-1]
            self.go(self.ends(by) if not ctrl else last.place(len(last.said)) if by > 0 else self.leaves(every[0])[0].place(0), shift)
        elif k == Gdk.KEY_BackSpace:
            self.erase(-1, ctrl)
        elif k == Gdk.KEY_Delete and not shift:
            self.erase(1, ctrl)
        elif k == Gdk.KEY_Return and not ctrl:
            self.new_line(shift)
        elif k == Gdk.KEY_Tab and not ctrl:
            self.cell(-1 if shift else 1) or self.shift(shift)
        elif ctrl:
            return self.with_ctrl(Gdk.keyval_to_lower(k), shift, some)
        else:
            return False
        return True

    def take_over(self, some, by):
        """What the pointer selected, as if the keys had: Shift goes on from its far end."""
        if some and self.anchor is None:
            self.leave()
            self.anchor, self.at = some if by > 0 else some[::-1]

    def with_ctrl(self, k, shift, some):
        clip = self.page.get_clipboard()
        if k == Gdk.KEY_a:
            every = [leaf for n in sorted(self.parts) for leaf in self.leaves(n)]
            self.leave()
            self.anchor = every[0].place(0)
            self.go(every[-1].place(len(every[-1].said)), True)
        elif k in (Gdk.KEY_c, Gdk.KEY_x, Gdk.KEY_Insert):
            if some:
                clip.set(self.words())
                if k == Gdk.KEY_x:
                    self.cut_out(*some)
        elif k == Gdk.KEY_v:
            def got(c, r):
                try:
                    words = c.read_text_finish(r)
                except GLib.Error:   # (a picture, say)
                    return
                if words and self.on:
                    self.type(words)
            clip.read_text_async(None, got)
        elif k == Gdk.KEY_z and not shift:
            self.back(self.was, self.next)
        elif k in (Gdk.KEY_y, Gdk.KEY_z):
            self.back(self.next, self.was)
        elif k in (Gdk.KEY_b, Gdk.KEY_i):
            self.style("**" if k == Gdk.KEY_b else "*")
        else:
            return False
        return True
