-- Window rules wiki https://wiki.hypr.land/Configuring/Basics/Window-Rules/

-- Generic floating position
hl.window_rule({ match = { float = true }, persistent_size = true })

-- Picture-in-Picture
hl.window_rule({
    match             = { title = "^([Pp]icture[-\\s]?[Ii]n[-\\s]?[Pp]icture)(.*)$" },
    float             = true,
    keep_aspect_ratio = true,
    size              = { "max(monitor_w, monitor_h)*0.25", "min(monitor_w, monitor_h)*0.25" },
    pin               = true,
})
-- YouTube Time Tracker's floating player (Alt+F in its popup): the window is
-- the video, so it floats like Picture-in-Picture, in the bottom-right corner.
-- Matched by class: Chrome gives the extension's windows "chrome-<extension id>-<profile>"
-- and only sets the page title after the window has opened, too late for a title rule.
-- (The id is this unpacked install's; it changes if the extension is loaded from another folder.)
hl.window_rule({
    match             = { class = "^(chrome-jaminlolpdogkliibdjbjlnbpkmboilh-.*)$" },
    float             = true,
    keep_aspect_ratio = true,
    size              = { "max(monitor_w, monitor_h)*0.25", "min(monitor_w, monitor_h)*0.25" },
    move              = { "monitor_w-window_w-24", "monitor_h-window_h-24" },
    pin               = true,
})

-- The isolated VM: black in screenshots, screen sharing and Mirror, so no program of this PC can take its picture
-- (no_anim: F12 takes it off the screen in one frame, no fade: vm.lua)
hl.window_rule({ match = { class = "^(isolated-vm)$" }, no_screen_share = true, no_anim = true })

-- Gaming
local gamingApps = "^(steam_app.*|gamescope)$"
local gamingWorkspace = "name:gaming"

hl.window_rule({ match = { content = "game" }, workspace = gamingWorkspace })
hl.window_rule({ match = { xdg_tag = "^(.*game.*)$" }, workspace = gamingWorkspace, fullscreen_state = 2, content = "game", sync_fullscreen = true })
hl.window_rule({ match = { class = gamingApps }, workspace = gamingWorkspace })
hl.window_rule({ match = { class = "^(steam)$", title = "^(Friends List)$" }, float = true })
hl.window_rule({ match = { class = "^(steam)$", title = "^(Launching\\.{3})$" }, float = true, center = true, workspace = gamingWorkspace })
hl.window_rule({
    match = {
        class         = gamingApps,
        title         = "^(.+)$",
        initial_title = "negative:^(.*\\\\home\\\\.*)$",
    },
    content          = "game",
    decorate         = false,
    fullscreen_state = 2,
    size             = { "monitor_w", "monitor_h" },
    sync_fullscreen  = true,
})
hl.window_rule({
    match = {
        class         = "^(steam_app.*)$",
        initial_title = "^$",
    },
    center           = true,
    float            = true,
    fullscreen       = false,
    fullscreen_state = 0,
    workspace        = gamingWorkspace,
})

-- Apps
hl.window_rule({ match = { class = "^(.*\\.exe)$", float = true }, monitor = PRIMARY_MONITOR, center = true, fullscreen_state = 0 })
hl.window_rule({ match = { class = "^(.*[Ll]auncher.*)$" }, float = true, monitor = PRIMARY_MONITOR })
hl.window_rule({ match = { class = "^(vesktop|discord)$" }, monitor = PRIMARY_MONITOR })
hl.window_rule({ match = { class = "^(.*[Cc]alc.*)$" }, float = true, size = { "max(monitor_w, monitor_h)*0.17", "min(monitor_w, monitor_h)*0.43" } })
hl.window_rule({ match = { class = "^(org\\.kde\\.keditfiletype)$" }, float = true })
hl.window_rule({ match = { class = "^(org\\.kde\\.ark)$" }, size = { "max(monitor_w, monitor_h)*0.40", "min(monitor_w, monitor_h)*0.40" } })
hl.window_rule({ match = { class = "^(.*swash)$", title = "^(Swash)$" }, min_size = { "max(monitor_w, monitor_h)*0.35", "min(monitor_w, monitor_h)*0.35" }, float = true })
hl.window_rule({ match = { class = "^(dev\\.)?(noctalia\\.Noctalia(\\.Settings)?)$" }, float = true, size = { "monitor_w*0.70", "monitor_h*0.70" } })

-- Opacity Overrides
local terminals = "^(kitty|ghostty|[Kk]onsole|Alacritty|gnome-terminal|xfce[0-9]?-terminal)$"

hl.window_rule({ match = { class = "^(firefox|zen)$" }, opacity = "1.0 override" })
hl.window_rule({ match = { class = terminals }, opacity = "1.0 override" }) -- Override opacity in favor of terminal settings for opacity. If your terminal doesn't support transparency, you can remove this rule.
hl.window_rule({ match = { class = "^(mpv|panels\\.videos|org.kde.haruna|.*plex.*|org\\.kde\\.gwenview|.*vlc.*)$" }, opacity = "1.0 override" })

-- Float Utility Windows
local floatApps = {
    { class = "^(kvantummanager|qt[56]ct|nwg-look)$" },
    { class = "^(org.pulseaudio.pavucontrol|blueman-manager|nm-applet|nm-connection-editor)$" },
    { title = "^(Winetricks.*|Protontricks.*)$" },
}
for _, m in ipairs(floatApps) do hl.window_rule({ match = m, float = true }) end

-- Float Common Modals
local modalMatches = {
    { title = "^(Open|Authentication Required|Add Folder to Workspace|Choose Files|Save As|Confirm to replace files|File Operation Progress)$" },
    { initial_title = "^(Open File)$" },
    { class = "^([Xx]dg-desktop-portal-gtk)$" },
    { title = "^(File Upload|Choose wallpaper|Library)(.*)$" },
    { class = "^(.*dialog.*)$" },
    { title = "^(.*dialog.*)$" },
    { class = "^(hyprland-share-picker)$"},
}
for _, m in ipairs(modalMatches) do hl.window_rule({ match = m, float = true }) end

-- Ignore maximize requests from all apps. You'll probably like this.
hl.window_rule({
    name  = "suppress-maximize-events",
    match = { class = ".*" },
    suppress_event = "maximize",
})

-- Fix some dragging issues with XWayland
hl.window_rule({
    name  = "fix-xwayland-drags",
    match = {
        class      = "^$",
        title      = "^$",
        xwayland   = true,
        float      = true,
        fullscreen = false,
        pin        = false,
    },
    no_focus = true,
})

-- Omarchy-style floating windows: TUIs, viewers, file dialogs
hl.window_rule({ match = { class = "^(TUI\\.float|imv|mpv|org\\.gnome\\.NautilusPreviewer|org\\.gnome\\.Evince|xdg-desktop-portal-gtk|codesync\\.folderpick|panels\\..*)$", title = "negative:^(panels-backdrop)$" }, tag = "+floating-window" })
hl.window_rule({ match = { title = "^(Open.*Files?|Open [Ff]older.*|Save.*Files?|Save.*As|Save|All Files|[Cc]hoose.*)$" }, tag = "+floating-window" })
hl.window_rule({ match = { tag = "floating-window" }, float = true, center = true, size = { 875, 600 } })
-- the code sync panel (waybar sync icon): two columns of details
hl.window_rule({ match = { tag = "floating-window", title = "^(syncpanel\\.py)$" }, size = { 1180, 640 } })
-- GUI panels (local/lib/panels, GTK): sized here, not by the app, so they open the same every time.
-- Each one's own size (its run()) must be the same as here: Hyprland shows a new window as the app made it and only
-- then resizes it, a visible jump. A share of the screen is (0.75, 0.82) there, rint(…) here: whole pixels in both.
-- A light pop-in: windowsIn's zoom from 87 % came on top of the panel's own start and made a click feel
-- ~1 s slow; none at all just blinked it in. From 92 % the zoom is small enough to be done at a glance,
-- and the fade (fadeIn, 173 ms) goes with the backdrop's
hl.window_rule({ match = { class = "^(panels\\..*)$", title = "negative:^(panels-backdrop)$" }, animation = "popin 92%" })
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.workspaces)$" }, size = { 940, 680 } })
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.system)$" }, size = { 980, 700 } })
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.audio)$" }, size = { 820, 630 } })
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.network)$" }, size = { 680, 620 } })
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.connections)$" }, size = { 900, 690 } })
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.launcher)$" }, size = { 640, 560 } })
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.bluetooth)$" }, size = { 760, 600 } })
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.notifications)$" }, size = { 490, 620 } })
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.power)$" }, size = { 640, 290 } })
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.polkit)$" }, size = { 560, 420 } })
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.mychrome)$" }, size = { 560, 380 } })
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.clip)$" }, size = { 1040, 600 } })
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.sessionend)$" }, size = { 620, 520 } })
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.setups)$" }, size = { 900, 560 } })
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.theme)$" }, size = { 1060, 480 } })
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.gallery)$" }, size = { 1040, 660 } })
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.overview)$" }, size = { 1200, 690 } })
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.shortcuts)$" }, size = { 760, 600 } })
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.backups)$" }, size = { 1000, 680 } })
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.codesync)$" }, size = { 1040, 640 } })
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.settings)$" }, size = { 1000, 680 } })
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.pair)$" }, size = { 680, 670 } })
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.mirror)$" }, size = { 760, 690 } })
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.lsend)$" }, size = { 1000, 690 } })
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.downloads)$" }, size = { 900, 580 } })
-- the phone's screen (mirror, scrcpy): floats at the phone's own shape, beside what you work on
hl.window_rule({ match = { class = "^(scrcpy)$" }, float = true, center = true })
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.agentmux)$" }, size = { 860, 620 } })
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.voice)$" }, size = { 900, 660 } })
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.mcp)$" }, size = { 940, 660 } })
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.browser)$" }, size = { 940, 660 } })
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.threads)$" }, size = { 1080, 700 } })
-- agentmux's pickers (agentpickgui.py): New thread (which agent), Open project (folder browser)
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.newthread)$" }, size = { 620, 440 } })
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.openproject)$" }, size = { 820, 600 } })
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.quitagentmux)$" }, size = { 560, 300 } })
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.agentqueue)$" }, size = { 620, 380 } })
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.agentrename)$" }, size = { 560, 200 } })
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.agentnote)$" }, size = { 560, 200 } })
-- a thread's details (threadgui.py, i on its row in Threads): it sets its own height as it opens, by what it shows
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.thread)$" }, size = { 520, 560 } })
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.agentswitch)$" }, size = { 620, 520 } })
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.agentaccounts)$" }, size = { 1040, 700 } })
-- agentmux's diff panel (agentdiffgui.py): the files and the selected one's diff side by side
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.agentdiff)$" }, size = { "rint(monitor_w*0.80)", "rint(monitor_h*0.86)" } })
-- Commit, from the Projects panel (commitgui.py): the message and the changed files
-- Commit (commitgui.py): the files and the selected one's diff side by side, so by the screen's size
-- Code (codegui.py): a file beside its project's folders
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.code)$" }, size = { "rint(monitor_w*0.90)", "rint(monitor_h*0.90)" } })
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.commit)$" }, size = { "rint(monitor_w*0.80)", "rint(monitor_h*0.86)" } })
-- Drawing (drawgui.py): a diagram or a web UI an agent wrote
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.drawing)$" }, size = { "rint(monitor_w*0.80)", "rint(monitor_h*0.86)" } })
-- Ask, from the Projects panel (askgui.py) and the Databases window (dbaskgui.py): large, by the screen's size
-- (1440×886 on 1920×1080, 1024×630 on 1366×768)
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.(ask|dbask))$" }, size = { "rint(monitor_w*0.75)", "rint(monitor_h*0.82)" } })
-- the System agent (sysagentgui.py): larger still, for long logs and config files (1536×929 on 1920×1080)
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.sysagent)$" }, size = { "rint(monitor_w*0.80)", "rint(monitor_h*0.86)" } })
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.ports)$" }, size = { 900, 640 } })
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.storage)$" }, size = { 900, 640 } })
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.updates)$" }, size = { 900, 640 } })
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.tokens)$" }, size = { 1120, 700 } })
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.env)$" }, size = { 1000, 640 } })
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.runsetup)$" }, size = { 820, 600 } })
-- a program in a terminal popup (termgui.py: the Docker panel's logs, shell, lazydocker)
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.term)$" }, size = { "rint(monitor_w*0.75)", "rint(monitor_h*0.82)" } })
-- the Open / Save dialogs (pickergui.py, the portal's file picker): Files' window, a little smaller than the screen
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.picker)$" }, size = { "rint(monitor_w*0.70)", "rint(monitor_h*0.78)" } })
-- the "Open with…" app chooser (openwithgui.py, the same service): a list of apps, not a page
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.picker)$", title = "^(Open with)$" }, size = { 560, 520 } })
-- the image viewer (imagegui.py): most of the screen, the picture is what matters
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.images)$" }, size = { "rint(monitor_w*0.80)", "rint(monitor_h*0.86)" } })
-- the video player (videogui.py): the same
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.videos)$" }, size = { "rint(monitor_w*0.80)", "rint(monitor_h*0.86)" } })
-- the PDF viewer (docgui.py): the same
hl.window_rule({ match = { tag = "floating-window", class = "^(panels\\.documents)$" }, size = { "rint(monitor_w*0.80)", "rint(monitor_h*0.86)" } })
-- the audio mixer (waybar volume click, Super + Ctrl + A): a few rows of streams, not a full page
hl.window_rule({ match = { tag = "floating-window", title = "^(wiremix)$" }, size = { 720, 300 } })

-- Slight transparency everywhere, except media. The same for unfocused windows: 0.9 made them look
-- dimmed (more of the dark blur behind showing through); Settings → Appearance sets the rest
hl.window_rule({ match = { class = ".*" }, opacity = "0.97 0.97" })
hl.window_rule({ match = { class = "^(zoom|vlc|mpv|imv|panels\\.images|panels\\.videos|panels\\.documents|org\\.kde\\.kdenlive|com\\.obsproject\\.Studio|steam_app.*|gamescope)$" }, opacity = "1 1" })
-- Our own windows: whole. Their glass is in their CSS (only the background's); a window's opacity is its menus' too, and
-- what lies behind an open menu showed through it
hl.window_rule({ match = { class = "^(agentmux\\.app|sami\\..*|panels\\..*)$" }, opacity = "1 1" })

-- The backdrop behind a GUI popup (gtkkit.py, System Settings → Appearance → Panels): a window over the
-- whole screen showing a still picture of it, blurred and darkened by GTK with the windows' blur settings
-- (Appearance → Blur); see-through and blurred by Hyprland only if that picture couldn't be taken. Focusable: with follow_mouse = 2 hovering doesn't take the focus, and
-- a click must land on it (it closes the popup). Not tagged floating-window (that one centres and
-- sizes the panels).
hl.window_rule({
    match       = { class = "^(panels\\..*)$", title = "^(panels-backdrop)$" },
    float       = true,
    size        = { "monitor_w", "monitor_h" },
    move        = { 0, 0 },
    border_size = 0,
    rounding    = 0,   -- the whole screen, whatever the style's corners are
    no_shadow   = true,
    animation   = "popin 100%",
    opacity     = "1.0 override 1.0 override",
})

-- Blur behind the bar and notifications (walker blurs its own box: a backdrop-filter in its style.css,
-- since Hyprland skips this rule for a GTK 4 surface that asks for blur itself)
hl.layer_rule({
  name = "omarchy-stack",
  match = { namespace = "^(waybar|swaync-notification-window|swayosd)$" },
  blur = true,
  ignore_alpha = 0.5,
})
hl.layer_rule({ name = "dock-noanim", match = { namespace = "^panels-dock$" }, no_anim = true })   -- it's dragged: at the mouse, not after it
hl.layer_rule({ name = "screenshot-noanim", match = { namespace = "^screenshot-(draw|pin)$" }, no_anim = true })   -- the frozen screen must look like the screen, and a pin is dragged
hl.layer_rule({ name = "walker-noanim", match = { namespace = "^walker$" }, no_anim = true })
-- the bar's tooltip cards (config/waybar/bartips): frosted like the bar, fading in and out
hl.layer_rule({
  name = "bartip",
  match = { namespace = "^bartip$" },
  blur = true,
  ignore_alpha = 0.5,
  animation = "fade",
})
