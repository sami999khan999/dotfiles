# dotfiles: the manual

CachyOS + Hyprland desktop configuration, riced after [Omarchy](https://github.com/basecamp/omarchy)
(its classic v3 stack: waybar, walker, swaync, swayosd, hyprlock, hypridle; awww for the wallpaper) in Tokyo Night.

This is the full manual: what everything does and how it's put together. For screenshots and a
short overview, see the [README](README.md).

## Bootstrap a new machine

Install CachyOS with Hyprland, then:

```bash
git clone https://github.com/sami999khan999/dotfiles.git ~/dotfiles
cd ~/dotfiles
setup/install.sh --dry-run --packages   # preview, changes nothing
setup/install.sh --packages             # packages + /etc files + symlinks
```

Then log out and back in. Re-run `setup/install.sh` (no flag) any time to relink.

That gives the same packages (`setup/packages*.txt` hold everything installed by name on the
first PC), the same config, toolchains, coding agents and their agentmux hooks. The rest needs
root or a choice, once per PC (`install.sh` prints the list at the end):

```bash
pkexec ~/dotfiles/system/greeter/install.sh   # login screen: greetd + the lock screen's look
pkexec ~/dotfiles/system/boot-splash.sh       # loading screen instead of boot text
pkexec ~/dotfiles/system/swap-setup.sh        # SSD swapfile after zram (the root btrfs)
pkexec ~/dotfiles/system/root-setup.sh        # Chrome policies (Memory Saver; our extension, Desktop Companion); dev servers at normal priority and kept in RAM; LocalSend and Mirror through the firewall; snapshots listable, 10 kept; Docker closed to the network + its on/off switch; downloads over two networks at once; the 1.1.1.1 service; the data drive, where it's attached
pkexec ~/dotfiles/system/dokploy-setup.sh     # Dokploy (deploy dashboard, localhost:23300), off at boot
system/vm/build.sh && sudo system/vm/install.sh   # optional: the isolated VM (needs Docker on, a few GB)
warp-cli registration new                     # 1.1.1.1 (after root-setup.sh): accept Cloudflare's terms
codesync enable                               # code backup (asks where the code is)
gh auth login && projects clone               # every project back into ~/code, with its branches
```

Then sign in: VS Code (Settings Sync brings its settings), Chrome, and the coding agents.
What isn't in git follows the repo by itself: at every login `settingslib.py restore` puts the
theme, cursor, fonts and clock format in gsettings back in line with `config/gtk-3.0/settings.ini`
and `config/hypr/settings.json` (also how a theme change made on one PC reaches the other).
Per-PC on purpose: monitor modes (`settings.local.json`), `config/codesync/machine.json`, time
zone, power profile, the GPU's own services. `install.sh --packages` leaves the NVIDIA driver
packages out on a PC without an NVIDIA card. The XDG Projects folder (file manager) is `~/code`.

## Layout

| Path | Links to | Contains |
|---|---|---|
| `config/` | `~/.config/` | settings — hypr, noctalia, gtk, qt, terminals, fish |
| `local/bin/` | `~/.local/bin/` | commands — `wsgroups`, `codesync`, `dotsync` |
| `local/lib/panels/` | `~/.local/lib/panels/` | the panels — GTK windows (`*gui.py`, shared look in `gtkkit.py`) and their older terminal versions (`panelkit.py`) |
| `local/share/` | `~/.local/share/` | assets — cursor theme, wallpapers, launcher overrides |
| `icons/` | `~/.icons/` | legacy cursor stub (`default/index.theme`) |
| `system/` | *manual, needs root* | `/etc` files — Chrome policies (Memory Saver at Maximum: idle tabs discarded, no memory or CPU, reload when you go back; localhost kept; nothing left running after the last window closes; its flags are `config/chrome-flags.conf`: one process per site), this PC's data-drive fstab line |
| `system/greeter/` | *manual, needs root* | login screen: our greeter, the lock screen's look (its animation, the card, the password field; see *Lock screen*), with noctalia-greeter as its fallback; the active colour theme, the desktop's wallpaper, your picture on the card (`~/.face`, else your initial); run it again after changing the theme, the wallpaper, the lock screen's animation, the clock format or `~/.face`; unlocks the keyring at login (its password must be the login password) — `pkexec ~/dotfiles/system/greeter/install.sh` |
| `system/swap-setup.sh` | *manual, needs root* | a 16 GB swapfile on the SSD (subvolume `@swap` at `/swap`, priority 10, after zram) so systemd-oomd doesn't kill VS Code when RAM fills — `pkexec ~/dotfiles/system/swap-setup.sh` |
| `system/boot-splash.sh` | *manual, needs root* | boot and shutdown show the loading screen (Plymouth) instead of text: adds `quiet …` to GRUB's kernel command line — `pkexec ~/dotfiles/system/boot-splash.sh` |
| `setup/` | — | `install.sh`, `setup-dev.sh`, package lists (`packages.txt`, `packages-aur.txt`), `vscode-extensions.txt` |
| `docs/screenshots/` | — | the README's pictures: `modern/`, `terminal/` (`docs/terminal.md`) and `videos/` (animated WebP), taken on demo data in a nested Hyprland, the Control Center's network rows blurred |

`setup/install.sh` is idempotent and never deletes: anything real it finds in the way
is moved to `~/.config-backup-<timestamp>/` first.

## Settings vs assets

Two different things, two locations:

- **`config/`** names a theme  — e.g. `gtk-theme-name=adw-gtk3`
- **`local/share/`** holds the theme itself

A setting pointing at an absent asset fails silently. Most themes here come from
packages (`/usr/share/themes`, `/usr/share/icons`), so `setup/packages.txt` matters as
much as the files. The exception is **Bibata-Modern-Ice**, which was hand-placed
and belongs to no package — it is committed here because nothing else restores it.

## Colour themes: Tokyo Night, Crimson, Onyx

`Super + Shift + T` (or Settings → Theme & fonts → Colour theme) opens the **theme picker**: the
themes side by side, each drawn as a small desktop in its own colours, with its name and what it's like. **Panel
style** (Terminal / Modern, `s`) is a toggle under them. `←` `→` or a click chooses, `Enter`, a double click or
**Use** applies it to the whole desktop at once: the
bar, window borders, terminals (kitty, alacritty, the starship prompt, btop, the greeting), the
launcher, notifications, the volume OSD, the lock screen, GTK and Qt apps, every panel and agentmux.
`theme next` from a terminal goes to the next one. The choice is `config/themes/active` (synced like
any other file: `dotsync` on the other PC applies it there).

| Theme | |
|---|---|
| Tokyo Night | the original: deep blue-black, a soft blue accent (`#6b8fe0`, a bit darker than stock) |
| Crimson | oxblood almost black (base `#140b0d`) with a quiet silver accent (`#a0918f`); red (`#e4656b`) only where something needs you (errors, alerts, critical levels), so the bloodborne wallpaper carries the red. Meets WCAG AA: every text colour is at least 4.5:1 on the background, a panel and a selected row (body text 13:1), dim icons 3:1, dark text on a red or silver button 6:1 and up |
| Onyx | near black, neutral greys and one soft blue (`#7c9ce0`); the window's frame, its page and the cards are three close shades, so they can be told apart |

**How it works.** Every file in this repo is written in Tokyo Night's colours, by hand, as before.
A theme is `config/themes/<id>/theme.json`: one colour for each of Tokyo Night's 34 roles (base,
overlay, line, muted, text, accent, alert, green…; the reference is `tokyo-night/theme.json`) and a
`preview.png` (a screenshot of the Control Center in it). `theme apply <id>` (`local/bin/theme`) makes
each app's file by swapping every Tokyo Night colour for the theme's colour of the same role, into
`config/themes/current/` (gitignored), and reloads what's running (Hyprland, waybar, swaync, kitty,
walker, swayosd, agentmux, and the workspace panels: Control Center, Docker, Projects; one busy with
git, a restore cloning, is left to take it when it next starts). Each app reads that file after its own
colours, with one line:

| App | Its line | Made from |
|---|---|---|
| Hyprland borders | `colors.lua`: `dofile …/hypr.lua` | `modules/colors.lua` |
| waybar, walker, swayosd, swaync | `@import` at the end of their `style.css` | the statements that change |
| hyprlock | `source =` | `hyprlock.conf` |
| Hyprland's own dialogs (*Application Not Responding*) | `source =` | `hyprtoolkit.conf` |
| kitty, alacritty | `include` / `import` | `themes/tokyo-night.*` |
| btop | `color_theme = "current"` (a link in `btop/themes/`) | `themes/tokyo-night.theme` |
| GTK 3 / 4 apps | `@import` in `gtk.css` | `tokyo-night.css`, `prompt.css` |
| Qt apps | `qt6ct.conf` → `themes/current/qt6ct.conf` | `qt6ct/colors/tokyo-night.conf` |
| agentmux (tmux) | `source-file -q` in `app.conf`, `agents.conf` | the same files |
| starship | `STARSHIP_CONFIG` (`fish/config.fish`) | `starship.toml` |

The GTK panels, agentmux's screens, the clock and the greeting swap their colours
themselves at start (`local/lib/theme/themelib.py`: `recolor(text)`, `rgbf("#6b8fe0")` for cairo).
The files are written in Tokyo Night's colours; two of them it shows darker itself (`shown` in its `theme.json`:
the window `#0a0a0f` and the page `#07070b`), so with it active only those two are swapped. A missing file (a new PC before its first login) means
Tokyo Night; `hyprland.lua` runs `theme restore` first thing, which makes the files when they're
missing or out of date: only when one of the files they're made from (listed in `current/.sources`) is
newer than `current/.stamp`, a quick `find` on every other config reload. When it does make them on a running
desktop (a sync brought another theme or style), what's running reloads too, as after `theme apply`: the pop-ups for
volume and media (swayosd), walker, kitty, the bar, the password prompt and the workspace apps would keep the old look until the next login.

**A new theme:** copy `config/themes/crimson/` to `config/themes/<id>/`, change the name and the 34
colours, `theme apply <id>`, then take its preview: `grim config/themes/<id>/preview.png` on the
Control Center's workspace. (It's for the README; the picker draws its own from the colours.) **A new colour
in a file:** use one of the roles (any Tokyo Night colour in `tokyo-night/theme.json`); a colour that
isn't one stays the same in every theme.

The login screen takes the theme when you run `pkexec ~/dotfiles/system/greeter/install.sh` again (it's
installed as root, so `theme apply` can't change it).

Not themed: Dolphin's own KDE colours (Files, the file manager, is) (`config/kdeglobals`: KDE has no include, and Settings writes
that file), lazydocker, wiremix, and VS Code (Settings Sync).

### Styles: Terminal, Modern

**One layout everywhere.** A window is one solid colour, with its title, its list and the key hints on it; what it shows
lies on one page a shade darker, with a thin line round it. Cards on that page have the window's colour again. What's
selected or active is a grey fill; the accent colour is for switches, the main button and the line under a tab. An explanation
is a tooltip on its row or title, not a text on the page. What folds slides open and shut in all of them (not with Settings → Animations off). The bar, notifications, the volume pop-up, walker and the terminals
have the same two colours.

The style is a second choice beside the colours: the shapes, font and icons on that layout. **Terminal** has square corners,
JetBrains Mono, glyphs and blue headings; **Modern**, after T3 Code and DevFlow, is the other: every panel and pop-up, the bar with its hover
cards, the notifications, the volume pop-up, the launcher, the quick clipboard and the lock screen (the same scenes as
soft light, without the characters). The login screen takes it when `pkexec ~/dotfiles/system/greeter/install.sh` is run again. agentmux's own workspace is a terminal
and keeps its look. Any style goes with any colour theme. Switch in Settings → Theme & fonts, in the
theme picker (`Super + Shift + T`, then `s`) or with `theme style`; panels already open keep theirs until reopened.

```bash
theme style            # the styles, the active one marked
theme style modern     # switch (and back: theme style terminal)
```

A style is a folder, `config/themes/styles/<id>/`: `style.json` (name, fonts), `gtk.css` (the panels, in place of
gtkkit's own CSS), `panels/<module>.css` (what one panel needs more), a file for an app named like its
generated one (`waybar.css`, `hypr.lua`, `gtk3.css`: VS Code's and other GTK 3 apps' questions…), added after that app's colours in `current/`, and `waybar.jsonc` (what the bar's
config has different). The choice is
`styles/active`. Terminal's panels are made from Modern's stylesheets (`themelib.squared`: no round corners, its font, a step
smaller), then `styles/terminal/gtk.css` over them, so a change to the layout is made once. For the apps outside the panels
the files themselves are Terminal. A missing or broken style is Terminal too.

**The bar in Modern.** One solid strip, 27 px high as in Terminal, with a short line between its groups (a
group with nothing to show takes its line with it) and only the workspaces in use: an icon shows
while its workspace has windows (`Super + 1`–`0` still opens an empty one). When there isn't room for everything (a
small screen with a download, the phone and a warning at once) the graph and the title shrink, then the frame rate,
temperature, storage and graphics step aside, in that order: they're rows of the processor's hover card then, and one
that warns stays. The tile of the current workspace slides to the one you go to. The audio graph sits beside its play
button. A grey tile marks where you are, blue the sound and what's new; the rest is grey. Icons are Solar's, in two shades: black and white in the bar, coloured by what they are in the windows. The text is Geist. A window title that doesn't fit fades out; hover it to read it
whole. Settings → Top bar → height works from 27 px up.

**Windows.** The workspace apps fill their workspace in the same frame: the list
on the frame, the page on a card beside it. Databases opens on a page of the connections you can open now; a
click on a workspace in the Control Center goes there, and the arrow in a card's corner opens the whole panel. A panel is a floating window: drag it by its title bar, resize it at its edges, keep several
open. `Ctrl + M` (or the − in its title bar) minimizes it into a dock at the bottom of the screen; a click there, or the
panel's own key, brings it back where it was. Drag the dock, by any part of it, to have it anywhere else: it stays there, also after a restart. A minimized panel rests: nothing in it is refreshed. The dock closes
with its last panel. What you pick from and leave (launcher, clipboard, power, theme picker) is still a pop-up over
the blurred screen. A question a panel asks (close, delete, discard…) looks the same, over its own window blurred.

**Overview** (`~/.local/lib/panels/overviewgui.py`, no key yet) shows your projects in numbers and charts: commits per
day, a year of activity, languages, what isn't committed or pushed. It only reads.

`uipreview` shows the **design gallery**, every shared control with made-up data, in the browser
(`http://127.0.0.1:8088`, this PC only), and a saved stylesheet at once; `uipreview settingsgui` shows a real
panel, whose buttons really work. `uipreview --style modern --theme onyx` tries a pair without switching the desktop.

**The bar's tooltips** are our own cards, not GTK's: hover a module and a frosted card fades in
under it. A header with the module's icon, its name in bold and a dimmed detail (the screen, the network),
the shortcut as key caps (`Super` `I`); values as a two-column list (what on the left, the value on the
right); what a click or a scroll does under a rule, the action as a key cap (`Click` networks). Moving
along the bar switches cards at once; a click hides it until you move to another module. A card that updates while
it's open (speeds, temperatures, the apps list) only ever grows: a shorter number never shrinks it or
moves anything under the pointer; it opens at its own size again next time.

Setups, System agent, Shortcuts, Settings, Bluetooth, network and volume share one icon (sliders,
`group/hub`): hover or click it for a menu of them in two parts: **Open** (the panels, with their
keys) and **Status** (Bluetooth, the network, the volume with a slider: click or drag it), each row's icon in a tile
that lights up under the pointer. Clicking a row does what clicking its icon did; right-click
and scroll too (mute, volume ±5). The modules still run, off the bar, so the menu is always current.

The pointer can move onto a card and it stays; it fades out once the pointer
is off both the card and its module. The clock's card is a month calendar: ISO weeks, today in a blue square, the
days around the month dimmed; scroll over the clock or its card for the previous / next month (it starts at this
month every time). The player's card (the play / pause icon, shown while something plays) is a remote: the
video itself for one that plays in a Chrome tab or in Watch Console's background player (`~/code/watch-console`, which sends its pictures itself: Chrome lets no other extension into its page) (behind another tab or on another workspace too; pictures are taken only while
the card is open and never saved: `local/lib/chrome/video.js` → `local/lib/cardvideo/host.py` → `config/waybar/bartips/video.c`), else
the cover (music, a protected video), the title and artist, a seek bar (a knob under the pointer: click or drag it to seek) with the time, and
previous / play-pause / next buttons. Previous goes back to the start once past 3 s, or when the player has no
previous track; next is dimmed when there is none. On YouTube, next / previous are YouTube's own next video
(the playlist's, or Up next) and the playlist's previous, else the video before: Chrome offers them to the desktop
because the Desktop Companion extension sets them in the page (`local/lib/chrome/youtube.js`), so the media keys
work there too. Scrolling does nothing on it or its icon; with nothing loaded it's one line, *Nothing playing*. It reads the position once a second only while it's open (`bartips/media.c`, over
MPRIS). It's a small plugin inside waybar (`config/waybar/bartips/bartips.c`, a `cffi`
module), compiled by `scripts/waybars.py` when its source changes (`systemctl --user restart waybar`);
its colours are in waybar's `style.css` (`.bartip-*`), so the colour themes reach it.

**The audio visualizer** fills the bar's gap (between the window title and the right side) while
something plays (cava), and hides when it's silent; click it to play / pause. `Super + Alt + B` (or a
right click on it) switches its style, and the choice is kept:
- **bars**: bars with a little space between them
- **solid**: the same bars side by side, one unbroken strip
- **mirror**: bars mirrored, the bass in the middle and the treble out at both ends
- **dots**: braille dots, twice as fine as the bars
- **wave**: a moving line, three sine waves added up (the bass a slow swell, the mids, the treble
  quick ripples), each as tall as its part of the sound is loud
- **off**: nothing
It's drawn exactly as wide as the gap, which it measures on the bar, so it follows the right side as
that changes (the play button, the clock's long view) and never moves or resizes
anything else (`scripts/visualizer.py`); when the gap gets too narrow for a proper graph (under 80 px) it
hides until there's room again. While something plays the window title stays small: 13 characters,
cut with … (the whole title is its tooltip); while nothing does it runs on into the gap (cut with … to the
room there is). Nothing on the right ever moves for it. It costs nothing while silent (it doesn't follow the bar until
something plays), ends cava on **off** (frozen, it held up all audio once the earbuds reconnected), and draws nothing under a fullscreen window.

The stats start with the frame rate: `󰓅 60/60` is how smoothly *this* screen drew whatever moved
in the last second (an animation, a scroll, a video), out of its refresh rate. Each screen's bar counts its
own. Hyprland only draws when something changes, so the frames that came back to back are what's
measured: a smooth panel animation reads `60/60`, a stuttering one less. A still screen, or a lone
redraw like the clock ticking, reads `0`, dimmed. The tooltip has the plain count of frames drawn.
Workspace switches and window switches within a workspace aren't animated (one frame, instant), so they
don't move it. Hyprland has no counter to ask, so `scripts/fps.py` gets a one-pixel screen copy of each
frame Hyprland draws (wlr-screencopy), with the frame's time. That costs next to nothing, but while it runs
Hyprland counts a screencast, and a fullscreen game isn't scanned out directly. Hide it in Settings →
Power & bar → Top bar.

Then the CPU, the GPU (only with an NVIDIA or AMD card), memory and storage, each with a card of its own:
- **CPU** (`scripts/cpu.py`): the model and threads, the load over the last 3 minutes as a graph,
  temperature, clock and load average, a column per thread, and the apps using the most. Click: System.
- **Memory** (`scripts/memory.py`): in use and swap, a memory stick drawn with what it holds (apps, cache,
  buffers, free), the sticks (slot, size, DDR type, speed) and the four apps holding the most (each
  app's cgroup, as System → Apps counts them). Click: System.
- **Storage** (`scripts/storage.py`; the bar shows how full the system drive is): a part per drive —
  what it's for, model, size, NVMe / SSD / HDD, temperature (amber / red when warm for its kind), health
  and life left, terabytes written, reading / writing now, and a bar of how full it is. Click: Storage.
- **GPU** (`scripts/gpu.py`): temperature, video memory, power, load, fan, a GPU die drawn with a gauge
  for each, and the apps on it. NVIDIA through one `nvidia-smi` left running; AMD from sysfs.

Health, wear and the memory sticks need root to read: `pkexec ~/dotfiles/system/root-setup.sh` once
installs `hwinfo.timer` (`system/hwinfo/`), which saves SMART and dmidecode's memory details to
`/run/hwinfo` at boot and every 30 minutes (only reading), and loads `drivetemp` for SATA drives'
temperatures. Until then those lines say so.

Wallpapers live in `local/share/backgrounds/wallpapers`; `Super+Ctrl+Space`
cycles them. awww draws them (`scripts/wallpaper.sh`): a screen whose workspace has windows shows a
blurred, darker copy of the picture (made once, kept in `~/.cache/wallpaper`), so the gaps around the
windows are soft; an empty workspace shows the picture itself, with a short fade between the two
(`modules/wallblur.lua`). Switching windows on a workspace is instant (no fade for the tiled windows
of the monocle workspaces, `wsgroups.lua`), so the wallpaper never flashes through. Helper scripts (power menu, toggles, screenshots) are in
`config/hypr/scripts/`.

The bar runs as waybar's own systemd user service (`autostart.lua` starts `waybar.service`): if
it crashes it comes back by itself within a second. Each screen has its own waybar (a drop-in,
`config/waybar/waybar.service.conf`, runs `scripts/waybars.py`, which starts one per screen and follows
screens being plugged in or out), so each screen's bar can hide on its own. Restart it with `systemctl --user restart waybar`.

**Hiding the bar:** Settings → Power & bar → Top bar → Hide the bar hides it on every workspace, or only
on the workspaces you pick (the row of ten buttons; highlighted = hidden there). Windows take the space it
leaves. Each screen's bar follows the workspace shown on that screen: hidden on workspace 1, the bar
goes only from the screen showing workspace 1. `Super + Ctrl + Shift + Space` adds or removes the workspace
you're on (the same setting). `Super + Shift + Space` still shows or hides the focused screen's bar by hand,
until that screen switches to a workspace that wants it the other way. Saved in `settings.json` (`bar`), applied by `modules/barhide.lua`.

Noctalia is still installed but no longer autostarted.

## Development

`setup/install.sh --packages` installs everything below, then runs `setup/setup-dev.sh`
for the toolchains that don't come from pacman.

| Tool | Installed by | Update with |
|---|---|---|
| docker (+ compose, buildx, lazydocker), go, uv, cmake, ninja, CLI tools | pacman (`setup/packages.txt`) | `sudo pacman -Syu` |
| VS Code (Microsoft build) | AUR (`setup/packages-aur.txt`) | `paru -Syu` |
| Node LTS (+ npm), pnpm, bun | mise (`config/mise/config.toml`) | `mise upgrade` |
| Rust stable, clippy, rustfmt, rust-analyzer | rustup | `rustup update` |
| Python 3 | system python; use `uv` for venvs and tools | `sudo pacman -Syu` |

- Git settings (identity, delta diffs, rebase on pull): `config/git/config`.
  The gh login helper stays in `~/.gitconfig`, which is per machine.
- VS Code: settings and keybindings are not in this repo; they come from VS Code Settings Sync
  (GitHub account). Extensions are listed in `setup/vscode-extensions.txt`.
- VS Code keeps its secrets (logins, tokens) in gnome-keyring: `"password-store": "gnome-libsecret"` in
  `~/.vscode/argv.json`, written by `setup/setup-dev.sh`. Without it VS Code doesn't recognise Hyprland
  as a desktop, finds no keyring and asks to use "weaker encryption" on every start.
- VS Code terminals don't take the editor down when memory runs out: the built-in terminal starts
  each shell with `systemd-run --user --scope` (VS Code setting `terminal.integrated.profiles.linux`;
  shell integration is then loaded from `~/.zshrc`), so systemd-oomd kills that terminal, not
  VS Code. `Ctrl+Shift+C` opens kitty in the project folder instead (`local/bin/kitty-here`, set
  as `terminal.external.linuxExec`), also as its own app. Memory rarely runs out at all: a 16 GB
  SSD swapfile (`system/swap-setup.sh`) takes what overflows zram, so oomd's 90 % swap line is far away.
- Dev servers (`pnpm dev`, `next dev`, tsx watch…) aren't held back by the rest of the desktop:
  CachyOS's ananicy-cpp ran node, bun and deno at idle priority (nice 16, `SCHED_IDLE`), so a first
  Next.js page took 35 s instead of under 2; `system/devspeed/node.rules` puts them at the editor's
  priority. And what runs in a tmux pane (agentmux's terminals and agents) is swapped out last, up to
  3 GB a pane (systemd `MemoryLow`, `setup/systemd/`): a server you left while in the browser answers
  at once, the browser's idle tabs go to swap first. Both need `system/root-setup.sh` once; a dev
  server started before that keeps idle priority until restarted. Check: `chrt -p $(pgrep -f next-server)`
  says `SCHED_OTHER`.
- Your windows come first while every core is busy (`setup/systemd/`, systemd's `CPUWeight`: a share of a full CPU,
  nothing while a core is free): apps 100, a tmux pane (agents, dev servers, tests) 30. Chrome puts each of its
  instances in one slice, the hidden ones agents test with as well: those get 20, one with a window 400
  (`closed-windows.service` sees the window). With nine test browsers and four busy panes a page went from 30 to 60
  frames a second. Check: `systemctl --user show 'app-com.google.Chrome-*.scope' -p Id,CPUWeight`.
  agentmux's app and the tmux server its threads are on have 400 too, its service 100: each moves itself to a scope of its own
  (`lib.own_share`: `app-agentmux.app-<pid>.scope`…), or one an agent restarted would count as that agent's work. Check:
  `systemctl --user show 'app-agentmux.*.scope' -p Id,CPUWeight`.
- Per-project versions: put a `mise.toml` in the project (`mise use node@22`).
- `Super + Shift + C` jumps to or opens VS Code.

## Syncing between PCs

```bash
dotsync                  # save local changes, pull the other PC's, push, relink
dotsync "what changed"   # same, with your own commit message
```

Run it after changing something, and before starting on the other PC. In order: it commits
everything changed here (`git add -A`), pulls the other PC's commits (`git pull --rebase`), pushes,
links any new files (`setup/install.sh`) and reloads Hyprland. When the pull brought a theme change
(`config/themes/`: the other PC switched theme, or changed one's colours), it also runs
`theme apply`, so the bar, terminals and panels follow at once. If both PCs changed the same lines it
stops and names the files to fix. `dotsync` lives in `local/bin/` and is linked into `~/.local/bin`.

Three minutes after a sync, `dotperf --quiet` measures the desktop (below): a notification only if it
got heavier.

What doesn't travel, on purpose: monitor modes (`settings.local.json`), `codesync/machine.json`, the
generated theme files (`config/themes/current/`, made on each PC from the synced palette), agentmux's
window layout and threads (`~/.local/state`), shell history, and anything outside the repo (VS Code
syncs through its own Settings Sync, Chrome through your Google account).

## Desktop health: dotperf

```bash
dotperf          # a minute's measurement of the desktop at idle, against this PC's baseline
dotperf --save   # ... and make it the new baseline (after a deliberate change)
```

What the desktop itself costs: every part running a program from this repo (the bar's scripts, each
panel, the agentmux sidebars, codesync) — its CPU, the processes it starts a minute, its memory. The
first run is the baseline (`~/.local/state/dotperf/baseline.json`, per PC). Worse is red in the table,
and `--quiet` (the daily `dotperf.timer`, and three minutes after `dotsync`) sends a notification
instead: CPU over twice the baseline, 30 more processes a minute, half as much memory again. It
waits for a calm PC and a settled desktop (not right after login). Agents, terminals and apps you run
aren't the desktop and don't count. `setup/install.sh` enables the timer.

## Code backup (codesync)

Code lives on the SSD in `~/code` (fast); `codesync` copies every change to the HDD at
`/mnt/data/code` a few seconds after you save, so a crash loses at most those seconds.

- Runs in the background as a systemd user service, starts at login (`codesync enable`).
- Mirror: the HDD matches the SSD. Anything the sync deletes or overwrites on the HDD is moved to
  `/mnt/data/.code-trash/<date>/` first and kept 30 days.
- Ignore list: `config/codesync/ignore` (`codesync ignore` opens it) — node_modules, .next, dist,
  .venv, caches… A project can add its own `.syncignore`. Ignored files are never copied and are left
  untouched on the HDD. So are build caches: any folder holding a `CACHEDIR.TAG` (Rust's `target/`).
- Safety: nothing runs if the HDD isn't mounted, and an empty `~/code` is never mirrored.
- A sync after a change looks only at the files that changed, so it takes seconds. Everything is compared
  (a full check, minutes) at start, once a day (`full_every`), after inotify loses track (an overflow), when
  the ignore list or a `.syncignore` changes, and on *Sync now* with nothing waiting: rarely, so the HDD can
  spin down. Every 15 min instead on a PC out
  of inotify watches, where some folders aren't watched.
- **Empty code folder, full backup** (new PC, wiped SSD, wrong folder picked): syncing holds, the
  icon turns amber and a notification says so. In the panel press `r` (or run `codesync restore`) to
  copy the backup into the code folder — nothing is deleted — and syncing resumes by itself.

**Waybar:** the sync icon next to the logo shows the state: grey (up to date), white (changes waiting),
blue (syncing or restoring), amber (paused, or restore needed), red (problem). Hover for a summary
(the last sync's time);
click opens the Code Sync panel (a window, `panels/syncgui.py`). At the left what it's doing, the two drives' free
space and the backup in numbers; at the right one of three (`Tab`): *Recent changes* by sync and project (git's own
files only counted), *Folders* by size with what the ignore list leaves out, and *Settings*: the two folders, when to
copy, how long old versions stay (↑↓ pick, ←→ change), the ignore list and the log. Right-click syncs now, middle-click
pauses/resumes.
Timing is stored in `config/codesync/settings.json`.

**Changing the folders:** in the panel's *Settings*, pick *Code folder* (where you work) or *Backup* (where copies
go) and press Enter (or click it). A folder dialog opens; after you choose, the panel shows what the
switch would do to the backup (+ new, ~ changed, − moved to old versions) and applies it on `y`.

| Command | Does |
|---|---|
| `codesync` | status: last sync, errors, paths |
| `codesync pause` / `resume` | hold syncing (changes still noticed, synced on resume) |
| `codesync now` | sync immediately |
| `codesync log` | follow what it's doing |
| `codesync restore` | copy the backup into the code folder (new machine, emptied SSD); never deletes. Alias: `pull` |
| `codesync enable` / `disable` | start / stop the background service |

**On another PC** the folders can be anywhere: `codesync enable` first asks where the code is and
where the backup goes (on the other drive), and saves that to `config/codesync/machine.json`, which is
gitignored, so every PC keeps its own paths while the ignore list and timing stay shared.
`codesync setup` (or the panel) changes them later. If that PC's backup already holds code, run
`codesync restore` first to copy it to the fast drive. Until codesync is enabled on a PC, its waybar icon stays hidden.
The backup drive must be mounted at boot on that PC: an `/etc/fstab` line (this PC's is `system/fstab-data`).
The program is `local/bin/codesync`.

## Projects

Every project in `~/code`, with its git remotes, is recorded in a list, so one command brings them all
back on a new PC or after losing the SSD. The Projects panel browses them: workspace 5's app (a tiled window, class `sami.projects`, like Docker), reached with **Super + Ctrl + P**, `Super + 5` or its workspace button in waybar.

`~/code` is flat: each project is `~/code/<name>`, and its status (Active, Paused, Done…) is in the list,
not in a folder. A folder holds only the repos of one project (`potherbazar/frontend`, `potherbazar/backend`).
Besides those: `templates/`, `notes`, and `inbox/` (scratch: not recorded, not backed up).

**The agents' skills** are a project too: `~/code/skills` (the private `skills` repo), every skill a
folder of its `skills/` (a `SKILL.md` and the files it needs). Only those named in its `in-use.txt` are
used: `setup/install.sh`, and so every `dotsync`, links each of them into `~/.claude/skills`,
`~/.codex/skills` and `~/.config/opencode/skills`, so Claude Code (every account), Codex and opencode all
have them, and unlinks one taken off the list (the skill stays in the repo). A new skill is a new folder
there plus its name in the list. `project-readme` writes a
project's README in the one format all of them share, with a live preview exactly as GitHub shows it.

**The list** is `~/code/.projects/projects.json`, a git repo of its own, **private** on GitHub
(`code-projects`): it names private and organisation repos, so it never goes in this public repo. It has
two copies, GitHub and the HDD (codesync backs up `~/code`, `.projects/` included). It follows `~/code` by
itself: `projects scan` runs at login and each time the panel opens, and commits + pushes what changed.
A folder you move is recorded as moved, also when its repo was renamed on GitHub with it (the scan asks
GitHub what the old URL is called now); a project that isn't on this PC stays listed. A project moved on
another PC is moved here too, at this PC's next scan (each PC remembers where it last saw every repo, so a
PC still on an old layout follows the list instead of writing its old folders back; one with something
running in it waits for the next scan). A `projects` older than the list (dotfiles not pulled yet) doesn't
write it.

| Command | Does |
|---|---|
| `projects` | status: one line per project — here / not cloned / local only, changed files, ahead/behind |
| `projects clone [<list url>]` | **new PC:** fetch the list (from the URL, else your `code-projects`), then clone every listed project that's missing into its folder, with a local branch for every remote branch. Projects already there are left alone. `projects clone <path>` for one |
| `projects scan` | record `~/code` now (`-n`: only show what would change) |
| `projects new <folder>/<name> [--template <t>] [--github <owner>] [--public]` | a new project: git + a first commit (from `templates/<t>`), a GitHub repo (private unless `--public`), recorded |
| `projects add <url> [path]` | clone a repo (default `~/code/<name>`) and record it |
| `projects forget <path>` | drop a project from the list |
| `projects mark <path> <status>` | set its status: `in-progress`, `active`, `testing`, `blocked`, `planned`, `idea`, `paused`, `done` (`none` clears it) |
| `projects init` | once, ever: create the private repo (already done) |

**Local only** projects (a folder with files and no git remote) can't be cloned back: only the SSD and
the HDD have them. The panel and `projects` mark them in amber; put them in git and push to make them safe.
A folder with repos right inside it is a group, not a local-only project, even with files of its own
(`potherbazar/`: its frontend and backend repos, and a `docker-compose.yml` for both, which only the HDD backs up).

**The panel** (`panels/projectsgui.py`): the `~/code` tree on the left (groups fold with ←/→ or a click;
a repo has a repo icon in the folders' icon column and shows its branch when it isn't on main, ● when it has uncommitted changes; a cloud for one that
isn't cloned; ⚠ local only; it follows the list, so `projects delete` / `move` on the command line show
up in a couple of seconds); `/` searches (the matches in their folders, best first); the dropdown above the search shows one GitHub account's or
org's projects only (or other remotes', or the local-only folders), in every section. Under the tabs, **Sort**:
*by folder* (the tree), *by status* (a section per status, under way first: In progress, Active, Testing, Blocked,
Planned, Idea, Paused, Done (folded), then No status), or *Only …* one status's projects. A project's status is the
dropdown left of Pin on its page (or `projects mark`); its row shows it at the right end, in its colour. Statuses
are in the list, so every PC has them, and follow a project that moves. On the right, the selected project:

- **State**, under its name: its branch, then what it needs in the list's own words (`3 changed` · `18 to push` · `5 to pull` ·
  `2 new branches` · `⚠ 1 to merge`) or `up to date`, and when GitHub was last asked. The project on the page is checked again in the
  background every 10 minutes; offline it says GitHub couldn't be reached, and when it last was.
- **Buttons**: **VS Code** (Enter), **Terminal** (`t`), **Agent** (`a`, an agentmux thread there), **Start**; at the right **Sync** (`s`)
  and **GitHub** (`g`); **Clone** for one that isn't here. The `⋯` menu has what's rarely done: What Start runs, Move (`m`), the deletes.
- **Changes** tab: all that this PC and GitHub don't both have, each part with its button: *Not committed* (the files; a click opens
  one in Commit, **Commit…** `c`), *Not pushed* (the commits, by branch; **Push**, `u` for the checked-out one, a new branch is made on
  GitHub; none where GitHub has newer commits too: merge first), *New on GitHub* (the commits and branches **Sync** brings). None of
  it: it says so, over the latest commits. `f` only asks GitHub what's new.
- **Start / Stop** (`r`, or `projects up` / `projects down <path>`): the whole project at once. Start runs its
  docker compose services (`up -d`), each dev command in an agentmux terminal of its own named `▶ dev` (the
  command typed into a shell there: Ctrl+C stops it, ↑ Enter runs it again), switches agentmux to the
  project with its terminals shown, and opens VS Code on it. Stop sends Ctrl+C to those terminals (closed
  once stopped) and stops the services (the containers stay). A green ▶ in the list marks a project running
  something (its services or a ▶ terminal; looked at every 10 s while the panel shows: one `docker compose
  ls` and one tmux listing). **What Start runs…** (in the `⋯` menu; its own popup, `panels/runsetupgui.py`) shows what Start starts: found by itself (compose files up to two
  folders down, with the project's `.env` — or the one its `.env.example` asks for — when the compose file's folder has neither; `package.json`'s `dev`
  script with its lockfile's runner, else a Makefile's `dev` target, else `manage.py runserver`), or edited
  and saved in the list for both PCs: a row per compose file and the `.env` passed to them, a row per dev
  command (its name, the folder it runs in, the command; ✕ drops a row, + adds one), VS Code or not; a file or
  folder that isn't in the project is outlined red. A `.env` the project wants and lacks here (an `.env.example` /
  `.sample` / `.template`… beside it, or the other PC's encrypted copy) is listed in an amber box with **Create**
  (a copy of the example, to fill in on the .env tab, which shows it at once) or **Pull**; Start still starts
  without it but says which is missing. **Save** (`Ctrl+S`); **Reset to what's found** forgets it. `projects running` lists what runs.
- **.env** tab: the project's `.env` files, as the .env panel (`Super + Ctrl + K`) shows them: keys (hidden, edit
  and Save or `Ctrl+S`), the ones its `.env.example` has that it lacks in red, Create from the example, and its
  encrypted copy for the other PC (Push / Pull / pick one when both changed). Its count: files with something to do.
- **Graph** tab: the last 300 commits of every branch as coloured lanes (merges and forks drawn, ◯ is HEAD),
  with branch / remote / tag labels on their commits: a remote label is bright when the local branch of the
  same name is there too. The dropdown shows one branch's history instead.
- **Conflicts** tab, only while there are any: the files to settle, and VS Code to do it in.
- **Branches** tab (Tab switches): each local branch next to its remote, `in sync` (green), `↑ to push`
  (amber, with **Push**), `↓ to pull` (cyan), `diverged` or `remote deleted` (red), `local only` (not on GitHub, its commits in another branch), and the
  remote's branches you don't have locally (`remote only`). A second GitHub repo the folder is connected to has its
  branches folded under its name at the end, apart from yours. **Check out** (refused while there are
  uncommitted changes; a remote one becomes a local branch tracking it), **Pull** (fast-forward, even for a
  branch that isn't checked out). Click a row for its history in the graph.

**+ New** (`n`) makes a project: a name, a folder (an existing group, or *New folder…* to type a path such
as `clients/acme`), and what it starts from: *Empty* (a README and git), a *template* (`templates/*`, copied
without git, dependencies and build output, then a fresh git), *Clone from GitHub* (a repo of yours or your
orgs' that isn't in the list yet, newest push first; type in the dropdown to search; the name defaults to
the repo's) or *Clone a URL* (any repo); a clone gets every branch. Unless it's
a clone, it can also create the GitHub repo (owner: you or one of your orgs; private by default) and push.
It's recorded in the list, which is pushed.

**On a new PC** the panel opens on a setup page when there's no list: the list's URL (your `code-projects`
repo, filled in when `gh` finds it; or paste any) and **Restore**, which clones it, then every project in it,
with a progress list (12 at a time: GitHub is slow per connection from here, not in total; each shows how far its download is and how fast; ✓ / ✗ per project, Stop skips the rest; at the end the list stays until Done). The folder structure is the
list's: before cloning, what's already in `~/code` is matched by remote URL (`git@host:o/r` and
`https://host/o/r.git` count as the same). A listed repo moves to its listed folder; a project the list
doesn't have (an unlisted repo, a folder without git) moves to `~/code/unsorted/` and is added to the list;
a listed folder already taken stays put. `projects arrange` (`-n`: just show) does the same any time. If `gh` isn't logged in, a
button above opens `gh auth login`. *Start a new list instead* creates the private repo from what's in `~/code`; then build the structure with + New
(*New folder…*, *Clone a URL*), one project at a time. Whenever listed projects aren't on this PC, the
header shows **Clone missing (N)**, which uses the same progress list. The panel notices projects
cloned or removed outside it (`projects clone` / `delete` in a terminal) within a couple of seconds.

**The list on the left** has tabs (`1`–`4`): **All** (the pinned projects first, with a pin, in their folders, then the
folder tree; each project once, folders fold with a click, Enter or ← →), **Changes** (uncommitted work or
commits on no remote), **Behind** (GitHub has commits or branches you don't) and **Conflicts** (branches
or files to merge by hand). Each tab says how many it would show; Behind and Conflicts are there only when they'd show some. The counts
follow every repo on their own: a commit, push, pull or fetch anywhere (VS Code, a terminal, an agent) recounts
that repo within a couple of seconds, and coming back to the workspace recounts them all (edits) when it's
been a couple of minutes. **Sync** at the end of the tabs syncs every project; while it runs it counts up
in blue (`12 / 75`) and the list and tabs follow as each repo is done. A row says what needs doing in words, under the name: *17
changed · 3 to push · 5 to pull · 2 new branches · ⚠ 1 to merge* (hover for the details), then the branch
checked out when it isn't the main one (at the right of the name when nothing needs doing). In a filtered tab the projects are one flat list
(by name, or by status with *By status*), with their folder in front of the name (pin a project with *Pin* or `p`;
pins are in the list, so every PC has them). When the panel
opens, and when you come back to it after an hour, every repo not fetched in the last hour is fetched in
the background, 8 at a time, so "behind" is current.

**A project's page** opens with its name (its status, pin and `⋯` at the right; point at the name for its
folder and its remotes' addresses) and under it one line on its state: the checked-out branch, what it needs, and when GitHub was last asked.

**Branches against main.** The *Branches* tab compares each branch to main (the repo's main branch,
whatever it's called). Each is a row (the checked-out one has the dot): its state on **GitHub**, then how it stands
**against main**: `same as main`, `in main` (all of it is in main, which has moved on since), or
`3 not in main` (3 of its commits main doesn't have yet). So a `dev` that's pushed but not merged reads
`in sync`, `3 not in main`. A click on a branch shows its history (Graph).

**Sync with GitHub.** Every branch on GitHub is also a branch here, kept up to date by **Sync** (`s`, one
project) or **Sync all** (in the *Out of date* section's header; 8 projects at a time, progress in the
status line, a summary after). Sync fetches, makes a local branch for every branch on GitHub,
fast-forwards the branches that are only behind, and deletes a local branch whose GitHub branch was
deleted, but only when all its commits are in a branch still there (main, dev…). It **never merges, pushes, forces or stashes**, and
never touches a folder with uncommitted changes: that branch is skipped and the reason said ("commit
them, then sync"). A branch checked out in another folder (a worktree) is left alone too: pull it there. A branch where you and GitHub both have new commits is left as it is and listed in
**Conflicts**. From a shell: `projects sync [path…] [-n]` (`-n`: only say what it would do).

**The sections** on the left: Pinned · Changes (uncommitted `● N`, unpushed `↑N`) · **Out of date**
(`↓N`: commits behind GitHub, all branches together, as `main ↓N` on the page; `+N new`: branches on
GitHub not here yet; *Sync all*) · **Conflicts** (`⚠ N`) · All projects.

**Conflicts tab** (in a project's page, beside Changes): files left with conflicts in the folder (from a
merge or pull you started: resolve them in VS Code, then commit), and every diverged branch: how many
commits each side has, and the files that would clash (or "would merge cleanly"). Merging is yours to
do, in VS Code; the panel only shows where things stand. The branch table's **main** column says
how each branch stands against main.

**Commit…** (`c`, when there are changes) opens a popup like every other panel (`commitgui.py`: the screen blurred behind it, `Esc` or a click outside closes it): a message (subject line, then a body if it needs one;
`Ctrl+Enter` commits; the subject's length beside it, amber past 72), under it the buttons that
commit it, then the changed files (untick what stays
out; each with its `+`/`−` lines, the name before its folder; a filter, and the box beside it ticks or unticks all
it shows; `Space` ticks the selected one), and on the right the selected file's diff (a click on a file,
or `↑↓` in the list: each line numbered, added / removed lines tinted, what's unchanged between folded to
a line that a click opens, a mark beside the scrollbar where each change is, a long line wrapped under its text), in its syntax colours, the changed words marked; the arrow above it opens the file
in a window of its own, **Code** (below); **Discard…** (small, red, above the diff, nowhere near Commit)
asks first, then throws away the changes to the file on the right or to every ticked file (a new file is
removed); they go into a `git stash`, so `git stash pop` in the project brings them back.
**Commit & push N files** (`Ctrl+Enter`; it publishes a branch GitHub doesn't have yet) closes Commit once
done; **Commit** (`Ctrl+Shift+Enter`) only commits and stays open on the files left; at the foot, how many commits are to push: **Push**
pushes the commits not on GitHub yet (**Publish** for a new branch); **Sync** brings GitHub's side down, as
the Projects panel's Sync does (fetch, fast-forward what's only behind, never merge or push). A normal
`git commit`: the project's hooks run. **Write it for me** has a free model write the message from the
ticked files' changes, in the style of the repo's recent commits, through `opencode run` (the free tier only
works from inside opencode). The dropdown beside it picks the model from opencode's free ones
(`mimo-v2.6-flash` at first); the choice is kept in the project list, so every PC uses it
(`PROJECTS_AI_MODEL` overrides it). Only
the diff is sent, from an empty temporary folder, and the opencode session it makes is deleted after;
free models may keep what they're sent, so don't use it on secrets.

The arrow above the code in Commit (and in agentmux's Changes) opens that file in the agentmux app, beside its project's folders
(*The project's files*, under the app).

**Ask** (`?`, or *Ask* in the header) is a chat about your projects (`askgui.py`): when a branch was last
pushed and by whom, what isn't pushed, what's behind GitHub, what changed lately… It starts on the project
selected in the panel ("this project"). The model dropdown is the same as Commit's. The chats are kept:
the side list has them, newest first (*+ New chat* or `Ctrl+N` starts one); a chat's bin deletes it (click
it again within 3 s; deleting the one still answering stops its answer). They stay on this PC, in `~/.local/share/projects/ask/` (only you can read them), since
they hold this PC's project data. It is **read-only**, by
construction rather than by instruction (`asklib.py`):
- the model (opencode, `--standalone`) runs in a **bubblewrap sandbox**: the system read-only, a throwaway
  empty home, network only; `~/code`, `~/.ssh`, git's and `gh`'s credentials aren't there at all. It only
  sees the text the panel writes for it, and can only answer.
- to look further it asks for queries from a fixed list (branches, log, one commit, status, pushes); the
  panel checks every argument against the project list and git and runs fixed read-only commands (no
  shell). *Pushes* are this PC's reflog of the remote branches (pushed from here / fetched) and GitHub's
  push events of the last 90 days (`gh api -X GET`, with who pushed). Each query shows as *looked at: …*.
- what it suggests doing (Sync, Sync every project, Check out, Push, Commit…) comes back as **buttons**,
  checked against the real projects and branches; only a click runs one, through the panel's own code.
  Commit… opens the Commit popup, where you write or check the message and the files.
It's sent the project list, branches, commit messages and authors and changed files' names, never a file's
contents; free models may keep what they're sent. Commit's *Write it for me* runs in the same sandbox.

**Changes, live.** A project's page opens on its *Changes* tab: every changed file (the first 300, then how many more; modified, new,
deleted, renamed; staged or not; a click on one opens Commit on its diff), and the chips above (branch, ahead / behind, how many changed). While
the panel shows, the project's git status is looked at every 2 s (read-only: no index lock), so an edit,
a commit, a checkout or a pull shows up by itself, the graph and the tree's dot too. *Graph* and
*Branches* are the other tabs (`Tab`).

**Move, delete** (at the right of a project's name; each opens a popup over the panel):
*Move…* (`m`) shows the folder tree of `~/code`: pick where it goes, optionally type a new folder to make
inside it and a new name; the line under them says where it ends up. Its HDD backup copy moves with it
(`codesync move`) and the list records it; it's refused while something runs inside the project (a
shell, a dev server, an agent). *Delete* (`Delete`) deletes the folder and drops it from the list,
first saying what only this copy has (uncommitted changes, commits on no remote, stashes); the HDD
backup keeps a deleted copy in codesync's trash for 30 days. *Delete on GitHub*, in the
same trash button's menu, shows only when your GitHub account may delete the repo (admin on it): type the repo's name to confirm; the folder stays,
without that remote (local-only). GitHub can restore a deleted repo for 90 days. The first time, gh
needs the `delete_repo` permission: the popup offers to grant it (`gh auth refresh`). A listed project
that isn't here has *Remove from list* instead. From a shell: `projects move`, `projects delete`,
`projects delete-github`, `projects delete-git` (remove `.git` only), `projects forget`.

The list syncs by itself: every change is committed and pushed, after pulling what the other PC pushed
(a scan, at login and whenever the panel opens, pulls first, and pushes a commit a failed push left
behind). If both PCs changed it at once and the two can't be put together, it says so and leaves the
merge to you in `~/code/.projects`.

The program is `local/bin/projects`.

## Databases

A database client for Postgres, Redis, MongoDB, S3 (AWS or anything S3-compatible: MinIO, R2…) and SQLite,
local or remote. Workspace 6's app (a tiled window, class `sami.databases`): `Super + 6`, `Super + Ctrl + 6`
or its workspace button. The program is `local/lib/panels/dbgui.py`; its drivers are `dblib.py`.

- **Connections** (`+ Connection` or `n`, `e` edits the selected one): a form per kind. For Postgres and
  Redis, paste a `postgres://` / `redis://` / `rediss://` URL and it fills the fields; MongoDB takes its
  connection string (`mongodb+srv://…`). **Test** tries it without saving. **SSH tunnel**: `user@server`
  or a host from `~/.ssh/config` reaches a Postgres / Redis that only listens on that server (key login).
  The list is `~/.local/share/dbclient/connections.json` (hosts and users only: it stays on this PC,
  never in this repo); passwords, keys and connection strings are in the keyring (gnome-keyring).
- **Projects**: the list is grouped by project (a connection's *Project* in its form; the rest are under
  *Other*), what you can open first: a project whose Docker databases are all stopped comes last, folded, and
  unfolds when it starts. The arrow at a group's left, Enter or a double-click folds it; its page on the right
  shows its connections as cards, a click opens one. `Esc` closes the connection form without saving (also from one of its fields).
- **Docker**: the databases running in Docker (Postgres and its variants such as pgvector / PostGIS / Timescale,
  Redis / Valkey / KeyDB / Dragonfly, MongoDB, MinIO as S3) are added by themselves, named after their
  compose service, in a group named after the compose project, with the user, password and database
  their container's environment sets up (`POSTGRES_USER`…, `--requirepass`, `MONGO_INITDB_ROOT_*`,
  `MINIO_ROOT_*`). The window looks when it comes on screen (and `F5` on a group). It connects on the
  published port, else on the container's own address. A Docker connection shows its port (the
  Docker glyph), dimmed with *stopped* while its container is down. A new port or password is picked up
  by itself; the name and group you gave it stay. Deleting one keeps it out of the list for good
  (`~/.local/share/dbclient/docker-ignored.json`).
- **Rename** (`F2`, or *Rename*): a connection's or a group's name is edited where it's shown; Enter saves,
  Esc leaves it. A group renamed to an existing group's name merges into it.
- **The tree** (left): Enter or a double-click opens a connection (a green dot while connected), then
  schemas → tables and views, Redis keys (with their type), databases → collections, buckets → folders →
  files. `/` filters the list: projects, connections (by name, type or address) and what was read inside them,
  folded or not (or, when the right side lists a schema's contents, searches those); on a Redis connection, Enter in the filter asks the server for keys
  containing it. The dropdown under it shows one kind of database only (*All types* by default). Redis keys and S3 files come a page at a time: open *more* for the next.
- **What's inside**: a schema, a Mongo database or an open connection of any kind shows what it holds on the
  right, as a grid with a search box: type to narrow it (`/` goes to the box), click a name to open it, or
  Enter for the first match. A Redis connection lists its keys (*More keys* for the next page); an S3 bucket or
  folder keeps its file table, with the search box above it. Those two come a page at a time, so their search
  asks the server: any part of the name, any case, up to the first 500, files however deep.
- **Back**: the button above the heading (`Alt + Left`, or `Backspace` outside a text box) goes to the place
  you picked before, its search as you left it; from a query's results, to what the query ran on.
- **The right side**: the selected table / key / collection / file with its size and columns (a bucket or
  folder: every file under it, however deep, with its size and date; an image file, picked in the tree or
  in that list, shows beside the table), a page at a
  time, and the selected row in full beside it. **Pages**: `«` `‹` `›` `»` (or `[` `]`), *rows 1,201–1,400
  of 3,000*, a page number to type (Enter), and 50 to 1000 rows a page. A table, a Redis list or sorted set
  and a Mongo collection jump to any page; a Redis hash / set / stream and a query's result go page by page
  (a query's pages are kept: going back doesn't run it again; its total shows once the last page is in).
  Postgres counts a table exactly when that's quick (else the planner's estimate, `~`). The **query box** (one line until you click in it) runs SQL, a Redis
  command (`HGETALL session:42`) or, on a collection, a Mongo filter `{…}` or pipeline `[…]`:
  **Ctrl + Enter** runs it, or just the selected part. **Stop** cancels a long Postgres / SQLite query.
  Full access: what you run applies at once. S3: Download, Upload…, Delete; Redis: Delete (click twice).
- **Changing rows** (under the table, for what it shows): **+ Row / Document / Field / Item / Member / Entry**,
  **Edit**, **Delete**, on one row or several: tick the checkbox beside each row (**All**: the whole page),
  or Ctrl / Shift + click, Ctrl + A; Enter or
  a double-click edits a row, `Del` deletes the picked ones (Delete asks twice). The form (Ctrl + Enter
  saves, Esc leaves) writes only the fields you change: a new row gets the database's defaults for the
  rest, an edit of several sets those fields on each and leaves the others. Postgres reads what's typed as
  the column's type (`2024-05-01`, `{a,b}` for an array, JSON), as psql would; **NULL** beside a field that
  can be one; a computed column is greyed out. One edit is one transaction: all of the rows change, or none.
  A table without a primary key is told apart by the row's place (`ctid`; SQLite: `rowid`); a table is
  shown in its primary key's order, so an edited row stays where it was. Views and query results are read-only.
  - MongoDB: a document is JSON as mongosh writes it (`{"$date": …}`, `{"$oid": …}`); its edit replaces it
    (its `_id` stays), a list `[{…}, {…}]` adds several; several documents get `{"field": value}` set on each,
    or an update such as `{"$inc": {"n": 1}}`.
  - Redis, inside a key: a hash's fields, a list's items, a set's or sorted set's members (several: one
    value / score for all), a stream's entries (add, delete), a string's value. **+ Key** on a Redis connection
    makes one (its type, value, expiry); **Edit key** renames it or changes when it expires.
  - S3, in a bucket or folder's file list: **Upload…** takes several files; Edit renames a file (`a/b.txt`
    makes folders) or moves the picked ones into a folder; never onto a file that's there. **Replace with a
    file…** (in one file's Edit, or *Replace…* on a file picked in the tree) uploads one from this PC in its
    place: same name, new contents.
- **Several in the tree** (Ctrl / Shift + click): connections → *Move to group* or delete them all (the
  databases themselves are untouched); one Redis connection's keys → *Set expiry* or delete; one S3
  connection's files → delete. `Del` deletes them too (twice).
- **Diagram** (`d`, or *Diagram* on a Postgres connection, schema or table, or a SQLite file): the schema's
  tables and the keys between them, inside the panel. Drag to move, scroll to pan, `Ctrl` + scroll to zoom (`+`
  `-`, `0` shows everything), drag a table to put it elsewhere, click one for its columns, keys and indexes (and
  the tables it's tied to: a click goes there); *all fields* / *keys* / *names*: how much of each table shows;
  *Export* saves a PNG in Downloads. It's painted on one canvas by a worker (DevFlow's diagram), so it keeps 60
  frames a second with hundreds of tables; while it shows, the window is solid (no blur behind it). The bar above
  it: the schema picker; **search** (`/`): only the tables whose name has it (just that one on an exact name);
  **Related** (`r`) adds the tables they join, by a key or by a column that only stores their id without one
  (`impersonated_by` → user: guessed from the name and the key's type, its key named `guessed: …`); *All tables*:
  the search cleared and every table in view; *Close* or `Esc`. The panel hands the page the schema from memory,
  nothing goes over the network. Needs `webkitgtk-6.0` (in `setup/packages.txt`).
- **Ask** (`a`, or *Ask* in the header): a popup like the other panels (`dbaskgui.py`), an AI about the
  connection and what's selected (`dbagent.py`; the System agent's model and machinery: opencode in a
  sandbox with no files, only the panel's tools). It reads on a connection of its own and can't change
  anything: one statement in a read-only transaction that's rolled back (Postgres), the file opened
  read-only (SQLite), reading commands only (Redis), find / aggregate without `$out`, `$merge` or
  JavaScript (MongoDB). *Put in query box* under a query it suggests sends it to the Databases window's
  query box and closes Ask; a write from it needs a second Run. **AI sees data** (per connection, off by
  default): off, the model only gets the structure (tables, columns, types, indexes, counts, Redis key and
  S3 file names), never rows or values; on, it can query the data, which is then sent to the model (free
  models may keep it). It never gets the host, user or password. Chats are kept per connection in
  `~/.local/share/dbclient/chats/` (for you only), deleted with the connection.
- **Light on the PC**: nothing runs until you open the workspace, and nothing polls. A connection opens
  when you use it and closes, with its tunnel, after 3 idle minutes. Each one does its work in a thread of
  its own, so a slow server never freezes the window. A driver's library loads the first time you open
  one of its kind.

## Files

Files (`Super + E`, `Super + Shift + F`, workspace 7; `local/lib/panels/filesgui.py`) is the file
manager: a GTK panel in the panels' look, so it follows the colour theme. It's the default for folders
(`sami-files.desktop` in `config/mimeapps.list`): `xdg-open` of a folder, a browser's "show in folder", a
run of `filesgui.py <folder>` all open the running one there. Dolphin is still installed (it lands on
workspace 7 too).

- **Left:** Places (home, the XDG folders, `~/code`, `~/dotfiles`) and Drives (`/`, what's mounted under
  `/mnt`, `/media`, `/run/media`). **Top:** back, forward, up, the path as crumbs (a deep one shows its last three folders after an …; click one to go there;
  click beside them or `Ctrl+L` to type a path), a filter (`/` or `Ctrl+F`: names containing what you type;
  the first match is selected, `↑` / `↓` move through the matches while you keep typing, `Enter` opens one),
  **+** (a new folder or file: the way in when the folder is too full to right-click its empty part), the
  details button.
- **The folder:** a table (name, size or a folder's item count, modified, type), folders first, sorted
  by a click on a column. The folder is watched: changes made anywhere show by themselves.
- **List or grid:** the two buttons beside the filter, or `Ctrl+1` / `Ctrl+2`. The grid shows icons, and pictures as
  themselves (a video too, when another app has made its thumbnail; a big photo's small version is kept in
  `~/.cache/thumbnails`, so it's there at once the next time). It has no columns to click: the button left of
  the two sorts it (the same one again turns the order round). What's selected and the order stay when you switch.
- **Details** (`Ctrl+I`, the button at the top right, or Details in the right-click menu): a pane on the right
  for what's selected, or the folder you're in when nothing is — type, size (a folder's added up as you
  watch: its files and folders, links not followed, not into another drive), where the folder is, what a link
  points to, modified / created / opened, what you may do with it, owner, MIME type, a picture's size in pixels.
  *Open*, *Rename* and *Trash* are buttons there. Several selected: how many and what they add up to. While it's
  open the table leaves out the type, so names have the room. It stays open (or closed) next time.
- **Keys:** `Enter` open (a file in its default app), `Backspace` / `Alt+←` back, `Alt+→` forward,
  `Alt+↑` up, `F2` rename, `Ctrl+Shift+N` new folder, `Ctrl+N` new file, `Del` to the trash, `Shift+Del` delete permanently
  (asks), `Ctrl+C` / `Ctrl+X` / `Ctrl+V` copy / cut / paste, `Ctrl+Shift+C` copy the path, `Ctrl+H` hidden
  files, `F4` a terminal here, `F5` reload, `Esc` clears the filter or the selection. Right-click a file or
  the empty part for a menu (both offer New folder / New file). Drag across the files (from a row or the empty part) to select several.
- **Archives:** opening one (double click, `Enter`) or *Extract here* (`Ctrl+E`, in the menu of a zip, tar.gz / xz / zst / bz2, 7z, rar…): an
  archive holding one thing comes out as that thing, one holding several as a folder named after it.
  *Compress to zip…* (`Ctrl+Shift+E`) zips what's selected, asking for the name. Both by `bsdtar`.
- Copy and cut put the files on the clipboard as file URIs too, so they paste into other apps; files another
  app copied paste here. A name that's taken gets " (2)". A drive without a trash (NTFS, `/tmp`) asks
  before deleting for good. It remembers the last folder, list or grid, the hidden-files choice and whether the details
  pane is open (`~/.local/state/files`).

**The password prompt.** When something needs your password (pkexec, starting a system service, mounting
a disk), a popup in the panels' look asks for it (`polkitgui.py`, polkit's agent, the user service
`polkit-agent.service`): what wants it, the command pkexec will run, who to authenticate as when there's a
choice, then the password, in the login screen's field (squares popping in, amber for Caps Lock, a sweep while
it's checked, red and a shake when wrong, green when right). Enter or the arrow (in Modern the Authenticate button) authenticates, Ctrl + H shows the
password, Esc or Cancel says no; a wrong password asks again. Details
shows the polkit action. polkit's own helper checks the password; if the prompt can't start,
hyprpolkitagent does the job instead (its prompt is styled by `hypr/hyprtoolkit.conf`).

**The file picker.** The Open / Save dialogs apps show (a browser's upload and Save as, VS Code's Open
Folder, GTK apps…) are Files windows too (`pickergui.py`): the same places, path, list or grid, and theme, the
app's file types as a filter, and for Save a name field (a click on a file takes its name; saving over one
asks first). It opens like every panel popup: the screen blurred behind it, pinned above it. `Enter` or a double click chooses; `Esc`, Cancel, a click outside it or a workspace switch cancels. It only picks: rename, trash and
paste are off (a new folder is allowed). It remembers its own last folder (`picker.json`). Another colour theme
or style and it quits once no dialog is open, so the next one opens in the new look.
How it's wired: it's the FileChooser backend of xdg-desktop-portal, a D-Bus service started on the first
dialog (`local/share/dbus-1/services/`), registered per user (`local/share/xdg-desktop-portal/portals/sami.portal`)
and chosen for Hyprland in `config/xdg-desktop-portal/hyprland-portals.conf` (GTK's picker after it, if it's
missing). `GTK_USE_PORTAL` / `GDK_DEBUG=portals` (`config/uwsm/env`) send GTK apps' dialogs there too. On a
PC where it's new, log out and in once (or `systemctl --user restart xdg-desktop-portal`).

**Open with…** The app chooser (Images' / Videos' / Documents' `o`, a browser opening a download, any app
asking the portal which app to use) is a panel too (`openwithgui.py`, shown by the same service as its
AppChooser backend): the apps the portal offers for the file's type with their icons, the default marked in
amber (two apps of one name show their ids). Type to filter, `↑` / `↓`, `Enter` or a double click opens it
with that app; `Esc`, Cancel or a click outside it doesn't.

## Screenshot & draw

`Super + Shift + D` (or `Ctrl + PrtSc`; `local/lib/panels/shotgui.py`) freezes every screen, you pick a part, and draw on it
right there. The quick screenshot stays on `Super + Shift + S` / `PrtSc`. The same shortcut again cancels.

- **Pick:** drag an area, click a window, or `F` for the whole screen. `T` starts it again in 3 seconds, to open a menu
  first. Afterwards its handles resize it, and a drag outside it picks another part; what's drawn stays.
- **Draw:** `P` pen, `M` marker, `L` line, `A` arrow, `R` box, `O` circle, `T` text (`Enter` ends it, `Shift+Enter` a new
  line, a click on a text goes on with it; the usual editing keys work: `Ctrl+Backspace`, `Ctrl+←/→`, `Shift` to select…), `N` step numbers (1, 2, 3…), `H` hides a part in large squares. `Shift` held:
  straight, square, round. `F` fills boxes and circles, the wheel changes the thickness.
- **Change:** `V`, then drag a drawing to move it, or click it and pick a colour, turn the wheel, or press `Delete`.
  `Ctrl+Z` / `Ctrl+Shift+Z` undo and redo. For a password use a filled box: squares can sometimes be guessed back.
- **Then:** `Enter` saves it to `~/Pictures/Screenshots` and copies it, `Ctrl+C` only copies, `Ctrl+P` pins it (it stays on top
  on every workspace: drag it, also to another screen, the wheel resizes it, a double click or its pen goes back to drawing on it, with everything still there to change, and a right click closes it), the phone button saves it and opens
  LocalSend with it. `Esc` closes; with drawings, twice.

The tool, colour and thickness are remembered (`~/.local/state/screenshot`).

## Images

Images (`local/lib/panels/imagegui.py`) is the image viewer, the default for pictures (`sami-images.desktop`
in `config/mimeapps.list`): opening a picture in Files (`Enter`), `xdg-open`, a browser's download… shows it
there, in the panels' look and colour theme. `imagegui.py <picture>` shows it and the other pictures in its
folder; several files, just those; a folder, its pictures. A running viewer takes what's opened next. Anything
GdkPixbuf / glycin reads: JPEG, PNG, GIF and WebP (animated too), SVG, AVIF, HEIC, JPEG XL, TIFF, BMP, ICO…

- **Move:** `←` / `→`, `Space` / `Backspace`, `PgUp` / `PgDn`, the mouse's back / forward buttons, `Home` /
  `End`; or a click in the thumbnail strip (`t`). Sorted by name (numbers by value), date or size (menu).
- **Zoom:** the wheel (at the pointer), a pinch, `+` / `−`, `0` fitted (never past 100 %), `1`–`4` that many
  times 100 %, a double-click 100 % there and back. Drag to pan; zoomed past the window, the arrows pan.
  Shrunk it's mipmapped, from 200 % it shows sharp pixels.
- **Turn:** `r` / `Shift+R` rotate, `h` / `v` flip; `Ctrl+S` writes that into the file (ImageMagick).
- **Show:** `f` / `F11` / the header's Fullscreen fullscreen (`Esc` leaves it), `s` slideshow (`[` / `]` slower / faster), `i` info
  (file, pixels, the camera's EXIF), `b` background behind transparency (panel, checkerboard, light), `p`
  pauses an animation.
- **Do:** `F2` rename, `Del` to the trash, `Ctrl+C` copy the picture, `Ctrl+Shift+C` its path, `w` set as
  the wallpaper, `e` show it in Files, `o` open with another app, `Ctrl+O` open, or drop files on it.
  Right-click for all of it. `Esc` / `q` closes.
- The folder is watched (a new screenshot shows up). It remembers the panes, the background, the sort
  and the slideshow's pace (`~/.local/state/images`). imv is still installed.

## Videos

Videos (`local/lib/panels/videogui.py`) is the video player, the default for video and music files
(`sami-videos.desktop` in `config/mimeapps.list`): opening one in Files, `xdg-open`, a browser's download… plays
it there, in the panels' look. mpv does the playing (`libmpv.py`: its renderer draws into the window, hardware
decoding where the GPU has it). `videogui.py <file>` plays it, then the rest of its folder; several files, just
those; a folder, its videos. A running player takes what's opened next.

- **Play:** `Space` / `k` or a click play / pause, `←` / `→` 5 s, `Shift` 30 s, `j` / `l` 10 s, `0`–`9` jump to
  that tenth, `Home` the start, `,` / `.` a frame back / on, drag the bar.
- **Sound:** `↑` / `↓` or the wheel volume (to 150 %), `m` mute; `a` the next audio track.
- **Show:** `f` / `F11` / a double-click fullscreen (the bar floats over the picture and hides with the pointer;
  `Esc` leaves), `c` the next subtitles (or off), `[` / `]` slower / faster, `Backspace` normal speed, `r` loop
  the file, `i` info (codecs, size, the decoder), `t` the playlist (numbered, each file's type and size,
  the playing one marked and kept in view).
- **Live captions:** `Shift+C` (or the CC button) writes what's said at the bottom of the picture, for any
  file, as it plays: whisper.cpp (`whisper-server`, package `whisper-cpp`) hears the sound up to a minute ahead
  of the playhead, so the lines come in time; a seek starts it again there. Only the speech is heard (a voice
  finder skips music and quiet, where whisper made lines up), in one language per file: yours (the locale) until
  what's heard is clearly another, then that one. A line whisper doubts, or a bare tag like `(music)`, isn't
  shown — speech in a language the model can't follow shows nothing rather than nonsense. Right-click →
  Captions in English translates. It runs only while captions are on (on 3 of the 4 cores, at low priority);
  the models (whisper's multilingual base, ~150 MB, and silero, ~1 MB) are downloaded the first time, to
  `~/.local/share/videos` (`captions.py`).
- **Do:** `n` / `p` (`PgDn` / `PgUp`, the mouse's back / forward buttons) next / previous, `s` a screenshot to
  `~/Pictures/Screenshots`, `Ctrl+Shift+C` copy the path, `e` show it in Files, `o` open with another app,
  `Del` to the trash, `Ctrl+O` open, or drop files on it. Right-click for all of it, tracks and speeds
  included. `Esc` / `q` closes.
- Each file resumes where it was left (`~/.local/state/videos/watch_later`); one watched to the end starts
  over, and the next in the folder plays. The folder is watched (a finished download joins the list). It
  remembers the volume, mute, the playlist pane and live captions (`~/.local/state/videos`). mpv is still installed.

## Documents

Documents (`local/lib/panels/docgui.py`) is the PDF viewer, the default for PDFs (`sami-documents.desktop` in
`config/mimeapps.list`): opening one in Files, `xdg-open`, a browser's download… shows it there, in the panels'
look. Poppler draws the pages (in a thread of their own, only those near the view; the paper stays white
whatever the colour theme). A running viewer takes what's opened next.

- **Move:** scroll, `Space` / `PgDn` / `→` on (the rest of a page first), `Shift+Space` / `PgUp` / `←` back, `↑`
  / `↓` a little, `Home` / `End`, `g` go to a page, the mouse's back / forward buttons; `t` the outline (the
  document's chapters, a click jumps there). A page link jumps, a web link opens in the browser.
- **Zoom:** `w` fit the width (the default), `z` fit the page, `+` / `−` or `Ctrl` + the wheel or a pinch,
  `1` printed size.
- **Show:** `f` / `F11` / the header's Fullscreen: a page fills the screen and `←` / `→`, `Space` or the
  wheel turn them, as a presentation (`Esc` or a double-click leaves).
- **Find:** `Ctrl+F`, `Enter` the next match, `Shift+Enter` the previous; matches amber, the current one
  blue; `Esc` clears them.
- **Do:** `Ctrl+C` copy the page's text, `Ctrl+Shift+C` its path, `i` info, `e` show it in Files, `o` open
  with another app, `F5` reload, `Ctrl+O` open, or drop a file on it. Right-click for all of it. A locked
  PDF asks for its password. `Esc` / `q` closes.
- The file is watched: rewritten (a LaTeX build), it's read again at the same place. Each file reopens at
  its page and zoom; the outline pane is remembered (`~/.local/state/documents`).

## LocalSend (phone transfers)

`Super + Ctrl + D` opens LocalSend: send files, folders or a message to the phone, and take what it sends.
Our own (`local/lib/lsend/lsend.py` + the window `local/lib/panels/lsendgui.py`), speaking the LocalSend
protocol: on the phone install the **LocalSend** app (Android, iPhone), be on the same Wi-Fi, and this PC
shows up in it under its hostname; no LocalSend package on the PC.

- **Send:** pick the device on the left (scan with `r` if it isn't there: open LocalSend on the phone
  first), drop files or folders on the window, `Ctrl+O` files / `Ctrl+Shift+O` a folder, `Ctrl+V` pastes
  files copied in Files or text; or type a message (a link, a code). `Enter` sends; the phone asks its user
  to accept. `lsend send <file>…` opens the window with those picked.
- **Receive:** send from the phone to this PC. The window opens (with a notification) and asks: `y` / Accept,
  `n` / Decline; nothing is saved without it (unanswered for 90 s = declined). Files go to `~/Downloads`
  (`name (2).ext` if taken; a folder keeps its folders); a file that arrives short of the size the phone
  announced fails instead of being kept (an empty JPG opened in the browser: there was no picture to read
  its type from). Uploads with or without a length (chunked) both work. A message shows with Copy. Activity lists both
  ways with progress, Cancel, Open, Show in Files.
- **The bar:** while files go either way, a send icon with the % shows in the bar (amber while a device
  waits for Accept; a click opens the window). Closing the window never stops a transfer: the service runs it.
- **A phone without the app** (`b`, Phone without the app): a code to scan (it takes the page's place until
  the phone is there, or Done) opens LocalSend in the phone's browser (`local/lib/lsend/web.html`, served by the service on the same port; the browser warns about this
  PC's own certificate once: Advanced → Proceed). While that page is open the phone is in Devices (a globe),
  and both ways work as with the app: what the PC sends shows on the page to Save (the browser's own
  download, with a one-time key; several files come as one zip, folders kept and stored as they are, as a
  phone's browser holds or drops a burst of downloads (100 at once: 5 came). The browser's download manager
  runs it, so it goes on with the page closed or the screen off; if the browser holds it, allow it or tap
  Continue; the card shows how far it is, its speed and time left, as the PC serves it) or Decline; Choose files / a message on the page land in `~/Downloads`
  without an Accept here (only who scanned this PC's code has the page; the app's transfers still ask). The code lasts until you log out; the page
  keeps it for that tab only. Closing the page takes the phone off the list (a download already running goes on). On the page, each Send files
  is a transfer of its own (progress, speed, time left, which file goes, Cancel; the screen stays on meanwhile,
  as a locked phone freezes the page and its upload), so several run at once; Activity lists both ways, newest first.
- **Several at once:** transfers no longer wait for each other, in either direction or from either kind of
  device (the app's ask each on their own card).
- **Safety:** HTTPS with this PC's own certificate (`~/.local/share/lsend`, made once, never in the repo);
  only private-network addresses are answered; before sending, the device's certificate must match the
  fingerprint it announced; an upload needs its session's token from the address that asked; received
  names can't leave `~/Downloads`.
- **The service:** `lsend.service` (a user service; `setup/install.sh` runs `lsend enable`) announces this
  PC and receives; it waits on its sockets, no timers. `lsend status` shows this PC's name and the devices
  seen. The firewall must let the phone in: `system/root-setup.sh` opens port 53317 (TCP + UDP) to private
  networks only. Another name than the hostname: `{"alias": "…"}` in `~/.local/share/lsend/settings.json`.

## Mirror (screens with the phone)

`Super + Ctrl + C` opens Mirror: this PC's screen on the phone, or the phone's screen on this PC, each driven
from the other side, and nothing of it kept on either. The bar shows a screen-and-phone icon while either is on
(blue: waiting for the phone; amber: the phone is watching this screen, or is shown here); a click opens the
panel. The panel has a tab each way (`1`, `2`). `mirror` (`local/lib/mirror/mirror.py`) does the work; each
way runs as a transient user unit (`mirror-share`, `mirror-phone`), so it carries on with the panel closed.
`mirror stop` ends both.

- **This PC on the phone** (`s`): switch on Share this screen and scan the code with the phone. The screen
  opens in the phone's browser, with no app: tap = click, long press = right click, two fingers = scroll,
  drag = drag. The bar at the top (`≡`) has Keys (the phone's keyboard types on the PC), Esc, Tab, Super,
  Screen (the next screen; or pick it in the panel), Sound (on from the start: the PC's sound plays on the
  phone) and End. Only one phone at a time; the PC gets a notification when it connects and when it leaves.
  Sharing stops by itself after 10 minutes with no phone watching.
- **Files, both ways** (instead of LocalSend, while the phone is connected): the page's Files button (in the
  `≡` bar) sends the phone's files to `~/Downloads` (Choose files; progress per file; names kept, never
  outside `~/Downloads`, a GiB of space always left), and lists what the PC offers: Send files… in the panel
  (or `mirror send FILE…`), then Save on the phone. A saved file is fetched into the page first, so the
  phone's download list never holds an address with the share's code. Offers last as long as the share.
- **The phone as a second screen** (`e`, or The phone shows → A second screen, then Share this screen): the
  phone gets a screen of its own instead of a copy of this one: a headless output named `PHONE`, made at the
  phone's own size (landscape, scaled to about 720 rows) right of this screen once the page connects. Move
  windows and workspaces to it as to any screen; when sharing stops the screen goes and its windows come back.
  Hyprland 0.56.2 crashes if a screen is removed while a capture (wayvnc) is still open on it, so `mirror`
  always stops wayvnc and waits for it before removing or resizing that screen.
- **Over the USB cable** (`c`, or Connect by → USB cable, before Share this screen; either way above): no
  Wi-Fi and no code to scan. With USB debugging on (see below), plug the phone in and allow it; the page opens
  in the phone's browser by itself (`adb reverse`: the PC's port 53321 is the phone's `localhost`), less lag
  than Wi-Fi. Unplug and plug in again to reopen it. adb runs its own server and key for the share, both gone
  at the end. Not at the same time as the phone on this PC over USB (two adb servers would fight over it).
- **The phone on this PC** (Android, `w` / `u`): once on the phone, turn on Developer options (About phone →
  tap Build number 7 times) and USB debugging. Over Wi-Fi: Show code, then on the phone Developer options →
  Wireless debugging → Pair device with QR code (or Pair with pairing code, and type its address and code in
  the panel). The QR code needs the phone to be heard over mDNS: a router that keeps multicast from Wi-Fi
  to wired devices hides it, and after 20 s the panel says to use the pairing code, which works there (the
  phone's debugging port is then found by trying its ports). Over USB: plug it in, Connect, and allow USB debugging on the phone, leaving "Always allow" off.
  The phone shows in a window (scrcpy) with its sound; the mouse and keyboard drive it. Close the window or
  Stop (`x`) to end.
- **Nothing kept:** everything a session needs is in `$XDG_RUNTIME_DIR/mirror` (in memory) and is deleted at
  its end. On the phone, the page has no cookies or storage and is never cached, and its one-time code is
  taken out of the address. Open it in a private tab (Chrome: a new Incognito tab, then the camera in its
  address bar) and nothing at all stays; a normal tab keeps only the bare address in its history. The
  certificate is made for that share only, so the browser warns that the connection isn't private: Advanced
  → Proceed. On the PC, the phone's clipboard isn't synced (it would land in the clipboard history). adb uses
  a fresh key and its own server each session, both gone at the end, and Wireless debugging is switched off
  on the phone afterwards. Android still lists a Wi-Fi pairing under Paired devices until you forget it, but
  that key can't be used again.
- **Safety:** HTTPS on port 53321, answered only to private-network addresses, every connection needs the
  share's one-time code; wayvnc listens on a Unix socket only. `system/root-setup.sh` opens 53321 (TCP) to
  private networks.

## Downloads (download manager)

`Super + Ctrl + J` (or the download icon in the bar) opens Downloads: what's downloading and what has, with
each one's progress, speed, time left and connections. Chrome's downloads come here by themselves; a link
pasted (`Ctrl+V`) or typed at the top is downloaded too (`downloads add <url>…` from a terminal).

- **Faster:** aria2 does the downloading — 8 connections per file (pieces from 2 MB; a server that allows only
  one still works), 5 downloads at once, the rest queued. 8 fills a 100 Mbit line (kernel.org: 45 s with one
  connection, 13 s with 8); 16 was no faster and got this PC banned by a server that counts connections. Magnet and torrent links work too
  (no seeding afterwards). Everything goes to `~/Downloads`; a name already there gets `.1`.
- **Two networks at once:** with a second way to the internet up beside the cable — the PC on a phone's
  hotspot (Wi-Fi) or the phone's USB tethering, on mobile data — a download goes over both and their speeds add
  up (aria2 spreads its connections over the networks). Everything else on the PC is shared too (browsing, `git`,
  `npm`, updates): each new connection goes out one network or the other by the address it's for, two in three over
  the main one, so a site stays on one network and one stream is no faster, many at once are. Containers, VMs and IPv6
  keep to the main network, and so does everything while a VPN is up. A network that stops answering is left out until
  it's back (asked every 10 s). **On a phone's hotspot this spends mobile data** on everything, not only downloads: its
  switch takes it out. The panel then shows a **Networks** strip: each network's share of the speed, the data the extra
  one has brought (mobile data), and a switch to take it out. It needs `system/root-setup.sh` once (a
  NetworkManager hook and `netshare.service`, both in `system/netsplit/`); until then
  the strip says so. A phone that is itself on your home Wi-Fi gains nothing: it's the same line.
- **The bar:** an icon appears while something downloads, with the overall %; green when it's finished,
  red when one failed, until the panel is opened. The tooltip has the count and the speed.
- **The panel:** Pause / Resume / Cancel (the partial file goes too) per download, Pause all / Resume all
  (`Space`); finished ones get Open, Show in Files; a failed or cancelled one Retry (same cookies, same
  referrer). A notification says when each finishes or fails. Unfinished downloads resume after a restart
  or a reboot (aria2's session in `~/.local/state/downloads`).
- **Chrome:** our extension, *Desktop Companion* (`local/lib/chrome/`, one extension for everything this desktop needs of
  Chrome, a file per job: downloads, tabs, YouTube, the agents' `my-chrome`), hands each download to the manager — the
  link, the name Chrome would give it, the page it came from and the site's cookies (so logged-in downloads
  work) — over native messaging (`native-host.py`), then cancels Chrome's own. If the manager isn't running,
  Chrome keeps the download. `blob:` / `data:` downloads (made inside the page) stay in Chrome. A download
  that only works once (a one-time link) may fail in the manager: Retry won't help there, use the browser's
  Save as from the page.
- **Background tabs stay dormant:** the same extension discards a tab opened in the background (a Setups
  restore, a saved tab group, Chrome's own restore, a link opened in a new tab) as soon as its address is known:
  no page runs until you go to it, then Chrome loads it. Until then it shows its address, not its title or icon.
- **YouTube's next / previous for the desktop:** it also gives YouTube pages the Media Session's next / previous
  (`youtube.js`, where YouTube leaves them empty), so the bar's player card and the media keys go to
  the next video or the one before.
- **Setup:** `downloads enable` (run by `setup/install.sh`) starts `downloads.service`, packs the extension
  with this PC's own key (`~/.local/share/downloads/chrome`, never in the repo) and registers its
  native hosts. `system/root-setup.sh` then force-installs the extension by Chrome policy, from the service on
  `127.0.0.1:53319` (localhost only); Chrome shows it as installed by your organisation. A change to the
  extension needs its `version` raised in `manifest.json`, then `downloads enable`; Chrome picks it up within
  hours, or at once with Update in `chrome://extensions`. It finds updates through the manifest's `update_url`
  (the policy's address only installs it): an install from before 1.4 has none and never updates. Reinstall
  such a one by taking the policy away for a moment (Chrome watches the folder, uninstalls it, installs it again):
  `sudo sh -c 'd=/etc/opt/chrome/policies; mv $d/managed/downloads.json $d/downloads.json.off && sleep 20 && mv $d/downloads.json.off $d/managed/downloads.json'`.
- **The service:** reads aria2's state once a second only while something downloads; idle, it waits. It
  writes the bar's JSON (`$XDG_RUNTIME_DIR/downloads-bar.json`) and signals waybar (`RTMIN+12`) only when
  what the bar shows changes. `downloads status` lists what's there.

## Ports

`Super + Ctrl + O` (`panels/portsgui.py`): everything listening on this PC, one row a port: who can reach
it (**this PC** only, or the **network**, amber), what it is and how long it's been up. A dev server shows
its project in `~/code` (the folder it runs in), then its program (`next-server`, `vite`, `http.server`); an
app or service its name (its cgroup, as the System panel's Apps tab names it); a Docker container its name
and compose project; root's services (DNS, mDNS…) are named by their port. The chips (`f` cycles) show
**All**, **Dev** (your processes in `~/code` and agentmux terminals), **Docker** or **System**; `/` searches; the
list can be ordered by kind, port, name or newest first. The random high ports apps (VS Code, Chrome, the agents)
open for themselves are left out and counted under the list: **Show all** (`a`), or a search, has them too. The
selected row has the buttons (its tooltip the PID and the whole command):
**Open** (Enter) opens `http://localhost:<port>`, **Copy URL** (`y`), **Stop** (`d`, twice within 3 s):
SIGTERM to the process (its whole job when a shell started it, so `pnpm dev` and its node stop together),
`docker stop` for a container; root's services can't be stopped here. One that still listens after Stop gets **Kill**
in its place (`Shift + D`: at once). It asks `ss` every 2 s while open
(docker at most every 10 s), nothing when closed.

## Unused

`Super + Ctrl + Shift + U` (`panels/unusedgui.py`): what runs on this PC and isn't used, what it holds in memory, and stopping it. Everything
that runs is in one of four lists (`f` goes to the next, `/` searches them all), each with why it's there. A row has the app's or agent's own logo, or its kind's icon, and its kind in that kind's colour:
agent thread, app, panel (this desktop's own windows), terminal, background app, command, dev server, container, service (yours), system service (root's), desktop.
The dropdown beside the search shows one kind only; the numbers, the line on top and *Stop all* are then that kind's.


- **Unused:** nothing used it for an hour (the dropdown: 30 minutes to a day). An app is used while one of its windows is in view, it plays sound
  or works hard; an agentmux thread when something was last said in it; a command an agent left running while it uses real CPU; a dev server
  and a Docker stack as `devservers` and `stacks` say; Docker and the VM's services while a container or the VM runs.
- **Standby:** quiet because that's its job (the code backup, LocalSend, downloads, the apps kept open on their workspaces), what you keep, and what
  can't be told (containers while Docker is locked).
- **In use**, and **System**: what the desktop and the PC need. Nothing there has a button.

A row's button does what's right for it: **Sleep** ends a finished Claude Code thread's agent, and opening the thread starts it again on
the same conversation (not while something is written in its box, queued, running or open on its screen); **Close** closes a window as you
would, so it may ask you to save; **Stop** asks a program or service to end (one of root's asks for your password), and one that doesn't gets **Force**. **Keep** (`k`) never
lists that one again. **Stop all** does those shown as unused in turn and forces nothing; each is looked at again right before, and left alone if it's in use since.

Nothing is ever stopped by itself. `unused.timer` looks every 10 minutes (0.3 s), because "last used" must be seen to be known: after a restart most things can
only be told after that hour. Once a day it tells you when unused things hold over 1 GB (the bell turns that off). `unused` prints the lists; how each is judged is in
`local/lib/panels/unusedlib.py`, its memory in `~/.local/state/unused.json`.

## .env files

`Super + Ctrl + K` (`panels/envgui.py`, or `projects env`): every project's `.env` files (`.env`, `.env.local`,
`.env.production`…, in the project and its apps two folders down), with a dot per project: green synced,
amber something to do, red changed on both PCs. A project's page lists each file's keys (values hidden; the
eye shows one): edit and **Save** (`Ctrl+S`) writes the file in place. A key its `.env.example` has and the file
lacks is in red: fill it in and Save. An example with no `.env` beside it: **Create from the example**.

**Synced to the other PC, encrypted**: each file is kept gpg-encrypted (AES-256) in the private list repo
(`~/code/.projects/env/`), with a passphrase you set once per PC (the same on both; kept in the keyring). The
repo only ever holds ciphertext and a keyed hash of each file (to tell which side changed). A file's state:
*synced*, *changed here* (**Push**), *newer on the other PC* or *only on the other PC* (**Pull**), *changed on
both* (**Keep this PC's** / **Take the other's**). **Sync** (`s`) pushes and pulls everything that isn't a
clash. `projects clone` pulls a project's files after cloning it. Command line: `projects env` (status),
`env push`, `env pull`, `env passphrase`.

## Updates

`Super + Ctrl + U` (`panels/updatesgui.py`). **Updates**: what pacman (`checkupdates`, which never locks the
database) and paru (`paru -Qua`) would update. *After the update* lists what needs something from you, a line each
with what to do: the kernel, the graphics driver, the core system, the boot loader, Hyprland (a new version can
change the config's syntax), Docker, what the panels run on, tmux, waybar, a Python version change. Everything else
is one line; click a line for its packages and versions. When pacman's repos or the AUR can't be asked (offline), a
red line says the list isn't complete. Above
them, Arch's news since your last full upgrade (a manual intervention is announced there). **Update all**
(`u`) runs `paru -Syu` in the terminal popup, where sudo asks for the password. It runs in a tmux session of
its own (`tmux -L update`), so closing the popup doesn't stop it: `Super + Ctrl + U` while it runs opens it
again where you left it (the wheel scrolls; Shift + drag selects text). Nothing checks in the background: it
looks when it opens (`F5` again).

**Snapshots**: snap-pac snapshots the system before and after every pacman run and grub-btrfs lists them in
the boot menu. After a bad update: reboot, open GRUB's **Arch Linux snapshots** submenu, boot the one from
before it (read-only: check it works), then **Open btrfs-assistant** → Snapper → Restore, and reboot. The list says when, what changed and the number of the
snapshot before and after it. `/home`
isn't in them: only the system goes back. The last 10 are kept (5 updates, a pre and a post each), plus up to 4
kernel updates; snapper's daily cleanup deletes older ones. Listing them here and that limit need
`system/root-setup.sh` once.

## Backups

`Super + Ctrl + H` (`panels/backupsgui.py`, its data `backuplib.py`): every backup of this PC. `↑↓` or `1`–`6` picks
the page, `F5` reads it all again.

- **Overview:** each backup in a number (a click opens its page), the drives, how much is on GitHub; what's worth a look (work that isn't on GitHub, a
  folder of projects outside the code backup); the home folders no backup covers.
- **Code:** codesync's copy of `~/code` on the HDD: sync now (`s`), pause (`p`), the drives, what was copied lately. *All settings* opens Code Sync.
- **Old versions:** what a sync replaced or deleted, by day: its projects (those where only git's own files changed are behind
  *Show*; one no longer in the code folder comes first), then their folders. A click on a file shows its versions of every day. **Put
  back** copies one into the code folder; if the file is still there it goes beside it, as `name (old 2026-12-24).ext`.
  How long they're kept is set here too.
- **System:** the snapshots of the system (snapper): take one (`n`; it stays until you delete it), delete one (twice),
  the steps to go back. *Size* is about what deleting one frees: the files only it still has, not what it shares with the system or
  another snapshot, nor Docker's own files (`snapsize.py`; measured while the page is open, some 15 s the first time, 5 s after). One marked important is never deleted here.
- **GitHub:** the projects with uncommitted changes, stashes or commits that no remote has, as of the last fetch.
- **Other copies:** what was copied by hand or by a tool (`*.old`, `*backup*` in the home folder…). One goes to the
  Trash on a second click; one with git projects inside can't, their work may be nowhere else.

## Storage

`Super + Ctrl + F` (`panels/storagegui.py`): the SSD and the HDD (which drive each is: its model, partition,
filesystem and kind; used / free; the bar green, amber from 60 %, red from 85 %), then what can be freed, each with what cleaning it means, its size (measured when it opens; `F5` again; the biggest first), **Open** (the folder in Files;
Docker's is root's, so it has none; the path is in the row's tooltip) and a
**Clean** button (twice within 3 s; its tooltip says how it's cleaned). The drives sit side by side at the top, then the total that can be freed and
**Clean all** (twice within 3 s: every row in turn, the package cache's terminal first so it asks for the password
while the rest is cleaned). The rows with something in them come first, each with a bar for its share; the empty
ones are listed under *Already clean*:
- **Docker build cache** (`docker builder prune -af`), **unused images** (`docker image prune -af`;
  a stopped container's image stays), **stopped containers** (`docker container prune -f`). Volumes never:
  they hold databases (the Docker panel deletes one by one).
- **Old projects' node_modules**: of `~/code` projects untouched for 30+ days (last commit, else newest file): codesync never
  backs them up, `pnpm install` brings them back. The arrow lists them, to delete one project's.
- **Old package downloads**: older versions of installed packages (the newest kept) and uninstalled ones
  (`paccache -rk1`, `paccache -ruk0`), in the terminal popup where sudo asks for the password.
- **App caches**, `~/.cache` (the arrow lists its folders, to delete one) and the **Trash** (what Files and the image viewer deleted: its files and their records).
It deletes only inside `~/.cache` and `node_modules` folders in `~/code`; never `/mnt/data` (codesync's
`.code-trash` is codesync's).

## Token usage

`Super + Ctrl + Y` (`panels/tokensgui.py`): where the coding agents' tokens go, per project, per day and per
hour, by model, harness and account, every PC together. Nothing calls a model to find out: `local/lib/tokens/tokenlib.py`
reads what each harness already writes to disk, as it's written:
- **Claude Code**: its transcripts (`~/.claude/projects/*/*.jsonl`, subagents included, shared by every
  agentmux account); a reply spread over several lines counts once (by its message id).
- **Codex**: `~/.codex/sessions/…/*.jsonl` (`token_count` events; its input counts the cached part, kept
  apart here). An agentmux account with its own `CODEX_HOME` too.
- **opencode**: its SQLite db (each assistant message's tokens, and its own cost).
- **Antigravity**: each conversation's transcript, its folder from `conversation_summaries.db` (its logs name
  no model: "antigravity").

The project is the git repo the session started in, named by its remote as in the project list
(`~/code/.projects/projects.json`), so a repo is one project on every PC whatever its path; outside a repo,
the folder (`~`, `~/scratch/x`; anything outside home, an agent's test in `/tmp`, is just `/tmp`). A
Claude session's account is the login it ran on, from its own transcript (a `session-owner` line with the
account's id), so the same account used at home and at the office is one: named as in agentmux's Accounts
panel, with its plan (*claude 2 (Pro)*). Each PC's names go with its usage (`usage/<pc>/accounts.json`), so
a PC names an account it never logged in to. Other harnesses' accounts come from agentmux's threads.

**Tokens** (read + written + saved to cache) is the measure in the chart and the tables. At the top: the API cost,
the tokens and the sessions; at the right, small, the four kinds: **Read** (input), **Written** (output, thinking
included), **Saved to cache** (cache writes), **Read from cache** (cache reads, counted apart: on a long
session they're most of the raw count, at a tenth of the price or less). **API cost** is what it would cost at
API prices (`config/tokens/prices.json`, kept by hand from Anthropic's pricing page, with the date it was
last checked: per model, input, 5-minute and 1-hour cache writes, cache reads, output); a subscription pays
none of it. The tooltip of each kind has what it cost and
each model's rate. Haiku 5.5's 5× rate for prompts over 100K tokens isn't applied (the logs are summed per hour). Codex and Antigravity have no price
there ("unpriced"); opencode keeps its own (0 for its free models).

The panel: the range's totals; then one choice, **Projects / Agents / Models / Accounts** (`g`), for a bar per day
(per hour for **Today**) and the table under it, whose dots are the bars' colours (tokens, cost, last used; today's,
the week's, cache reads and sessions in a row's tooltip; *N more* shows the rest). The hovered bar's breakdown shows
beside it. **When**, at the end, is hour × weekday. `Enter` (or a click) opens a project: its days by model, its
sessions (started, agent, account, model, tokens, cost), `Backspace` back. `1`–`5`: today, 7 / 30 / 90 days, all time.
`F5` reads the logs again and syncs. It opens with the range, split and PC last picked (`~/.local/state/tokens/panel.json`), on what's kept, then reads what's new and syncs in a thread. A range with more days than fit (90 days, all time) scrolls sideways, opened on the newest: drag the bars, scroll sideways (touchpad, Shift + wheel) or use the scrollbar; the wheel scrolls the page.

`tokens` (the command, `tokens help`) says the same in a terminal: today / 7 / 30 days and the week's top
projects; `tokens projects [-d N]`, `tokens project NAME [-d N]`, each with `--json` (for an agent asked
"how much did this project use?").

**Kept and synced.** In `~/.local/share/tokens/usage.db`, as hourly buckets (hour × harness × session × project
× model). Claude Code deletes its old transcripts after a month, so this db and the synced files are what
keep the history: a row is never dropped because its log went. Each PC writes only its own
`~/code/.projects/usage/<pc>/<YYYY-MM>.jsonl` (numbers and project names, never what was said), committed and
pushed with the project list's own helpers and pulled from the others, so git never has two PCs editing one
file; the panel shows every PC together (the header's PC filter, once there are two). `<pc>` is the hostname, so
**every PC needs its own** (`sudo hostnamectl set-hostname …`): two with one name write one folder, and each hides
the other's sessions as its own. A renamed PC moves its rows to the new name at its next run, the old folder
keeping the other PC's (or a `moved` note, so the others drop it). When: after each
agent turn the agentmux hook reads the logs in place (prints nothing: the agent's context gets nothing
from it) and syncs in the background at most every 30 minutes; at login (after `projects scan`, at low priority:
a new PC's first run reads every log, a few seconds); before Suspend, Log out, Restart and Shutdown (with the
dotfiles and the project list: `endsync.py`); when the panel opens; `tokens sync`. Another PC's latest
hours show once it has synced. `tokens rebuild` starts the db afresh: every log read again, the history whose
logs are gone and the other PCs' back from the sync files.

**Starting fresh.** `config/tokens/settings.json` `"since"` is the first day counted (local midnight, shared by every
PC): each PC drops its rows before it, and from its sync files, at its next run, and never reads them back from the
logs. Set to 2026-12-15: until then two PCs with one name had mixed their rows. To start again, put a new date there;
the old sync files stay in the project list's git history.

## App hotkeys (AutoHotkey-style)

`config/hypr/apps.conf` maps keys to apps, one per line:

```
SUPER + B    | google-chrome     | google-chrome-stable
```

The key jumps to that app's window on any workspace, cycles through its windows
on repeat presses, and launches it if nothing is open. Find a window's class with
`hyprctl clients | grep class`, then `hyprctl reload`. Loaded by
`config/hypr/modules/apps.lua`, run by `scripts/focus-or-launch.sh`.

## Mouse keys (the cursor on the arrows)

`Super + Alt + M` turns mouse keys on (an OSD says so); the same keys or `Esc` turn them off. While on:

| Keys | Does |
|---|---|
| Arrows | move the cursor; held, it glides and speeds up; two at once go diagonally |
| Shift / Ctrl + arrows | fast / one pixel at a time |
| `Space` or `Return` | left click (Shift: right, Ctrl: middle) |
| `Page Up` / `Page Down` | scroll |

Every other key types as usual. A Hyprland submap (`config/hypr/modules/mousekeys.lua`): Hyprland moves
the cursor, `wlrctl` (AUR) clicks and scrolls.

## Workspace groups

`config/hypr/workspaces.conf` gives each kind of app its own workspace:

| Workspace | Group | Apps |
|---|---|---|
| 1 | Agents | agentmux (Super + A) |
| 2 | Code | VS Code windows, each with its kitty (below) |
| 3 | Web | Chrome windows |
| 4 | Terminal | kitty |
| 5 | Projects | the Projects panel (below) |
| 6 | Data | the database client (see Databases above) |
| 7 | Files | Files (`filesgui.py`; Dolphin opens here too) |
| 8 | Discord | Discord |
| 9 | Docker | the Docker panel and the Dokploy window beside it (below) |
| 10 (key 0) | Control | the Control Center (below) |

```
1 | Code     | code            | code ~/dotfiles
2 | Web      | google-chrome   | google-chrome-stable
```

**Settings → Workspaces** (Super + I) edits all of it: what opens on each workspace (name, bar icon,
window class, launch command, Super + N; or "Use an open app"), the order (↑ ↓ swap two
workspaces: their open windows, bar icons and screens go along, and the VS Code pairs' scrolling
layout and the Control Center follow their apps), and, with more than one screen, which screen
each workspace lives on (saved per PC in `settings.local.json`, since screens differ). The bar
icon is the 6th column of `workspaces.conf`.

With two screens, the focused screen (the one the keys act on) changes only with a click or a
shortcut, not when the cursor crosses over: point at one screen and `Super + 1…0` still switches the
other.

Windows of that class always open on that workspace, maximized (waybar and gaps stay).
A fullscreen video stays fullscreen when you switch away with `Super + Q…P` (window-switcher mode) or `Alt + Tab`,
and is fullscreen again when you come back (a mouse click on another window exits it).
**Floating windows:** `Super + T` turns the focused window into a desktop-style window: out of
maximize, 60 % × 70 % of the screen, centred (the first time). Drag it with `Super` + left mouse,
resize it by grabbing any edge (the cursor shows the arrows; tiled windows' edges resize the split)
or with `Super` + right mouse. It stacks like a desktop window: focus another window of the workspace
and that one covers it; it's in front again once you focus it (`Super + Q…P`, `Alt + Tab`). (The focused
tiled window takes the maximized state for that, the same size in monocle; not on the VS Code + kitty
workspace, where floats stay on top.) `Super + T` again puts it back in the tiles; floated again later,
it comes back where you left it, at the same size. `Super + O` does the same and pins it (it follows
you to every workspace, always on top).
The waybar module on the right shows the current group and window, e.g. `Code 2/3`;
hover for the numbered window list. A popup panel doesn't count: while one is open, the count
and the title beside it stay on the window it opened over.

**Code workspace: VS Code + kitty pairs.** Every VS Code window (Super + N, `code`, File > New
Window…) opens with its own kitty beside it: kitty 45 % on the left, VS Code 55 %, together the
whole screen. kitty starts in that window's project folder (found from the window title under
`~/code`; an empty window gets `~/code`) and runs as its own app, so a dev server that runs out of
memory takes down that kitty, not VS Code. A window opened while the Code workspace isn't on screen
(Setups opening a setup) gets its kitty when you first go there, so the screen isn't pulled over. The two appear together, each in its
place: a new VS Code window isn't seen until its kitty is there (2.5 s at most). The workspace uses Hyprland's scrolling layout: pairs
sit side by side and `Super + Q…P` / `Alt + Tab` slide to VS Code window N with its kitty (kittys
aren't counted). Opening another project in a VS Code window takes its kitty along: it `cd`s
there if it's idle, or opens a new tab there if something is running; a project with agentmux threads
opens as those, and an idle shell nobody typed in closes instead of becoming one more. Closing a VS Code window
closes its kitty; a kitty that closes on its own (its last tab ended) is opened again beside its VS Code. `Super + F` (fullscreen) or `Super + Alt + F` (maximized, bar stays) makes
the focused VS Code or kitty fill the screen; press it again and the pair is back side by side.
`Super + Alt + C` / `Super + Alt + T` do the same for the VS Code / the kitty on screen, whichever
has the focus. **Pair layout:** `Super + Alt + P` on a VS Code window or its kitty opens a popup
(`panels/pairgui.py`): the kitty's width (presets 20–80 % or a slider), either one full width
(Kitty full / VS Code full / Side by side), the kitty's side (left / right), this pair or every
pair, and whether new pairs open like this (saved in `config/hypr/codepair.conf`). VS Code can't
go below ~640 px (its title bar doesn't draw narrower; squeezed, it gets cropped). It applies as you
change it; keys: `← →` width,
`l` / `r` side, `b` / `k` / `c` side by side / kitty full / VS Code full, `a` every pair, Esc closes. Lost a kitty? `kitty-pair <address>`
(address from `hyprctl clients`) opens it again. Code: `modules/codepair.lua`, `local/bin/kitty-pair`.

| Key / command | Does |
|---|---|
| `Super + Ctrl + G`, or click it in waybar | open (or close) the manager window: map open apps to workspaces, edit, launch, tidy |
| `Super + X` | window-switcher mode on / off. While it's on, the bar's window counter takes the accent colour and shows the focused window's letter (`W 2/4`), and `Super + Q W E R T Y U I O P` don't do their usual things (close, Files, Settings…): they pick window 1…10. It stays on until `Super + X` again (also across `hyprctl reload`) |
| `Super + Q…P` (in that mode) | switch to window N of the current workspace: the letter row under the digits, Q = 1 … P = 10 (in the order they were opened; reorder them by dragging a row in the Workspaces panel's Open windows list (Super + Ctrl + G), or Alt + ↑ ↓ on it — the bar's `2/4` and the letters follow, for as long as the windows stay open) |
| `Alt + Tab` / `Alt + Shift + Tab` | next / previous window of the current workspace, same order |
| `Super + ←/→/↑/↓` | on a group workspace (one window fills the screen): `←` `↑` previous, `→` `↓` next window, same order as Alt + Tab; on Code (side by side): focus the window in that direction (none that way: the other screen), and `Super + Shift + ←/→/↑/↓` swaps the focused window with it — only within the workspace, never with the other screen's window |
| `` Super + ` `` | back to the window you were on before on this workspace; again, back again |
| `` Super + Shift + ` `` / `Super + Ctrl + Tab` | back to the workspace you were on before; again, back again |
| `Super + Ctrl + 1…0` | go to workspace N; launch its programs if none are open |
| `Super + N` | open another window of the current workspace's app (a new Chrome window on Web…), or the app itself when none is open there (the Control Center after it was closed) |
| `Super + Shift + Alt + ←/→/↑/↓` | move the current workspace, with its windows, to the screen in that direction (counted from the focused screen); it stays there, also after a restart: its screen in Settings → Workspaces follows (per PC) |
| `wsgroups launch N\|all [-f]` | launch a group's programs |
| `wsgroups tidy` | move already-open windows to their workspaces |
| `wsgroups list` | show groups and numbered windows |

The manager is a real window (GTK, `local/lib/panels/wsgui.py`): the ten workspaces on the left (icon, windows, apps),
the selected one on the right: *Go there*, *Open its apps*, its open windows, its setup. Click an open window to jump to
it, drag it to reorder. Edit a field and press Enter (or *Save*, which shows once something is changed; *Undo* takes it
back); *Add* beside Apps puts a running app on the workspace; *Remove* asks for a second click.
Keys when no field is focused: `1`–`0` select, `l` launch,
`g` go, `t` tidy, `Delete` remove, `Esc` close. `wsgroups tui` is the old terminal version.

Several launch commands are separated with `;` and open in that order.
Loaded by `config/hypr/modules/wsgroups.lua`; the program is `local/lib/hypr/wsgroups.py` (the command `local/bin/wsgroups` launches it).

### Panels

Every panel is a GTK window (`local/lib/panels/*gui.py`) in the look of the Control Center cards:
icon and title with details on the right, a blue underline, blue section headings, amber keys and
window classes, green / amber / red levels, key hints at the bottom. The popups float in the middle of the screen; running one again (its
key or waybar click) closes it, and so does `Esc`. The hints at the bottom list each panel's keys.
`F11` makes any panel fullscreen and back (`Esc` leaves fullscreen first; `set_fullscreen` in `gtkkit.py`
unpins a popup for the while, as Hyprland won't make a pinned window fullscreen). Images, Videos and
Documents also hide their header and hints there.
A click anywhere outside a text field (a search box…) leaves it, so the panel's keys work again
(`leave_text` in `gtkkit.py`; Projects goes back to its list).
A window shows its page once it knows what's on it, half a second at most (`wait_for` / `ready` in `gtkkit.py`), so
nothing moves or swaps just after it opens: Databases' groups, Projects' first project, the Control Center's numbers.
While a popup is open the whole screen behind it is blurred and darkened, the bar too: a full-screen
window under it shows a still picture of the screen taken as the popup opens (`grim`), blurred once, with
the windows' blur strength and colour (Settings → Appearance → Blur), so panels and windows look the same.
A still picture, not the live screen: Hyprland re-blurring the whole screen whenever something behind
redrew (a web page) dropped frames. If the picture can't be taken, the backdrop is see-through and
Hyprland blurs it live (`Backdrop` in `gtkkit.py`, `panels-backdrop` in `modules/windowrules.lua`; the bar
is on the bottom layer, under windows, so it's covered as well); a click there closes the popup. The popup stays on the workspace it opened on: switch away and back
and it's still there over its backdrop (it's pinned above the backdrop, so that click can't cover it,
and unpinned while another workspace shows). A popup opened from a popup (LocalSend's Files… picker)
adds no second blur: its backdrop is clear, over the first one's, and the popup below is hidden until it
closes. Settings → Appearance → Panels: on / off and darkness (the blur is
Appearance → Blur's, the windows'). The windows themselves are solid: their page is a shade darker than the window
round it, which wouldn't show through glass.

Popups open at once because the next one is already started: `local/bin/panel` (their `#!` line) hands the
file to a waiting process (`panelspare.py`, about 70 MB, idle) that has Python, GTK and the graphics ready; a
new one starts after each popup. Started at login; by hand: `panel --spare`. Without it popups still open, slower.

| Panel | Opens with | Does |
|---|---|---|
| Apps (`launchergui.py`) | `Super + Space`, waybar logo | the app launcher, in place of walker's. Type to search: an app's name first (whole, its start, a word's start), then what it's for (generic name, keywords, command), then its letters in order (`ffx`: Firefox); an app's own actions too (`chrome incog`: New Incognito Window). The apps you open most come first, empty or searching (counts in `~/.local/state/launcher.json`, per PC). `=` calculates (`= 2^10`, `= sqrt(2)`; a plain `12*7` too): `Enter` copies the result. `@` searches the web; the last row offers it for anything typed. Apps open through uwsm, each in its own scope. Walker stays for emoji (`Super + Ctrl + E`) and the clipboard quick list (`Super + Ctrl + V`) |
| Workspaces (`wsgui.py`) | `Super + Ctrl + G`, waybar groups icon | above |
| System (`sysgui.py`) | `Super + Ctrl + T`, waybar CPU / memory, the busy warning | tabs (`1`–`5`): **Overview** (CPU, memory, GPU — a 90 s graph and the details: temperature, clocks, swap, video memory, power…), **Apps** (CPU by what caused it: each app, service, Docker container and agentmux thread, with what in it is busy — `vitest 150%` — and the new processes a minute. From the cgroups systemd gives each of them, so the short processes a list never catches count too: a test runner's helper commands, Docker's health checks. `Enter`: its processes, or the Docker panel for a container. 100% is one whole core), **Processes** (every process, by what it is — a script's name, not `python3`; `chrome · page` — and what it's part of: an app, a service, a container, an agentmux thread; sort by a column, `/` search, the selected one's whole command and End process / Kill, on a second click, in a bar under the list), **Storage** (each drive: SSD / HDD, read / write now, each partition's usage; one that isn't mounted is a line at the end; *Free up space* opens the Storage panel), **Ports** (the [Ports](#ports) panel's own list, with **Process** on a row to find it in Processes). In Processes a program's ports follow its name (`node · :3100`); `Enter` on it opens them in Ports |
| Audio (`audiogui.py`) | `Super + Ctrl + A`, waybar volume | outputs, inputs, what's playing: volume, mute, **Use** to make one the default (the one in use says so); the Wiremix button opens wiremix |
| Network (`netgui.py`) | `Super + Ctrl + W`, waybar network | connection, what's going down and up now and in total, the 1.1.1.1 switch (`v`, see below), addresses; "Manage connections" (`Enter`) opens Connections |
| Connections (`connectionsgui.py`) | the Network panel's "Manage connections" | in place of nmtui. **Wi-Fi** in range, strongest first (Connect asks a new secured one's password; enterprise / WEP ones aren't supported), **Hidden network** to join one by name, **Saved** (wired, VPN, Wi-Fi out of range), **This PC** (the hostname: asks for your password). A saved one's **Settings**: name, connect automatically, IPv4 automatic or a fixed address, DNS servers (replace the network's own), the Wi-Fi password; Save (once something changed) applies them at once if it's up. `Enter` connect / disconnect, `f` forget (twice), `r` scan, `w` Wi-Fi on / off. A wrong password on a new network removes it again; passwords go to NetworkManager over D-Bus, never on a command line |
| Bluetooth (`btgui.py`) | `Super + Ctrl + B`, waybar Bluetooth | your paired devices (Connect / Disconnect, battery, Forget on a second click) and the ones nearby: it scans while open (Stop looking / Look for devices), and Pair pairs, trusts and connects in one go. A device that shows a code (phone, keyboard) has it on the status line. The switch (`p`) turns Bluetooth on / off, unblocking rfkill if needed; `s` stops / starts the scan |
| Shortcuts (`keysgui.py`) | `Super + K`, waybar keyboard icon | every shortcut, live from the config; type to fuzzy-search |
| Projects (`projectsgui.py`) | workspace 5: `Super + Ctrl + P`, its workspace button | see Projects above |
| Backups (`backupsgui.py`) | `Super + Ctrl + H`, Settings → Other panels | see Backups below |
| Code Sync (`syncgui.py`) | waybar sync icon | see Code backup above |
| Settings (`settingsgui.py`) | `Super + I`, waybar cog icon, "Settings" in Walker | see Settings panel below |
| Voice (`voicegui.py`) | `Super + Alt + V` | what agentmux says out loud: the voice, the words, when it is quiet, each project |
| MCP servers (`mcpgui.py`) | `Super + Ctrl + X` | the tool servers of every agent: add, sign in, switch off, choose their projects ("MCP servers" below) |
| Browser (`browsergui.py`) | `Super + Ctrl + Shift + B` | the agents' browser tools: who uses your Chrome and what it did, stop one or all, sites, the activity of 30 days, the hidden browsers ("Your own Chrome" below) |
| Unused (`unusedgui.py`) | `Super + Ctrl + Shift + U` | what runs and isn't used (apps, threads, dev servers, services), what it holds, and stopping it ("Unused") |
| Threads (`threadsgui.py`) | `Super + Ctrl + Shift + A` | every conversation and plan the agents keep on this PC, by project: find, read a plan, delete, or let old ones go by themselves ("Old threads and plans" under agentmux) |
| Notifications (`notifgui.py`) | `Super + .`, the bell beside the clock | see Notifications below |
| Power (`powergui.py`) | `Super + Esc`, the power key, waybar power button | Lock, Suspend, Log out, Restart, Shutdown as tiles: a tile's letter (`L S O R P`), `←→` + `Enter` or a click. Before Suspend, Log out, Restart or Shutdown, everything shared with the other PC is pushed without asking (`endsync.py`): the dotfiles (`dotsync`: what changed is committed, the other PC's pulled, pushed), the project list (`projects scan`: a project cloned or made today is listed, so `projects clone` finds it there) and token usage (`tokens sync`) — Suspend waits for it in the popup (`Esc` cancels), the others in the session-end panel; if the dotfiles can't be pushed (offline, or both PCs changed the same lines) it stops there, says why, and offers **Try again** (`T` in the session-end panel) or **… anyway** (the same letter); the other two failing doesn't stop it. A project's own code is never committed for you: work only this PC has — uncommitted changes or commits not pushed, in any project in `~/code` or a worktree of one (`~/code/.wt/…`, an agent's in `/tmp`; there only files whose content no commit has yet), or commits on a `~/dotfiles` branch other than the one `dotsync` pushes — turns the popup into a warning first: each project and what it has, **Push** (its branches, there and then; what failed says why, and once nothing is left the tiles are back) or **Commit…** when files aren't committed (its Commit popup), **Back**, or the same letter / **… anyway** to go regardless; with nothing pending it goes on as before. Log out, Restart and Shutdown ask once (the tile turns red: the same again within 3 s does it), then a panel shows it happen (`sessionendgui.py`): every app is a row going closing… → closed (each window closed as `Super + W` would, an app with several windows such as Chrome or VS Code told to quit so it reopens all of them), then agentmux's threads end (they come back next time), the dotfiles, the project list and token usage sync with the other PC (each a row, started as the apps close, waited for), and the panel lists what systemd stops after that (your services, Docker's containers) as the system goes down. If an app is still open after 15 s (asking to save?) nothing goes down: it's focused with the panel beside it, Show / Force quit per app, `F` force quits them all, and once the last one closes it carries on. `Esc` cancels |
| Clipboard (`clipgui.py`) | `Super + V` | the clipboard history by day, with pinning, search and a preview: see Clipboard below |
| Setups (`setupsgui.py`) | `Super + Ctrl + R`, waybar briefcase icon; after a login, when the last Log out / Restart / Shutdown left windows open | save and open work environments, the last session among them: see Setups below |
| System agent (`sysagentgui.py`) | `Super + Ctrl + S`, waybar sparkles icon | ask an AI about this PC, strictly read-only: see System agent below |

**Busy warning.** While the CPU stays busy (85% for 30 s) a red chip appears left of the idle indicator,
naming what causes it (`󰍛 starter-kits·1`: an agentmux thread; a container, an app); its tooltip has the top
three with what they run, a click opens System on Apps. It goes once the CPU has been calm for 30 s.
`config/hypr/scripts/loadwatch.py` reads `/proc/stat` every 5 s and the cgroups only while busy (no
process started); it tells the visualizer, which makes room.

### 1.1.1.1 (Cloudflare WARP)

The Network panel (`Super + Ctrl + W`) has a switch for it (`v`), and so has the bar's hub: its *1.1.1.1* row shows
the state, right-click turns it on / off. Two modes:

- **WARP:** everything to the internet goes through Cloudflare's tunnel, encrypted as far as Cloudflare; sites see
  one of its addresses, not yours. It isn't for changing country: there's none to pick.
- **DNS only:** just the name lookups, encrypted, to 1.1.1.1; no tunnel.

It stays as you left it, on or off, after a reboot. The local network (LocalSend, Mirror, the router) and Docker's
own networks stay outside the tunnel. Downloads go through it, over the main network only: two networks at once
pauses while the tunnel is up, and comes back after.

It's Cloudflare's client (`cloudflare-warp-bin`, the `warp-svc` system service) driven through `warp-cli` by
`local/lib/hypr/warplib.py`; its own tray app is masked by `setup/install.sh`. Once per PC: `system/root-setup.sh`
(the service), then `warp-cli registration new` (Cloudflare's terms; no account needed).

### Lock screen

`Super + Ctrl + L`, Lock in the power panel, or idle (Settings → Idle & lock) locks the screen with
`local/bin/lockscreen` (hypridle's `lock_cmd`). It shows the wallpaper blurred and dimmed, an
animation drawn in characters over it (the night ocean, the aurora or one of four in space), and a frosted-glass card with the clock, the date (always in English) and the password field. Type the
password and press `Enter` (or click the arrow); `Esc` clears it; `Ctrl + ←/→` switches the animation.

- **Who:** your picture (or your initial) and name above the field.
- **The password field:** a padlock, a square for each character (each pops in, lit blue for a
  moment; the newest stay in view), an eye that shows the password as text (`Ctrl + H`), and an arrow
  that fills blue once there's something to send. While it's checked, a blue line sweeps along the
  field's foot. The field glows blue while you type, amber with Caps Lock on, red after a wrong password
  (it shakes, and says how many tries faillock still allows: *2 tries left*; then *Last try before a
  10 min lockout*), green when it's right (the padlock opens). With more than one keyboard layout, a
  badge shows the active one (`US`, `DE`…). Under it: the keys (`Enter`, `Esc`, `Ctrl ←→` on key caps),
  *Checking…*, *Caps Lock is on*, or what went wrong.
- **The animation:** Settings → Idle & lock → *Animation* picks it: *Night ocean*, *Aurora*, *Nebula*,
  *Star warp*, *Black hole*, *Ringed planet*, or *A different one each time*. *Preview* locks for 8 seconds and unlocks by itself. In the Modern style the scenes are
  sharp, drawn by the graphics card at the screen's resolution, and only the card's glass is blurred: dark, black and
  white, the stars with a hint of colour (a wrong password turns them red), the moon from NASA's maps; in Terminal they're characters. On the lock screen,
  `Ctrl + ←` / `Ctrl + →` switches to the previous / next one, and that becomes the setting (unless
  it's *A different one each time*). In Terminal they're shaded in characters (` .·:-=+*#%@`, from dark to
  bright), in Modern they're soft light.
- **The night ocean:** waves rolling in perspective under the moon, shaded like a 3D scene. Each
  character shows how much light the water sends back there: the moon's glint path, slopes turned to
  the moon or away from it, haze on the horizon. The moon crosses the sky: it rises from the sea on the
  left, arcs over, and sets on the right every 8 minutes, and its path of light on the water follows
  it (the sea goes dark while it's down). Stars twinkle, hidden while the moon passes in front of them.
  Each key you type sends a ripple across the water. A wrong password sends a red one.
- **The aurora:** curtains of northern lights fold and drift over a mountain range, green at their
  foot to violet at the top, rays shimmering, stars between them. A lake at the bottom mirrors it all,
  wavering. Each key makes the lights flare and ripples the lake. A wrong password turns them red for a
  moment.
- **In space** (`space.py`; a wrong password turns each red for a moment):
  - *Nebula*, after web-lock's: clouds of gas folding slowly, stars twinkling through. A key sends a wave of light out.
  - *Star warp*, web-lock's Starfield Warp (in Modern the same stars, on black): flying through the stars. A key is a push forwards.
  - *Black hole*: its disk turns, its far side seen over and under the hole because the light bends round it (the
    rays are really traced), and so do the stars passing behind. A key makes the disk flare.
  - *Ringed planet*: it turns, its moon goes round, shooting stars pass. A key sends one.
- **The login screen** is the same: the animation, the card, the password field (*Log in*), with
  suspend, restart and power off in the bottom-right corner. It's `greeter.py` beside the locker,
  logging in through greetd, inside noctalia-greeter's compositor; `system/greeter/install.sh` copies it
  root-owned to `/usr/local/lib/dotfiles/greeter` with what it can't read from your home (the wallpaper,
  the theme, the animation from Settings, the clock format), so run that again after changing them
  (`Ctrl + ←/→` there only switches for the moment). If it can't start or dies, noctalia-greeter
  takes over (`system/greeter/greeter`).
- **How it's drawn:** it's our own lock screen, `local/lib/lockscreen/locker.py`, drawing with `ui.py`
  (shared with the login screen). It uses GTK4 and the
  Wayland session-lock protocol through gtk4-layer-shell, with PAM through hyprlock's service. NumPy
  draws the animation 30 times a second (`ocean.py`, `aurora.py`, `space.py`, sharing `cells.py`): every cell at
  once, a few ms a frame. The ocean's sky is redrawn only when the moon moves, twice a second. The GPU colours the characters and blurs them under
  the card. Nothing is drawn while the screens are off.
- **If it fails:** hyprlock is the safety net. If the locker can't lock, or dies while locked, the
  wrapper starts hyprlock to take the lock over (`misc.allow_session_lock_restore`). hyprlock uses the
  same layout without the animation (`config/hypr/hyprlock.conf`).

### Notifications

The bell beside the clock shows them: a plain bell, blue with a dot when something new came since you
last looked, crossed out (red) while **do not disturb** is on. Click it for the panel; right-click it, `Super + Ctrl + ,` or the panel's switch for do not disturb (nothing
pops up; everything is still kept for the panel). The panel lists them by day, newest
first: one row per thread (or app), its earlier ones behind *12 earlier*, and the day's screenshots together as
pictures (the newest three; *more* shows them all, larger, under Screenshots). A blue dot marks what's new. **All / Agents / Screenshots** at the top (or `Tab`) shows only those. Click one to
open what it's about (an agentmux one its thread, a screenshot its picture, any other the window of the app that sent
it); `×` (or `Delete`) takes it out with its earlier ones, Clear all empties it. At the bottom, what notifies at all: **Apps** (Settings → Power & bar →
Notifications: hide an app's notifications, the corner, how long they stay) and **Agents**
(agentmux's settings: needs you / finished / error / agent quit, each on or off). `Super + ,`
dismisses the newest on screen, `Super + Shift + ,` all of them, `Super + Alt + ,` opens the newest,
`Super + Shift + Alt + ,` shows the last one again (its text only).

On the popup: its buttons are under the text (a break reminder's *Keep watching* / *Go to work*…); a click
on the text does its main action, a right- or middle-click dismisses it, and it stays while the mouse is on it.
One with a red edge is urgent: it stays until you act on it. While do not disturb is on, an urgent one
may flash for a moment before it's taken away. Do not disturb stays on over a restart.

How: swaync draws the popups (`config/swaync/`: `config.json`, `style.css`; `start` runs it with `top.c`, which puts the
picture at the top: its style file can't) and runs `scripts/notifications.py log`
for every notification (`scripts` in `config.json`), which keeps the last 200 with their time in `~/.local/state/notifications.json`
and signals the bell (waybar signal 10). Nothing polls.

### Clipboard

`Super + V` opens the clipboard history (`clipgui.py`); `Super + Ctrl + V` is walker's quick list of the same
history (`Ctrl+P` pins, `Ctrl+D` deletes there too). The history is elephant's clipboard provider
(`~/.cache/elephant/clipboard.gob`, images in `clipboardimages/`); `config/elephant/clipboard.toml` keeps pinned
items on top. Elephant runs under `elephant-guard`: its clipboard provider can freeze (a copy landing just as
it saves), after which the history looks empty and records nothing; the guard asks it for one item shortly
after each copy and restarts it if it doesn't answer (`journalctl -t elephant-guard` lists the restarts).

- Beside the search: All, Pinned, Text, Images, Links, with counts (`Ctrl+1…5`, `Ctrl+Tab`). Typing searches
  the text of the whole history. The list is by day, a picture with its thumbnail; more rows come as you scroll.
- A click shows an item in full on the right (text you can select, an image), its actions under it:
  - `Enter` (or a double-click) copies it and closes; `Shift+Enter` pastes it into the window under the panel
    (`Ctrl+Shift+V` in a terminal).
  - `Ctrl+P` pins / unpins. Pinned items keep their place in the list (marked with a pin; the Pinned tab has them all) and survive Clear history.
  - `Delete` deletes; a pinned one asks once.
  - `Ctrl+E` opens it in the editor, `Ctrl+O` opens a link, `Ctrl+S` sends it to the phone with LocalSend
    (text as a `.txt` file).
- Clear history (`Ctrl+Shift+Delete`, asks once) deletes everything that isn't pinned; Pause beside it stops
  recording copies until Resume.
- *Couldn't read the history* means elephant didn't answer in 15 s (a very busy PC): nothing is lost, Try again.

### Setups (work environments)

`Super + Ctrl + R` (or the briefcase in the bar) opens Setups: work environments saved by name — which windows
are open, on which workspace, with what in them — and opened again in one go.

- **What's kept, per window:** a Chrome window's tabs, a VS Code window's folder, a terminal's folder, agentmux
  and its project, any other app by its workspace group's command (or exactly how it was started, in its
  folder). Popups, panels, the VS Code kittys (they come back with their VS Code) and the Control Center
  aren't kept.
- **Left:** *Last session* (this PC's: what the last Log out / Restart / Shutdown left), then your setups.
  **Right:** the selected one's workspaces folded: each
  shows its apps' icons and how many windows, or how many of them are open now; a click opens it to its windows, those open
  already marked *open now* (Chrome's never: opening adds them again). `×` takes a window out,
  *Add a window* puts an open window or an app into that workspace. A setup's empty workspaces are buttons under them: a
  click fills one. While a setup opens they all unfold, with a bar and a count over them and each window's state at its right.
- **Keys:** `Enter` (or a double-click; a click only selects) open · `r` record the desktop as it is now as a new setup (then type its name) · `n` a new
  empty one · `a` add: an open window, a whole workspace (all its windows), or an app (the workspace groups'
  and the app hotkeys') · `u` update it from the desktop now · `F2` rename · `Delete` delete (`u` and `Delete`
  ask once: the button turns red, the same again within 3 s does it). On Last session, *Save as setup* keeps it.
- **Opening is gentle:** one window at a time, the next once the last one's window is up and the CPU has
  calmed down (under half busy, 15 s at most), each straight onto its workspace: the screen never moves, and
  the backdrop goes dark until everything is open, so nothing flickers behind the panel. The rows show
  waiting → opening… → open (point at it: how long it took); if one didn't open, the panel stays and names it. It adds to what's open: what's there already is left alone
  (that VS Code folder, a terminal in that folder, a single-window app like Discord or a panel); a Chrome
  window always opens. It runs in the background (a user unit, `setups-restore-<time>`): closing the panel (`Esc`, a
  click outside it) leaves it going, a notification says when everything is open, and the panel opened again
  shows how far it got. *Stop* (where Open was) stops it after the window being opened; you're free to move around.
- **Windows in their places:** a setup keeps each window's place on its workspace (`Super + Q`, `W`, `E`… as they
  were, your own order from the Workspaces panel included), opens them in that order and puts the order back
  once all are open; a window that was there already comes after them. An app whose first window is a splash
  (Discord's updater) still opens without moving the screen: the workspace rules stay quiet until the whole
  restore is open and its windows have stopped coming.
- **After a login:** if the last Log out / Restart / Shutdown (the power menu: the session-end panel saves what's
  open before it closes anything) left windows open, Setups opens with Last session selected: `Enter` opens it
  again, another setup can be picked instead, `Esc` leaves everything closed. Asked once either way; Last
  session stays in the list. After a crash or a power cut there's nothing to offer.
- **Synced:** setups live in `~/code/.projects/setups.json`, the private project-list repo (never this one: tabs
  are in it). The panel pulls when it opens and commits + pushes each change, so both PCs have the same ones.
  Folders are full paths: a project cloned to the same place (`projects clone`) opens on either PC.
- **Chrome's tabs** come from Chrome's own session file (`~/.config/google-chrome/<profile>/Sessions/Session_*`, in
  the profile Chrome last used — `Default` or `Profile 1`…; Chrome keeps it up to date as you browse): each window with its tabs, in order, shown with its current tab's title.
  Incognito windows are never in it: one is kept as an incognito window that opens empty (its tabs never are). Our extension (Desktop Companion) also reports the tabs
  (`~/.local/state/setups/chrome-tabs.json`); when that report is newer it's used instead. Opening a Chrome window
  is `google-chrome-stable --new-window <its tabs>`; only the current tab loads, the others wait until you go to
  them (the extension's dormant tabs, under Downloads). **Every tab comes back, its tab group doesn't:** Chrome saves every group it sees in its saved
  groups strip (left of the bookmarks bar), so a group Setups made again was saved once more: a new set of dots
  at every restore. So grouped tabs open as plain tabs in their window, in their places, and the group itself is a
  click in that strip. (Leaving grouped tabs to the strip altogether opened most windows empty. Delete extra dots
  there: right-click → Delete group.) **Pinned tabs** come back:
  the command line can't pin, so the extension does, a couple of seconds after the window is up (Setups leaves
  them in `$XDG_RUNTIME_DIR/setups/regroup.json`; the extension's next tab report finds the window by its tabs
  and the reply says what to pin).
- **Chrome's own restore stays out of it:** set to *Continue where you left off*, Chrome brings its last session
  back with the first window it opens, and the setup's windows came on top of it (17 windows for 9). So when a
  restore is the one starting Chrome, Chrome's last session files are moved to `~/.cache/setups/chrome-session/`
  first (the previous ones there are dropped): only the setup's windows open. With Chrome already running nothing
  is moved.
- `python3 ~/.local/lib/panels/sessionlib.py show` prints the last session and the tabs Chrome last reported.

#### Recently closed windows

`Super + Z` opens the last window you closed again, on the workspace it was on, and takes you to it; again, the one
before that. Windows closed within 2 s of each other come back together. The last 20 are also in Setups under
*Recently closed*: *Reopen* one, *Reopen all* of a group, *Clear* the list.

- **What comes back** is what a setup keeps: Chrome's tabs (pinned ones too, not their groups or their back / forward
  history), VS Code's folder, a new shell in the terminal's folder (not what was running in it), agentmux's project,
  any other app started again. A VS Code folder that's open already is gone to instead.
- **Not kept:** incognito windows, popups and panels, the kitty beside a VS Code window, a Chrome window with only a
  new tab, and a splash (an app's window that closes as the same app opens its real one).
- **How:** `closed-windows.service` (`closedlib.py watch`) follows Hyprland's events and knows each open window before
  it closes; Chrome's tabs are read from its session file, once at the close and again 3 s later, when Chrome has
  written it. The list is `$XDG_RUNTIME_DIR/setups/closed.json`: this login's only, never on disk, never synced.
- `python3 ~/.local/lib/panels/closedlib.py show` prints the list; `systemctl --user status closed-windows` the service.

### System agent

`Super + Ctrl + S` or the sparkles in the bar: a chat with a free AI model (through opencode, picked in the
dropdown by Ask) about this PC — why a service failed, what's using the memory, where a setting lives, what
a config file does, what Hyprland sees, which packages are installed. It looks before it answers (each
thing it read is listed under the answer) and says where the answer comes from. The chats are kept in
`~/.local/share/sysagent/chats` (only for you); a chat's bin deletes it (a second click within 3 s).

It is **strictly read-only**, by construction (`sysagentlib.py`), in three layers, each enough alone:

1. The model runs in opencode in a bubblewrap sandbox holding none of your files (an empty, throwaway
   home), with network only to reach the model. opencode's own tools are refused (edit, write, bash,
   read, web…): `bash` and `read` stay listed as *ask*, which opencode's free tier requires and a
   non-interactive run always rejects.
2. Its only usable tools are the panel's own (an MCP server on `127.0.0.1` at a random secret path,
   alive only while it answers), and they only read: a file, a folder, find, search, a shell command
   in the reader sandbox, and fixed status commands (processes, services and their status, the journal,
   Hyprland's state, packages, Docker, ports, system info) with every argument checked.
3. Files and commands are read in the reader sandbox: the whole filesystem mounted read-only, no
   network, an empty `/run` and `/tmp` (no session bus, Hyprland, Docker or other sockets), its own
   process namespace (it can't see or signal your programs), no privileges, and a seccomp filter that
   refuses `socket()`, `connect()` and io_uring. Keys, tokens, browser profiles, shell history and every
   `.env` under `~/code` are covered: it can't read them either.

When something needs changing it tells you what to run. Free models may keep what they're sent.

### Settings panel

`Super + I` (or the cog in waybar, or "Settings" in Walker) opens one window for every setting: a sidebar of sections
(type anywhere to fuzzy-search sections and the settings in them) and a page per section. Every
control applies at once; the bottom line says where it was saved.

| Group | Sections |
|---|---|
| Look & feel | Appearance (gaps, borders, corners, opacity, blur, shadow (its size in the Terminal style: Modern's windows float with a soft shadow of their own; on / off holds in both), what's behind an open panel: on / off, how blurry, how dark) · Animations (on/off, speed, workspace slide) · Wallpaper (thumbnails, fill / fit) · Theme & fonts (dark mode, icons, cursor, fonts; nwg-look / qt6ct for more) |
| Input & display | Keyboard (layouts, switch key, repeat, Num Lock) · Mouse (speed, acceleration, natural scroll, focus follows mouse, zoom) · Key mapping (any key or mouse button, side buttons included, to Copy / Paste / media / a shortcut / a command) · Display (mode and scale, with a 15 s "keep?" that reverts; VRR) · Night light (warmth, schedule) |
| Power & bar | Idle & lock (lock / screen-off timeouts, lock before sleep, the lock screen's animation and a preview, stay awake) · Power profile · Notifications (corner, timeout, Do not disturb, hidden apps) · Top bar (position, height, stats: frames drawn, processor, memory…) |
| System | Default apps (terminal, browser…, and what opens links / files) · Date & time (time zone, NTP, 24-hour clock) · More settings (opens the other panels) · About this PC |

Where values go (`local/lib/panels/settingslib.py` does the reading and writing; `settingsgui.py`
is only the layout):

- **Hyprland options** → `config/hypr/settings.json` → generated `modules/settings.lua`, required
  last in `hyprland.lua`, so a value set in the panel wins over the hand-written modules. "Back to the
  config's values" on Appearance forgets them. Display modes are per PC: `settings.local.json` →
  `modules/settings_local.lua` (both gitignored). Screens sit side by side as Hyprland lines them
  up; where they stand the other way round on the desk, give each a `"position"` (`"0x0"`,
  `"1920x0"`) in `settings.local.json` → `monitors`.
- **Everything else** in its own file, by line edits of the known keys: `hypridle.conf`,
  `swaync/config.json`, `waybar/config.jsonc`, `variables.lua` (+ `uwsm/env`, `kdeglobals`),
  `mimeapps.list`, `gtk-3.0/settings.ini`, `xsettingsd.conf`, `qt6ct.conf`, plus gsettings.
- Key mapping: press a key or mouse button in the box (it shows its name, and what already uses it),
  pick an action, Add. Saved as `remaps` in settings.json; `modules/settings.lua` gets an `hl.bind`
  per mapping (Hyprland reloads). Copy / Paste send Ctrl+C / Ctrl+V to the focused window; in a
  terminal (kitty, agentmux, the VS Code kittys) Copy takes the selection to the clipboard instead
  (`wl-paste --primary | wl-copy`: Ctrl+C would interrupt) and Paste is Ctrl+Shift+V. A mapped key
  or button does only that, everywhere. Super + K lists the mappings.
- Night light: `toggle.sh nightlight [on|off|auto]` reads the warmth and schedule from
  settings.json; the schedule is two systemd user timers (`settings-nightlight-on/off.timer`), and
  `auto` at login. The bar clock's 24-hour switch and the wallpaper's fill / fit are in
  settings.json too.

The older terminal versions (`sysmon.py`, `keys.py`, `audiopanel.py`, `netpanel.py`,
`syncpanel.py`, `dockerpanel.py`, `controlcenter.py`, `wsgroups tui`) still work if run directly.

### Agents: agentmux

`Super + A` (or workspace 1's button in waybar) opens **agentmux**, a tmux workspace for coding agents, by
project: **Projects** | **Agents** (that project's threads) | the thread | **terminals** (regular
shells). Drag the borders (or `Ctrl+Alt+←→`) to resize; widths are remembered.

```
┌Projects─┬Agents──────┬─ the thread ───────────────┬─ terminal ──┬─────────────┐
│▸cloud_t │◐ 1 diagram │                           │ $ pnpm dev  │ › 3  + ◫ ─  │
│ inkwell │✳ 2 docs    │                           │             │▎▣ pnpm  ◫ × │
│+ open   │+ new thread│                           │             │ ┌◫ fish     │
│         │            │                           │             │ └◫ git      │
└─────────┴────────────┴───────────────────────────┴─────────────┴─────────────┘
 agentmux │ + Terminal Ctrl+Alt+T  × Terminal Ctrl+Alt+W  + Thread Ctrl+Alt+N  Open project Ctrl+Alt+O  ? keys   cloud_track · 1
```

- **A thread's rows in Threads:** its title; then which agent (`claude`, `codex`, `agy`; left out while
  the title is still the agent's name), its account (its name: Rename in the Accounts panel), what it's doing and how
  long it's been up (left out when it doesn't fit); then a bar of how far its account is into its limit, with the window
  (`━━━━━━ 87% wk · Opus 5.5`: green, amber from 60 %, red from 85 %; its 5-hour window, else weekly,
  else monthly; for Antigravity the model's group) and the model its conversation last used (from the conversation
  itself: Claude Code's and Codex's file, agy's database; before its first answer the model the agent
  is set to start with). Read from files, and again only once they change. The usage is asked again
  live when a thread finishes a turn or stops on an error (`agentmux usage`, at most once a minute
  per account), and whenever the Accounts panel is open.
- **A thread's tokens:** `━━━━━━ 2% 5h · 335K tok · Opus 5.5`: its work so far (input + cache writes +
  output, as the Tokens panel counts it, `Super + Ctrl + Y`), before the model so a narrow sidebar cuts the
  model's name instead. The home screen's welcome box has the project's: `today 370K · 7 days 2.4M tokens`.
  Read from the usage db, which the agents' hook updates as each turn ends, and again only once it changed.
- **How full its context is:** `ctx 21%` before the tokens: what the conversation's last answer held,
  as a share of what fits (Claude: until Claude Code compacts it by itself, about 367K tokens on today's 1M models unless
  `/autocompact` set another size; Codex reports its model's window),
  amber from 60 %, red with `compact?` from 80 % (time for `/compact` or a new thread). agy's logs name no model,
  so its count shows as tokens (`ctx 340K`); opencode's shows as a % only on a Claude model. **`❄`** in front means the
  thread has been idle longer than its prompt cache lasts (Claude: 5 min or 1 h, as that answer wrote it; the others
  5 min). The next message then reads the whole context again at full price, so a big, cold thread is cheaper
  compacted or started fresh. The sidebar wakes once, when the cache runs out, to draw it (not a poll). When the
  sidebar is wide enough the row has the thread's **cost** at API prices (`$2.00`, an equivalent: a plan pays none
  of it), and the home screen's line the project's (`· ≈$21.86 at API prices`). All of it is read from the agents'
  own files and the usage db, again only once they change.
- **Synced with the VS Code kittys.** Every thread is a session on a separate tmux server
  (`tmux -L agents`). The kitty beside a VS Code window starts in one (kitty-pair), and agentmux's
  middle pane attaches to the same one: one agent, two live views, nothing restarted or copied. A
  new thread made in agentmux also opens as a tab in that project's VS Code kitty, and the other way
  round: opening a project in VS Code that agentmux already has threads in, its kitty opens with a tab
  on each of them (a fresh thread only when there are none); a VS Code window switching to such a
  project adds the ones its kitty doesn't show yet. The agent
  redraws at the size of the view you last typed in. Pictures an agent draws (Claude Code's thumbnail of
  a pasted image) show in both; the middle pane's go through `imgrelay.py`, as it is a tmux inside a tmux.
  A picture goes only to the views open when it's drawn. A VS Code kitty's session is listed as a thread
  only while an agent runs in it (`claude`, `opencode`, `codex`, `agy` typed there): a dev server,
  tests or a plain shell in it stay that kitty's terminal (`lib.runs_agent`).
  `Ctrl+Shift+T` in a VS Code kitty opens the new tab where the shown tab is (its shell's directory,
  not the folder kitty started in), as a thread of the same project (`kitty-pair --new-tab`). Each
  tab is titled after its thread: the agent's own title, or the shell's directory.
- **`Super + N`** on its workspace (1) opens the agentmux app if it isn't open; else it starts a new thread in
  the agentmux you used last: the app (its `Ctrl+N`), or this one (`Ctrl+Alt+N`; it asks for a project first if none is open).
- **The home screen** (the middle pane with no thread shown) has a prompt box: `↵` starts a thread
  in the agent picked with `Tab`, your text as its first message. Above it are the project's threads,
  or with none yet, every agent (uninstalled ones greyed out): click one (or `↑↓` `↵`) to start it.
- **New thread** asks which agent: Claude Code, opencode, agy, Codex (the installed ones; the others
  greyed out). Any number of threads, of any agent, per project; each is its own session. This
  picker and the project picker are GTK popups like every other panel (blurred backdrop; Esc or a
  click outside closes them).
- **The Projects list** shows what you opened, what has a thread and what's open in VS Code, in a
  fixed order: each project keeps the place it first got (a new one goes last), so nothing
  moves as threads and VS Code windows come and go (`order` in `state.json`).
- **Reorder projects and threads** by dragging a row up or down its list, or with **`Alt+Shift+↑↓`**
  (remappable): with a sidebar focused it moves the selected row, anywhere else the shown thread
  (`Shift+↑↓` / `K` `J` also work while a sidebar has the keyboard). The order is kept (`order` / `thread_order` in `state.json`) and is the one
  `Ctrl+Tab` and the home screen go by; a new thread goes last. **Hold a dragged row on `↑ more` / `↓ more`** (or past
  the list's edge) and it keeps moving a place at a time, the list scrolling with it, until you let go or move back
  into the list. Moving by hand works in the list's own order: with a sort or a search on, it says so instead.
- **Search, filter and sort** both sidebars, in a box under the header (square, in the panels' lines). **`/`** searches as you type (Backspace, `Ctrl+U` clears, Enter opens
  the selected match and keeps the search, **`Esc`** clears it), the matched letters lit: Projects by name, folder,
  branch and their threads' titles, names and notes; Threads by title, your name, note, agent, account, model,
  branch and `#number`. **`>words`** searches what you typed to the threads instead (their prompts, from the agents'
  own files), showing the line it found. **`f`** / **`F`** steps through the filters, skipping those nothing passes:
  Projects *Needs you, Working, Done, Has threads, No threads, Changes, Ahead / behind, In VS Code, Not a repo*;
  Threads *Needs you, Working, Done, Waiting, Exited, Pinned, Subthreads, Worktree, Context ≥ 60%, Cold cache, Has a
  note, Snoozed, Archived* and one per agent listed. **`S`** steps through the sorts: Projects *Manual, Last active,
  Status, Name, Cost today, Changes*; Threads *Manual, Last active, Status, Newest, Context, Cost, Tokens, Name*
  (pinned threads first in every sort, a subthread under its thread). **`a`** in Threads lists **every project's
  threads** (each row says whose; opening one goes to its project). Under the header, two lines as in the Projects panel:
  the **search** (an input on a thin rule, blue while typing: click it, or `/`) with the **Sort** button at its end (green while a sort is on), and the
  **filter tabs** with their counts, the chosen one underlined (Projects: All, Working, Changes, Sync; Threads: All, Working, Needs you, Done,
  as many as fit; a click picks one, again goes back to All), ending in **▾**: the other filters, with their counts
  (Threads' also *Every project's threads*); one picked there shows in that cell. A menu opens its list under it
  (the current one ticked). `Esc` takes it all off; the header counts what's shown (`3/12`). Filter, sort and scope are kept
  (`view_projects` / `view_threads` in `state.json`), the search isn't.
- **Each project's spend today** ends its row (`$12.40 today`): every session of it, closed ones too, at API prices,
  from the Tokens panel's usage db, which the agents' hook writes as each turn ends.
- **Picking a project** (`Ctrl+Alt+O`, or `+ Open project`) is a folder browser. The first time (agentmux
  opens it by itself) it asks for your projects folder, the **root**, and remembers it
  (`~/.local/state/agentmux/state.json`); after that it opens there. `↵` or a click opens
  the folder, a git repo (its picture, its branch unless it's main, how long ago something was done in it) or any other
  one, and the app goes to a new thread's page for it. The ones worked in last come first. `→`, or the arrow of a folder
  that's no repo, looks inside; `←` goes up (also above the root, to open something anywhere); in there *Open this folder*
  (`Ctrl+↵`) opens the shown one and `^R` makes it the root. Typing searches folders
  up to 3 levels below (fuzzy, like the shortcut list); a query starting with `/` or `~` is a path (with a `/` at its end,
  that folder is the first).
- **Threads come back where you left them.** Each thread remembers its own conversation
  (`sessions` in `state.json`): Claude Code, Codex and agy report its id through their hooks;
  opencode has no hooks, so agentmux names its session itself when it starts the thread
  (`opencode --session <id>`). When agentmux (the app or the tmux one) opens after a restart or a logout, every open project
  gets its threads back at once, each on its exact conversation (`claude --resume <id>`,
  `codex resume <id>`, `agy --conversation <id>`, `opencode --session <id>`) under its old name, and
  the tmux one shows the thread you had in front of you. **The others sleep** (a moon in the lists, *Asleep* in the
  filter): they're there with their titles, but an agent only starts, in a second or three, once you open
  its thread or something is written to it (your message, a queued one, a subthread's report). A sleeping
  thread takes under 1 MB, a waiting agent 100–300 MB. An agent that runs is never put to sleep, and waking
  one sends it nothing. Settings → Threads → *Start every thread's agent after a restart* starts them all
  at once instead. Opening a project later brings back any of its
  threads that should be running but aren't. A thread without a known conversation (one that hadn't
  heard from its agent yet) continues the latest session of its agent there instead (`--continue`,
  `codex resume --last`). Closing a thread yourself (`x`, `×`, `Ctrl+Alt+X`) or quitting its agent forgets
  it (closed, its conversation is kept: see Closed threads below); closing the project doesn't (reopen it and its threads come back). A project with nothing
  remembered (a new one) starts nothing: the home screen asks which agent, with the keyboard on its
  prompt. `+ thread` starts fresh. Skipped for an agent whose conversation already runs straight in
  the project's VS Code kitty. Settings → Projects switches it all off.
- **More than one Claude Code, Codex or Antigravity account.** All stay logged in. One per agent is
  the **default**: new threads of that agent start on it, and it stays the default until you change
  it. **`Ctrl+Alt+K`** opens the **Accounts** panel: the agents down the left (each with its number of
  accounts and its default; a click or `Tab` picks one, the shown thread's agent first), the picked
  agent's accounts at the right, a card each: who's logged in (or *not logged in*), the plan, and each
  usage window as a bar (amber from 75 %, red from 90 %) with when it resets (*Resets in 2h 54m*; the time itself in its tooltip):
  Claude Code's **5-hour** and **weekly**, Codex's (a Free plan has one **monthly**),
  Antigravity's per group of models, as agy itself shows them (*Gemini Models*: Flash, Pro; *Claude and
  GPT models*: Opus, Sonnet, GPT-OSS; each a weekly limit). Percentages are *used* (agy's own screen
  says what's *left*). A **Free** plan (Codex's; Antigravity's, told by having no 5-hour limit) is a line per limit, without a
  budget: a day's part of it would be less than a turn. Numbers older than 10 minutes say how old they are beside the email. Beside a paid plan's limits, the **daily budget** shows how much of the weekly (or monthly) limit you can use per day
to make it last. Its days run from the limit's reset time to the same time the next day (a week that
resets Sunday 19:00 has days from 19:00 to 19:00, the last one ending as it resets): what was left as
the day began, divided by the days from then to the reset (`36% left`, 4 days → `9.0% a day`), so what
you use today doesn't shrink today's share. On the last day, all of what's left is the day's. Its bar
shows what the day has used against that share (*4% of 33%*, *29% left today*), amber from three quarters of it, red once
it's over. A limit given back before its time starts the budget again: all of it over the days left.
The day's start comes from `agentmux-usage.timer`, which reads
every account at each account's reset time of day (after a PC was off or asleep, as soon as it's back;
kept in `~/.cache/agentmux/usage.json`, also read after every turn; `agentmux usage all` moves the timer
when a reset time moves). If the nearest reading is more than an hour from the day's start, the budget
counts from that reading instead (its tooltip says since when). *this thread* marks the shown thread's account, *default* the
  default. `Enter` restarts the shown thread's agent in place on the selected account, on the same
  conversation (`claude --resume <id>`: for when its account runs out of usage); the default doesn't
  change. `Ctrl+D` or a row's **Make default** makes it the default (with no thread shown, `Enter` does).
  A click on a card does what `Enter` does for the shown thread; it never makes it the default (with no
  thread shown it only selects the card).
  **Drag** a card to another place to reorder an agent's accounts (or `Shift+↑` / `Shift+↓`, or **Move up** / **Move down**
  in its **⋯**): the app's account menu lists them in that order too, and so does every PC.
  Not while the agent is working. Any number of accounts per agent: **+ Add account** (under the cards)
  goes straight to its login (below); once logged in it's named after its email (before the @, Rename
  changes it), and one that doesn't get logged in, or turns out to be an account already there (the
  same email), isn't kept. With more than six accounts there's a search line; type a name that isn't an account yet in it (any text,
  `Client: Acme`; its folder's name is made from it): the same, under that name. A card that isn't logged in has **Log in**: the agent's
  own login on a page of the panel that's a terminal (vte4; `Ctrl+W` or **‹ Back** returns to the cards,
  and so does the login ending, the panel then saying who's logged in; a click on a link opens it in the
  browser, agy's *Click here to authenticate* too, `Ctrl+C` copies a selection; `Ctrl+V`, the **Paste** button or a middle-click
  types the clipboard's text in, a sign-in code: as keys, since agy's code field ignores a terminal's paste), no thread, and the threads that
  run are left alone (`agentmux account login`; without vte4 it runs in a kitty and the panel comes back
  after): Claude Code `claude auth login`, Codex `codex login`, Antigravity `agy login`, each into the account's own
  folder, where the agent keeps it.
  A logged-in card's **⋯** has **Log in again**: the same login over the old one (highlighted when its login has expired).
  **Remove** (or `Delete`; a second click confirms) logs it out on this PC and drops it from every
  PC's list (not `main`, the agent's own login; not one a thread runs on; its conversations stay). **Rename** (or `F2`)
  gives an account the name it's shown by everywhere (the panel, the threads, the status bar, the
  home screen; at most 24 characters, a longer one from before is shown cut with …): Enter keeps
  it, Esc doesn't, an empty name is its own again (`main` for the agent's own
  login, else the name it was added as, which stays its folder's). The names and the list of accounts
  are in `config/agentmux/accounts.json`, in the repo: another PC shows the same accounts under the same
  names, *not logged in* until you log in there (logins never go in the repo; an account added on
  another PC gets its folder here the first time a thread runs on it). The default stays per PC.
  The usage first shows what was read last (Claude Code's own in each account's `.claude.json`,
  agentmux's in `~/.cache/agentmux/usage.json`), then what the agents have written since (every account at once,
  again every minute while the panel is open, and right away with **Update** in the header or `F5`). agy is
  asked with its own `agy usage`, Claude Code with its own `/usage` (a reading over 5 minutes old, or with **Update**; about 2
  seconds, 0 tokens), so an account shows its limits without a prompt on it; Codex writes them only after a turn. A thread's turn shows at once: the panel follows the usage files. An account that
  couldn't be read shows its saved numbers and when they were (*Read 2h ago*).
  An account is a config folder (`CLAUDE_CONFIG_DIR`, `CODEX_HOME`, agy's `GEMINI_HOME`): `main` is `~/.claude` /
  `~/.codex` / `~/.gemini`, the others are `~/.local/share/agentmux/accounts/<agent>/<name>/` on each PC (logins
  never go in the repo), linked to main's for everything but the login: settings and hooks, skills,
  plugins, history and the conversations (Claude's `projects/`, Codex's `sessions/`), which is why
  another account can resume one. Claude Code asks before it goes on with a conversation another account
  started (*This session belongs to another account*): the thread shows *needs you*, and you answer on its
  screen (**Copy to … and continue**, then **Continue**). agentmux never picks that for you. **Antigravity**'s accounts work
  the same way since 2026-12-25: agy keeps an added account's login in that account's folder
  (`AGY_CLI_FORCE_FILE_TOKEN_STORAGE`), so its accounts run side by side. `main` is agy's own login, in the keyring as
  always. Before that agentmux kept the others' logins in the keyring itself (`agentmux-agy`) and swapped them:
  those accounts need **Log in** once more, and `secret-tool clear service agentmux-agy account <name>` removes an old one.
  A new Claude Code account's own `.claude.json`
  starts with main's theme, MCP servers and folder trust. Add one in the panel (or `agentmux account
  add <name>`), make it the default, start a thread: Claude Code's first-run screens and `/login` (as
  that account). `agentmux account` lists them (`*` the default); `agentmux account default <name> [agent]`, `agentmux account add "<name>" [agent]` / `remove <account> [agent]`,
  `agentmux account switch [thread] [name]` do the panel's two things. Each thread's row
  and the status bar name its account, and the home screen the default.
  The first message after a switch reads the whole conversation again on the new account (the cache
  is per account): `/compact` first on a long one. A thread reopened after a restart is on the account
  it had. Remove one: delete its folder.
- **Panels close and reopen:** `Ctrl+Alt+1` / `Ctrl+Alt+2` / `Ctrl+Alt+3` (Projects / Threads / Terminals), or the `×` in a
  panel's header (`─` in the terminal list's); a closed one shows as `▸ projects Ctrl+Alt+1` in the status bar (click it) and stays closed
  until reopened; reopened, it has the keyboard. Closing Terminals only hides the column: its shells keep running.
- **Collapse Projects / Threads:** `‹` beside a sidebar's `×` (or `c` in it) folds it to a narrow strip:
  a row per project (its state dot and initial) or thread (its state and number), `+` at the bottom;
  click one to open it, `›` at the top (or `c`) opens the sidebar back to its width. It stays
  collapsed until opened (`collapsed` in `state.json`); dragging its border wide opens it too. Each sidebar
  has a minimum and a maximum width (Projects 20–40 columns, Threads 24–50): dragged narrower than its
  minimum it collapses to its strip, and it stops at its maximum.
- **States and notifications, for every agent.** Each thread shows *needs you* (a permission prompt,
  a question, a plan to approve), *error*, *working*, *done* (finished, not looked at yet), *waiting*
  or *agent exited*; a desktop notification comes when it needs you (stays until you act, and goes away by itself once
  you open the thread, answer it (a permission approved counts: Claude Code's PostToolUse hook), the
  agent finishes or quits, or the thread is closed), finishes,
  fails or exits, once, and not for the thread you're looking at; clicking it opens the thread.
  Where it comes from: the agents' own hooks (`agentmux hooks` installs them into
  `~/.claude/settings.json`, `~/.codex/hooks.json` + `codex_hooks` in `~/.codex/config.toml`,
  `~/.gemini/config/hooks.json`; `setup/setup-dev.sh` runs it), and the screen, read by tmux in the
  sidebars' subscription: "esc to interrupt" (agy: "esc to cancel") = working, a dialog's footer
  ("Esc to cancel", Codex "Press a number to choose", opencode the choices of its permission or question, agy "↑/↓
  Navigate") = needs you. opencode 2.x has no hooks: screen only. **Subagents count as working**: a
  thread stays *working* ("· 2 agents") while its subagents or background agents run, even after its
  own turn ended, and notifies *done* when the last one finishes (SubagentStart / SubagentStop hooks,
  Claude's `◯ <agent> <task>` rows on screen, agy's `fullyIdle`).
- **What needs you, wherever it is:** `Ctrl+Alt+U` shows the next thread, in any project, that needs you
  (a permission, a question, Claude's trust screen), failed, or finished while you weren't looking: the most
  urgent first, then the one waiting longest. Press again for the one after (`agentmux attention`).
- **Go to any thread (`Ctrl+Alt+Space`):** every project's threads in one list, the shown project's first.
  Type part of a thread's name or its project's, Enter goes there (that project's terminals too).
- **On the bar:** the robot icon left of the code-backup one is agentmux's threads, seen from any workspace.
  Red with a count when some need you or failed, amber when some finished unseen, green while agents work, hidden
  when all are idle. Its card lists them. A click jumps to the next one (as `Ctrl+Alt+U`, and brings agentmux
  up); a right-click just opens agentmux. The sidebars write `$XDG_RUNTIME_DIR/agentmux/bar.json` when what it shows
  changes and signal waybar (15): nothing polls.
- **Your own name for a thread:** `e` on its row in Threads (`agentmux rename`). The name is shown instead of the
  agent's title, in Threads, the home screen, the bar card and its notifications, kept across restarts and into
  the archive. Empty: the agent's title again.
- **Notifications say what matters first:** *inkwell is done*, *inkwell is asking*, *ran into an error* or *the agent
  quit*, with the project's picture and the agent's logo on it; then, quietly, the agent and the thread; then the start of
  its answer, or the very question or command it waits on. A click (or **Open**) shows the thread in the agentmux you
  used last, the app or the tmux one. None comes for the thread you're looking at. A subthread finishing a task for another thread doesn't notify you: its
  reply goes to that thread. Settings → *Also when a turn took under a minute* off: only longer turns notify.
- **Voice:** what a notification says is also said out loud, with which thread it is: *Dotfiles, Claude 2, thread 3, finished*
  (the project, the agent and its account by the name you gave it, the thread's # in the lists), *Renovo, Codex 1, thread 1, wants to run a
  command*. Several at once are one sentence, and what you opened or answered meanwhile isn't said.
  The **Voice panel** (`Super + Alt + V`, `agentmux voice panel`, or Settings → Voice) has all of it: *Voice* (volume, speed, and which one:
  listen, use, download, remove), *What it says* (the account, the number, the title, the start of the answer; for which events),
  *When it's quiet* (do not disturb, the microphone in use, hours of the day) and *Projects* (say nothing about one, or how to
  say its name: type it as it sounds). `Space` there: hear it, `s`: stop talking. `agentmux voice on | off | test | stop` from a terminal.
  Online voices (Jenny at first) are Microsoft's, through edge-tts, installed with Piper; Audio Cursor isn't needed: **each sentence is sent to
  Microsoft**, which makes the speech. The others are Piper's, made on this PC (`~/.local/share/agentmux-voice`, installed by `setup/setup-dev.sh`):
  nothing is sent, and one of them (Amy) steps in when the online one can't be reached: no internet, or no answer in 10 s and three
  tries, each on a new connection (how it went is in `journalctl --user | grep Neural`). No tokens either way, and it only runs while it speaks.
- **A working thread's row says how long its turn has run** (`working 4m`, from its first minute).
- **`y`** on a thread's row copies its agent's last answer (the text, no tool calls) to the clipboard
  (`agentmux copy-reply`).
- **`X`** in Threads closes the project's settled threads and the idle ones that finished, at once, after asking.
  Never one that works, needs you, is pinned or still owes a reply. Their conversations are kept (reopen from home).
- **An agent that quit** leaves its thread a shell, its row saying `agent exited · R restarts`. `R` (or the
  *Restart* button on the "Agent exited" notification, `agentmux restart`) starts the same agent again on its
  last conversation, account and folder. A running agent is never restarted.
- **Pin, snooze, settle** (keys on a thread's row in Threads; `agentmux mark pin|snooze|settle|wake [thread]`):
  `p` **pins** it (listed first, `` beside its number). `z` **snoozes** it: 30 min, again 2 h, again tomorrow 9:00,
  again awake. A snoozed thread folds into one `▸ 2 snoozed` row (Enter opens it, each with `zz 14:30`) and keeps
  working. It comes back by itself when its time is up (the sidebar wakes once then, not a poll) or sooner when it
  needs you or fails. `s` **settles** it: done for now, dimmed at the bottom, until its next turn. The order is also
  the one `Ctrl+Tab` and `Ctrl+1…9` go by. Kept in `state.json` (`marks`).
- **Archive** (`A`, `agentmux mark shelve`): a thread you're keeping but not using folds into one `▸ 3 archived` row
  at the bottom (Enter opens it), dimmed, until its next turn or `A` again. One left waiting (or exited) for 3 days
  is archived by itself (agentmux settings, `Ctrl+Alt+S` → Projects; never one that works, needs you, just finished or is pinned, nor the
  one on screen); `A` on it brings it back and its days count from then. An archived thread is still
  open; a closed one is under *Closed* on the home screen.
- **A note per thread** (`N`, `agentmux note [thread] [text]`): one line of your own (`✎ waiting on the client`),
  in amber under its name, found by the search, shown in its details. A popup takes it; empty removes it
  (`notes` in `state.json`).
- **Thread details** (`i` on a thread's row, `Ctrl+Alt+V` for the shown thread, `agentmux details [thread]`): the thread in numbers — prompts and turns,
  how full its context is and how it grew turn by turn (the drops are compactions), its
  tokens (in, out, cache) and their cost at API prices (in Terminal also by hour), how long it worked and its longest turn,
  the model, account and its limit, branch and folder, the commits made in its folder since it started (anyone's)
  with the files and lines, and every prompt you typed, newest first. Each prompt can be **copied** or started
  as a **new thread** of the same agent, in the same project, on the same account (for a thread whose context is
  full): only your words, nothing added. The window (`threadgui.py`) is one narrow column as tall as what
  there is to show: the newest three prompts and commits, the rest behind **Show all**; Terminal: a page
  over agentmux (`details.py`: `↑↓` a prompt, `y` copy, `n` new thread with it, `r` read again, `Esc` close);
  `I` opens the other one. All of it is read from the agent's own files, the usage db and git: no agent is asked.
- **Closed threads:** a thread you close keeps its conversation (the last 40). The home screen lists the
  project's latest five under **Closed** (`↺ title · claude · closed 2h ago`), and Enter or a click reopens one on its
  conversation, on its account, in its worktree if it had one and that's still there (`agentmux reopen <id>`).
- **Old threads and plans** (`Super + Ctrl + Shift + A`, `threadsgui.py`): every conversation Claude Code, Codex, opencode and
  Antigravity keep on this PC, in agentmux or not, by project, with its size and when it was last used; **Plans** has the plan
  files (Claude Code's `~/.claude/plans`, Antigravity's), each with **Read**. Filter by time (*Not in 30 days*…, or two days clicked in its calendar),
  agent or words, tick some or *Select all*, then **Delete** (twice: it's for good). A thread that's open, also in a closed
  project, or used in the last 10 minutes can't be deleted; Claude's memories are never touched, and its tokens are counted first.
  **Automatic deletion** (off until you switch it on, for this PC only) does the same once a day: threads and plans each have their
  own switch and their own time, 7 days to a year, since they were last used (a plan: last written); *Old enough now* shows what would go (`agentmux clean-old -n`).
  Claude Code has a clean-up of its own: after 30 days, **open threads too**. The panel says so while that's on; its *Stop that*,
  or either switch, puts it off for ten years (`cleanupPeriodDays` in `~/.claude/settings.json`), so only what you set here counts.
- **Subthreads: one agent hands work to another.** Say it in plain English, in any thread: *"ask agy to write the
  tests for auth.ts"*, *"get Codex to review this, then fix what it finds"*. The agent writes a detailed prompt and
  runs `agentmux spawn agy <file>`. agy opens as that thread's **subthread**, listed right under it
  (`↳ ✳ agy #5`; the parent's row says `· 1 sub`). Click it to watch, type into it, close it, like any thread.
  When it finishes, one line is typed back into the parent once it's idle: `[agentmux] subthread #5 (agy)
  finished. Its reply (320 words): ~/.cache/agentmux/replies/<thread>.md`. The parent reads the reply and carries on.
  More work for the same subthread: `agentmux tell 5 <file>`, reported the same way.
  - **How the agent knows:** a message that names another agent (`claude`, `codex`, `agy` / `antigravity`,
    `opencode`) gets one line telling the agent the command (`hint.py`, a waited-for hook: Claude Code's and
    Codex's `UserPromptSubmit`, agy's `PreInvocation`). Other messages get nothing. opencode has no hooks: it can
    be a subthread, and a parent if you tell it the command.
  - **No loops:** a subthread can't hand tasks on (it gets no hint and `spawn` refuses), each task is reported
    once, turns you start in a subthread report nothing, and a thread waits on at most 3 subthreads at a time and hands
    out at most 10 tasks an hour; past that it's told to ask you. Nothing is typed into a thread showing a dialog.
  - Subthreads run in the parent's folder (its worktree, if it has one); `--worktree` gives one its own.
    Closing a parent leaves its subthreads as ordinary threads. A reply file goes when its thread is closed.
  - `agentmux hooks` once (after updating) adds the hint hook to each agent; agents already running may pick
    it up only in their next session.
- **One thread reads another, when you name it.** Every thread has a number, unique in its project: it's at the end of its row (`#2`), in the app and the tmux one. What a thread started
  (subthreads, Claude Code's own agents) counts as `#S1`, `#S2` … under it in the app; a subthread's own number is in its tooltip. Write *"see what thread 2 decided about the login"* (or *threads 2 and 3*) and
  the agent you wrote it to can run `agentmux read 2`: that thread's last turn (your message, its answer, the files it changed).
  `agentmux read 2 5` gives the last five turns, `agentmux read 2 all` puts the whole conversation in a file to search.
  - **Only the ones you name**, in your own words: any other is refused, and so are numbers in a paste, in an agent's report or in
    another project. It goes one way (thread 2 can't read this one), and ends when either thread closes or the PC restarts. A
    subthread reads none. It's `agentmux` that refuses, not a sandbox: an agent's shell can still open files of yours.
  - Thread 2 isn't woken, told or asked: its own conversation file is read, whichever agent it is. It costs one line (~70 tokens),
    on that message only, and what the agent then reads. A bare `#2` does nothing (it may be a pull request).
  - **Every agent can**, and can be read. The line comes from a hook in Claude Code, Codex and Antigravity; for the app's own Codex
    threads it goes beside your message, where Codex takes such notes. opencode has neither, so the line is put under your message
    (you see it in opencode's own screen, not in the app), and only for messages sent from the app or the queue: typed in
    opencode's own screen, nothing sees them. Codex and opencode get a pass in the line (`--pass …`): it says which thread asks,
    as Codex's sandbox can't reach tmux.
- **Two threads on the same file** (the app): when both changed it within the hour, each one's row says *Shares 3 files with #2*
  beside an amber sign; point at it for their names. *Shared files…* in the thread's menu (right-click) lists them under
  the other thread, with their folders: a file opens in the Code window, the thread's row goes there. Files since deleted don't count. Looked up as a turn ends, only in a project with more than one thread awake, from what the
  agents noted down; threads in worktrees of their own never clash. Only you see it: 0 tokens.
- **Git numbers in Projects** (`~3 ↑1`) are asked again at most once a minute, and only while agentmux can be
  seen (its window on a shown workspace, or attached in another terminal). Coming back to it refreshes them.
- **Queue (`Ctrl+Alt+J`):** write the shown thread's next message while it works. Enter queues it, and it's typed in
  once the thread finishes its turn (pasted, then Enter, as you would). An idle thread gets it at once. Queue
  several: one goes in per finished turn, oldest first, never while the thread asks you something or after an
  error. The popup lists what's queued: a click takes one back into the line to edit, `×` drops it. The thread's row
  says `⧗ 2 queued`. Claude Code, Codex and agy: their Stop hook; opencode: its screen going idle (seen by the
  Threads sidebar, or by the app's service while only the app runs). Closing the thread drops its queue. Only your text goes in: nothing is added, and nothing is
  sent on a timer (`agentmux queue add <thread> <text>` from a script).
- **Checkpoints:** with them on for a project (`agentmux checkpoints on [dir]`; `off` stops them), each turn
  starts by saving the project's files as they are: a commit object of the whole working tree (untracked files
  too, ignored ones not) under `refs/agentmux/<thread>/<n>`, made with a copy of the index, so the agent's index,
  branch, HEAD, stash and files are never touched. Claude Code and Codex: their prompt hook; agy: its
  `PreInvocation`; opencode: when its screen turns *working* (seen by the Threads sidebar or the app's service, so while either is
  open). A turn that changed nothing adds none. The last 50 per thread are kept, and they go when the thread is
  closed. `agentmux checkpoints [thread]` lists them. A worktree thread always has them. They are what the Changes
  panel's Rewind works from. 0 tokens: the agent never hears of them.
- **Several repos in one project:** a project folder that isn't in a git repo but holds some directly inside it (`backend` and
  `frontend`, up to 8; more is a folder of projects) shows theirs. Projects says `dev · 2 repos` when all are on one branch, else each with
  its own (`backend dev · frontend main`), their changes added up. Checkpoints are made in each; Changes has a dropdown for the repo, and compares,
  rewinds and commits that one only. A worktree thread of such a project gets a folder with a worktree of each repo side by side, all on
  the same new branch name; the project's other files (its `AGENTS.md`, a compose file) are links there to the real ones, so a change to
  those is the project's at once. **Merge** merges each repo's branch into that repo's own, or none if one can't be; closing the thread
  removes all of them or none. `lib.nested_repos`.
- **Worktree threads:** in a git project, the New thread picker has **In a worktree** (`Tab` flips it;
  `agentmux new-thread <agent> --worktree`). The thread runs in a git worktree of its own, on a new branch
  `am/<repo>-<n>` from the project's HEAD, so it can't trip over the project's other threads. The folder is
  `~/.local/share/agentmux/worktrees/<repo>-<id>/<n>`, outside `~/code`, so the project list and codesync don't
  take it for a project, and its uncommitted work isn't in the code backup until committed. It's listed under its
  project with its branch (` demo-1`), has checkpoints by itself, and reopens in its folder after a restart. It
  doesn't open in the VS Code kitty, which shows the project's own folder. **Merge** in Changes merges its
  committed work into the project's current branch: it asks once, and is refused while either side has
  uncommitted changes or a thread is working in the project. A conflict is undone, to merge by hand. Closing the
  thread removes the worktree and branch only when nothing would be lost (no uncommitted change, the branch
  merged); otherwise both stay, and the status bar says where.
- **Changes (`Ctrl+Alt+G`):** which prompt of which thread changed what, a popup like every panel (`agentdiffgui.py`).
  **Prompts** lists every prompt that changed files, the newest first, of all the project's threads (closed ones, and
  a thread's own from before a `/clear`, for 3 days): *Thread #2 · Prompt 21*, its
  time and your words. One opens onto the files it changed, with only its own changes: two threads in one folder are told apart, and a
  commit takes nothing away. Claude Code notes for a command whatever changed in the folder while it ran (another thread's edits during a long
  test run too): each change goes to the thread that made it. A file changed several times shows what came of it in the end; one made and deleted
  again isn't listed. Files in another working folder of the project (`git worktree`) are there too, as far as the agent noted them. It's read from the agents' own logs (`agentmux/prompts.py`, `edits.py`; 0 tokens), so what a script of an
  agent's changed outside the project isn't in it, and a file its agent only noted the name of is shown from the checkpoints. A prompt's
  number is its place in its thread: point at a message of yours in the app and it's under it (*Prompt 21*); a click opens Changes on it.
  **Not committed** is all of git's uncommitted work, each file under the prompt whose lines these are, the newest (*Not by a thread*: no
  thread's, so yours or a script's); the app's files column has the same list (`⋯`, *Not committed yet*). **Commits** lists the branch's commits, the newest first (100 at a time, *Older commits* at the end; the line over
  them says how many aren't pushed); one opens onto the files it changed. The last tab is
  **Not pushed** on the main branch (all GitHub doesn't have yet, committed or not) and **Since main** on another one (all that differs from
  the base branch: the remote's default, else main / master). The selected file's diff is at the right (`diffview.py`,
  shared with Commit), the words that changed within a line marked. **Rewind** (on a prompt of this thread; press twice, it turns red
  first) puts all the folder's files back to how they were before that prompt, so what came after it goes too, other threads' work as
  well: changed and deleted ones restored, files made since deleted, ignored ones (`node_modules`…) untouched. A checkpoint of now is made
  first (`agentmux checkpoints` lists them). It's refused while the thread works or another thread works in the same folder. The
  conversation isn't touched (Claude Code's `/rewind` does that), nor are the index and branch: what was staged stays staged. Without
  checkpoints there's no Rewind: **Turn on** starts them for this project. **Commit…** opens Commit on the folder, wherever it is;
  **VS Code** opens it; a worktree thread's has **Merge** too.
- **MCP servers for every agent, without starting a thread again** (`Super + Ctrl + X`, `panels/mcpgui.py`): paste what a server's
  page tells you (its address, a command, a line for Claude Code or Codex, or JSON) and press *Add*. Claude Code (every account), Codex,
  opencode and Antigravity have its tools at their next step, in the threads already open too. *Move here* takes over a server that only
  one agent has, once it works from here. If a server wants a sign-in, its page opens in your browser, once for all agents.
  Each server and each of its tools has a switch, and *Projects* keeps it to the projects that need it (their worktrees too): what's off
  costs no tokens. The page says about how many tokens its tools are.
  Under them is each agent, with everything it has: from its own settings, with Claude Code and its plugins, not signed in yet, and shared by all.
  Claude Code's page has a dropdown for its accounts: each has its own connectors, connected and disconnected on claude.ai (*Manage*), shown as that
  account's newest chat had them.
  How it works (`local/lib/mcphub`): every agent has one server, `hub`, which has no tools of its own. In a thread it's a waiter of
  0.6 MB. A server starts at its first call (one for each thread, or *One for all threads*) and stops after 15 minutes without one, or
  with its thread; the hub (`mcphub.socket`, about 12 MB) runs only while one is in use. Adding a server keeps what the agents have cached:
  Claude Code only gets the new tools' names, at the end of the conversation. Keys and sign-ins are in `~/.local/share/mcphub`, only yours to read,
  on this PC only and not in the dotfiles. Only tools go through it, not a server's prompts or resources. A thread started before the hub was there needs
  starting again once.
- **A browser for every agent**, to test the project it works on: ask it to "open localhost:3000 and
  check the sign-up form" and it opens pages, clicks and types, takes screenshots, reads the console
  and network requests, runs Lighthouse or a performance trace. It's the `browser` MCP server
  (`browser-mcp`: Google's chrome-devtools-mcp, a pinned version installed by `setup/setup-dev.sh`),
  registered for Claude Code (every account), Codex, opencode and agy by `agentmux hooks`. Each
  thread gets its own Chrome, started on its first browser call: headless (nothing on screen),
  1366×768, with a throwaway profile deleted when it closes, so it never sees your own Chrome's logins,
  tabs or cookies. To watch one click around, switch *Show the window* on in the
  Browser panel, or start one agent with `BROWSER_MCP_SHOW=1`.
  Until that first call a thread holds only a tiny waiter (under 1 MB: `local/lib/agentmux/browserwait.c`), not the
  ~90 MB server. After 30 minutes without a browser call the server and its Chrome are stopped; the next call opens
  a new, empty browser (the Browser panel changes the minutes, or `BROWSER_MCP_IDLE_MIN` in one agent's environment, `0` = never).
  It's also made to cost few tokens (`browserslim.py`): a tool list a quarter as long (the rare tools, like
  Lighthouse, traces and dark mode, are asked for with `tool_help`), `batch` to run several steps in one call,
  page snapshots cut at 20,000 characters, with `find` for one part of a long page and link addresses only when asked
  for (`links`), only what changed on the page after a click, and lists without what loaded fine. A page is read once
  what the last step asked the network for has come (2.5 seconds at most), so an app isn't read while it's still empty.
- **Your own Chrome, with your permission** (`my-chrome`): for work that needs your logins, any agent (Claude Code,
  Codex, opencode, agy) can use the Chrome you have open: ask it to "use my Chrome to …". It works in its own tabs, in a
  purple tab group with its name, without taking the tab in front from you, and never sees your other tabs. To hand it
  the one you're on, ask it to ask for it; drag a tab out of the group to take it back.
  - **You can watch**: a thin purple border is round the page while an agent works in it (until 30 seconds after its last step, or Stop; never in
    its own pictures). Bring its tab to the front and a purple cursor with the agent's name goes to each thing it clicks or
    types in. Behind another tab there's none, so it loses no time there. On a workspace that isn't on the screen it
    works too: the agent reads, clicks and takes pictures, only a video doesn't get going.
  - **It asks first**, in a popup that says which agent, which site and why: *Once* (until it goes to
    another site), *This session*, *Always* (every agent; `my-chrome forget <site>` takes it back), or *No*. No answer in two minutes is No. On a site you allowed it reads and clicks freely, but asks
    again, naming the button, before a step that sends, buys, deletes, publishes, uploads or the like (`rules.py`; in
    doubt it asks).
  - **The same step for 10 minutes**: the popup offers it beside *Once* where the same button means the same thing (Save, Post,
    Enter in one field, an upload). It's for that agent, on that site, that button; an upload only for files of the folder you
    approved. Never offered for paying, deleting, signing out, or a *Yes* / *OK* / *Confirm*. Stop ends it.
  - **Without asking**: Browser panel → *Sites*, the arrow on a site's row, sets what every agent may do there unasked: save changes,
    upload (pictures, videos, sound), post and send, delete. All off at first; *Always here* in the popup sets one too (not
    deleting). Always asked: paying, signing out, deleting an account or a whole project, a *Yes* / *OK* / *Confirm*.
  - **The Browser panel** (`Super + Ctrl + Shift + B`): *Now* (your Chrome: each agent, its last step, its tabs, what you said No to, what it may do without asking; stop it,
    go to its tab, or switch agents off altogether; and the threads' hidden browsers: close one, how long until it closes by
    itself, show its window), *Sites* (one list: each site is asked about first, allowed or blocked) and *Activity* (the log
    below as it grows, by day, agent and browser; the search finds a site).
  - **Files**: it can upload to a file field or through the button that opens the file window (the window itself stays
    closed), and asks you each time, naming the files.
  - **Extensions' pages** (`chrome-extension://…`, like DevFlow's) work the same, in front or behind: asked about like a site, by
    the extension's name. Chrome allows it only when started with `--extensions-on-extension-urls` (`config/chrome-flags.conf`, read as
    Chrome starts), which holds for every extension with the debugger permission. Password managers' and wallets' pages are blocked.
    In the hidden browser an agent loads an unpacked extension from its project's folder itself (`install_extension`, through
    `batch`): without your login or data.
  - **Never**: password, card and one-time-code fields (you fill those), incognito, Chrome's own pages, password
    managers, payment sites and banks (a starting list, it can't know them all: `my-chrome block <site>` adds one).
  - **Stop**: Desktop Companion's button in Chrome, `Alt+Shift+Q` (while Chrome has the keyboard), *Cancel* on Chrome's "started debugging" bar, or `my-chrome stop`. It
    lets go of every tab at once, and an agent has to ask you before it goes on.
  - **Said no and changed your mind?** An agent can't ask about the same thing again for 10 minutes; `my-chrome ask-again`
    lets it, and the popup opens again on its next try.
  - **Off** altogether: `my-chrome off`, until `my-chrome on`; downloads and the rest of the extension go on.
  - `my-chrome status` says what's connected and which sites are always allowed; `my-chrome forget <site>` asks about one
    again. Those are per PC (`~/.config/my-chrome/sites.json`). What was done, there and in the hidden browsers, is logged
    for 30 days in `~/.local/state/my-chrome/` (typed text only as its length).
  - **Its limit**: this guards against mistakes and pages that try to trick an agent. It's not a wall against a program
    running as you: an agent that may run any shell command could go round it. And what an agent reads goes to its model's
    company, as everything it reads does.
  - How: a part of Desktop Companion (`local/lib/chrome/agents.js`; set up as under Downloads) and the program it talks to
    (`local/lib/mychrome/host.py`, started by Chrome and gone with it), which decides everything and which the agents reach
    over a socket. `agentmux hooks` gives it to the agents once the extension is installed (new threads have it).
- **Terminals, like VS Code's:** the shown terminal takes the column's full height; a thin list at
  its right names every terminal of the project (`+` in its header, or `Ctrl+Alt+T`, adds one).
  Click a row (or `↑↓` `↵` in the list, `Ctrl+Alt+↑↓` anywhere) to show it; a long list scrolls
  (the wheel, `↑ more` / `↓ more`). Split is separate: the split button (`Ctrl+Alt+D`) splits the
  shown terminal in two, stacked, sharing the height evenly; the list shows each half as its own
  row, joined by `┌ └`. The shown and the hovered row have their own split button (that terminal in
  two) and a `×` that closes that terminal alone (one half of a split stays); `Ctrl+Alt+W` closes
  the focused one; the last one closes the column. `─` in the header minimizes the column (`Ctrl+Alt+3`): its shells keep running,
  `▸ terminals` in the status bar brings it back. Drag the border left of the list (or of the
  column) to resize; both widths are remembered. Dragged narrower than its names, the list collapses to its
  icons; the terminal itself stops at 20 columns. The shown terminal's row has the blue edge at its right, collapsed too.
  `›` at the left of its header (beside the count of terminals) collapses it to just that (`‹` expands it back to its width; it stays
  collapsed in every project until expanded). Each terminal is a window of the project's
  `<project>·terms` session on the agents server (`local/lib/agentmux/termlist.py` is the list).
- **Maximize a panel:** `Ctrl+Alt+Z` gives the focused panel (Projects, Threads, the thread, or the
  terminals, which count as one with their list) the whole width; the others are hidden and the
  status bar says `maximized`. `Ctrl+Alt+Z` again puts the layout back as it was (the widths aren't
  touched). A focus key for another panel, or closing one, also puts it back first.
- **Terminals are per project:** the column shows only in the projects where you opened it (`Ctrl+Alt+T`);
  switching to another project hides it (its shells keep running) and brings it back when you return.
- **Agents started before this** (straight in a kitty, not in tmux) show as `⚠ title`; Enter on
  one (or `a`) **adopts** it: `/exit`, then the same conversation resumes in tmux in that same kitty
  (`claude --resume <its session>`, found by its title). Only when you choose; it asks first.
- Keys (no prefix; Ctrl+Alt so nothing clashes with Hyprland or Claude Code), all **remappable** in
  Settings: `Ctrl+Alt+P` / `Ctrl+Alt+A` / `Ctrl+Alt+M` / `Ctrl+Alt+E` focus Projects / Threads / the
  thread / the terminals (a closed one is brought back), `Ctrl+Alt+F` the next part (left to right,
  wrapping), `Ctrl+Alt+N` new thread, `Ctrl+Alt+K` accounts, `Ctrl+Alt+O` open project, `Ctrl+Alt+T` terminal,
  `Ctrl+Tab` / `Ctrl+Shift+Tab` next / previous thread of the project (round again), `Ctrl+1` … `Ctrl+9` its 1st … 9th thread
  (in the Threads list's order; an option in Settings → Projects, off gives those keys to the agent); with Projects
  focused (`Ctrl+Alt+P`) the same keys go through the projects, and the focus stays in Projects,
  `Ctrl+Alt+D` split terminal, `Ctrl+Alt+↑↓` previous / next terminal, `Ctrl+Alt+W` close terminal, `Ctrl+Alt+X` close, `Ctrl+Alt+1/2/3` panels, `Ctrl+Alt+Z` maximize, `Ctrl+Alt+←→`
  resize, `Ctrl+Alt+S` settings, `Ctrl+Alt+R` reload (configs read again, every pane restarted; agents
  and shells keep running), `Ctrl+Alt+Q` quit, `Ctrl+Alt+?` this list. In the sidebars: `↑↓`, Enter or a click, the
  wheel; long lists scroll with the selection (`↑ more` / `↓ more`); both: `/` search, `f` / `F` filter, `S` sort, `Esc`
  clear; Agents: `n` new, `a` every project's threads, Enter on a ⚠ row adopts it, `r` rescan, `p` pin, `z` snooze,
  `s` settle, `A` archive, `e` name it, `N` note, `i` details (`I` the other style's), `R` restart an agent that quit,
  `y` copy its last answer, `X` close the settled and finished.
- **Closing the window only detaches:** the agents keep working (and notifying), the terminals keep
  running, and `Super + A` comes back to it as it was. **`Ctrl+Alt+Q` really quits:** a popup asks
  first (`↵` quit, `Esc` cancel), saying what's still running (agents at work or waiting on you, terminals running a
  program), then ends the workspace, its threads and its terminals. Threads also open in a VS Code
  kitty keep running there; the others are remembered and come back on their conversations the next
  time agentmux opens, as after a restart. Terminals don't come back.
- **Settings** (`Ctrl+Alt+S`, or System Settings → More settings → agentmux): a window laid out
  like System Settings (search, sections: Shortcuts, Notifications, Projects). Click a shortcut and
  press the new keys (Esc cancels); a key already in use is refused, and so are Super (Hyprland's) and
  Ctrl + a letter without Alt (the shell's and the agents'). `Default` / `Reset all` put them back.
  Switches for the notifications (needs you / finished / error / agent quit) and for resuming a
  project's agents when it opens. Saved in `config/agentmux/settings.json` (only once something
  changes; synced with the dotfiles) and applied at once: the keys, the status bar, `Ctrl+Alt+?` and
  the Super + K list follow.
- **Closing:** a project or thread shows its `×` when selected or under the pointer; a click on it
  asks right under that row without opening it (also `x` / `Delete` in a sidebar). The question says
  what ends; `y Close` (or `y` / `↵`) does it, `n Cancel` (`n`, `Esc`, a click elsewhere) doesn't.
  `Ctrl+Alt+X` (remappable in Settings) asks the same for the selected row of the focused sidebar,
  or else for the shown thread. Closing a thread ends its agent. Closing a project ends its threads
  and terminals and takes it off the list, except a thread open in a VS Code kitty (ending it would
  close that kitty): it stays, and the project stays listed while VS Code has it open.
- **A thread's CPU:** one using 10% of a core or more shows it in Threads, in place of *working*:
  `claude · 156% vitest` (amber from a whole core: it's what slows the PC). Read from the thread's
  cgroup (each tmux pane is one), so the commands it ran that already finished count too.
- Light by design: the sidebars sleep until tmux reports a change (a control-mode subscription,
  checked by tmux once a second); nothing polls tmux. While a thread works or shows its CPU, Threads
  looks at its cgroup every 5 s (a file read). A thread nobody watches that is just an
  idle shell is closed when its last viewer leaves; running agents and terminals stay.
- Copy and paste work as in any terminal, in agentmux and in the VS Code kitty (both are tmux): the
  wheel scrolls the history; a drag (or double / triple click) selects; `Ctrl+C` copies the selection
  to the clipboard (nothing selected: interrupt, as usual); `Ctrl+V` pastes; typing or `Esc` drops the
  selection. A selection also goes to the primary selection (middle-click). Shift + drag is kitty's
  own selection (`Ctrl+Shift+C` / `V`). The agents differ, and `agents.conf` evens them out: Claude
  Code and opencode select and paste themselves (the mouse goes to them). Codex and agy take the
  mouse but can't select, so there a drag or double / triple click is tmux's selection; `Ctrl+V`
  there pastes the clipboard's text as a terminal paste (`agentmux paste`; Codex reads Ctrl+V only
  as "paste an image", agy not at all), an image on the clipboard still goes to Codex as its image
  paste; and `Ctrl+Backspace` in agy (which ignores it) is sent as `Ctrl+W`, delete the word.

#### The agentmux app (`Super + Alt + A`, or `Super + N` on workspace 1)

The same threads in a window of our own (`Super + A` still opens the terminal agentmux: both stay, both can be
open, and what you do in one shows in the other). Projects and threads at the left, the chosen thread's conversation, a box to write in. The agents run as
they always do, in tmux; `agentmuxd` (`agentmux daemon`, started by the window) reads what they write and types in
what you send. Codex threads started here run on Codex's own app-server.

| Key | |
|---|---|
| `Enter` / `Shift+Enter` | send / a new line (`/` the agent's commands, `@` the project's files; `↑` in an empty box: your last message, again: the ones before it, `↓` back) |
| `Ctrl+J` | the next thread that needs you (also *1 needs you*, over the list) |
| *2 working* · *3 done*, over the list | the threads at work (with the agents they started), and the finished ones you haven't looked at: each click goes to the next one (all three counts at once are a sign and a number each) |
| `Alt+Y` / `Alt+N` · `Alt+1…9` · `Alt+S` | allow / deny · pick an answer to its question · skip the question |
| `F1` | all the keys (change them in its Settings → Shortcuts: click one, press the new key) |
| `Ctrl+N` · `Ctrl+O` | new thread · open a project |
| `Ctrl+K` · `Alt+↑↓` | search threads and projects (Enter opens the first) · previous / next |
| `Ctrl+F` | find words in the conversation, all of it: `Enter` (or `↑`) the match before, `Shift+Enter` (`↓`) the next, `Esc` closes. In what you and the agent said, not in its steps |
| `Ctrl+T` · `` Ctrl+` `` | the thread's real screen · the project's terminals |
| `Ctrl+E` | the project's files, in the terminals' place |
| `Ctrl+G` · `Ctrl+I` | its changes · its details |
| `Ctrl+B` | the card at the right: shown or minimized |
| `Esc` | stop the agent (in the box, while it works; or the red **Stop**, in Send's place until you write) |

- **A new thread's page** asks what to build: beside Send are the agent, the model it starts on and how hard it thinks (its effort), for every agent:
  its usual ones until you pick others, for that thread only. The levels are those the model has; one without any shows none. Codex's, Antigravity's and opencode's
  lists come from the agents themselves (`agentmux/starts.py`; Antigravity takes a few seconds, once an hour; if opencode's server isn't running, a click on
  either button starts it). Under the box the project,
  where it works, the mode and the account.
- **What Claude says comes as its terminal has it.** Its log, which the chat is drawn from, gets a message only once the tool call after it is
  written too (up to a minute, for a long file). So while a thread you look at works, its
  screen is read a few times a second (4 ms each, no tokens) and the answer grows in the chat line by line, tables and code included, also once
  its beginning has gone off that screen, and when you leave and come back; its log's own text takes its place at the end. *Working* shows
  as soon as you send, with the step from the screen (*Running a command*), as the log has that only once it's done.
- **Compacting** has its line too, from the moment you send `/compact` or when an agent does it by itself: *Compacting the conversation for 12s*, with
  the tokens written so far (Claude Code; Esc or Stop ends it). Then *Context compacted, 369K to 117K tokens* stands in the chat, and a click on it
  opens the summary the agent goes on with (Codex keeps its own to itself). The second number counts its instructions and tools, as the first does and as the card's Context;
  Claude Code's own leaves them out. Cancelled, or with too little to compact, it says so. `/compact` works in a Codex thread of the app as well, without instructions after it.
- **When the API fails**, the line says what and when it tries again: *529 Overloaded, trying again in 5s (4 of 10)*.
- **Text can be selected** with the mouse and copied (`Ctrl+C`, `Ctrl+Insert`): messages, steps, questions and their choices, plans, titles. In the chat,
  on a question's or a permission's card and in a plan a drag goes on across paragraphs, choices, lists, tables and messages, and scrolls at the edges. On what a click
  opens or chooses, a drag or a double click selects and a click still does its job. A thread's name in the list: *Copy its name* in its ⋯.
- **Questions as cards.** Claude Code's permission prompts and questions come to the window while it's open
  (`agentmux ask`, a hook `agentmux hooks` installs: run that once on each PC); the small terminal icon hands one back to its own screen.
  A permission says what it is for in plain words, then all it was given (a command, a file's change, the other settings by name); several wait their turn.
  With no window open the agent shows its own dialog, as before. Nothing is ever answered for you.
  A question only on its screen (going on on another account asks two in a row) stays one card: what you chose is marked while it's
  pressed in, the next question fades in where it was, and the card slides away once nothing more is asked.
  A question is T3 Code's: over the box, one at a time (*2/3*, *Back*); a click on a choice, or `Alt+1` … `Alt+9`, goes on to the next (several choices: tick them, then *Next*).
  While the box is empty `←` / `→` (or the arrows by *2/3*) go between the questions, answered or not, and `↑` / `↓` between the choices (`Enter` takes one).
  After the last one comes a review of every answer: click one (or its `Alt+number`) to change it, and nothing goes before *Send answers* (`Alt+Y`, or `Enter`).
  *Skip* (`Alt+S`) leaves the one shown unanswered and goes on; the review says *Skipped*, and you can still answer it there. A single
  question skipped goes back to the agent at once. Codex and opencode get no answer for it, Claude Code (and opencode asking only one) the word *Skipped*.
  A single question waits for *Send answer* too. **Your own answer**: the last choice (*Write your own answer*), or just write in the box:
  it's that question's answer as you type, in place of a single choice, beside the ticked ones; go to another question and back, and your
  words are in the box again. A message you were writing when the question came stays a message (the card says so); choosing *Write your
  own answer* puts it aside until you've answered. All of it is kept if you look at another thread, or if the question moves to the agent's
  own screen (after 10 minutes, or with no window open): it's the same card there, and your answers are typed in for you. What
  you were already writing when it came stays a message. Its header folds it away.
- **Files with a message**: drop them anywhere in the box, or the paperclip, or `Ctrl+V` for a copied image. A picture
  shows as itself, another file or folder as a small card (`×` takes it out); the agent gets their paths. A limit that's
  nearly used up says under the box when it resets.
- **What you wrote and didn't send** stays in its thread's box, also after the window was closed or the PC was off (30 days, `app-drafts.json`
  in agentmux's state folder, only yours to read). The list marks those threads with a pencil: point at it for the words.
- **`/` and `@`**: `/` at the start lists the agent's commands, then yours (skills and commands, with what each is for);
  `@` the project's files. `↑↓` or the pointer choose, `↵`, `Tab` or a click puts it in the box, `Esc` closes the list.
- **The box** is T3 Code's: what you write, then the agent (a thread: its model) and Send. Under it, a new thread's
  project, where it works and the account (where: the project's folder, said by its branch, or by each repo's when it holds several
  (`backend dev · frontend main`); a click lists the branches here, one of which it switches the folder to, *Find or create…* for the others, and *New worktree*, a folder and branch of its own made from what's committed there); a thread's account (a click: every account's limits and today's part of the week, and moving this thread to another, once it isn't working; its branch too, beside it), then a small ring each for its 5-hour limit, its week (a click: the accounts) and its context (a click: the thread's details; amber from 75%,
  red from 90%; point at them for when they reset, click the account or the limits for the list; *Manage accounts…* is the Accounts page). There, a card has one line on who it is and a
  meter per limit and one for the daily budget; *Use for this thread* and *Make default* show on the card you point at, the rest is in its ⋯. An image (pasted, dropped, picked, or its path typed) shows as
  a picture in the box, with a × to take it out, and as a small *Image 1* plate in the words where it was put, with the same number on the picture: the
  agent gets it at that place, so "*Image 1* is right, *Image 2* isn't" works. Deleting the mark takes the picture out. It's in the message once it's sent; a click opens it.
- **The project's files** (`Ctrl+E`, or the code button at the top; `codepane.py`): a small VS Code at the right of the chat, the open file and
  beside it the folders. It has the terminals' place, so opening one closes the other, each project its own. The line between is dragged
  to any width, over the chat too: past half of the narrowest chat it takes the whole width (`⛶` does the same), and dragging from the left
  edge brings the chat back. The folders' own line is dragged as well; *Keep the folders open* (`⋯`, on at first) keeps them
  beside the file however narrow the column, and opens the same folders again the next time, each project its own; without it they step aside under 400 px. It shows the thread's own folder (its worktree): `v` opens the file in VS Code, `⋯` in its own app.
  - *Find a file* finds one by its path (`/` or `Ctrl+P`), *Search in all files* looks for words in them (`Ctrl+Shift+F`, or `⋯`; a capital in it makes capitals
    count), *Not committed yet* (`⋯`) lists what isn't committed, under the words of the prompt that changed it (`#1 · 3`: thread 1, prompt 3; `Closed`: that thread is gone; a click or `←` / `→` folds it), each file with the folder it's in; `×` or `Ctrl+P` goes back to the folders. The two window icons at the top put the open file or the folders away: with only the folders the column is
    narrow (it keeps its own width), a click on a file brings its place back, and closing the last tab puts it away. Icons are VS Code's; a changed file has its letter and colour. What `.gitignore` names stays out.
  - A file only looked at (its name slanted) gives its tab to the next, `Enter` or a double click keeps it; `Ctrl+Tab`, `Ctrl+W` and a middle click as in VS Code.
  - *Code* has the changed lines marked, *Changes* the diff (`n` / `p` the next / previous one), *Preview* draws it (`fileviews.py`): Markdown with its
    pictures and links, PDF, pictures, CSV and Excel tables, Word and PowerPoint (their words, not their look), notebooks, archives, video and sound.
    Nothing is fetched from the web: a badge in a README is its words.
  - `Ctrl` with `+` `−` `0` or the wheel sizes it (code, pages, PDF and pictures each keep their own), `Ctrl+F` finds in it (in a PDF too), `w` wraps long lines.
  - **Writing in a file**: click in *Code* and type, `Ctrl+S` saves (`Ctrl+Shift+S` all of them). Until then its tab has a dot; each file has its own undo, also
    after you looked at another. What isn't saved is kept (agentmux's state folder, `unsaved/`, only yours to read) and is there again after the app closed or
    restarted; closing its tab asks. If an agent writes to the same file meanwhile, a line over the text says so (*Use the new one*, *Keep yours*), and saving asks
    before it goes over that. VS Code's keys: `Ctrl+/` comments, `Alt+↑` / `↓` moves a line, `Shift+Alt+↑` / `↓` copies it, `Ctrl+Shift+K` deletes it, `Ctrl+Enter` a line
    under this one. Line ends, permissions and links stay as they were. A file that isn't UTF-8, is over 3 MB or has lines over 20,000 characters is only to read.
  - **New, rename, delete…**: a right click in the folders (or the two buttons over them): *New file*, *New folder* (`a/b.ts` makes the folder too), *Rename* (`F2`), *Delete*
    (`Del`, asks; to the Trash), *Cut*, *Copy*, *Paste* (`Ctrl+X` `C` `V`, also files from Files or to it), *Duplicate*, its path, Files or a terminal there. Drag a line onto a folder to move it
    (`Ctrl`: a copy), or onto the chat's box to attach it. `Ctrl+Z` in the folders takes the last of these back. Nothing is ever written over: a name that's taken is said.
    Open tabs follow a rename, and what isn't saved in them. A right click on a tab closes the others, those to the right or all. A deleted file leaves the folders; *Not committed yet* still has it.
  - A file the agent writes is shown again as it's saved. `codeopen.py <folder> [file]` opens one from a script.
- **The box to write in** is as tall as its words, up to about fifteen lines. From the third line on, the button at its top right
  (or `Ctrl+Shift+E`) expands it over most of the chat, with buttons for bold, italic, code, a list and a quote; the button, `Esc` or sending makes it small again.
  Markdown turns into what it means as you type: `- ` is a bullet, `1. ` a number, `- [ ] ` a to-do's box, `> ` a quote's line, `# ` a title,
  `**bold**`, `*italic*`, `` `code` ``, a ```` ``` ```` block, `[words](link)`. The marks show again where the caret is; the agent gets exactly the
  characters you typed. In a list `Shift+Enter` starts the next item (in an empty one it ends the list), `Tab` / `Shift+Tab` move it a level in / out,
  and `Backspace` at its first letter makes it plain text.
- **Its answers** are set for reading: lists with their marks in a column, tables as tables, quotes, code on a small
  plate. Lines are at most 736 px (T3 Code's column). Point at a table or a block of code for its Copy. Under the last
  answer of a turn, while you point at it, a Copy of the whole of it. The mouse wheel glides, as in every panel (not with Settings → Animations off); *Latest*, over the box, goes to the newest message.
- **What it draws, drawn**: a diagram in an answer shows as a picture in the theme's colours: Mermaid (flowchart, sequence, class, ER, state, Gantt, mind map…),
  Graphviz, D2, PlantUML, Vega-Lite charts and SVG. They are in the theme's own colours, its accent only on a decision and on what's going on,
  and in the style's cut: round corners in Modern, square ones and right angles in Terminal; what the agent coloured itself stays. So does a whole web page (HTML, with Tailwind) or a React component (JSX / TSX); a smaller piece of one has a *Preview*.
  Point at a picture for its code. A click opens it in a window (`drawgui.py`): a diagram to drag and zoom (the wheel, `+` / `-`, `0` fits it), a page to try out at a
  phone's, a tablet's or the full width (`1` `2` `3`, `r` restarts it); *Save* puts it in Downloads. One that can't be drawn stays code, and says why when you point at
  *Couldn't be drawn*. What's drawn with characters (`│ └ ▼`) keeps its lines joined. Agents aren't told of any of it (0 tokens): ask for "a Mermaid diagram", say.
  All on this PC, by a process that's gone 20 s after the last picture (`agentdraw.py`; the pictures are kept in `~/.cache/agentmux/drawings`). An agent's page has no network and
  no files: pictures and icon sets from the web are missing in it. The libraries come from `setup/draw-libs.sh`. A file works too: `drawgui.py <file>`. Plans still show the code.
- **The card** at the top right of the chat, and of a new thread's page (T3 Code's): the thread's (or the project's) folder in VS Code, its branch, *Commit & push* (the Commit window)
  and what isn't committed yet, in lines (a click: the Changes window). It lies over the chat's corner, nothing moves for it. The − on it, the button at the
  top right or `Ctrl+B` minimizes it, and that's remembered; its numbers are in the header then. On the agent's own
  screen, and on a new thread's page without the room for it, it goes by itself, and the button opens it as a menu.
  git is asked when a thread is opened, when its agent finishes a step, and after a commit or a switch made anywhere; never on a timer.
  A project of several repos has a row for each, with its branch (a click opens the branches of all of them, that repo's first), and under it what isn't committed or pushed there, with its own Commit button.
  Under them, what the thread used and uses (a line with nothing to say isn't there): **Browser**, its calls to the hidden browser and to your Chrome, a green dot and the
  open pages while one is in use (a click: the Browser panel); **MCP servers**, how many it can use, and has used; a click lists them by who has them: every agent
  (the MCP panel's), your Claude account, only this agent, and those the panel keeps for other projects. For a Claude Code thread that's what its own log says it has, for the
  others (and before a thread starts) what their settings say;
  **Subagents** it started and how many work (shows or folds them in the list); **Context** (its details); **CPU** and **Memory** of the thread and all it started (100% is one
  whole core). Counted from what agentmux already reads, so 0 tokens; CPU and memory (its hidden browser's too) are read only while the card is
  in sight: every 3 s while the thread works or has a browser open, else every 10 s.
  A new thread's page says how many MCP servers the project has.
  The branch button under the box has them all in one menu: a part for each repo with *New branch* and its branches, one search over them; what's picked switches that repo only.
- **Its plan** (Claude Code's plan mode, Codex's): when one is ready the thread says *Plan ready*, and a card over the box says what it's about and how it goes on, with *Review*
  (`Alt+1`) and *Start working* (`Alt+Y`). Review opens it beside the chat, to read whole: point at any part and its button writes a
  comment under it (`Ctrl+Enter` keeps it), and the box at the bottom is for the rest: a question about the plan, or what to change. *Send* (`Enter`) sends them all as your message, and the
  agent answers in the chat (a panel that fills the window goes back beside it), or makes a new version, still changing nothing; go on as long as you like. *Start working* stays while the thread is in plan mode: Claude Code goes into the mode at the arrow, Codex into its default one, and gets "Implement the plan." as your message, with your changes under it. What you write in the chat's own box while a plan waits does the same. Versions are at the top: *Changes* marks what's new and what's gone since the one before,
  under what you had asked for. *Start working* lets it begin; the arrow beside it says how Claude Code goes on (*Continue in auto mode*, *Edit files
  without asking* or *Ask before each edit*, remembered); the card has the same arrow. Comments you haven't sent are kept, also when the window closes (30 days), and it asks before
  starting without them. `Esc` closes it; a plan's row in the chat opens it again.
  **Click anywhere in the plan and write**: a click puts the caret there and changes nothing else, tables stay tables. `Enter` begins the next paragraph or step (the numbers after it
  follow), in a table it goes to the cell below and `Tab` to the next, after the last one a new row; `Tab` in a list goes a level in. What you type is Markdown (`- `, `` `code` ``), `Ctrl+B` / `Ctrl+I`
  bold and italic. A drag selects, also to type over, and links open. `Ctrl+Z` undoes, `Esc` or a click beside the panel goes back to reading; what you wrote is kept, also with the window closed. Your changes are marked,
  *Undo my changes* takes them all back. A new version opens whole, a green line beside what's new; the versions are a list at the top. Claude Code starts
  with the plan as you left it, with no turn in between; Codex can't be handed one, so *Send* sends it your changes.
  All the thread's plans are in the card at the top right: *3 plans* opens the list in place (kept open or shut), the newest first, the one you're reading marked; the number on
  one opens its versions, each with its own name and time. A plan that waits for no answer, also an **approved** one, can be
  changed and commented on the same way: the arrow in the box (`Enter`) sends a message with only those parts, also while the agent works, and your changes stay in the plan you see.
  A permission nobody answers for 10 minutes goes to Claude Code's own screen: the card then has that screen's choices (`Alt+1` …), and answers there.
  So do the other lists an agent shows on its own screen (*This session belongs to another account*, *Resume this conversation?* after days away, *Trust this folder?*, a question of its own): the
  card shows what it says and its choices, and picks the one you click, or go to with `↑` `↓` and take with `Enter`. One it can't read for sure (several ticks, words to type) has *Open its screen* only.
  A panel you open with a command is in the card too: Claude Code's `/resume` lists every earlier conversation of the thread's folder, by day, with
  its name, your last message, when and how big (`agentresume.py`, from its files). Type to search, `↑` `↓` and `Enter` or a click goes on in that one, `Esc` closes.
  One open in another thread takes you there; those nothing was said in are left out. The others (`/status`, `/mcp`, `/memory`, `/usage`, Codex's and opencode's own lists…) say which is open,
  with *Close it* (`Alt+N`) and *Open its screen*. No message is typed into one. A Codex thread of the app has no screen, so Codex's own commands aren't sent there.
  opencode's permissions (*Allow once*, *Always allow*, *Reject*) are answered there too, and its questions get the same card as Claude Code's, with several questions,
  ticks and your own words. While any of them waits, no message is typed into it.
- **Codex and a new folder:** Codex only reads in a folder you haven't told it to trust. A thread started in the app asks *Trust this folder?* first, as Codex's own
  terminal does, and keeps your answer in Codex's own config.
- **Out of usage:** a thread waiting for Claude Code's limit to reset says *Limit*, not *Needs you*, and the card says when it goes on by itself, and how long that is;
  *Don't continue* (`Alt+N`) stops that.
  **Its mode**, under the box: each agent's own, also while it works. Claude Code: *Auto*, *Manual*, *Accept edits*, *Plan*. Antigravity: *Auto*, *Plan*,
  *Default*, *Accept edits*. opencode: its agents (*Build*, *Plan*, one of yours). Codex: *Default*, *Plan*. `Shift+Tab` in the box goes to the next, as in the
  agent itself. The button says the one it's in. A new thread of Claude Code, Antigravity or Codex starts in the one you pick.
  A plan waits up to a day; with the window closed, Claude Code asks on its own screen, and the card you find later answers it there for you
  (only your own changes in the text can't be handed over there: they go as a message). agentmux adds only your words, each under a short quote of its part, and never
  answers a plan by itself. `agentmux/plans.py`, `panels/agentplan.py`.
- **Another branch**: click the card's branch. *New branch* starts one from where you are; type to find one. One that's only on GitHub
  gets a copy here that follows it; those open in another worktree can't be switched to, and wait behind the last line. Threads in one folder share its branch, so the list says how many
  others it changes, and none can be picked while an agent works there. What isn't committed comes along; if the other
  branch would overwrite it, nothing is switched and you're told which files are in the way. The agent isn't told.
- **The list** is grouped by project, in your order: a click on a project's heading folds its threads (kept for next time), and
  folded it says how many there are and the most pressing of what they're up to. Point at it for a new thread there and its
  menu (⋯, or a right click: its terminals, pin, its place, its picture, archive, close, *Fold all projects*). Drag it by its
  heading to another place, its threads with it (Esc puts it back). A project with no
  thread yet (one you just opened) has its heading too: a click on it opens a new thread's page. A **pinned** project stays over the others, with a pin; an **archived** one waits behind *Archived* at the list's end: nothing of it stops, it still counts
  when it needs you, a search or a filter finds its threads, and *Unarchive* in its menu, *Unarchive project* in a thread's of it (or *Open a project* on it) brings it back.
  Both are the app's only: the lists on `Super + A` don't change. While you search or filter, all are
  open at first. Opening a thread by a key or the search opens its project. Pinned threads are over the projects, and first in their own; snoozed and archived
  ones wait behind one line at the list's end (*Archived 3*: a click opens it), under their own project's heading there: a project with one
  thread archived shows its others in the list and that one there, and each heading folds by itself. One opened by a key or the search
  opens that line. Any *Order* but *Your order* (*Filter and sort*) mixes the projects, each card then naming its own.
  *Running* (*Filter and sort*) lists only the threads in the middle of a turn (working, waiting for your answer, or with an
  agent of theirs at work), always under their projects, whatever the order. *Archived* lists the threads and the projects you put away
  (a project's heading has the archive's sign then). Archiving is the same for both: nothing stops, it only moves out of the way.
- **A new thread's page** lists the project's recently closed threads under the box: a click on one reopens it, *Show all* lists the rest.
- **A thread with nothing said in it**, new or after `/clear`, shows its agent and project in the middle of the chat until the first message.
  The account under the box opens the list of them, a bar per limit; one that's signed out, and *Manage accounts…*, open Accounts.
  The card (branch, commit, changes) floats in its corner, over the chat, which never moves for it; the header's button (`Ctrl+B`) hides it.
- **A thread** is a line under its project: its agent's mark, its title, what it's up to (a ring while it works, with how long it has so far; a tick when done, with how long that took; words when it needs you or failed) or, once you've looked, its age (its tooltip still says what its last turn took); a second line only for a branch of its
  own, what's queued or your note. The agents it started are a number beside its title: a click shows them under it, or folds them. Pinned ones are at the top too, under *Pinned* (a click on it folds them, kept for next time), a line each with its project's picture (the one that's open is lit in both places; while you search or filter, each is listed once, in its project); in another order every thread is a card with its project and account (a pinned one has a pin).
  Until the agent has named a thread, its title is what you first asked there (*New thread* before that). The agents it started
  hang under it on a branch.
- **Long threads** cost no more than short ones: a thread opens with its newest 100 items, *Show earlier* puts 100 more over
  them while what you read stays where it is, and following a thread for hours lets its oldest rows go (*Show earlier* has them).
- **Switching threads** is at once: the last 5 chats you left stay made, hidden (2 MB each), and agentmuxd keeps every thread as far as it has
  read it (about 0.5 MB each), so only what was said since is read and drawn. The threads you haven't opened are read ahead, one by one.
- **What you send** shows the moment you press Enter, before the agent has it (it's typed into its terminal, a second or so): in the
  chat, or dashed in its queue while it works. The agent's own copy then takes its place; refused, it goes back into the box.
- **What agentmux costs the agents**: a hook after each step and before each message, answered by the launcher itself (`local/bin/agentmux`,
  in sh: about 10 ms) unless something changed. All of agentmux together is under 2% of the PC's CPU while agents work.
- **The dashes** at the chat's left edge (T3 Code's) are your messages, the ones in view lit. Point at one for what you asked
  and how it was answered, click it to go there; the arrows over and under them go to the message before and the next one.
- **Its steps** between two answers are one line in words (*Ran 2 commands, read 1 file*, then the newest one as the agent
  describes it, and a failure); a click opens them, and a step opens to its command and what came back.
- **The code it writes** stands under its steps, a card for each run of them: every file with how much changed, its lines numbered and in
  their syntax colours, what was added or taken out tinted and the words that changed marked. A file changed several times in the run is
  there once. The first three files are open at 14 lines (*Show 40 more lines* has the rest), a click on a name folds or opens one, and
  pointing at it shows *Copy* (the new code) and *Open* (the Code window). Deleted files, lock files, `.env` files and what a `git pull` or a
  checkout brought are listed shut. It's read from what each agent notes itself: Claude Code's edits and what its shell commands changed,
  opencode's and Codex's edits, and Antigravity's as it wrote them (often without line numbers). Of a shell command of the other three only a
  file written out in it (`cat > a.py <<EOF`) is known; the Changes window has all of it. An edit that failed, or that you refused, isn't
  shown as code. A question whether it may change a file shows the change the same way, all of it.
- **In a browser** its steps are a card: *Background browser* (its own) or *Your Chrome*, the page it's on (a click on the address
  opens it in your Chrome), what it's doing in words (*Clicking Sign in*, *Waiting for "Jobs"*) and the newest picture it took (a click
  opens it). A click on the card shows every step, with its pictures and what went wrong; a step opens to what was sent and what came
  back. A password it types is never shown. The pictures are Claude Code's; the other agents keep theirs to themselves.
- **Lines and notes in between**: *You stopped it*, a usage limit and when it goes on, what a `/command` answered, your own `!` commands
  (*You ran git status*), Claude's recap after you've been away, a message from another Claude session, and a pull request it opened (a
  click opens it).
- **While it works**, the chat ends in a line with a turning ring: how long the turn has run, and what the agent is at (*Thinking*,
  *Running a command*, *Editing notes.md*, *Waiting for 2 agents*), with that step's own time once it has taken ten seconds.
- **What runs in the background** (a dev server, a long test run, a watcher, an agent, an MCP server's tool that takes over two minutes) stays in a card over the box, while the agent
  works and after: what it is, the last line it printed, its address once it answers there (a click opens it), how long it has run.
  *Details* (or a click on the row) opens the command and what it prints, live, with *Copy output* and *Open it whole*; an agent's opens
  its conversation. *Stop* (twice) ends that one and what it started; the agent that started it may be told, and go on from there (an MCP tool has
  neither: ask the agent to stop it). More
  than two fold under one line. Claude Code's threads, and Codex's started in the app (what one of its commands printed in its first
  second shows only once it ends); a Codex in a terminal keeps its own list (`/ps`).
- **Side questions**: `/btw` and a question asks the agent something beside its conversation, also while it works or a question or plan of
  its waits. The question and its answer stand on a card over the box and never get into the conversation. *Ask another* begins the next
  one, *Copy* takes the last answer, × or `Esc` closes the card (closed, they're gone: no agent keeps them). It works in all four, each its own
  way: Claude Code's and Antigravity's own `/btw` is typed in, its card (since Claude Code 2.1.358 a panel at the right of a wide screen) read and closed again; opencode's own server answers, with the
  words its `/btw` sends; Codex gets a fork of the conversation that isn't saved and can only read (its `/side`, which works as a name for it
  too), and there the next question knows the ones before it, until you close the card. Each costs what a question costs. A message
  you send while Claude Code answers one goes in right after it.
- **Queued messages** (sent while it works) wait at the end of the chat in dashed bubbles; each says when it goes. *Edit* puts it in the box again, before what you had begun to write, to change and send again; it isn't sent meanwhile. What Claude
  Code already has but hasn't read comes back out of its own queue (`agentmux queue back <thread>`: its `↑`), all of it at once, and its work
  goes on. *Delete* takes it back the same way and drops it (*Delete all*, when Claude Code holds several). *Send now* doesn't wait: Claude Code reads it right away (its own `Ctrl+X Ctrl+S`: a command that runs goes on in the background, an
  answer it's writing is cut short), a Codex thread of the app is stopped and given it, and the others get it typed in while they work. It
  isn't sent while the agent has a question open.
- **Your messages** show Copy and Edit under them while you point at them. Edit makes the message a box to write in (`Enter` sends,
  `Shift+Enter` a new line, `Esc` leaves it as it was); sent, Claude Code goes back to before it with its own `/rewind` and
  gets the new words. Its pictures are in the box too, each with a × to take it out. What came after leaves the conversation; the files stay as they are (the Changes window puts those
  back). Claude Code's threads only, and not while it works. 0 tokens besides your message.
- **The model** of a thread is picked in the box, for every agent. Claude Code's: the four it lists first, ten older ones on a page of
  their own (*More models*); it types `/model …`. Codex's are the ones your account has; a thread in a terminal changes in its own `/model`,
  for that session. agy's are the ones your plan has (`agy models`); opencode's
  are read from its own list, which opens for a moment the first time you click. All but Codex
  also make it their default for new threads.
- **The account** of a new thread is picked under the box, each with what's used of its limits: 5-hour and weekly, or the ones its plan
  has (a free Codex: monthly; a free agy: weekly). Codex's and agy's are read anew when you open the list, at most every 5 minutes.
- **A thread without an answer yet** shows what you sent and *Open its own screen*, where a question or an error would be.
- **The effort** (how hard it thinks) is picked beside it, for every agent, with the levels its model has. It is the agent's own
  setting, changed the way you would, and sends nothing to a model: Claude Code and agy get `/effort …` (also their default for new
  threads; Claude's Max is this thread's only), opencode's is picked in its `/effort` list (it keeps it for that model), Codex's goes with
  your next message, or through `/model` for a thread in a terminal (this session only). Claude Code takes it while it works, the others
  when they've finished; a draft in the agent's own box stops it, so nothing is ever sent by mistake. `agentmux/effort.py`.
- **Pictures:** each agent has its logo, each project the favicon or logo its repo ships (else its letters); another one:
  *Choose its picture…* in the project's ⋯.
- **In the list**, the search finds threads and projects. A mark for what's going on (working, needs you, failed, done; none while idle), names in bold for what's
  new, the agent named only when it isn't your usual one. Filter and order are behind the funnel: each filter says how many threads it has, *Order* and the projects open a page of their own. What you write and
  don't send stays with its thread.
- **Screen** is the agent's own terminal; **Terminals** the project's shells, a column on the right like the list on the left, open or closed for each project by itself (it's remembered; drag the line between, which lights up under the pointer, to make it wider or narrower: it stays so; double-click it for the usual width). Their tabs
  scroll (the wheel) when there are many; the × on the one you point at closes it, asking first if something runs in it.
- **Reload** (the round arrow under the threads) starts the window again in place, with the code as it is now: the thread it shows and what
  you're writing stay, the agents keep working. With a question half answered it asks you to finish that first.
- **It follows the theme and the style** (`Super + Shift + T`): the window starts again in place in the new look, on
  its own workspace, with the thread and the text you had. While a question is on screen it waits for your answer.
- **Trying another checkout:** with `AGENTMUX_NS` set it's a sandbox: its own threads, the desktop's look, and its
  own question hook for the threads it starts (`lib.sandbox_hooks`).

Code: `local/lib/panels/agentsgui.py` (the window), `agentchat.py`, `agentlogos.py` (the pictures; `logos/`), `agentcomplete.py`; `local/lib/agentmux/`
`daemon.py`, `client.py`, `chat.py`, `codexapp.py`.
- **The agents a thread started** hang on a line under it in the list; the count on its own row (*3 agents*) folds them
  (open while one works, until you fold it): its subthreads, and the agents Claude Code runs by itself (its newest 8).
  Claude Code's own are threads like the others: a click opens the conversation, you write to it in the same box, Esc
  stops it, and its `⋯` renames it, stops it, goes to its thread or removes it from the list (the thread's own `⋯` brings
  removed ones back). Claude Code takes such messages only on its own screen, so agentmux types them there, through its
  `/tasks`: about 5 seconds, and what the agent answers is told to its thread too, which uses tokens. It can't reach an agent
  from before the thread was last restarted, or one of two with the same name: the window says so and your words
  stay in the box. Commands (`/…`) go to the thread, and its model is the one its thread chose. One level: a
  subthread can't start subthreads, and agents of agents aren't listed. In the chat, such an agent's step shows what it
  was asked and what it answered, and a line says when it finished; messages you send while Claude works show too.

#### Rules agentmux keeps (the agents' terms, checked 2026-12-24)

agentmux runs each agent's **own, unmodified CLI** in a terminal you type into. Sources: Claude Code's
[legal and compliance](https://code.claude.com/docs/en/legal-and-compliance) page, Google's
[Antigravity terms](https://antigravity.google/terms) (section 6), OpenAI's
[terms of use](https://openai.com/policies/terms-of-use/); opencode is MIT.

- **0 tokens added.** agentmux never adds a system prompt or instructions, never registers MCP tools
  of its own (the `browser` server is the only one, used when the agent chooses to; the `hub` only passes on the servers you add), and never calls a model
  by itself (no titles, commit or branch names written by a model). Everything it shows is read from the
  agents' own files and hooks. The two exceptions are one line each, added only to a message of yours that asks for it: the **subthread hint** (about 75 tokens)
  when it names another agent, and how to read a thread (about 70) when it names one (*thread 2*). The first can be turned off: Ctrl+Alt+S, *Tell an agent how to hand
  a task to another*. (Checked by recording what Claude Code 2.1.358 sends with and without agentmux: the same,
  but for those lines.)
- **Nothing sent on your behalf.** What goes into an agent is what you wrote, or what you asked for: a queued
  message is typed in once, when that thread is idle; a subthread's task is the prompt the agent you asked
  wrote; its reply goes back to that agent once per task. Never in a loop, never on a timer, never into a dialog
  an agent opened: permissions, questions and whose account a conversation is are yours to answer. A few of Claude Code's
  own menus are worked for you, only when you ask for it: `/btw` (a side question's card; Antigravity's too), `/rewind` (Edit on a message), `/tasks` (a message to an agent it started, or its Stop), `/model` and `/effort`.
- **Subthreads are ordinary threads.** Each is the agent's own interactive CLI, visible in Threads, on your
  default account, using that agent's usage as if you had started it. agentmux never runs an agent headless
  (`claude -p`, `codex exec`, `agy -p`): Anthropic asks that scripted use go through API keys. Antigravity's
  terms allow agy to be called from another harness.
- **No getting around limits.** OpenAI's terms forbid circumventing rate limits, and Anthropic's limits assume
  ordinary, individual use. So agentmux never switches an account by itself when a limit is hit, and it
  doesn't suggest a switch either. Switching stays something you choose in the Accounts panel.
- **Antigravity:** wrapping the unmodified agy is allowed in so many words. Its OAuth tokens must not be
  used outside the agy runtime, so agy makes, keeps and renews every account's login itself (a folder per account, as T3
  Code does it), and its usage comes from `agy usage --json`. Pooling an
  entitlement across several *people* is banned. Several accounts of your own are not addressed.
- **Logins are never touched.** Logging in is always the agent's own (`claude auth login`, `codex login`, agy's
  sign-in). agentmux reads only *whether* an account is logged in and who as: from Claude Code's `.claude.json` (its login
  file is never opened), from `agy login --status`, and from the id token in Codex's `auth.json`, the only place
  Codex writes who. It never keeps, uses or sends a login's token: Anthropic's page says apps "may not collect,
  store, or intermediate … session tokens".
  Usage limits come only from what the agents hand out themselves: what Claude Code gives its status line
  command after each answer (`agentmux limits`, set by `agentmux hooks` unless you have a status line of your
  own; it prints nothing) and what its own `/usage` screen reads, the
  `rate_limits` in Codex's session logs, `agy usage --json`. (Before 2026-12-24 agentmux asked Claude's and
  Codex's usage servers with the stored login; that's gone.) For `/usage`, agentmux opens Claude Code itself
  for about 2 seconds where you don't see it, once per account, and closes it: when you open the Accounts page or an account menu and a
  reading is over 5 minutes old, on *Update*, and as each account's day begins. It sends no prompt, uses 0 tokens and starts no 5-hour window;
  if Claude Code asks something (a folder to trust, a login), it's closed unanswered. Nothing pretends to be an official client.
- **Names and logos** (`local/lib/panels/logos/`) are their owners': shown only to tell the agents apart. agentmux isn't made by,
  endorsed by or connected to Anthropic, OpenAI, Google or opencode.

**What an agent can't do to you through the window:** a permission card shows all of what it asks for (long ones scroll
  and say how long they are; characters you couldn't see show as codes, `⟨U+202E⟩`), and takes no key or click for its
  first half second. Links in answers open only `http(s)` and `mailto`, their address in the tooltip. What's typed into a
  thread is stripped of control characters. agentmux's folders are yours alone (0700), its socket too; pasted pictures
  go after a day.

Code: `local/bin/agentmux`, `local/lib/agentmux/` (`lib.py`, `sidebar.py`, `home.py`, `termlist.py`), `local/lib/panels/agentmuxgui.py` (settings), `local/lib/panels/agentpickgui.py` (the pickers: new thread, open project, accounts),
`config/agentmux/{agents,app}.conf`, `local/bin/kitty-pair`. Needs `tmux` (in `setup/packages.txt`).

### Docker panel (workspace 9)

`panels/dockergui.py`, workspace 9's app (a tiled window, class `sami.docker`), opened together with the
Dokploy window (below), its second window on 9: the header's **Dokploy** / **Docker** button brings the
other one up (workspace 9 shown, that window in front; opened if it was closed), or `Super + X`, then `Q` / `W`. Only the one in front polls. Tabs for
Containers, Images, Volumes and Networks (`1`–`4`, `Tab`, `←→` or a click); Dokploy's containers aren't
on Containers (nor in its counts or Delete stopped), they're in the Dokploy window. The list on the left,
the selected item's details, actions and a lower pane on the right. Both dividers drag: the one between the
two sides, and the one between the details and the pane below (until it's dragged it sits under the details;
dragged up, the details scroll).
The header sums it up: how many run and are stopped, what the images and volumes take on disk.

- **Find:** the search box over the list (`/`; `Esc` clears it) matches names, images, projects, ports,
  subnets and a network's containers; the chips beside it (`f` cycles) show all, running or stopped
  containers (in use / unused for the other tabs). A collapsed project shows its matches. A dot per row
  says its state: green up, amber starting / restarting / paused, red unhealthy or failed, dim stopped.
- Containers are grouped by compose project, the running ones first; a stopped one starts folded (`Enter` or its
  arrow folds and unfolds). A project is a row too: Stop all / Start all,
  Restart all, **Pull & up** (`U`: newer images, then recreate what changed) and **Rebuild** (`B`: build
  again, then recreate) from its compose files, Logs (all its containers in one stream), Folder (`F`, in
  Files) / VS Code (`C`), and **Delete all** (`d` twice:
  `docker compose -p NAME down`, its containers and network; volumes stay).
  In the Modern style its page has what they take together (CPU, memory, network) as tiles and lists its containers as a
  table (state, CPU, memory, ports): a click on one opens it. Folder, VS Code and Copy are icons at the row's end.
- Container: `s` start/stop · `r` restart · `p` pause / resume · `l` logs · `e` shell · `x` run a command ·
  `o` open the first port · `y` copy its ID · `d` twice deletes it (stopped first if it runs). The details
  add its networks and IPs and its restart policy. The lower pane (`w` cycles, or a click) is its
  **Logs** (formatted by `panels/dockerlogs.py`: local time, level, message, details dimmed; it follows
  the end while you're there; **Errors** keeps the errors and warnings), **Env**, **Mounts** or the whole
  **Inspect**; the pane's own filter (`Ctrl+F`) keeps the lines with that text. `l` follows the logs in
  `less` in a terminal popup. **Shell** (`e`) opens the container's own shell straight away in a
  terminal popup (bash, else ash, else sh); **Run…** (`x`) runs a command (presets, the last ones,
  "as root"). The terminal popup (`panels/termgui.py`) opens over the blurred backdrop like every panel
  popup and closes when its program ends; every key is the program's (Esc too), `Ctrl+Shift+C / V` copy and
  paste, a click opens a link, Close or a click on the backdrop ends it.
- **Delete stopped (N)** in the header (`D`, twice) deletes every stopped container at once; their
  volumes and images stay. On Images it's **Delete dangling (N)**: the untagged images no container uses.
- Images: `u` pull, `n` run it once in a terminal (`docker run --rm -it`), `y` copy its name. Images,
  volumes, networks: `d` twice deletes it (docker refuses if in use). A first press turns the button red
  ("Click again to delete") for 3 s.
- `L` opens lazydocker in the terminal popup.
- **Docker on / off:** the header's **Turn off Docker** (twice) stops `docker.service` and its socket, so no
  `docker` command starts it again; every container stops, Dokploy goes off first. While it's off the window is
  only a card in the middle ("Docker is off", its service, data folder, whether it starts at boot) and
  **Start Docker** (`Enter`, your password) brings it back (with the containers set to restart). Turning it off asks
  for none (`system/docker/50-docker-switch.rules`).
- **Locked:** whoever can use Docker can become root, so your account isn't in the `docker` group and Docker asks for your
  password. That opens it for an hour, to all your programs; then it locks again, as it does when Docker restarts or the
  isolated VM starts. Containers keep running while it's locked. **Unlock Docker** in this panel, `docker …` typed in
  a terminal and Start / Stop of a project ask by themselves; `dockerlock unlock` and `dockerlock lock` do it by hand. While
  it's locked, the other panels (Ports, Storage, Databases, System) and the idle stacks reminder don't see containers.
  `system/docker/docker-access`, installed by `system/root-setup.sh`; restart the PC after the first time.
- **Closed to the network:** Docker opens published ports to everyone, ahead of ufw. `root-setup.sh`
  installs `system/docker/docker-firewall.sh`, which docker.service runs as it starts: new connections from
  the network into a container are dropped (`DOCKER-USER`). This PC still reaches every port on
  `localhost`; containers still reach out (the internet, a Tailscale tunnel).
- Light on Docker: it follows `docker events` instead of asking every second, waits while workspace 9
  isn't on screen, reads CPU / memory (`docker stats`) only on Containers and the volumes' sizes
  (`docker system df`, which measures every volume) only on Volumes. It used to keep dockerd at about half
  a core; now ~10% while you look at it, nothing while you don't.
- **Idle stacks:** every 15 min (`stacks.timer`) a Compose stack whose project has had nothing working
  in it for an hour (no editor, agent, dev server or shell with its folder open), or whose folder is
  gone, gets a notification with a **Stop** button (`docker compose -p NAME stop`, as Stop all). It
  never stops one itself and asks once per idle stretch. `stacks` lists them (in use / idle for how
  long); `local/bin/stacks`, `setup/install.sh` enables the timer where Docker is installed.
- **Dev servers nobody uses:** an agent starts one and leaves it running, up to 1 GB each. Every 15 min (`devservers.timer`) one in an
  agentmux thread that has been unused for an hour gets a notification with *Stop*. In use: it sent something (a page, a hot reload), used real
  CPU, or its thread's agent is working; a tab that's only open doesn't count (the notification says there's one). It never stops
  one itself and asks once per idle stretch. Servers in your own terminals aren't looked at. When a background command ends, Claude Code tells its agent, which may
  take a short turn. `devservers` lists them; `local/bin/devservers`.

### Dokploy

[Dokploy](https://dokploy.com) deploys apps (Git repos, Compose files, templates) into Docker, with a
dashboard on <http://localhost:23300>. Installed once per PC with `pkexec system/dokploy-setup.sh` (its
official installer: Swarm mode, its Postgres, the dashboard, Traefik on ports 80 / 443; then the dashboard
moved off the installer's port 3000, which dev servers want).

- **Off unless started:** it never comes on by itself. `docker.service` runs `dokployctl down` as it stops
  and again as it starts (`system/docker/docker.service.conf`, installed by `root-setup.sh`), so a reboot,
  a crash or Docker switched off leaves it off. Start it from the Dokploy window or with `dokployctl up`;
  it brings back the apps that were running when it went down.
- `dokployctl status | up | down` (`local/lib/dokploy/dokployctl.py`): off = its Swarm services scaled to
  0, Traefik and its apps stopped (`unless-stopped`, so Docker doesn't restart them); what was running is
  kept in `~/.local/state/dokploy/stopped.json` for `up`. `dokployctl stop | start | restart <app>` does one
  app deployed as a Swarm service: stopped = scaled to 0 (its replicas remembered for Start), and `up`
  leaves an app stopped this way stopped.
- **The Dokploy window** (class `sami.dokploy`, on workspace 9 beside Docker and opened with it (behind it, when you watch it open), in the same
  process: one Python and GTK for both, `WindowsApp` in `gtkkit.py`; closed while Docker is open it's only
  hidden, and `dockergui.py --dokploy` or the header button brings it back) is the Docker panel's window for Dokploy alone: the apps it deployed (the **Apps** tab),
  with the same search, filter, logs, shell and panes. Its own containers (the dashboard, its Postgres,
  Traefik) aren't listed: the header switches Dokploy. While Dokploy is off the window is only a card in the
  middle: "Dokploy is off", its dashboard, version, apps, data and boot setting, and **Start Dokploy**
  (`Enter`); while Docker is off, the same with **Start Docker**. The list comes back once it's on. An app scaled to 0 while Dokploy is off has no
  container after a reboot: its Swarm service is listed in its place (stopped, its logs from the service).
  The header says on / off, what runs and how many apps, with **Stop / Start Dokploy** (Start
  Docker while Docker is off) and **Open dashboard**; with no app picked, those two are on Dokploy's own page instead:
  its address, apps, CPU / memory, services, router, version, and whether this PC keeps it off at boot and closed to
  the network (point at those two for the whole story; amber when `system/root-setup.sh` still has to be run), with
  **Open dashboard**, **Stop Dokploy**, **Logs**, its folder and Copy URL.
- Dokploy's things are switched and deleted by Dokploy: its own Swarm containers' Start / Stop is Dokploy's
  switch. An app's **Stop / Start** (`s`) scales its Swarm service to 0 and back and **Restart** (`r`) gives
  it a new container (`dokployctl stop | start | restart`): a plain `docker stop` would only be undone by
  Swarm. Dokploy and the other apps stay as they are. An app it deployed has no Pull & up / Rebuild / Delete all here (redeploy or delete it in the
  dashboard), or the panel and Dokploy would disagree.
- **On the internet:** an app gets a public `https://NAME.<tailnet>.ts.net` address from a Tailscale
  container beside it, with Funnel on (Tailscale's ACL: `tag:app` may Funnel and reach nothing else). The
  auth key lives in `~/.local/share/dokploy/tailscale-authkey` (not in git); Dokploy gets it as the app's
  `TS_AUTHKEY`. Nothing else of it is published: the network can't reach its ports (above).

### Isolated VM

A separate computer in a window: CachyOS and Hyprland with this desktop's look, Chromium, a terminal and a file manager, nothing else.
It can reach the internet and nothing of this PC or the home network; nothing can connect to it.

- **Set up once per PC**, with Docker on: `system/vm/build.sh` (as you: makes the system, no questions asked, nothing
  to install by hand), then `sudo system/vm/install.sh`. No BIOS change if virtualization is already on (`/dev/kvm`
  exists).
- **Open it:** Super + Space → *Isolated VM*, or `isolated-vm`; it asks for your password and starts it. Its window
  (`panels/vmwindow.py`) opens a VM with a screen as big as the one it's on, and has a bar with *Start fresh* (deletes everything in it and starts a new one), minimize,
  *Full screen* and ×. In full screen the bar comes back with the pointer at the top edge. Floating (Super + T), the
  bar moves it. `F12` (or `Ctrl + Alt + M`), also from inside the VM, or the − in the bar minimizes it into the dock at the bottom of
  the screen. The keys are handled by Hyprland itself (`hypr/modules/vm.lua`), not by the window, so it's out of sight at once
  also when the VM, its window or the whole PC is overloaded; pausing it (and its sound) and the dock's icon follow as
  soon as the PC gets to them. **Everything in it is paused there**: pages, downloads and sound stop, and go on where they were when a click there or
  opening it again brings it back. (Should it still be paused with its window in view: move the pointer over it, or press a key.) It keeps its memory, nothing is wiped. After more than a minute there its network card is
  taken out and put back as it returns (half a second): sites had dropped its connections meanwhile, and Chromium waited on the dead ones with every page stuck.
  A download or call that was running is cut off, and its clock is behind until it has asked the internet for the time. It takes up to 4 GB of memory while on.
- **Off means wiped.** Closing the window, *Start fresh* (each asks once more, in the button), shutting
  down inside it, a crash of the VM or of its window, logging out: each switches it off, and everything it stored is
  deleted. The next start is a fresh system. There's no undo, so what you want to keep has to be uploaded from in there.
  Restarting inside it keeps its files. `isolated-vm kill` (your password) does the same without the window, and also
  gives it a new network address.
- **How that works:** the built system (`/var/lib/libvirt/isolated/base.qcow2`) is locked and never written to. For each
  start `system/vm/qemu-hook` makes a disk over it, encrypted with a random key that is only in the kernel's memory, and
  drops both when the VM stops. After a power cut the encrypted file is left, unreadable, until the next start deletes it.
  Its memory is never swapped out to the SSD, and it's in no crash dump, snapshot or backup.
- **The VM can't reach this PC** (`system/vm/firewall.nft`, `domain.xml`, `isolated-qemu`): its own nftables rules, ahead
  of ufw's and Docker's, put up again at each start (without them it doesn't start), let it reach the internet and nothing
  else. No shared folders, clipboard, file dragging, USB, microphone, graphics card or network screen. A VM that broke out
  of QEMU would be a user without rights, network or view of your files (Landlock). It shares this PC's public IP address.
- **This PC can't look into the VM:** its files belong to root, libvirt asks for your password each time, the window's
  memory is closed to your other programs, and it's black in screenshots, screen sharing and Mirror (yours too).
  What stays possible: **root sees everything**. That takes your password, also through Docker, which is locked again as the
  VM starts ("Docker panel"): unlock it meanwhile and your programs could look in. A program running as you could also change these files, type into the window or record the sound. A computer
  that must be hidden from this one has to be another computer.
- **What leaves this PC:** only what you send from its browser. Its files are in no backup (codesync copies `~/code`), and
  git has only the code that builds it.
- **Its look** is copied when it's built (`stage.py`), never shared: no accounts, projects, agents or user name. Two
  workspaces, the browser and the terminal, and a file manager (Thunar, Super + E: opens Downloads). There's no graphics card, the CPU draws it all, so windows
  are solid and square, without blur, shadows or animations: up to 60 pictures a second. Each takes 27 ms of CPU, so the VM gets a larger share of it than
  your other programs while its window is in view (`machine.slice.conf`); with every core taken by dev servers it's still nearer 50.
- **Many tabs:** what doesn't fit in its 4 GB is compressed inside them (zram, never on the disk), and tabs out of view get
  less of the CPU than the one you look at. If even that is full, the browser loses a tab instead of the VM hanging.
- **Update it:** Super + Ctrl + U in it lasts until the next wipe; for good, run `build.sh` again, then
  `sudo system/vm/install.sh --replace`.
- **Remove it:** `sudo system/vm/install.sh --remove`.

### Control Center (workspace 10)

`panels/ccgui.py`, workspace 10's app (class `sami.controlcenter`): one GTK window, five cards,
all visible at once, in the look of the original terminal version (`controlcenter.py`) —
Workspaces and System on top; Shortcuts, Audio and Network below. Every card has an icon and
title with details on the right, a blue-then-grey underline, and its own key hints at the bottom.

| Card | Shows | Keys |
|---|---|---|
| Workspaces | the ten workspaces: name, window class, a dot per open window; the selected one's launch command | `↑↓` / `1`–`0` select, `g` / Enter go, `l` launch, `t` tidy; `a` `e` `d` open the full manager |
| System | CPU, memory, disk, GPU (bar in green / amber / red), the biggest apps; load in the footer | — |
| Shortcuts | search and every shortcut | type to search, `esc` clear |
| Audio | outputs, inputs, what's playing; ● marks the default | `←→` volume, `m` mute, Enter default, `w` wiremix |
| Network | the connection, down / up with the last minute as bars, the details, 1.1.1.1 | Enter manage connections, `v` 1.1.1.1 on / off |

Click a card (or Tab into it) to focus it — blue border; keys go to it. It starts at login in the
background (`wsgroups launch 10 --background` in `autostart.lua`); `Super + Ctrl + 0` goes there.

## Shortcut list

`Super + K` (or the keyboard icon in waybar) opens a window listing every
shortcut, read live from `binds.lua`, `apps.conf` and `workspaces.conf`. Type to search, Esc clears / closes.
The search is fuzzy (plain letter matching, no index): a word matches as a substring, as an
abbreviation (`nwin` → "next window", `kpaw` → "keep screen awake") or with one typo (`fulscren`);
the best matches come first, with the matched letters highlighted. `win` / `mod` also find Super.
A bind's description comes from a built-in table in `panels/keys.py`; to label
a new bind yourself, end its line with a comment:

```lua
bind("SUPER + M", launch .. "mpv") -- open mpv
```

## Launcher and default apps

- `local/share/applications/*.desktop` hide apps from Walker (`NoDisplay=true`).
  Delete one to bring that app back.
- `config/mimeapps.list` sets default apps: Images for every picture type GdkPixbuf reads, Videos for
  every video and audio type (playlists and MIDI excepted), Documents for PDFs. A type that's in neither
  list (or a file with no type, like an empty one) goes to `xdg-open`'s fallback, the browser.

## Editing

The files in `~/.config/*` are symlinks to this repo, so editing either path edits
the same file. Commit here afterwards.

Never replace a symlink with a regular file — some editors "save" by delete-and-
recreate, which silently detaches the file from the repo. Check with `ls -l ~/.config`.
