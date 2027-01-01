#!/usr/bin/env python3
"""stage.py <folder> — collects what the isolated VM gets of this desktop into <folder>/home (build.sh runs it).

Only the look and the few panels a browser machine needs, copied once: the bar, launcher, sound, network,
notifications, shortcuts and power menu, Hyprland with its binds, the active theme and the wallpapers. Never
accounts, projects, agents, backups, git config or this PC settings (settings.local.json). The user name in the
files is replaced too. A bind or bar module whose program is not in the VM is left out.
"""
import os, re, shutil, sys

REPO = os.path.realpath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", ".."))
OUT = os.path.join(sys.argv[1], "home")
NAME = os.path.basename(os.path.expanduser("~"))

PANELS = "audiogui audiopanel endsync gtkkit keys keysgui launchergui netgui netpanel panelkit panelspare " \
         "popups powergui settingslib tips uikit usage windock uiframe".split()
SCRIPTS = "clock.py cpu.py memory.py notifications.py storage.py waybars.py wintitle.py wsbar.py wallpaper.sh " \
          "power-menu.sh toggle.sh indicator.sh focus-or-launch.sh".split()
CONFIG = ["config/hypr/modules", "config/hypr/settings.json", "config/hypr/codepair.conf",
          "config/hypr/hyprtoolkit.conf", "config/themes", "config/waybar", "config/gtk-3.0", "config/gtk-4.0",
          "config/kitty/kitty.conf", "config/kitty/themes", "config/swaync", "config/swayosd"]
# the VM bar: its two workspaces, network and sound, the clock, power. Everything that moves in it is drawn by the CPU
BAR = {
    "modules-left": ["cffi/bartips", "custom/logo", "custom/wsbar", "group/wsbuttons", "custom/window"],
    "modules-right": ["custom/divider", "group/hub", "custom/clock", "custom/power"],
}
HUB = ["custom/hub", "network", "pulseaudio"]
WORKSPACES = ["custom/ws1", "custom/ws2"]   # Web and Terminal (workspaces())
NO_BINDS = ["FILE_MANAGER", "EDITOR", "CALCULATOR", "tui(", "walker", "hyprpicker", "lock-session", "wsgroups\"",
            "sami.projects", "widenPairHalf", "openPairPanel", "toggleMouseKeys", "visualizer", "toggle.sh idle",
            "toggle.sh nightlight", "bar-hide"]


def dest(rel):
    for a, b in (("config/", ".config/"), ("local/", ".local/")):
        if rel.startswith(a):
            return os.path.join(OUT, b + rel[len(a):])
    raise ValueError(rel)


def copy(rel):
    src, dst = os.path.join(REPO, rel), dest(rel)
    if os.path.isdir(src):
        shutil.copytree(src, dst, symlinks=False, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("__pycache__", "*.so", "noctalia*", "thumbnail.png",
                                                      "settings_local.lua", "mako", "tmux-*"))
    else:
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy(src, dst)


def edit(rel, change):
    path = dest(rel)
    with open(path) as f:
        old = f.read()
    new = change(old)
    if new == old:   # the original moved on: better no VM than one half changed
        sys.exit(f"stage: nothing to change in {rel}: update system/vm/stage.py")
    with open(path, "w") as f:
        f.write(new)


def write(path, text, mode=0o644):
    path = os.path.join(OUT, path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, mode)


def modules(text, key, names):
    listed = ", ".join(f"\"{n}\"" for n in names)
    new, n = re.subn(r"(\"%s\":\s*)\[[^\]]*\]" % re.escape(key), lambda m: m[1] + "[" + listed + "]", text, count=1)
    if n != 1:
        sys.exit(f"stage: no {key} in waybar config")
    return new


def bar(text):
    for key, names in BAR.items():
        text = modules(text, key, names)
    for group, names in (("group/hub", HUB), ("group/wsbuttons", WORKSPACES)):
        head, tail = text.split(f"\"{group}\": {{", 1)
        text = head + f"\"{group}\": {{" + modules(tail, "modules", names)
    return text


def binds(text):
    """One-line binds whose panel or script is not in the VM go."""
    have = {f"{p}.py" for p in PANELS} | set(SCRIPTS)
    keep = []
    for line in text.splitlines():
        if line.startswith("bind("):
            files = re.findall(r"(?:panels|scripts) \.\. \"([\w.-]+)", line)
            if any(f not in have for f in files) or any(w in line for w in NO_BINDS):
                continue
        keep.append(line)
    text, n = re.subn(r"^for ws = 1, 10 do$", "for ws = 1, 2 do", "\n".join(keep), flags=re.M)
    if n != 1:
        sys.exit("stage: the workspace keys moved on in binds.lua")
    return text + "\n\nbind(\"SUPER + CTRL + U\", launch .. \"kitty sudo /usr/local/bin/vm-update\") -- update the VM\n"


def power(text):
    """Restart and Shutdown, at once: no lock (no password here), no projects to save first."""
    text = re.sub(r"^    \(\"[lso]\", .*\n", "", text, flags=re.M)
    text = text.replace("[sys.executable, END, \"reboot\"]", "[\"systemctl\", \"reboot\"]")
    text = text.replace("[sys.executable, END, \"poweroff\"]", "[\"systemctl\", \"poweroff\"]")
    text = text.replace("self.tiles[\"l\"]", "self.tiles[\"p\"]").replace("\"L S O R P\"", "\"R P\"")
    return re.sub(r"def unsaved\(\):\n", "def unsaved():\n    return []\n\n\ndef _unsaved():\n", text)


def workspaces():
    """Web and Terminal, with the icons this PC gives them."""
    icon = {}
    for line in open(os.path.join(REPO, "config/hypr/workspaces.conf")):
        cols = [c.strip() for c in line.split("|")]
        if len(cols) >= 6 and not line.startswith("#"):
            icon[cols[1]] = cols[5]
    return f"1 | Web | chromium | chromium | | {icon.get('Web', '')}\n2 | Terminal | kitty | kitty | | {icon.get('Terminal', '')}\n"


def main():
    shutil.rmtree(sys.argv[1], ignore_errors=True)
    for rel in CONFIG + [f"local/lib/panels/{p}.py" for p in PANELS] + [f"config/hypr/scripts/{s}" for s in SCRIPTS] + \
            ["local/lib/theme", "local/lib/hypr", "local/bin/panel", "local/bin/wsgroups", "local/share/fonts",
             "local/share/icons/Bibata-Modern-Ice", "local/share/backgrounds/wallpapers"]:
        copy(rel)

    edit("config/waybar/config.jsonc", bar)
    edit("config/hypr/modules/binds.lua", binds)
    edit("local/lib/panels/powergui.py", power)
    edit("config/hypr/modules/workspacerules.lua",   # the Control Center's, always there
         lambda t: re.sub(r"^hl\.workspace_rule\(\{ workspace = \"10\".*\n", "", t, flags=re.M))
    edit("config/kitty/kitty.conf", lambda t: t + "\nbackground_opacity 1\n")   # see-through is slow without a graphics card
    edit("config/hypr/scripts/notifications.py",
         lambda t: t.replace("Click: notifications · Right-click: do not disturb", "Click: do not disturb"))
    # the theme code finds config/ beside itself in the repo; here it is ~/.config
    edit("local/lib/theme/themelib.py", lambda t: t.replace('os.path.join(REPO, "config", "themes")',
                                                            'os.path.expanduser("~/.config/themes")'))
    edit("config/hypr/modules/variables.lua", lambda t: t.replace("google-chrome-stable", "chromium"))
    write(".config/hypr/workspaces.conf", workspaces())
    write(".config/hypr/apps.conf", "SUPER + B | chromium | chromium\nSUPER + C | kitty | kitty\n"
          "SUPER + E | thunar | thunar ~/Downloads\n")
    os.makedirs(os.path.join(OUT, "Downloads"), exist_ok=True)   # there before the first download, for the key above
    here = os.path.dirname(os.path.realpath(__file__))
    for name, to in (("hyprland.lua", ".config/hypr/hyprland.lua"), ("autostart.lua", ".config/hypr/modules/autostart.lua"),
                     ("vm.lua", ".config/hypr/modules/vm.lua")):
        write(to, open(os.path.join(here, "hypr", name)).read())
    # powergui loads the project list, which is not here
    write(".local/bin/projects", "# not in the VM: powergui.py only loads it\n", 0o755)
    write(".config/systemd/user/waybar.service.d/screens.conf",
          open(os.path.join(REPO, "config/waybar/waybar.service.conf")).read())
    write(".config/uwsm/env", "export PATH=\"$HOME/.local/bin:$PATH\"\nexport BROWSER=chromium\n"
          # nothing is drawn at another size, so no smoothing between pixels: a third less work for each frame
          "export LP_PERF=no_linear\n"
          "export HYPRCURSOR_THEME=Bibata-Modern-Ice HYPRCURSOR_SIZE=16 XCURSOR_THEME=Bibata-Modern-Ice XCURSOR_SIZE=16\n")
    for app in ("uuctl", "xgps", "xgpsspeed", "thunar-bulk-rename", "thunar-settings"):   # come with the system: the launcher lists the apps
        write(f".local/share/applications/{app}.desktop", "[Desktop Entry]\nType=Application\nName=-\nExec=true\nNoDisplay=true\n")
    write(".bash_profile", "[ \"$(tty)\" = /dev/tty1 ] && exec uwsm start hyprland.desktop\n")
    write(".config/mimeapps.list", "[Default Applications]\ntext/html=chromium.desktop\n"
          "x-scheme-handler/http=chromium.desktop\nx-scheme-handler/https=chromium.desktop\n"
          "inode/directory=thunar.desktop\n"
          # a download opened in the file manager: the browser shows these itself
          + "".join(f"{t}=chromium.desktop\n" for t in (
              "application/pdf", "image/png", "image/jpeg", "image/gif", "image/webp", "image/svg+xml", "text/plain",
              "video/mp4", "video/webm", "audio/mpeg", "audio/ogg")))

    # the wallpaper this PC shows now, if it is one of the repo pictures
    try:
        pic = os.path.basename(open(os.path.expanduser("~/.local/state/wallpaper")).read().strip())
        if os.path.exists(os.path.join(OUT, ".local/share/backgrounds/wallpapers", pic)):
            write(".local/state/wallpaper", f"/home/user/.local/share/backgrounds/wallpapers/{pic}\n")
    except OSError:
        pass

    # this PC user name, everywhere it is written (paths, window classes: the same change on both sides)
    word = re.compile(re.escape(NAME))
    for folder, _dirs, files in os.walk(OUT):
        for name in files:
            path = os.path.join(folder, name)
            try:
                with open(path, encoding="utf-8") as f:
                    text = f.read()
            except UnicodeDecodeError:
                continue
            if word.search(text):
                with open(path, "w", encoding="utf-8") as f:
                    f.write(word.sub("user", text))


main()
