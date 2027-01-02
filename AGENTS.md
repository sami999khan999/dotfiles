# AGENTS.md — working on these dotfiles

CachyOS + Hyprland desktop config for one user (sami), shared between PCs through GitHub.
Riced after Omarchy (waybar, walker, swaync, swayosd, hyprlock, hypridle; awww for the wallpaper), Tokyo Night,
plus custom tools: workspace groups, a Control Center, and `codesync` (code backup SSD → HDD).
`MANUAL.md` is the user manual (`README.md` is GitHub's front page: screenshots, an overview, links
into the manual); this file is what an agent needs to change things safely.

Task-specific guides live in `.claude/skills/*/SKILL.md` (plain Markdown, usable by any agent):

| Skill | Use it when |
|---|---|
| `hyprland-config` | editing anything under `config/hypr/` (binds, rules, autostart, Lua gotchas) |
| `waybar` | adding or restyling a bar module |
| `workspace-groups` | adding, moving or renaming a workspace group |
| `gtk-panel` | building or restyling a GTK panel / popup (`*gui.py` on `gtkkit.py`): the checklist (backdrop, size rule, shared controls) and an off-screen snapshot helper |
| `tui-panel` | the older terminal panels (`panelkit.py`) |
| `codesync` | anything about the code backup service |

## How the repo is wired

- `config/*` is symlinked into `~/.config/*`, `local/bin/*` into `~/.local/bin/`, `local/share/*/*`
  into `~/.local/share/*/`, `local/lib/*` into `~/.local/lib/`, by `setup/install.sh` (idempotent; backs up whatever is in the way).
  Editing `~/.config/hypr/…` and `~/dotfiles/config/hypr/…` edits the same file.
- **Never replace a symlink with a regular file.** Write files in place (`open(path, "w")`), not by
  write-to-temp-then-rename onto the link. Check with `ls -l ~/.config`.
- A new top-level entry in `config/`, `local/bin/` or `local/lib/` needs `setup/install.sh` once to get linked.
  VS Code settings are not in this repo: they come from VS Code Settings Sync.
- `dotsync` (in `local/bin/`) = `git add -A`, commit, pull --rebase, push, relink, `hyprctl reload`.
- Generated or per-machine files are gitignored (see `.gitignore`): Noctalia colour files,
  `__pycache__/`, `config/codesync/machine.json`, `fish_variables`.

## Map

| Path | What |
|---|---|
| `config/hypr/hyprland.lua` | entry point: `require`s the modules in `config/hypr/modules/` |
| `config/hypr/modules/*.lua` | binds, window rules, workspaces, autostart, colours, animations… |
| `config/hypr/apps.conf` | app hotkeys (focus-or-launch), read by `modules/apps.lua` |
| `config/hypr/workspaces.conf` | workspace groups (app, launch, bar icon), read by `modules/wsgroups.lua`, `local/lib/hypr/wsgroups.py` (the `wsgroups` command), `scripts/wsbar.py`, `codepair.lua`; edited and reordered in Settings → Workspaces, which also pins workspaces to screens per PC |
| `config/hypr/scripts/` | shell helpers (tui.sh, panel.sh, toggles, screenshots…) + waybar modules (wsbar, wintitle) |
| `local/lib/panels/` | the panels: GTK windows `*gui.py` (in use; shared `gtkkit.py`, Control Center `ccgui.py`) and the older terminal versions (`panelkit.py`) |
| `local/bin/panel`, `local/lib/panels/panelspare.py` | popups open at once: `panel` is their `#!` line, and hands the file to a spare process that already has Python, GTK and GL started and becomes the popup (then a new spare starts). So run a popup's file directly, never `python3 <file>` (a cold start, 0.3 s to seconds). A spare older than the code it loaded starts the file cold once. Its units are `run-*`, never swapped while waiting |
| `local/lib/panels/settings*.py` | Settings panel (Super + I): `settingslib.py` reads / writes / applies every setting, `settingsgui.py` is the window. Key mapping (keys / mouse buttons → an action) is `remaps` in `settings.json` → `hl.bind`s in `settings.lua`. `settingslib.py restore` (run at login) puts gsettings back in line with the repo files. Hyprland values: `config/hypr/settings.json` → generated `modules/settings.lua` (required last; don't hand-edit). Per-PC: `settings.local.json` (gitignored) |
| `config/waybar/` | `config.jsonc` + `style.css`; the tooltips are our own cards (`bartips/bartips.c`, a C `cffi` plugin compiled by `scripts/waybars.py`), which also makes the controls one hub icon with a menu (`group/hub`); the Modern style's bar is `config/themes/styles/modern/waybar.css` + `waybar.jsonc` (its keys win over `config.jsonc`), `bartips/dress.c` and the icon font `local/share/fonts/ModernBarIcons.ttf`; waybar runs as its packaged systemd user service (restarts itself after a crash), one waybar per screen (`waybar.service.conf`, a drop-in → `scripts/waybars.py`) so each screen's bar hides on its own |
| `config/themes/`, `local/bin/theme`, `local/lib/theme/themelib.py`, `local/lib/panels/themegui.py` | colour themes: a palette per theme, `active`, the generated `current/` (gitignored); `theme apply <id>` makes the files and reloads; the picker is Super + Shift + T. `styles/<id>/`: the style on the one layout every panel has (Modern: `gtk.css`, `panels/<module>.css`, a file per app; Terminal: the same stylesheets through `themelib.squared`, then `styles/terminal/gtk.css`), `theme style <id>` |
| `local/lib/panels/uikit.py`, `config/themes/styles/modern/icons/` | reusable components on top of gtkkit (`busy`, `confirm`, `actions`, `field`, `search`, `text_area`, `segments`, `group`, `item`, `empty`, `loading`, `failed`, `carded` / `carded_rows` / `grouped` (a page's, a list's or loose setting rows on cards), `style_choice`…), each with a page in the gallery; `gtkkit.icon(glyph)` / `button(…, icon=glyph)` draw the Nerd Font glyph in Terminal and its Solar two-tone icon in Modern (`icons.json`; add one with `.claude/skills/gtk-panel/solar.py`, then `.claude/skills/waybar/barfont.py`) |
| `local/lib/panels/folds.py` | what folds in a panel slides: `folds.fold(head, repaint, key)` round the repaint, `folds.caret(key, on)` for its arrow. Only the drawing moves (in `FadeViewport`), the list is made again as before |
| `local/bin/uipreview`, `local/lib/panels/gallerygui.py` | the design gallery (every shared control) or a panel in the browser, reloading a style's CSS as it's saved |
| `local/bin/agentmux` (a launcher for `local/lib/agentmux/cli.py`), `local/lib/agentmux/`, `config/agentmux/`, `local/lib/panels/agentpickgui.py` | agentmux (Super + A): threads are sessions on `tmux -L agents` (kitty-pair attaches the VS Code kitty to one), the workspace is `tmux -L agentmux`. Sidebars follow a control-mode subscription — never poll tmux; the one timer reads a working or busy thread's cgroup (CPU) every 5 s (the app's card does the same for the thread shown, with its hidden Chrome's, only while it's in sight: `panels/agentstats.py`; its counts of calls are `tally.py`'s, sent by `agentmuxd`). The New thread / Open project pickers are GTK popups (`agentpickgui.py`); Changes is `agentdiffgui.py`: which prompt of which thread changed what, from the agents' logs (`prompts.py`; the numbers in the chat are `chat.py`'s, counted the same way: keep them so) (its code view `diffview.py`, GtkSourceView, shared with Commit and the app's files column `codepane.py`, which `codeopen.py <folder> [file]` opens from anywhere). After a restart only the thread shown last starts its agent, the others sleep (`lib.doze` / `lib.wake`, state `asleep`): type into a thread only through `lib.type_message`, which wakes it and waits for its box. Subthreads (`agentmux spawn`, one agent handing a task to another) are told the command by `hint.py`, the only hook whose output reaches an agent: keep it to one line, only on messages naming another agent or another thread. `across.py`: a thread reads another (`agentmux read`) only after the user named it ("thread 2") in a message to it, noted by that hook (for opencode and the app's Codex threads by what sends the message: `hint.with_note`, `Daemon.note`): never widen it, and call those only on the user's own words, never on an agent's task; `read --pass` must work from files alone (Codex's sandbox: try it with `codex sandbox`); it also finds the files two threads both changed. `voice.py` says each notification out loud (Microsoft's online voices through edge-tts, or Piper on this PC, run by its own Python in `~/.local/share/agentmux-voice`; only while it speaks); `voicegui.py` is its panel |
| `local/lib/panels/agentsgui.py` (`agentchat.py`, `agentbrowse.py`: the card for its steps in a browser, worded by `agentmux/browsing.py`, `agentcode.py`: the code its steps wrote, from `agentmux/edits.py`, the one place that knows how each agent notes an edit, `agentcomplete.py`, `agentfind.py`: Ctrl+F, `codepane.py`: the project's files at the right (Ctrl+E), written in and made, renamed, deleted there (`codeedit.py`; what touches the disk is in `codefiles.py`: never over something else without asking, a delete to the Trash, what isn't saved kept in agentmux's `unsaved/`; try a change on a throwaway folder), in the terminals' place (one of the two at a time); `fileviews.py` draws what isn't only text (PDF, Markdown, tables…), runs and fetches nothing of it, `agentresume.py`: `/resume`'s list, from `oldthreads.resumable`, `agentplan.py`: a plan's review, written in as it's drawn by `agentpen.py` (its `leaves` follows `agentchat.markdown`: change them together), `agentdraw.py`: diagrams and web UI in an answer, drawn by a process of its own, `drawgui.py --render` (also their window; WebKit, `draw-web/draw.js`, Mermaid by Pele, Mermaid itself only where that fails; the looks, a cut per style, in `dress.js`, libraries pinned in `setup/draw-libs.sh`): an agent's page runs there with no network and no files, never give it either, and never run WebKit in the app; raise `VERSION` when the same code is drawn otherwise, `agentaside.py`: side questions (`/btw`), asked by `agentmux/aside.py`, `agentbg.py`: what runs in the background; test its Stop on a command of your own, it ends real ones), `local/lib/agentmux/daemon.py` (`client.py`, `chat.py`, `codexapp.py`, `plans.py`, `saying.py`: Claude's words its log doesn't have yet, read from its screen by the colour of the dot before them) | the agentmux app (Super + Alt + A; the tmux one on Super + A stays, never remove it): the threads in a GTK window, drawn from what `agentmuxd` reads of the agents' own files. Class `agentmux.app`, not `sami.*`: `theme` restarts those by their workspace's command, this one restarts itself in place (`look_changed`), keeping the thread and the draft |
| `~/code/skills` (its own private repo, not this one) | the agents' shared skills, each a folder of `skills/` (e.g. `project-readme`, the README format of every project); `setup/install.sh` links the ones named in its `in-use.txt` into `~/.claude/skills`, `~/.codex/skills`, `~/.config/opencode/skills` |
| `local/lib/agentmux/oldthreads.py`, `local/lib/panels/threadsgui.py` | the Threads panel (Super + Ctrl + Shift + A): every agent's conversations and plans on this PC, deleted by hand or by `agentmux-clean.timer` (`agentmux clean-old`, only there while switched on; `clean.json` in agentmux's state, per PC). It deletes for good: `kept()` is asked again right before each one (open, running, just used), and state that can't be read stops it: keep both. Codex, opencode and Antigravity through their own delete commands. Try a change to it with a throwaway `HOME`, never on the user's threads |
| `local/bin/browser-mcp` | the agents' browser: the `browser` MCP server (chrome-devtools-mcp, pinned in `setup/setup-dev.sh`; a headless Chrome with a throwaway profile per thread), behind `local/lib/agentmux/browserwait.c` (under 1 MB: waits, answering from kept answers), which becomes `browsermcp.py` on the first browser call (starts the server, stops it after 30 idle minutes) and back; `browserslim.py` shortens the tool list and every answer (a pinned-version upgrade: check its `TOOLS` / `EXTRA` names and the answers it matches), and adds `batch`; `browserlog.py` notes each step for the Browser panel's Activity (typed text only as its length: keep it so), registered in every harness by `agentmux hooks` (`install_browser`) |
| `local/bin/mcp-hub`, `local/lib/mcphub/`, `local/lib/panels/mcpgui.py` | the MCP panel (Super + Ctrl + X): every agent has one server, `hub`, and it offers what the panel has, also in threads already open. In a thread it's `hubwait.c` (0.6 MB: answers from `~/.local/share/mcphub/offer`, says `list_changed` when that changes); `hub.py` (`mcphub.socket`) runs only while a server is used. **It offers no tool of its own**, and only the panel adds a server, never an agent or a command. `hublib.scope` and `hubwait.c`'s `above` work out a project's file the same way: change them together. A thread hears of a change only if its own list changed (each costs tokens): keep it so. After any change: `trial.py` (made-up servers, no model) |
| `local/lib/chrome/` | Desktop Companion, the one Chrome extension of this desktop: a module per job (`downloads.js`, `tabs.js`, `agents.js` + `page.js`, `video.js`: a playing tab's video for the bar's player card, through `local/lib/cardvideo/host.py`, only while a card asks (Watch Console's background player has no tab and opens the line itself: its `player-frame.js`, by its fixed id in `video.js`), `youtube.js`), imported by `background.js`. What the desktop needs of Chrome goes here, never into a second extension; sami's other extensions are projects of their own in `~/code`: leave them alone. Packed, served and its native hosts registered by `downloads enable`. **A change needs the manifest's `version` raised.** Test in a throwaway profile, never in the user's Chrome (loaded from a folder it may read files by path, installed by policy it may not: turn *Allow access to file URLs* off there; under `bwrap` with an empty `/etc/opt/chrome`, or the policy installs the live one there too) |
| `local/bin/my-chrome`, `local/lib/mychrome/`, `local/lib/panels/mychromegui.py`, `browsergui.py` (the Browser panel, Super + Ctrl + Shift + B, over `state.py`: what agents may do on a site without asking is the user's `free` in `sites.json`, sorted into kinds by `rules.groups`: paying, signing out, whole accounts and Yes / OK are in none, keep it so) | the user's own Chrome for the agents, with their permission (the `my-chrome` MCP server: `open`, `read`, `act`, `look`, `tabs`; behind the same waiter). `client.py` (one per agent) → a socket → `host.py` (Chrome's native host: sessions, permissions, log) → `local/lib/chrome/agents.js`. **Every permission is decided in `host.py` with `rules.py`, never in the client or the page**; never add an op that runs JavaScript or reads cookies (the extension may, for downloads), it would go round them. Another extension's page: `chrome.scripting` is refused there, `page.js` goes in through the debugger (`inWorld`), and only a new tab can open one. After changing how this or `browser-mcp` waits or what it sends: `trial.py` (speed, size, pages read too early; throwaway Chromes), before and after. The popup answers *no* for anything but a clear yes |
| `local/bin/tokens`, `local/lib/tokens/tokenlib.py`, `local/lib/panels/tokensgui.py`, `config/tokens/prices.json` | token usage (Super + Ctrl + Y): every harness's own logs (Claude Code, Codex, opencode, Antigravity) read into hourly buckets in `~/.local/share/tokens/usage.db`, never by calling a model; each PC's synced as `~/code/.projects/usage/<pc>/<YYYY-MM>.jsonl` (the **private** project-list repo, only its own folder, so no conflicts). Updated by agentmux's notify hook after each turn (`count_tokens`, silent), at login, when the panel opens. Rows are never dropped when a log goes: Claude Code prunes its transcripts |
| `local/bin/projects`, `local/lib/panels/projectsgui.py` | the project list: every repo in `~/code` and its remotes, in `~/code/.projects/projects.json` (a **private** repo, never in this one); `projects clone` gets them all back; the panel is Super + Ctrl + P |
| `local/lib/panels/backupsgui.py`, `backuplib.py`, `snapsize.py` (snapshot sizes without btrfs quotas) | Backups (Super + Ctrl + H): codesync, its old versions, snapper, GitHub, one-off copies. `put_back` never overwrites, nothing here writes to the backup drive, and a copy with git projects in it is never offered to the Trash: keep all three |
| `local/lib/panels/overviewgui.py`, `uiframe.py` | Overview: your projects in numbers and charts, read from `~/code`'s git (read-only; the Projects panel does the work). The first panel drawn for Modern, after DevFlow's app; `uiframe.py` has its reusable parts (`Frame` + `nav_list`, the sidebar whose current row opens into the page: also Settings and Connections; bars, ring, year). No key yet: run the file |
| `gtkkit.py` `ViewHost.windowed`, `local/lib/panels/windock.py` | Modern's panels are floating windows, after DevFlow's: a title bar to drag, no backdrop, several open at once. Minimize (Ctrl+M) moves one to Hyprland's hidden workspace `special:panels`; `windock.py` (a layer-shell bar at the bottom, running only while something is in it, follows Hyprland's events) lists them. A workspace app (`toggle=False`) gets the same frame, filling its workspace (`ViewHost.filled`); its list and page are put on it by `uiframe.split` (the view says `framed = False`), and the Control Center's cards have a Modern layout each (`build_hub`). `floats = False` on a view keeps it a popup over its backdrop (launcher, clipboard, power, pickers) |
| `local/lib/panels/setupsgui.py`, `sessionlib.py` | Setups (Super + Ctrl + R): saved work environments and the last session. `sessionlib` captures the desktop per window (Chrome windows and tabs replayed from Chrome's own session file, `<last used profile>/Sessions/Session_*`, or the downloads extension's newer report, VS Code folders from titles, terminals' cwd, agentmux's project) and opens items one at a time (`open_gently`: window up, CPU calm; Chrome's own last session moved aside before a restore starts Chrome, or *Continue where you left off* reopens it too). Setups are in `~/code/.projects/setups.json` (the **private** project-list repo, synced through `projects`' commit / pull), never in this one; the session-end panel saves the last session first. `closedlib.py` (Super + Z, *Recently closed* in Setups) keeps the windows closed since the login as the same items: `closed-windows.service` follows Hyprland's events, the list is in the runtime directory only. It also gives a Chrome with a window its large CPU share (`setup/systemd/chrome-cpu.conf`: hidden ones get 20, tmux panes 30) |
| `local/lib/panels/sysagent*.py` | the System agent (Super + Ctrl + S): an AI chat about this PC, strictly read-only — opencode in a sandbox with no files, whose only tools are the panel's read-only MCP gate, which reads in a second sandbox (read-only filesystem, no network, no sockets, own PIDs, secrets covered). Never give it a tool that writes |
| `local/bin/lsend`, `local/lib/lsend/lsend.py`, `local/lib/panels/lsendgui.py` | LocalSend with the phone (Super + Ctrl + D, bar signal 14): our own implementation of the LocalSend protocol — `lsend.service` (announces, receives over HTTPS, asks before saving) and the window, talking over `$XDG_RUNTIME_DIR/lsend.sock`. Port 53317 opened to private networks by `system/root-setup.sh` |
| `local/lib/panels/shotgui.py` | Screenshot & draw (Super + Shift + D): grim's picture of each screen on a layer window (gtk4-layer-shell, loaded before GTK: so it starts cold, never through `panel`), a selection and drawings on it, saved through `screenshot.sh saved`. It takes the whole screen and the keyboard: try it in a nested Hyprland, not on the user's screen |
| `local/bin/mirror`, `local/lib/mirror/` (`mirror.py`, `viewer.html`), `local/lib/panels/mirrorgui.py` | Mirror (Super + Ctrl + C, bar signal 13): this screen on the phone (wayvnc on a Unix socket + our HTTPS / WebSocket bridge on port 53321 + a noVNC page; sound as raw PCM) and the phone here (scrcpy over adb, its own server and a throwaway key). Each way is a transient user unit (`mirror-share`, `mirror-phone`); all session state lives in `$XDG_RUNTIME_DIR/mirror` and goes at the end — keep it that way: nothing written to disk, no clipboard sync, nothing stored by the page |
| `local/bin/downloads`, `local/lib/downloads/`, `local/lib/panels/downloadsgui.py` | the download manager (Super + Ctrl + J, the bar's download icon): `downloads.service` runs aria2 (8 connections per file: 16 was no faster, and got banned by a server) and talks to the window over `$XDG_RUNTIME_DIR/downloads.sock`; Chrome's downloads come through our extension (`local/lib/chrome/downloads.js`, packed per PC by `downloads enable`, force-installed by `system/root-setup.sh` from `127.0.0.1:53319`) and its native host (`native-host.py`). Two networks up (the cable + a phone's hotspot): aria2 binds to both (`--multiple-interface`, restarted on a netlink event), each routed out its own gateway by `system/netsplit/` (a NetworkManager hook) A change to the extension needs its manifest `version` raised |
| `local/bin/dokployctl`, `local/lib/dokploy/dokployctl.py`, `system/dokploy-setup.sh`, `system/docker/` | Dokploy on / off / status (off = Swarm services at 0, its containers stopped); its window is `dockergui.py --dokploy` (class `sami.dokploy`), beside Docker on workspace 9, in Docker's process (`gtkkit.WindowsApp`). Never on by itself: docker.service runs `dokployctl down` as it starts and stops (`system/docker/docker.service.conf`). `system/docker/` also closes containers to the network (`DOCKER-USER`) and locks Docker: `docker-access` (`dockerlock`) opens its socket for an hour with the password. Never put the user back in the `docker` group, and never have root or the `docker` group run a file from the home folder: either is a way to root without one |
| `local/bin/lockscreen`, `local/lib/lockscreen/` (`locker.py`; `ui.py`, the scene and card it shares with the login screen, `greeter.py`; `pwfield.py`, the password field, also the polkit prompt's (`panels/polkitgui.py`); the animations `ocean.py`, `aurora.py`, `space.py` (nebula, star warp, black hole, planet) on `cells.py`, picked in Settings → Idle & lock: `settings.json` `lockscreen.animation`; Modern's look is `styles/modern/lockscreen.css` and `shaders.py`, the same scenes sharp, GLSL through libepoxy, with the cells without characters (`soft`) as the fallback when GL fails; `greeter.py --demo` shows it in a window), `config/hypr/hyprlock.conf` | the lock screen (hypridle's `lock_cmd`): our GTK4 session-lock window (an animation in shaded characters, NumPy at 30 fps, frosted card, PAM via hyprlock's service); hyprlock is only the fallback when it can't lock or dies. Never leave a lock that can't unlock: any error in `locker.py` exits, so hyprlock takes over |
| `system/vm/`, `local/bin/isolated-vm`, `local/lib/panels/vmwindow.py` (its window, GTK 3) with `vmscreen.py` (the VM's screen, keys and sound over QEMU's D-Bus display: SPICE showed 30 torn pictures a second) | the isolated VM: `build.sh` (as the user, in Docker: `Containerfile`, `disk.sh`; the look picked by `stage.py`, which fails if a file it edits moved on) → `install.sh` (root: libvirt, `firewall.nft` through `network-hook`, `network.xml`, `domain.xml`) → `reset.sh` (`isolated-vm kill`). `qemu-hook` makes the disk at each start (a key nobody keeps, over the locked `base.qcow2`) and wipes it at each stop; the window starts the VM so that it stops with it; `isolated-qemu` runs QEMU behind Landlock. Isolation is the point: never add a shared folder, clipboard, USB, guest agent, GPU or the `libvirt` group, never keep anything of it after it stops, and don't look into it |
| `config/codesync/` | backup ignore list, shared timing (`settings.json`), per-PC `machine.json` |
| `local/bin/` | `wsgroups` (a launcher for `local/lib/hypr/wsgroups.py`), `codesync`, `dotsync`, `stacks` (offers to stop idle Docker stacks; `stacks.timer`), `devservers` (the same for the dev servers agents leave running; `devservers.timer`: never test its Stop on a server you didn't start), `dotperf` (what the desktop costs at idle vs this PC's baseline; daily timer, and after `dotsync`) |
| `local/lib/panels/usage.py` | CPU by what caused it, from cgroups (each app, service, container, tmux pane): System → Apps, the bar's busy warning (`scripts/loadwatch.py`), agentmux's thread CPU, dotperf |
| `local/bin/unused`, `local/lib/panels/unusedlib.py`, `unusedgui.py` | Unused (Super + Ctrl + Shift + U): everything running, judged by when it was last used (`unused.timer`, every 10 min; window focus noted by `closedlib.py`). It never stops anything by itself, `stop` looks again first, what can't be told is never "unused": keep all three. New desktop services go in its `DESKTOP` / `WAITS`. A thread sleeps through `lib.put_to_sleep`, which refuses when anything would be lost: try a change with a stand-in `claude` in an `AGENTMUX_NS` sandbox and a throwaway `HOME` |
| `local/lib/hypr/hyprsock.py` | ask Hyprland over its socket (`query("clients")`, `request("dispatch …")`), not by starting `hyprctl`: the bar's scripts, `wsgroups` and `gtkkit.hypr_socket` use it; `follow()` is the event socket for a daemon (reconnects with a pause). `waybarsig.send(n)` signals waybar by pid, not with `pkill` |
| `local/lib/hypr/warplib.py` | 1.1.1.1 (Cloudflare WARP) through `warp-cli`: the Network panel's switch and the hub's `custom/warp` row follow `warp-cli -l status` (events, no polling). With its tunnel up nothing bound to a LAN address reaches the internet, so `downloads.py` stops binding to networks then |
| `setup/` | `install.sh` (links + `--packages`), `setup-dev.sh`, `packages*.txt`, `vscode-extensions.txt` |
| `system/` | root-only bits, run once per PC with `pkexec` (`install.sh` lists them): `root-setup.sh` (drive SMART + memory sticks into `/run/hwinfo` for the bar's cards (`hwinfo/`); Chrome policies: Memory Saver, the download manager's extension; the firewall for LocalSend and Mirror; node / bun / deno at normal priority (ananicy-cpp, `devspeed/`) and `MemoryLow` on the user slices so tmux panes swap last (with `setup/systemd/`); Docker closed to the network, its switch, Dokploy off at boot; each network's traffic out its own gateway (`netsplit/`: downloads over two networks, and `netshare`, which shares every other new connection between them; test it in `unshare -rnm`, never on the live routes); the 1.1.1.1 service; this PC's data-drive fstab line, only where that drive is attached), `swap-setup.sh` (SSD swapfile after zram, on the root btrfs), `boot-splash.sh` (quiet boot), `greeter/install.sh` (greetd + our greeter, `local/lib/lockscreen/greeter.py`, copied root-owned to `/usr/local/lib/dotfiles/greeter` and run in noctalia-greeter's compositor, noctalia-greeter its fallback; `greetd.toml`) |

## Apply and verify every change

Don't report a change as done without seeing it work:

| Changed | Apply | Check |
|---|---|---|
| Hyprland config | `hyprctl reload` | `hyprctl configerrors` must print nothing |
| waybar | `systemctl --user restart waybar` (a live `SIGUSR2` reload can crash it) | screenshot |
| a waybar custom script | same | run the script by hand; its output is JSON |
| agentmux sidebars / home | `agentmux reload` (Ctrl+Alt+R: restarts the views, the agents keep running) | `tmux -L agentmux capture-pane -p -t %0`, `~/.cache/agentmux/errors.log` |
| a package, a service, state outside `config/` | add it to `setup/` (packages lists, `install.sh`, `setup-dev.sh`) or `system/` | `setup/install.sh --dry-run` |
| codesync | `systemctl --user restart codesync` | `codesync status`, `journalctl --user -u codesync` |
| anything with colours | `theme apply tokyo-night` (or `theme restore`) | the other themes and both styles must still look right: `theme apply crimson`, screenshot, `theme apply tokyo-night` |
| anything that runs in the background | the item's own check, then `dotperf` | no part worse than the baseline |
| a GTK panel | close and reopen it (Control Center / Docker: kill its PID, `wsgroups launch 10 --background`) | off-screen screenshot (see the `tui-panel` skill) — don't pop windows on the user's screen |

Screenshots: `grim -g "0,0 1366x34" out.png` (the bar; the screen is 1366×768), `grim out.png`
(whole screen). Crop/zoom with `magick in.png -crop WxH+X+Y -scale 300% out.png`, then look at it.

## Conventions

- **agentmux adds 0 tokens.** It never injects a prompt or instructions, never adds an MCP tool of its own, and never
  calls a model by itself; it reads the agents' own files and hooks. Anything that uses an agent's login or limits
  follows MANUAL.md "Rules agentmux keeps" (the agents' terms). Work on agentmux in a git worktree and its
  `AGENTMUX_NS=<name>` sandbox (`lib.NS`): `~/dotfiles` is live code for every running agent's hooks.
- **Colours**: write Tokyo Night's, by hand, as always — base `#1a1b26`,
  overlay `#292e42`, line/border `#3b4261`, muted `#565f89`, subtext `#a9b1d6`, text `#c0caf5`,
  accent `#6b8fe0` (darker than stock), alert `#f7768e`, green `#9ece6a`, amber `#e0af68`.
  **One layout in every window**: the window `#16161e` (`--bg`), its content on one page `#0e0e13` (`--page`, `.win-card` or
  `uiframe.Frame`) with a hairline round it, cards in the window's colour; selected = a grey fill (`--selected`), explanations
  in tooltips (`tip`, a row's `sub`), not on the page. Tokyo Night shows those two colours darker (`shown` in its `theme.json`):
  still write the ones above. Shapes and names are in `config/themes/styles/modern/gtk.css`, for both styles; Terminal (square,
  1px lines in `#3b4261` at 70%) is made from it, so check a change in both.
  Other colour themes (Crimson…, `Super + Shift + T`) are made from those: `config/themes/<id>/theme.json`
  maps each Tokyo Night colour (role) to its own, and `theme apply` / `themelib.recolor` swap them (MANUAL.md
  "Colour themes"). So a new colour must be one of the 34 in `config/themes/tokyo-night/theme.json` (or be
  added there and to every theme), Python that draws must pass its colours through `recolor` / `rgbf` (gtkkit
  does it for `css`; markup, cairo and ANSI need it explicitly), and an app's own colours stay ahead of the
  line that reads `config/themes/current/` (keep those `@import` / `include` / `source` lines last).
- Font: JetBrainsMono Nerd Font. Icons are Nerd Font glyphs; write them as `\uXXXX` / `\U000fXXXX`
  escapes in Python so they survive editors.
- Match the surrounding code: short header comment saying what the file is and how it's used,
  comments that explain *why*, no dead code. Lua and Python modules follow the existing layout.
- A new keybind gets a trailing `-- description` comment: `keys.py` (Super + K) shows it.
- When behaviour changes, update the matching MANUAL.md section in the same commit (and README.md if
  its overview, keys or screenshots no longer match).

## Hard-won gotchas

- **Hyprland uses the Lua config (0.56).** Legacy dispatch syntax is rejected:
  `hyprctl dispatch workspace 2` fails. Use `hyprctl dispatch 'hl.dsp.focus({ workspace = "2" })'`.
  Anything that sends legacy commands (e.g. waybar's built-in `hyprland/workspaces` click) silently
  does nothing — that's why the workspace buttons are custom modules (`scripts/wsbar.py`).
- **Hyprland blocks SIGTERM, and what it starts inherits that**: a program from a bind may never hear `kill` / `pkill`. Python that starts
  or is one unblocks it first (`gtkkit.py`, `local/bin/theme`); what must be gone is checked, then killed (`theme`'s `end`).
- API reference: `/usr/share/hypr/stubs/hl.meta.lua` (events, window fields, config keys).
- `fullscreen_state` in a window rule **pins** the state: apps can no longer go real fullscreen
  (YouTube stayed in the tile). Maximize once on open instead (`hl.on("window.open", …)` in
  `wsgroups.lua`).
- Window rules matched through a tag (`floating-window`) are applied after plain ones; a size
  override for a tagged window must also match the tag.
- The audio visualizer fills the bar's gap to the pixel by measuring it (a one-row `grim` finds the
  dividers either side; the title block's end is worked out from its text and `BLOCK_PX`, keep that in
  step with style.css); never a measured padding (that pushed the power button off). The title is
  13 characters at most while something plays (`wintitle.py` `MAX`); silent, it may run on into the gap,
  GTK cuts it (max-length). Its threads share
  one lock: Pango isn't thread-safe (two at once aborted the script). See the `waybar` skill.
- swaync (notifications): critical ones ignore its do not disturb and any timeout, and a notification it
  doesn't show never gets "closed", so a sender waiting for an answer hangs: `notifications.py log` closes
  those itself. `config.json` takes no comments, and swaync keeps nothing (`popup-only` = transient).
- `mpris` tooltips are plain text (markup shows raw).
- waybar/GTK prefers ellipsizing a label over moving the centre island, so the window title is
  truncated in `scripts/wintitle.py`, not with `max-length`.
- waybar signals in use: `RTMIN+16` … `+25` workspace buttons (one each), `+9` idle, `+10` notifications, `+11` codesync,
  `+12` downloads, `+13` mirror, `+14` lsend (LocalSend), `+15` agentmux (its threads, `lib.bar_update`).
- **Nothing polls while unseen.** A workspace app (Control Center, Projects, Docker…) stays open on its
  workspace: gtkkit pauses its `refresh()` while that workspace isn't on a screen and calls
  `shown_changed(True)` the moment it is; a card whose graph keeps a history samples in
  `hidden_refresh()`. Prefer events (`pactl subscribe`, `gtkkit.hypr_events`, inotify) to timers, and the
  socket (`hyprsock`) to `hyprctl`. A Python command run often (a hook, a bar module) is a short launcher in
  `local/bin/` importing a module: a script is compiled on every run, a module once.
- `pkill -f <pattern>` also matches the shell running it and kills your own command. Use
  `pkill -f '[c]ontrolcenter\.py'`-style patterns, or better, signal by PID.
- agentmux's sidebars are terminal UIs in tmux panes (`local/lib/agentmux/term.py`), sharpened to look
  like the GTK panels by its kitty (`config/kitty/agentmux.conf`: 10pt, `cell_height`, 1px box lines).
  A gap finer than a line is a block character (`▀` …), which kitty draws to the pixel.
- Keys sent to an app (Key mapping's Copy / Paste…): `hl.dsp.send_shortcut({ mods = "CTRL", key = "v" })`.
  In a terminal Ctrl+C interrupts: Copy there takes the primary selection to the clipboard instead.
- The Bash tool's shell is zsh/fish-like: `--include=*.lua` globs fail and `$PIPESTATUS` is empty.
  Wrap scripting in `bash -c '…'`, or use Python.

## Every PC the same

A fresh CachyOS + `setup/install.sh --packages` + the `system/` steps must give this exact desktop.
So: a package you install goes into `setup/packages.txt` (or `packages-aur.txt`); a tool from an
installer goes into `setup-dev.sh`; a user service, a gsettings value or anything else outside the
repo needs a step that recreates it (`install.sh`, `settingslib.py restore`, or `system/` for root).
Per-PC on purpose: monitor modes (`settings.local.json`), `codesync/machine.json`, time zone, power
profile, GPU services.

### One-time steps a PC may still need — check, and remind the user

At the start of a session, run each check; if it prints `NEEDED`, tell the user the command (it needs
their password: they run it themselves in a terminal, never through `!` or a prompt you start).

- **Chrome's Desktop Companion extension below 2.0** (from an install before 1.4, without an `update_url`,
  it never updates; 2.0 has the agents' `my-chrome` in it). Check:
  `python3 -c "import json,os;h=os.path.expanduser('~');i=open(h+'/.local/share/downloads/chrome/id').read().strip();s=json.load(open(h+'/.config/google-chrome/'+json.load(open(h+'/.config/google-chrome/Local State'))['profile'].get('last_used','Default')+'/Preferences'))['extensions']['settings'].get(i) or {};v=tuple(map(int,s.get('manifest',{}).get('version','0').split('.')));print('NEEDED' if v<(2,0) else 'ok')"`.
  Fix — Chrome uninstalls and reinstalls it cleanly:
  `sudo sh -c 'd=/etc/opt/chrome/policies; mv $d/managed/downloads.json $d/downloads.json.off && sleep 20 && mv $d/downloads.json.off $d/managed/downloads.json'`
  (first `downloads enable`, so the extension served is the current one).

- **The old My Chrome extension still in Chrome's policy** (it's part of Desktop Companion now). Check:
  `grep -q my-chrome.xml /etc/opt/chrome/policies/managed/downloads.json && echo NEEDED || echo ok`.
  Fix: `pkexec ~/dotfiles/system/root-setup.sh`, then `downloads enable && agentmux hooks`.

- **Everything over both networks** (`netshare`, not only downloads). Check:
  `test -f /etc/systemd/system/netshare.service && echo ok || echo NEEDED`. Fix: `pkexec ~/dotfiles/system/root-setup.sh`.

- **Docker locked behind the password** (your account out of the `docker` group, which is as good as root). Check:
  `getent group docker | grep -qw "$USER" && echo NEEDED || echo ok`. Fix: `pkexec ~/dotfiles/system/root-setup.sh`, then restart the PC.

- **swaync instead of mako** (notifications, with their buttons). Check: `pacman -Q swaync >/dev/null 2>&1 && ! pacman -Q mako >/dev/null 2>&1 && echo ok || echo NEEDED`.
  Fix: `sudo pacman -S --needed swaync && sudo pacman -Rns mako`, then (no password)
  `pkill -x mako; systemctl --user daemon-reload; systemctl --user start swaync`, and remove a dangling `~/.config/mako` link.

## Safety

- `/dev/sda` is the Windows install: never mount it read-write, never modify it.
- `/mnt/data` is `/dev/sdc1`, NTFS (ntfs3), the HDD holding the code backup. Don't write there except
  through `codesync`; its `.code-trash/` holds recoverable old versions.
- Don't start `pkexec`/`sudo` prompts you then kill: three failed auths lock the account for
  10 minutes (faillock). Ask the user to run root commands themselves (`! sudo …`).
- Workspace 10 is the Control Center, started at login; restarting it is fine, closing its
  window just means relaunching it (`wsgroups launch 10 --background`).

## Commits

- Commit as the user (sami). **No `Co-Authored-By` or other AI attribution lines.**
- Small, focused commits with a subject like the existing history: `waybar: …`, `hypr: …`,
  `codesync: …`. Push only when asked.
