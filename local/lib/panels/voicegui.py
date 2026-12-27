#!/usr/bin/env panel
# voicegui.py — the Voice panel (GTK 4): everything about what agentmux says out loud (local/lib/agentmux/voice.py).
# Super + Alt + V, `agentmux voice panel`, or agentmux's Settings → Voice; running it again closes it. Which voice (Microsoft's
# online ones, Piper's made on this PC: listen, download, use), how loud and fast, what a sentence says,
# when it's quiet, and each project. Saved in config/agentmux/settings.json, used from the next sentence on.
#
#   ↑↓  pages     Space  hear it     s  stop talking     Esc  close
import os, subprocess, sys, threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gtkkit import Gdk, GLib, Gtk, Stays, box, button, clear, dropdown, label, rule_heading, run, setting_row, slider, switch
import uiframe, uikit
from agentmuxgui import AgentmuxSettings, Section
import lib
import voice

KINDS = [("done", "Finished", "An agent's turn is over"), ("needs", "Needs you", "A permission, a question, a plan to review"),
         ("error", "Error", "An agent stopped on an error"), ("exited", "Agent quit", "The agent closed")]
PARTS = [("agent", "The agent and its account", "“Claude 2”: the account by the name you gave it. A login is never read out"),
         ("number", "The thread's number", "“thread 3”: the # it has in the lists"),
         ("title", "The thread's title", "The name you gave it, else the agent's own short title")]
HOURS = [(h, f"{h:02}:00") for h in range(24)]


class Voice(AgentmuxSettings):
    title, subtitle = "Voice", Stays("what agentmux says out loud")
    icon = "\uf028"
    hints = [("↑↓", "pages"), ("Space", "hear it"), ("s", "stop talking"), ("Esc", "close")]
    css = AgentmuxSettings.css + """
    .voice-foot { padding: 10px 14px; }
    .voice-says { font-size: 12pt; }
    """

    def __init__(self):
        super().__init__()
        self.mine = self.settings["voice"]
        self.getting = {}   # voices being downloaded: how far
        self.sections = [
            Section("voice", "\uf028", "Voice", "", self.page_which),
            Section("says", "\uf0f3", "What it says", "", self.page_says),
            Section("quiet", "\uf186", "When it's quiet", "", self.page_quiet),
            Section("projects", "\uf07b", "Projects", "", self.page_projects),
        ]

    def build(self):
        page = super().build()
        self.search.set_visible(False)
        self.master = switch(self.settings["options"]["voice"], self.set_on)
        foot = setting_row("Say it out loud", "Off: nothing is said, the notifications still come", self.master)
        foot.add_css_class("voice-foot")
        foot.get_first_child().set_hexpand(False)   # (it would widen the list, by as much as each page leaves)
        foot.insert_child_after(Gtk.Box(hexpand=True), foot.get_first_child())
        self.search.get_parent().append(foot)
        self.search.get_parent().set_hexpand(False)
        return page

    def set_on(self, on):
        self.settings["options"]["voice"] = on
        self.save("The voice is on" if on else "The voice is off")
        if not on:
            voice.hush()

    def save(self, said):   # (no shortcut changed: nothing to bind again)
        self.store()
        self.say(said)

    def change(self, key, value, said):
        self.mine[key] = value
        self.save(said)

    def hear(self, **what):
        """On a thread: starting the speaker takes a moment."""
        threading.Thread(target=lambda: voice.add("", "test", **what), daemon=True).start()

    def key(self, keyval, state):
        if not self.typing():
            if keyval == Gdk.KEY_s:
                voice.hush()
                return True
            if keyval == Gdk.KEY_space and not isinstance(self.window.get_focus(), (Gtk.Button, Gtk.Switch)):
                self.hear(text=self.example())
                return True
        return super().key(keyval, state)

    # ---- which voice, how loud and fast ----------------------------------------------------------
    def page_which(self, p):
        p.append(rule_heading("Sound"))
        p.append(setting_row("Volume", "Next to the PC's own volume",
                             slider(10, 100, 5, self.mine["volume"], lambda v: self.change("volume", int(v), f"Volume: {int(v)}%"), "{:.0f}%")))
        p.append(setting_row("Speed", "1: as the voice speaks by itself",
                             slider(.7, 1.6, .05, self.mine["speed"], lambda v: self.change("speed", v, f"Speed: {v:g}×"), "{:.2f}×")))
        self.lists = {}
        for key, title, about in (
                ("online", "Online", "The most natural. Microsoft makes the speech, so each sentence is sent to it: the "
                 "project's name, the agent, and the start of the answer if you have that read. Without internet a voice on this PC speaks"),
                ("here", "On this PC", "Nothing is sent anywhere, and it works without internet"),
                ("more", "More to download", "They speak on this PC too. Listen to one before you download it")):
            p.append(rule_heading(title, spaced=True))
            p.get_last_child().set_tooltip_text(about)
            if key == "online":
                p.append(label(Stays("Microsoft makes this speech: each sentence is sent to it"), "setting-sub", "bare", wrap=True))
            self.lists[key] = box(True, 0, classes=("bare",))
            p.append(self.lists[key])
        self.paint_voices()

    def paint_voices(self):
        here = {v: voice.have(v) for v in voice.LOCAL}
        for key, voices in (("online", voice.ONLINE), ("here", {k: v for k, v in voice.LOCAL.items() if here[k]}),
                            ("more", {k: v for k, v in voice.LOCAL.items() if not here[k]})):
            clear(self.lists[key])
            rows = [self.voice_row(vid, v, key) for vid, v in voices.items()]
            if key == "online" and not voice.have("en-US-JennyNeural"):
                rows = [setting_row("Not installed on this PC", Stays("~/dotfiles/setup/setup-dev.sh brings these voices"))]
            elif not rows:
                rows = [setting_row("None yet" if key == "here" else "You have them all", None)]
            self.lists[key].append(box(True, 0, *rows, classes=("card", "group")))

    def voice_row(self, vid, v, key):
        about = " · ".join(x for x in (v["who"], v["place"]) if x)
        hear = button("", lambda: self.hear(sample=vid) if key == "more" else self.hear(voice=vid, text=self.example()), "flat",
                      icon="\uf04b", tooltip=f"Hear {v['name']}")
        if key == "more":
            if vid in self.getting:
                end = [label(f"{self.getting[vid]:.0%}", "sub")]
                self.getting_label = end[0]
            else:
                end = [button(f"Get · {v['size'] / 1e6:.0f} MB", lambda: self.get(vid), "flat", tooltip=f"Download {v['name']}")]
        elif vid == self.mine["name"]:
            end = [uiframe.pill("In use", "accent")]
        else:
            end = [button("Use", lambda: self.use(vid), "flat", tooltip=f"Speak as {v['name']}")]
            if key == "here" and vid != voice.SPARE:
                end.insert(0, uikit.confirm("Remove", "Remove it?", lambda: self.remove(vid), "flat", "danger"))
        return setting_row(v["name"], Stays(about), hear, *end)

    def use(self, vid):
        self.change("name", vid, f"It speaks as {(voice.ONLINE | voice.LOCAL)[vid]['name']} now")
        self.paint_voices()
        self.hear(voice=vid, text=self.example())

    def remove(self, vid):
        voice.remove(vid)
        self.say(f"{voice.LOCAL[vid]['name']} is removed: it can be downloaded again")
        self.paint_voices()

    def get(self, vid):
        if self.getting:
            return self.say("One download at a time", "bad")
        self.getting[vid] = 0
        self.paint_voices()

        def progress(done):
            if int(done * 100) != int(self.getting.get(vid, 0) * 100):
                self.getting[vid] = done
                GLib.idle_add(lambda: self.getting_label.set_text(f"{done:.0%}") and False)

        def work():
            try:
                voice.get(vid, progress)
                why = None
            except Exception as e:
                why = str(e)
            GLib.idle_add(got, why)

        def got(why):
            self.getting.pop(vid, None)
            if why:
                self.say(f"{voice.LOCAL[vid]['name']} didn't download: {why}", "bad")
                self.paint_voices()
            else:
                self.use(vid)
        threading.Thread(target=work, daemon=True).start()

    # ---- what it says ----------------------------------------------------------------------------
    def example(self):
        return voice.sentences([{"name": f"dotfiles{lib.SEP}3", "kind": "done", "project": f"{lib.HOME}/dotfiles", "harness": "claude",
                                 "account": lib.accounts("claude")[-1], "title": "Faster search"}], self.mine, reply=False)

    def page_says(self, p):
        p.append(rule_heading("Sounds like this"))
        self.shown = label(self.example(), "voice-says", wrap=True)
        self.shown.set_hexpand(True)
        p.append(box(False, 14, self.shown, button("Hear it", lambda: self.hear(text=self.example()), icon="\uf04b"), classes=("setting",)))
        p.append(rule_heading("Beside the project, it says", spaced=True))
        for key, title, about in PARTS:
            p.append(setting_row(title, about, self.member("parts", key, title)))
        p.append(self.option_row("voice-reply", "The start of the answer", "When an agent finishes: the first sentence of what it wrote, "
                                 "without code and paths. English answers only"))
        p.append(rule_heading("It speaks when", spaced=True))
        for key, title, about in KINDS:
            row = setting_row(title, about, self.member("kinds", key, title))
            if not self.settings["options"][f"notify-{key}"]:
                row = uikit.off(row, "Its notification is off (agentmux Settings → Notifications), and the voice says what notifies you")
            p.append(row)

    def member(self, part, key, title):
        """A switch for one of a list's words (parts, kinds)."""
        def flipped(on):
            self.change(part, [k for k in lib.VOICE[part] + ["title"] * (part == "parts") if (on if k == key else k in self.mine[part])],
                        f"{title}: {'said' if on else 'not said'}")
            self.shown.set_text(self.example())
        return switch(key in self.mine[part], flipped)

    # ---- when it's quiet ---------------------------------------------------------------------------
    def page_quiet(self, p):
        p.append(rule_heading("Says nothing"))
        for key, title, about in (("dnd", "During Do not disturb", "The bell's switch (Super + Ctrl + ,)"),
                                  ("mic", "While the microphone is in use", "A call, a recording, dictation")):
            p.append(setting_row(title, about, switch(self.mine[key], lambda on, key=key, title=title:
                                                      self.change(key, on, f"{title}: {'quiet' if on else 'it speaks'}"))))
        hours = box(False, 8, *(w for key, word in (("from", "from"), ("to", "to")) for w in (
            label(word, "sub"), dropdown(HOURS, self.mine[key], lambda h, key=key: self.change(key, h, self.hours_said())))))
        hours.set_sensitive(self.mine["hours"])

        def flipped(on):
            hours.set_sensitive(on)
            self.change("hours", on, self.hours_said() if on else "No quiet hours")
        p.append(setting_row("At these hours", "Every day; they may go over midnight", hours, switch(self.mine["hours"], flipped)))
        always = "It's always silent about the thread you're looking at, and about one you opened or answered before it got to speak."
        p.append(label(Stays(always), "setting-sub", "bare", wrap=True))

    def hours_said(self):
        return f"Quiet from {self.mine['from']:02}:00 to {self.mine['to']:02}:00"

    # ---- projects ------------------------------------------------------------------------------------
    def page_projects(self, p):
        p.append(rule_heading("How each is said, and whether"))
        for path in sorted(set(lib.projects()) | set(self.mine["muted"]) | set(self.mine["says"]), key=lambda x: lib.project_name(x).lower()):
            p.append(self.project_row(path))

    def project_row(self, path):
        name = lib.project_name(path)
        plain = voice.spoken(name) or "a project"
        said = Gtk.Entry(text=self.mine["says"].get(path, ""), placeholder_text=plain, width_chars=18)
        said.set_tooltip_text("How the voice should say it, as it sounds: “ree hal” for rihal")

        def keep(*_):
            text = " ".join(said.get_text().split())
            if text != self.mine["says"].get(path, ""):
                self.change("says", {**{k: v for k, v in self.mine["says"].items() if k != path}, **({path: text} if text else {})},
                            f"{name} is said “{text or plain}”")
        said.connect("activate", lambda *_: (keep(), self.hear(text=said.get_text() or plain)))
        leave = Gtk.EventControllerFocus()
        leave.connect("leave", keep)
        said.add_controller(leave)

        def flipped(on):
            self.change("muted", [m for m in self.mine["muted"] if m != path] + ([] if on else [path]), f"{name}: {'spoken' if on else 'quiet'}")
        return setting_row(name, path.replace(lib.HOME, "~", 1), said,
                           button("", lambda: (keep(), self.hear(text=said.get_text() or plain)), "flat", icon="\uf04b", tooltip=f"Hear “{name}”"),
                           switch(path not in self.mine["muted"], flipped))


def make():
    return Voice()


if __name__ == "__main__":
    run(make(), "panels.voice", (900, 660))
