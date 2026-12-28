---
name: gtk-panel
description: Build or change a GTK panel / popup in this dotfiles repo (local/lib/panels/*gui.py on gtkkit.py — Setups, Settings, Workspaces, the pickers, any new window) so it looks and behaves exactly like the others, and check it off-screen. Use for any new panel or any change to how one looks.
---

# GTK panels (gtkkit)

Every window of this desktop's own (Setups, Settings, Workspaces, Power, the agentmux pickers…) is a
`gtkkit.View` in `local/lib/panels/<name>gui.py`, run as a popup. They must look like one family. Read a
neighbour before writing one (`wsgui.py` list + detail, `pairgui.py` settings, `powergui.py` tiles,
`sessionendgui.py` progress rows), and reuse gtkkit's pieces instead of building your own.

## Checklist (each of these has been got wrong before)

1. **Backdrop: leave it on.** `View.backdrop` is True by default: a blurred, dimmed full-screen backdrop
   behind the popup. Don't set `backdrop = False` "because windows open while it's up": only the
   session-end panel has none (you watch the apps closing). The pair popup and Setups both lost their blur
   by copying that line.
2. **A size rule.** Add one line to `config/hypr/modules/windowrules.lua` beside the others:
   `hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.<name>)$" }, size = { W, H } })`.
   Give `run()` the same size: Hyprland draws the first frame at the app's size and then resizes it to the rule's, a
   visible jump. A share of the screen is `"rint(monitor_w*0.75)"` in the rule and `(0.75, 0.82)` in `run()`. Nothing
   inside may need more width than that (text: `ellipsize=True` or `wrap=True`), or the window grows as it loads. Then
   `hyprctl reload`, and check that `hyprctl configerrors` prints nothing.
   A question whose length varies sets `fits = <width>`: in Modern the window is then as tall as what it shows
   (`ViewHost.fit`, called again when that changes); the rule stays for Terminal.
3. **The app id is `panels.<name>`.** That makes it float, centred, with the popin animation, and toggled:
   running it again closes it. Binds and waybar `on-click` run the file directly (`panels .. "<name>gui.py"`),
   so `chmod +x` it, and its first line is `#!/usr/bin/env panel` (a warm start, `local/bin/panel`; a workspace
   app's stays `python3`). Other code opens it the same way: `Popen([path, …])`, not `["python3", path]`.
   What runs before the window shows delays it: no subprocess in `__init__` / `build()` that a thread could do.
4. **The module layout.** A header comment says what it is, how it's opened, and its keys. Then
   `class X(View)` with `icon` (the same Nerd Font glyph as its bar icon, written as a `\U000fXXXX` escape),
   `title` and `subtitle`. Then `make()` returning the view (the Control Center uses it), and
   `main()` → `run(make(), "panels.<name>", (W, H))`.
5. **Width.** The scrolled area holding the content must `set_hexpand(True)` when it sits in a horizontal
   box (list + detail). Otherwise a wrapped label (an empty state, a hint) gets the minimum width and
   breaks one word per line. Always look at the **empty state** too, not just the full one.
6. **Use the shared controls, not hand-made ones:**
   - a setting → `setting_row(title, sub, control)`;
   - a choice → `dropdown([(value, text)], current, on_change)`, not a row of toggle buttons;
   - on / off → `switch`;
   - numbers → `spin` / `slider`;
   - a section → `rule_heading("Name", right, spaced=True)` (`spaced` between blocks of a window);
   - look in the gallery first (`uipreview`): a component made there is used, not made again; a new one goes in
     `uikit.py` with its own page in `gallerygui.py`;
   - text → a class of the text system (the gallery's Text page), never a size of its own: `heading` a page or section,
     `bold` a name, none for text, `setting-sub` what explains it, `caption` a group's label, `micro` counts and keys,
     `mono` ids and paths, `display` an empty page's title;
   - motion → what `modern/gtk.css` has at its end (colours 120 ms, small moves 150 ms), `uikit.pages()` for pages,
     `gtkkit.arriving(popover)`; never `scale()` on anything with text: GTK cuts the letters' edges (only seen in a
     real window, not off-screen);
   - text that may not fit → `label(…, ellipsize=True)`: Modern fades it out where it's cut, whole in its tooltip (never
     "…"), Terminal keeps the "…"; `set_ellipsize(START)` for a path, whose end matters;
     a file's name under its icon → `filesgui.TileName` (breaks at _ - or a space, "…" in the middle, the extension stays);
   - in Modern a panel is a window to move and minimize; one that's picked from and gone sets `floats = False`, one that draws its whole surface `framed = False`;
   - a tooltip → `tooltip="What it does (key)"` or `set_tooltip_text`, as always: `tips.py` draws it inside the window, the
     key as a cap. One that depends on where the pointer is (a chart) → a `tip_at(x, y)` method, never `query-tooltip`;
   - rows to put in another order → `uikit.Reorder(moved, order)`: the row is lifted and the others make room, never GTK's drag and drop inside one list;
   - a menu → a `Gtk.Popover` opened with `popup()`, a question → `Gtk.AlertDialog`: `popups.py` keeps both inside the window
     (a `Gtk.MenuButton`'s menu needs `set_create_popup_func(lambda b: popups.fit(b.get_popover()))`);
   - what scrolls → `scrolled(child)`, not a `Gtk.ScrolledWindow` of your own: Modern fades it out at each edge that has more, and the wheel glides
     and what a click folds or opens in it slides: `folds.fold(head, self.paint, key)` instead of `self.paint()`, its arrow `folds.caret(key, on)`;
     (one you must make yourself: `gliding(…)`; "is it at the end?" asks `scroller.glide.going()`, where it will be);
   - an icon → `icon(glyph)`, never a glyph inside a text: only then can a style draw its own;
   - a form's fields → `uikit.field(title, control, help)`, its `error()` for what's wrong; `uikit.search`, `password`,
     `readonly`, `text_area`; one of 2 to 5 → `uikit.segments`, of more → `dropdown` (`search=True` over 7);
   - settings → `uikit.group(title, *setting_rows)`, one that can't be used now → `uikit.off(row, why)`;
   - filters made of buttons (`.chip`, the chosen one `.on`) → in a `box(…, classes=("chips",))`: one segmented control in Modern whose mark slides
     (`gtkkit.Slides`; its colour is the row's CSS `color`);
   - a list in a bordered box → the border on what holds the `scrolled()` (`.files-frame`), or it fades with the rows;
   - a page of `rule_heading`s and `setting_row`s → `uikit.carded(page)` after it's filled: Modern puts each heading's rows
     on a card (a widget with the class `bare` stays off them); a list whose headings are rows → `uikit.carded_rows(list)`
     after every rebuild;
   - a sidebar → `uiframe.Frame(side, stage, nav)` with `nav_list()` / `nav_row()`, and `framed = False`;
   - nothing to show, waiting, failed → `uikit.empty`, `loading`, `failed`; several lines that may be cut → `fading_lines`;
   - asks once before destroying → `uikit.confirm`; work that takes time → `uikit.busy`;
   - buttons → `button(text, fn, classes)`; `fn` is called with **no arguments** (`lambda: self.x()`,
     `lambda i=i: self.remove(i)`, never `lambda _b: …`):
     - `"primary"` for the one main action (Open, Restore, Done);
     - `"flat"` for the rest;
     - `"flat", "danger"` for destructive ones;
     - ask once with the `armed` class (red; the same again within 3 s does it; see `powergui.py`): add and
       remove the class on that button, **don't redraw the panel** to show it (a redraw drops what's being
       typed and moves things: Setups' name box vanished on Delete).
   - a left list → a `Gtk.ListBox` (SINGLE) in `box(True, 0, …, classes=("side",))`, 260–360 px wide;
     the detail beside it in `scrolled()`, with 18–20 px margins.
   - a dropdown repeating a heading's words says less: `1 · Agents`, not `Workspace 1 · Agents`.
7. **Colours.** Only Tokyo Night's, in the view's `css`; gtkkit recolours it for the other themes.
   - Text classes: `dim`, `sub`, `accent`, `amber`, `green`, `red`, `bold`.
   - Pango markup needs `recolor("#…")`, cairo needs `rgbf("#…")`.
   - The layout is the same in both styles: the window in one colour, the content on one darker page with a line round it, cards
     in the window's colour, a grey fill for what's selected. A panel's own rules go in
     `config/themes/styles/modern/panels/<module>.css`; Terminal's are made from it (`themelib.squared`).
   - An explanation is a tooltip: `setting_row`'s sub and `uikit`'s notes become one by themselves; a state that must stay
     in sight is a `Stays("…")`.
8. **Keys.**
   - `hints = [(key, what), …]` with `("Esc", "close")` last; call `self.host.show_hints()` after changing them.
   - gtkkit closes the popup on Esc *before* `view.key()` is called, unless a text field has the keyboard.
     So Esc can't mean "back" in a sub-view: give it a Done button.
   - Letter keys act only when `not self.typing()`.
   - Enter on a ListBox row also fires `row-activated`: make the action idempotent.
9. **Threads.** GTK is main-thread only. Slow work (git, opening apps, docker) goes in a
   `threading.Thread(daemon=True)`; the UI changes from it go through `GLib.idle_add(fn, …)`.
   Nothing polls while unseen: `interval = 0` for a popup updated by events or by its own actions.
10. **Redrawing.** `clear(box)` then building again is fine, but a widget kept across redraws (a text field being
    typed in) still belongs to the old container: `w.get_parent().remove(w)` before appending it again, or it
    silently doesn't show. A button pressed while a field is being typed in keeps what was typed first.
11. **Status.** `self.say(text, "ok"|"bad", seconds)` for messages, `self.set_subtitle()` for progress.

## Check it without a window on the user's screen

Don't open the panel on the user's screen to look at it. Use the snapshot helper beside this file:

```bash
python3 .claude/skills/gtk-panel/snapshot.py <module> "<view expr>" out.png --size WxH \
    --setup 'm.somelib.save = lambda *a: None' --then 'view.selected = "x"; view.paint()'
```

- It draws the panel under `gtk4-broadwayd :7` and saves the window as PNG; then read the PNG.
- Use `--setup` to stub whatever saves, pulls, pushes or opens apps (it gets the module as `m`).
- Use `--then` to reach another state (it gets the view as `view`). `click("Label")` presses a button the way a
  click does: **press every button you add** and check that something happened. gtkkit's `button(text, fn)` calls
  `fn()` with no arguments. A `lambda _b: …` handler raises a TypeError on every click and does nothing, which
  left all of Setups' buttons dead.
- `--wait 2500` when a thread still has to read something (git, processes): the default 300 ms photographs it empty.
- Look at each state: empty, full, the longest text, a sub-view (picker), progress.
- Two at once: give the second `SNAPSHOT_DISPLAY=8`, or they disturb each other.
- `DOTFILES_THEME=crimson` in front checks another theme, `DOTFILES_STYLE=modern` the other style. Check both styles.
- `uipreview <module>` (`local/bin/uipreview`) shows it live in the browser, reloading a style's CSS on save.

Broadway has no compositor, so **the blurred backdrop and the window's transparency don't show** in a
snapshot (the background looks flat grey). Check those by reading instead:
- the view has no `backdrop = False`;
- the size rule exists;
- the id starts with `panels.`.

`pkill gtk4-broadwayd` when done.

## Keep it fast

These were measured on this PC (Intel graphics and a GT 1030; the reasons are in gtkkit.py's comments):

- no blur of its own: a popup has its still, blurred backdrop, and a second blur halved the frame rate;
- no transition in Terminal; in Modern only under `window.motion`, on small controls, 150 ms at most (a hover fade
  redrew about 15 frames); no loops, and the caret stays steady;
- no shadow on list rows, no rounded clipping (`overflow: hidden` with a radius) around a scrolling area.

`bench.py [module]` compares Modern with Terminal in real windows for about a minute: **ask the user first**.
Limits: opening at most 10 % slower, no more idle frames, frames made in under 16.7 ms while scrolling,
at most 5 MB more. Off-screen (Broadway) its numbers mean nothing: that isn't the graphics card.

## Then

- A key goes in `config/hypr/modules/binds.lua` with a `-- description` (Super + K lists it). A bar icon
  follows the `waybar` skill.
- Describe the panel in MANUAL.md: the panels table, plus its own section if it has keys.

## A Modern layout for a panel

The logic stays one copy; only `build()` branches on `MODERN = themelib.style() != themelib.TERMINAL`, and Terminal's
picture must stay the same (compare old and new with `snapshot.py`).

- A list beside a page: `framed = False` on the view and `uiframe.split(side, page)`: the list on the frame, the page on a card.
- Setting rows: `uikit.carded(page)` under `rule_heading`s, `uikit.grouped(page)` without headings (after every repaint).
- A page with nothing in it: `uikit.empty(glyph, title, text)`. An icon only Modern's button has: `icon=styled("\uf067")`.
- Never open `sessionendgui.py` to photograph it: it ends the session.

**Restructure, don't reskin.** A Modern page is built from the stage's parts in `uiframe.py`, after Overview:
`stage(lead, title, actions, *cards, after=[pill(…)])` (the head and the scrolling cards), `stats([...])` (number
tiles), `section(title, sub, child)` / `card` / `titled`, `table(columns, rows, on_open)` (columns that line up, a
click opening a row), `tiles(items, on_open)`, `pill`, `tile`. Their look is in the style's `gtk.css`, so a panel's
own CSS holds only what is its alone. Each panel is one of these shapes:

| Shape | Panels |
|---|---|
| Sidebar app: `Frame` or `split`, the list on the frame, a `stage` page | Projects, Docker, Databases, Files, Settings, System, Tokens, Storage, Ports, Updates, Connections, Workspaces, Setups, Sync, Downloads, LocalSend, agentmux settings, .env |
| Dashboard: `stats` then cards, each opening its app | Control Center |
| Dialog / picker: a search head, `uikit.item` rows, `uikit.actions` under them | launcher, clipboard, power, polkit, pickers, commit, notifications, the hub's popups |
| Viewer: the picture edge to edge, a floating toolbar, details in a card | image, video, documents, Mirror |
| Chat: the conversation on the stage, history on the frame, the composer a card | Ask, System agent, database Ask |

Check it with `snapshot.py … --filled` (a workspace app) `--style modern --theme onyx`, and Terminal with
`--style terminal` from the old and the new code: `magick compare -metric AE old.png new.png null:` must say 0.
