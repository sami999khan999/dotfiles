-- Auto-start config: the classic Omarchy stack (waybar, walker, swaync, swayosd, hypridle; awww draws the wallpaper)
-- if you dont use UWSM add your auto start programs here, otherwise use XDG autostart https://wiki.archlinux.org/title/XDG_Autostart

local launch = "uwsm app -- "

hl.on("hyprland.start", function ()
    hl.exec_cmd("dbus-update-activation-environment --systemd --all")
    hl.exec_cmd("xhost +SI:localuser:root")

    -- the packaged user service (Restart=on-failure): waybar comes back by itself if it crashes
    hl.exec_cmd("systemctl --user start waybar.service")
    hl.exec_cmd("systemctl --user start swaync.service")   -- notifications (its packaged service, like waybar's)
    hl.exec_cmd(launch .. "swayosd-server")
    hl.exec_cmd(launch .. "hypridle")
    -- elephant through its guard, which restarts it when the clipboard history freezes (local/bin/elephant-guard)
    hl.exec_cmd(launch .. "~/.local/bin/elephant-guard")
    hl.exec_cmd(launch .. "walker --gapplication-service")
    -- the next popup, started already, so one opens at once (local/bin/panel)
    hl.exec_cmd("~/.local/bin/panel --spare")
    -- the password prompt (polkitgui.py); hyprpolkitagent if it fails
    hl.exec_cmd("systemctl --user start polkit-agent.service")
    -- remembers each window as it closes, for Super + Z (closedlib.py)
    hl.exec_cmd("systemctl --user start closed-windows.service")
    hl.exec_cmd("~/.config/hypr/scripts/wallpaper.sh restore")
    hl.exec_cmd("~/.config/hypr/scripts/toggle.sh nightlight auto quiet") -- on now if inside its schedule (Settings)
    -- gsettings (theme, cursor, fonts, clock) back in line with the repo: a new PC, or a change synced from the other one
    hl.exec_cmd("python3 ~/.local/lib/panels/settingslib.py restore")
    -- the private project list (~/code/.projects) follows ~/code: record what changed, push it
    hl.exec_cmd("~/.local/bin/projects scan")
    -- token usage: what the agents' logs gained, this PC's pushed to that same repo, the other PCs' pulled
    -- (after the scan, so the two don't commit at once; at low priority: a first run reads every log)
    hl.exec_cmd("sh -c 'sleep 90; exec nice -n 19 ~/.local/bin/tokens sync --quiet'")
    -- the Control Center, on whichever workspace workspaces.conf gives it (10 by default: Super + Ctrl + 0)
    hl.exec_cmd("~/.local/bin/wsgroups launch " .. (workspaceOfClass("sami.controlcenter") or "10") .. " --background")
    -- what was open before the last Log out / Restart / Shutdown: a panel asks whether to open it again
    hl.exec_cmd("python3 ~/.local/lib/panels/sessionlib.py ask")
end)
