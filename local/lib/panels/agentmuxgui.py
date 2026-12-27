#!/usr/bin/env panel
# agentmuxgui.py — agentmux's settings (GTK 4, laid out like System Settings, Super + I). Ctrl+Alt+S in
# agentmux (`agentmux settings`) opens it; running it again closes it. Every shortcut (remappable: click
# it, press the new keys) and every option, saved in config/agentmux/settings.json (lib.SETTINGS) and
# applied at once: `agentmux apply-keys` rebinds the keys, the status bar and the help line follow.
#
#   type  search     ↑↓  sections     Esc  cancel the key being recorded / clear / close
import copy, os, subprocess, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "agentmux"))
from gtkkit import note, hushed, Stays, Gdk, GLib, Gtk, View, box, button, label, rule_heading, run, scrolled, setting_row, switch
from gtkkit import themelib
import uiframe, uikit
import keys
import lib

HERE = os.path.dirname(os.path.abspath(__file__))
MODERN = True   # one layout in every style
AGENTMUX = lib.BIN   # the live launcher, or a sandbox's (lib.NS)
DEFAULT_KEYS = {a: k for a, _, _, k in lib.ACTIONS}
DEFAULT_OPTS = {o: d for o, _, _, d in lib.OPTIONS}
# the shortcuts page, in groups: (heading, action ids)
GROUPS = [
    ("Focus", ["focus-projects", "focus-threads", "focus-thread", "focus-terminals", "focus-next"]),
    ("Threads & projects", ["new-thread", "next-thread", "previous-thread", "move-up", "move-down", "close-thread", "open-project"]),
    ("Terminals", ["new-terminal", "split-terminal", "next-terminal", "previous-terminal", "close-terminal"]),
    ("Columns", ["toggle-projects", "toggle-threads", "toggle-terminals", "maximize", "resize-left", "resize-right"]),
    ("agentmux", ["settings", "reload", "help"]),
]
EXPLAIN = {   # the dim line under a shortcut
    "focus-terminals": "Opens the column first if it's closed (the same for Projects and Threads)",
    "focus-next": "Left to right: Projects, Threads, the thread, the terminals, round again",
    "next-thread": "The project's threads in the Threads list's order; with Projects focused, the projects. "
                   "Ctrl+1 … Ctrl+9 jump to one (Projects page)",
    "close-thread": "The selected project or thread in a sidebar, else the shown thread; asks under its row first",
    "new-terminal": "Full height, listed at the right of the column, like VS Code's terminals",
    "split-terminal": "The shown terminal in two, stacked; each half is its own row in the list",
    "close-terminal": "The focused shell (one half of a split, else the terminal); the last one closes the column",
    "toggle-terminals": "Hiding the column keeps its shells running",
    "maximize": "Projects, Threads, the thread or the terminals (with their list) take the whole width; the focus keys go back first",
    "reload": "Configs read again, every pane restarted; agents and shells keep running",
    "help": "The list in the status bar",
}
LABEL = {a: label_ for a, label_, _, _ in lib.ACTIONS}
MODIFIER_KEYS = {"Control_L", "Control_R", "Alt_L", "Alt_R", "Shift_L", "Shift_R", "Super_L", "Super_R",
                 "Meta_L", "Meta_R", "ISO_Level3_Shift", "Hyper_L", "Hyper_R", "Caps_Lock"}
GDK_NAMES = {"Return": "enter", "KP_Enter": "enter", "BackSpace": "backspace", "Delete": "delete",
             "Insert": "insert", "Page_Up": "pageup", "Page_Down": "pagedown", "Home": "home", "End": "end",
             "Left": "left", "Right": "right", "Up": "up", "Down": "down", "Tab": "tab", "ISO_Left_Tab": "tab",
             "space": "space"}


def pressed_key(keyval, state):
    """A key press as agentmux's "ctrl+alt+k" text, or (None, why not)."""
    name = Gdk.keyval_name(keyval) or ""
    if state & Gdk.ModifierType.SUPER_MASK:
        return None, "Super shortcuts belong to Hyprland; use Ctrl / Alt"
    ctrl, alt = state & Gdk.ModifierType.CONTROL_MASK, state & Gdk.ModifierType.ALT_MASK
    shift = state & Gdk.ModifierType.SHIFT_MASK
    if name in GDK_NAMES:
        key = GDK_NAMES[name]
    elif name.startswith("F") and name[1:].isdigit():
        key = name.lower()
    else:
        ch = chr(Gdk.keyval_to_unicode(Gdk.keyval_to_lower(keyval)) or 0)
        if not ch.isprintable() or ch in "\0 ":
            return None, f"{name or 'That key'} can't be a shortcut"
        if not ch.isalpha():
            shift = False   # "?" is already the shifted key
        key = ch
    fkey = key.startswith("f") and key[1:].isdigit()
    if not alt and not fkey and not (ctrl and len(key) > 1):
        return None, "Add Alt: Ctrl + a letter (and plain keys) are the shell's and the agents' own"
    if ctrl and shift and len(key) == 1:
        return None, "Ctrl + Shift + a letter doesn't reach tmux; try Ctrl + Alt or Alt + Shift"
    mods = [m for m, on in (("ctrl", ctrl), ("alt", alt), ("shift", shift)) if on]
    return "+".join(mods + [key]), None


class Section:
    def __init__(self, key, icon, title, words, build, note=""):
        self.key, self.icon, self.title, self.words, self.build, self.note = key, icon, title, words, build, note


class AgentmuxSettings(View):
    framed = False   # Modern: the list is on the frame, the page on its card (uiframe.split)
    title, subtitle = "agentmux", Stays("settings")
    icon = "\U000f06a9"
    interval = 0
    hints = [("type", "search"), ("↑↓", "sections"), ("click a shortcut", "record a new one"), ("Esc", "close")]
    css = """
    .settings-side { min-width: 210px; border-right: 1px solid alpha(#c0caf5, .07); }
    .am-page .settings-side { min-width: 210px; border-right: none; }   /* a page of the app */
    .settings-side list > row { padding: 4px 14px; }
    .settings-side .side-icon { color: #6b8fe0; min-width: 18px; }
    .settings-page { padding: 6px 26px 20px 22px; }
    .page-title { font-size: 14pt; font-weight: 700; margin: 8px 0 10px 0; }
    .am-page .settings-page { padding-top: 16px; }
    .am-page .page-title { margin: 0 0 4px 0; }
    .am-page .page-note { margin-bottom: 14px; }
    .key-text { color: #e0af68; font-weight: 700; }
    button.keycap { color: #e0af68; min-width: 130px; font-weight: 700; }
    button.keycap.recording { background: #6b8fe0; color: #16161e; }
    .changed { color: #565f89; font-size: 9pt; }
    """

    def __init__(self, app_keys=None):
        """app_keys: the agentmux app's own (agentsgui.Keys): this is a page of it, and the terminal
        workspace's shortcuts (below) aren't its."""
        super().__init__()
        self.app_keys = app_keys
        self.settings = lib.load_settings()
        self.saved = copy.deepcopy(self.settings)
        self.pages, self.keycaps, self.defaults, self.changed = {}, {}, {}, {}
        self.recording = None
        self.sections = [
            Section("keys", "\uf11c", "Shortcuts", " ".join(LABEL.values()) + " keys remap keyboard focus",
                    self.page_keys),
            Section("notify", "\uf0f3", "Notifications", "notify alert needs permission question finished done "
                    "error exited quit desktop", self.page_notify),
            Section("voice", "\uf028", "Voice", "voice speak say aloud sound speech read answer volume mute projects", self.page_voice),
            Section("projects", "\uf07b", "Projects", "resume session agents open project threads ctrl numbers", self.page_projects),
        ]
        if app_keys:
            self.sections = self.sections[1:] + [Section("keys", "\uf11c", "Shortcuts", "keys keyboard", self.page_app_keys,
                                                        "Click a shortcut, then press the new keys. Esc cancels.")]
            self.sections[0].note = "Never for the thread you're looking at. Clicking one opens its thread."
            self.sections[1].note = "Says what the notifications say."
            self.sections[2].note = "What happens when a project opens, and how its threads behave."

    # ---- frame (as in System Settings) ---------------------------------------------------------
    def build(self):
        self.search = Gtk.Entry(placeholder_text="Search settings…")
        for edge in ("start", "end", "top"):
            getattr(self.search, f"set_margin_{edge}")(12 if edge != "top" else 10)
        self.search.connect("changed", lambda *_: self.filter())
        self.search.connect("activate", lambda *_: self.first_match())

        self.side = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.side.connect("row-selected", self.selected)
        self.rows = {}
        for s in self.sections:
            row = Gtk.ListBoxRow(child=box(False, 10, label(s.icon, "side-icon"), label(s.title)))
            row.section = s
            self.rows[s.key] = row
            self.side.append(row)
        self.side.set_filter_func(self.matches)

        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.NONE, hexpand=True, vexpand=True)
        left = box(True, 6, self.search, scrolled(self.side), classes=("settings-side",))
        self.side.select_row(self.rows[self.sections[0].key])

        # recording a shortcut takes every key first, before Esc closes the window or a text field types
        grab = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        grab.connect("key-pressed", self.record)
        self.window.add_controller(grab)
        GLib.idle_add(lambda: self.search.grab_focus() and False)
        if self.app_keys:   # on the app's own card, and three pages need no search
            self.search.set_visible(False)
            return box(False, 0, left, self.stack)
        if MODERN:
            return uiframe.split(left, self.stack)
        return box(False, 0, left, self.stack)

    def matches(self, row):
        q = self.search.get_text().strip()
        return not q or keys.fuzzy(q, row.section.title, row.section.words) is not None

    def filter(self):
        self.side.invalidate_filter()
        sel = self.side.get_selected_row()
        if sel is None or not self.matches(sel):
            self.first_match()

    def first_match(self):
        for s in self.sections:
            if self.matches(self.rows[s.key]):
                self.side.select_row(self.rows[s.key])
                return

    def selected(self, _list, row):
        if row is None:
            return
        s = row.section
        if s.key not in self.pages:
            content = box(True, 0, label(s.title, "page-title"), classes=("settings-page",))
            if hushed(s.note):
                content.get_first_child().set_tooltip_text(s.note)
            elif s.note:   # what the page is for, under its name
                content.append(label(s.note, "setting-sub", "page-note", wrap=True))
            s.build(content)
            uikit.carded(content)
            self.pages[s.key] = scrolled(content)
            self.stack.add_named(self.pages[s.key], s.key)
        self.stack.set_visible_child_name(s.key)

    def key(self, keyval, state):
        if keyval in (Gdk.KEY_Down, Gdk.KEY_Up) and self.search.has_focus():
            visible = [self.rows[s.key] for s in self.sections if self.matches(self.rows[s.key])]
            cur = self.side.get_selected_row()
            i = visible.index(cur) if cur in visible else -1
            i = min(i + 1, len(visible) - 1) if keyval == Gdk.KEY_Down else max(i - 1, 0)
            if visible:
                self.side.select_row(visible[i])
            return True
        if keyval == Gdk.KEY_Escape and self.search.get_text():
            self.search.set_text("")
            return True
        if keyval == Gdk.KEY_Escape:
            self.close()
            return True
        return False

    # ---- saving --------------------------------------------------------------------------------
    def store(self):
        """Only what changed here: another window (the Voice panel, the app's Settings) may have saved since."""
        now = lib.load_settings()
        for part, values in self.settings.items():
            now[part].update({k: v for k, v in values.items() if v != self.saved[part].get(k)})
        lib.save_settings(now)
        for part, values in self.settings.items():
            values.update(now[part])
        self.saved = copy.deepcopy(now)

    def save(self, said):
        self.store()
        subprocess.Popen([AGENTMUX, "apply-keys"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.say(f"{said} · saved to config/agentmux/settings.json")

    # ---- Shortcuts -----------------------------------------------------------------------------
    def page_keys(self, p):
        for i, (heading, ids) in enumerate(GROUPS):
            p.append(rule_heading(heading, spaced=i > 0))
            for aid in ids:
                cap = button("", lambda a=aid: self.start_recording(a), "keycap",
                             tooltip="Click, then press the new shortcut")
                reset = button("Default", lambda a=aid: self.set_key(a, DEFAULT_KEYS[a]), "flat",
                               tooltip=lib.key_label(DEFAULT_KEYS[aid]))
                self.keycaps[aid], self.defaults[aid] = cap, reset
                p.append(setting_row(LABEL[aid], EXPLAIN.get(aid, ""), reset, cap))
                self.show_key(aid)
        p.append(rule_heading("All shortcuts", spaced=True))
        p.append(setting_row("Back to the defaults", "Every agentmux shortcut as it came",
                             button("Reset all", self.reset_all, "danger")))

    def page_app_keys(self, p):
        for aid, what, _ in self.app_keys.ACTIONS:
            cap = button("", lambda a=aid: self.start_recording(a), "keycap", tooltip="Click, then press the new shortcut")
            reset = button("Default", lambda a=aid: self.set_app_key(a, ""), "flat", tooltip="As it came")
            self.keycaps[aid], self.defaults[aid] = cap, reset
            row = setting_row(what[0].upper() + what[1:], "", reset, cap)
            row.get_first_child().set_valign(Gtk.Align.CENTER)
            p.append(row)
            self.show_key(aid)
        p.append(rule_heading("Always these", spaced=True))
        for key, what in self.app_keys.FIXED:
            p.append(setting_row(what[0].upper() + what[1:], "", label(key, "key-text")))

    def set_app_key(self, aid, accel):
        why = self.app_keys.set(aid, accel)
        if why:
            return self.say(why, "bad")
        self.recording = None
        self.show_key(aid)
        self.say("Saved")

    def show_key(self, aid):
        cap = self.keycaps[aid]
        if self.recording == aid:
            cap.set_label("Press the keys…")
            cap.add_css_class("recording")
        elif self.app_keys:
            cap.set_label(self.app_keys.text(aid))
            cap.remove_css_class("recording")
        else:
            key = self.settings["keys"].get(aid)
            cap.set_label(lib.key_label(key) if key else "—")
            cap.remove_css_class("recording")
        if self.app_keys:
            return self.defaults[aid].set_visible(self.app_keys.now[aid] != self.app_keys.default[aid])
        self.defaults[aid].set_visible(self.settings["keys"].get(aid) != DEFAULT_KEYS[aid])

    def start_recording(self, aid):
        was, self.recording = self.recording, aid
        if was and was != aid:
            self.show_key(was)
        self.show_key(aid)
        self.say("Press the new shortcut (Esc cancels)")

    def record(self, _ctrl, keyval, _code, state):
        aid = self.recording
        if not aid:
            return False
        name = Gdk.keyval_name(keyval) or ""
        if name in MODIFIER_KEYS:
            return True   # still holding the modifiers
        if keyval == Gdk.KEY_Escape and not state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK):
            self.recording = None
            self.show_key(aid)
            self.say("Not changed")
            return True
        if self.app_keys:
            self.set_app_key(aid, Gtk.accelerator_name(Gdk.keyval_to_lower(keyval), state & self.app_keys.MODS))
            return True
        text, why = pressed_key(keyval, state)
        if why:
            self.say(why, "bad")
            return True
        self.set_key(aid, lib.parse_key(text))
        return True

    def set_key(self, aid, key):
        if not key:
            return self.say("That isn't a key tmux knows", "bad")
        clash = next((a for a in LABEL if a != aid and self.settings["keys"].get(a) == key), None)
        if clash:
            return self.say(f"{lib.key_label(key)} is already “{LABEL[clash]}”: change that one first", "bad")
        self.settings["keys"][aid] = key
        self.recording = None
        self.show_key(aid)
        self.save(f"{LABEL[aid]}: {lib.key_label(key)}")

    def reset_all(self):
        self.settings["keys"] = dict(DEFAULT_KEYS)
        self.recording = None
        for aid in self.keycaps:
            self.show_key(aid)
        self.save("Every shortcut back to its default")

    # ---- options -------------------------------------------------------------------------------
    def option_row(self, oid, title, sub):
        def flipped(on):
            self.settings["options"][oid] = on
            self.save(f"{title}: {'on' if on else 'off'}")
        return setting_row(title, sub, switch(self.settings["options"][oid], flipped))

    def page_notify(self, p):
        if not self.app_keys:   # there the page's own name and note say it
            p.append(rule_heading("Desktop notifications"))
        p.append(self.option_row("notify-needs", "Needs you",
                                 "Permission prompts, questions, plans to approve; stays until clicked"))
        p.append(self.option_row("notify-done", "Finished", "An agent's turn is over"))
        p.append(self.option_row("notify-done-quick", "Quick turns too", "Off: \"Finished\" only after a turn of a minute or more"))
        p.append(self.option_row("notify-error", "Error", "An agent stopped on an error (API, crash)"))
        p.append(self.option_row("notify-exited", "Agent quit", "The agent closed and its thread is a shell again"))
        if not self.app_keys:
            note(p, "Never for the thread you're looking at. Clicking one opens its thread.")

    def page_voice(self, p):
        if not self.app_keys:
            p.append(rule_heading("Out loud"))
        p.append(self.option_row("voice", "Say what happened", "“Dotfiles, Claude 2, thread 3, finished.” For whatever notifies you"))
        p.append(setting_row("Everything else about it", "Which voice, how loud and fast, what it says, when it's quiet, each project",
                             button("Voice panel\u2026", lambda: subprocess.Popen([os.path.join(HERE, "voicegui.py")], start_new_session=True))))

    def page_projects(self, p):
        p.append(rule_heading("Opening a project"))
        p.append(self.option_row("resume-on-open", "Resume its agents",
                                 "Every agent the project used comes back in its last session "
                                 "(claude, codex, opencode, agy); off: an empty project"))
        p.append(rule_heading("Threads", spaced=True))
        if not self.app_keys:
            p.append(self.option_row("thread-numbers", "Ctrl + a number shows that thread",
                                 "Ctrl+1 … Ctrl+9: the project's 1st … 9th thread, in the Threads list's order; with Projects "
                                 "focused, the 1st … 9th project (off: those keys go to the agent)"))
        p.append(self.option_row("auto-shelve", f"Archive threads left waiting {lib.SHELVE_DAYS} days",
                                 "Folded into the Archived row at the bottom of Threads until their next turn "
                                 "(never one that works, needs you, is pinned or is on screen); A archives one by hand"))
        p.append(self.option_row("subthread-hint", "Agents can hand tasks to each other",
                                 "A message naming another agent (\u201cask agy to \u2026\u201d) gets one line (~50 tokens) "
                                 "telling the agent how to open it as a subthread; other messages get nothing"))


def make():
    return AgentmuxSettings()


def main():
    run(make(), "panels.agentmux", (860, 620))


if __name__ == "__main__":
    main()
