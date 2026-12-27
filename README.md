<div align="center">

# dotfiles

**A Tokyo Night desktop on CachyOS + Hyprland, built around coding agents.**

Riced after [Omarchy](https://github.com/basecamp/omarchy), with tools of its own: a tmux workspace for coding agents, GTK panels in one look, workspace groups and a live code backup. One repo, every PC the same.

![CachyOS](https://img.shields.io/badge/CachyOS-Arch-1a1b26?style=for-the-badge&logo=archlinux&logoColor=6b8fe0&labelColor=292e42) ![Hyprland](https://img.shields.io/badge/Hyprland-Lua_config-1a1b26?style=for-the-badge&logo=hyprland&logoColor=7dcfff&labelColor=292e42) ![tmux](https://img.shields.io/badge/tmux-agentmux-1a1b26?style=for-the-badge&logo=tmux&logoColor=9ece6a&labelColor=292e42) ![GTK](https://img.shields.io/badge/GTK-4-1a1b26?style=for-the-badge&logo=gtk&logoColor=e0af68&labelColor=292e42) ![Theme](https://img.shields.io/badge/theme-Tokyo_Night-1a1b26?style=for-the-badge&labelColor=292e42)

[**Manual**](MANUAL.md) &nbsp;·&nbsp; [**Features**](#features) &nbsp;·&nbsp; [**Screenshots**](#screenshots) &nbsp;·&nbsp; [**Getting started**](#getting-started)

</div>

<p align="center"><img src="docs/readme/divider.svg" width="100%" height="48" alt=""></p>

<h3 align="center">Features</h3>
<p align="center"><code>Super + A</code> opens agentmux, a workspace for coding agents by project; the rest makes it one desktop on every PC.</p>

<table>
  <tr>
    <td width="33%" align="center" valign="top"><b>Any agent, any number</b><br><sub>Claude Code, Codex, opencode and agy, as many threads as you like in one project.</sub></td>
    <td width="33%" align="center" valign="top"><b>Live in two places</b><br><sub>Each thread is a tmux session shared with the kitty beside VS Code: one agent, two views.</sub></td>
    <td width="33%" align="center" valign="top"><b>Knows what they're doing</b><br><sub>Needs you, working, done or error, from the agents' own hooks, with a notification when it matters.</sub></td>
  </tr>
  <tr>
    <td align="center" valign="top"><b>Picks up where you left off</b><br><sub>After a restart every thread comes back on its own conversation.</sub></td>
    <td align="center" valign="top"><b>Terminals like VS Code's</b><br><sub>Each one full height, a thin list at the side, split when you need two.</sub></td>
    <td align="center" valign="top"><b>Yours to arrange</b><br><sub>Any panel full width with <code>Ctrl+Alt+Z</code>, panels hide and resize, every key remappable.</sub></td>
  </tr>
  <tr>
    <td align="center" valign="top"><b>Workspace groups</b><br><sub>One workspace per kind of app, each opened or focused with one key.</sub><br><sub><a href="MANUAL.md#workspace-groups">More →</a></sub></td>
    <td align="center" valign="top"><b>codesync</b><br><sub>The code folder backed up from the SSD to the HDD as you work.</sub><br><sub><a href="MANUAL.md#code-backup-codesync">More →</a></sub></td>
    <td align="center" valign="top"><b>Every PC the same</b><br><sub>Packages, agents and settings from the repo; <code>dotsync</code> keeps them in step.</sub><br><sub><a href="MANUAL.md#syncing-between-pcs">More →</a></sub></td>
  </tr>
  <tr>
    <td align="center" valign="top"><b>Projects</b><br><sub>Every repo in the code folder on a private list: one command clones them all back. A panel for branches and history.</sub><br><sub><a href="MANUAL.md#projects">More →</a></sub></td>
    <td align="center" valign="top"><b>Files</b><br><sub>A file manager in the panels' look and the colour theme.</sub><br><sub><a href="MANUAL.md#files">More →</a></sub></td>
    <td align="center" valign="top"><b>System agent</b><br><sub>Ask an AI about this PC: it reads the config, logs and services, in a sandbox where it can't change a thing.</sub><br><sub><a href="MANUAL.md#system-agent">More →</a></sub></td>
  </tr>
</table>

<p align="center"><img src="docs/readme/divider.svg" width="100%" height="48" alt=""></p>

<h3 align="center">Screenshots</h3>
<p align="center">The agentmux app, the desktop and its panels, in Tokyo Night and the Modern style; the moving ones are short loops. Every name and project in them is demo data.</p>

<p align="center"><img src="docs/screenshots/modern/agentmux.png" width="100%" alt="The agentmux app: projects and threads at the left, a thread's conversation, the project's card at the right"></p>
<p align="center"><img src="docs/screenshots/modern/bar.png" width="100%" alt="The top bar"></p>
<p align="center"><img src="docs/screenshots/videos/agentmux-tour.webp" width="100%" alt="Moving between threads in the agentmux app, then reading a plan beside the chat"></p>

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/modern/agentmux-plan.png" alt="Plan review"></td>
    <td width="50%"><img src="docs/screenshots/modern/diff.png" alt="Changes"></td>
  </tr>
  <tr>
    <td align="center"><b>Plan review</b><br><sub>A plan opens beside the chat, tables and all; write in it before it starts.</sub></td>
    <td align="center"><b>Changes</b><br><sub>What a thread changed, file by file, with a commit one click away.</sub></td>
  </tr>
</table>

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/modern/commit.png" alt="Commit"></td>
    <td width="50%"><img src="docs/screenshots/modern/code.png" alt="Code"></td>
  </tr>
  <tr>
    <td align="center"><b>Commit</b> &nbsp;<sub><code>Ctrl+Enter</code></sub><br><sub>Pick the files, write the line (or have it written), commit and push.</sub></td>
    <td align="center"><b>Code</b><br><sub>A project's files and changes, read-only, without opening an editor.</sub></td>
  </tr>
</table>

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/modern/newthread.png" alt="New thread"></td>
    <td width="50%"><img src="docs/screenshots/modern/openproject.png" alt="Open project"></td>
  </tr>
  <tr>
    <td align="center"><b>New thread</b><br><sub>Claude Code, opencode or Codex; in a worktree if you like.</sub></td>
    <td align="center"><b>Open project</b> &nbsp;<sub><code>Ctrl+Alt+O</code></sub><br><sub>Any folder under the code folder, its branch beside it.</sub></td>
  </tr>
</table>

<p align="center"><img src="docs/screenshots/videos/desktop-tour.webp" width="100%" alt="The desktop: agentmux, the Control Center, Projects and the Overview, one workspace each"></p>

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/modern/controlcenter.png" alt="Control Center"></td>
    <td width="50%"><img src="docs/screenshots/modern/projects.png" alt="Projects"></td>
  </tr>
  <tr>
    <td align="center"><b>Control Center</b> &nbsp;<sub><code>Super + 0</code></sub><br><sub>Workspaces, system, audio, network and shortcuts on one page.</sub></td>
    <td align="center"><b>Projects</b> &nbsp;<sub><code>Super + Ctrl + P</code></sub><br><sub>Every repo in the code folder: branches, changes, history, sync.</sub></td>
  </tr>
</table>

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/modern/overview.png" alt="Overview"></td>
    <td width="50%"><img src="docs/screenshots/modern/system.png" alt="System"></td>
  </tr>
  <tr>
    <td align="center"><b>Overview</b><br><sub>Your projects in numbers: commits by day, what's going on, what isn't pushed.</sub></td>
    <td align="center"><b>System</b> &nbsp;<sub><code>Super + Ctrl + T</code></sub><br><sub>CPU, memory, apps, processes, storage and ports.</sub></td>
  </tr>
</table>

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/modern/settings.png" alt="Settings"></td>
    <td width="50%"><img src="docs/screenshots/modern/workspaces.png" alt="Workspaces"></td>
  </tr>
  <tr>
    <td align="center"><b>Settings</b> &nbsp;<sub><code>Super + I</code></sub><br><sub>Everything in one window, searchable as you type.</sub></td>
    <td align="center"><b>Workspaces</b><br><sub>What opens on each workspace, its key and its bar icon.</sub></td>
  </tr>
</table>

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/modern/files.png" alt="Files"></td>
    <td width="50%"><img src="docs/screenshots/modern/storage.png" alt="Storage"></td>
  </tr>
  <tr>
    <td align="center"><b>Files</b> &nbsp;<sub><code>Super + E</code></sub><br><sub>A file manager in the panels' look and the colour theme.</sub></td>
    <td align="center"><b>Storage</b> &nbsp;<sub><code>Super + Ctrl + F</code></sub><br><sub>What fills the disks, and what can be cleaned.</sub></td>
  </tr>
</table>

<p align="center"><img src="docs/screenshots/videos/panels-tour.webp" width="100%" alt="Popups: the launcher, Settings, the shortcut list, notifications and the power menu, each searched or opened by a key"></p>

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/modern/launcher.png" alt="Launcher"></td>
    <td width="50%"><img src="docs/screenshots/modern/notifications.png" alt="Notifications"></td>
  </tr>
  <tr>
    <td align="center"><b>Launcher</b> &nbsp;<sub><code>Super + Space</code></sub><br><sub>Apps, a calculator with =, a web search with @.</sub></td>
    <td align="center"><b>Notifications</b> &nbsp;<sub><code>Super + .</code></sub><br><sub>The history, by app or agent, and do not disturb.</sub></td>
  </tr>
</table>

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/modern/keys.png" alt="Shortcuts"></td>
    <td width="50%"><img src="docs/screenshots/modern/audio.png" alt="Audio"></td>
  </tr>
  <tr>
    <td align="center"><b>Shortcuts</b> &nbsp;<sub><code>Super + K</code></sub><br><sub>Every shortcut, live from the config, fuzzy-searched.</sub></td>
    <td align="center"><b>Audio</b> &nbsp;<sub><code>Super + Ctrl + A</code></sub><br><sub>Outputs, inputs and what's playing, each with its volume.</sub></td>
  </tr>
</table>

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/modern/theme.png" alt="Theme"></td>
    <td width="50%"><img src="docs/screenshots/modern/power.png" alt="Power"></td>
  </tr>
  <tr>
    <td align="center"><b>Theme</b> &nbsp;<sub><code>Super + Shift + T</code></sub><br><sub>A colour theme and a panel style, switched live.</sub></td>
    <td align="center"><b>Power</b> &nbsp;<sub><code>Super + Escape</code></sub><br><sub>Lock, suspend, log out, restart, shut down: one letter each.</sub></td>
  </tr>
</table>

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/videos/lock-ocean.webp" alt="Lock screen"></td>
    <td width="50%"><img src="docs/screenshots/videos/lock-warp.webp" alt="Its other scenes"></td>
  </tr>
  <tr>
    <td align="center"><b>Lock screen</b> &nbsp;<sub><code>Super + Ctrl + L</code></sub><br><sub>A moonlit ocean behind a frosted card.</sub></td>
    <td align="center"><b>Its other scenes</b> &nbsp;<sub><code>Ctrl + ←/→</code></sub><br><sub>An aurora, a nebula, a star warp, a black hole, a planet.</sub></td>
  </tr>
</table>

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/modern/controlcenter.png" alt="Modern"></td>
    <td width="50%"><img src="docs/screenshots/terminal/controlcenter.png" alt="Terminal"></td>
  </tr>
  <tr>
    <td align="center"><b>Modern</b><br><sub>Soft corners, a sans-serif face, two-tone icons.</sub></td>
    <td align="center"><b>Terminal</b><br><sub>Square corners, 1 px lines, JetBrains Mono everywhere.</sub></td>
  </tr>
</table>

<table>
  <tr>
    <td width="33%"><img src="config/themes/tokyo-night/preview.png" alt="Tokyo Night"></td>
    <td width="33%"><img src="config/themes/crimson/preview.png" alt="Crimson"></td>
    <td width="33%"><img src="config/themes/onyx/preview.png" alt="Onyx"></td>
  </tr>
  <tr>
    <td align="center"><b>Tokyo Night</b><br><sub>Deep blue-black with a soft blue accent.</sub></td>
    <td align="center"><b>Crimson</b><br><sub>Oxblood almost black, a silver accent; red only for alerts.</sub></td>
    <td align="center"><b>Onyx</b><br><sub>Near black: neutral greys and one soft blue.</sub></td>
  </tr>
</table>

<p align="center"><a href="docs/terminal.md">Every screenshot in the Terminal style</a> &nbsp;·&nbsp; <a href="MANUAL.md#colour-themes-tokyo-night-crimson">How themes work, and making one</a> &nbsp;·&nbsp; <a href="MANUAL.md#panels">All the panels</a></p>

<p align="center"><img src="docs/readme/divider.svg" width="100%" height="48" alt=""></p>

<h3 align="center">Getting started</h3>
<p align="center">On a fresh CachyOS with Hyprland.</p>

> [!NOTE]
> Log out and back in afterwards. The one-time root steps (login screen, boot splash, swap) are in <a href="MANUAL.md#bootstrap-a-new-machine">Bootstrap a new machine</a>.

```sh
git clone https://github.com/sami999khan999/dotfiles.git ~/dotfiles
cd ~/dotfiles
setup/install.sh --packages   # packages, toolchains, coding agents, config links
```

<p align="center"><img src="docs/readme/divider.svg" width="100%" height="48" alt=""></p>

<h3 align="center">Usage</h3>
<p align="center">The keys to know first; every one is in the <a href="MANUAL.md#shortcut-list">shortcut list</a>.</p>

<table align="center">
  <tr>
    <td align="center"><code>Super + A</code></td><td>agentmux</td>
    <td align="center"><code>Super + K</code></td><td>every shortcut, searchable</td>
  </tr>
  <tr>
    <td align="center"><code>Super + I</code></td><td>Settings</td>
    <td align="center"><code>Super + .</code></td><td>notifications</td>
  </tr>
  <tr>
    <td align="center"><code>Super + Ctrl + T</code></td><td>System</td>
    <td align="center"><code>Super + X</code>, <code>Super + Q…P</code></td><td>window-switcher mode, the Nth window of the workspace</td>
  </tr>
</table>

<p align="center"><img src="docs/readme/divider.svg" width="100%" height="48" alt=""></p>

<h3 align="center">dotfiles</h3>
<p align="center"><a href="#dotfiles">Back to top</a> &nbsp;·&nbsp; <a href="MANUAL.md">The manual</a> &nbsp;·&nbsp; <a href="MANUAL.md#agents-agentmux">agentmux</a> &nbsp;·&nbsp; <a href="MANUAL.md#syncing-between-pcs">Syncing between PCs</a></p>
<p align="center"><sub>Tokyo Night colours · a Modern and a Terminal style · JetBrains Mono for code</sub></p>
<p align="center"><sub>Made by <a href="https://github.com/sami999khan999">sami999khan999</a></sub></p>
