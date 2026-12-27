-- The isolated VM's F12 (system/vm, panels/vmwindow.py): its window out of sight at once, into the panels' dock.
-- Done in here, by Hyprland itself: the key is read here first, and nothing has to start, answer or draw for the
-- window to go. Its own program used to do it, and with the PC overloaded the key waited until that got its turn.
-- What can take longer comes after: the window's program sees it moved and freezes the VM, the dock shows its chip.

local CLASS = "isolated-vm"
local SHIELD = "\u{f0498}"   -- its icon in the dock, as in vmwindow.py
local DOCK = (os.getenv("XDG_RUNTIME_DIR") or "/tmp") .. "/panels-dock"   -- as in gtkkit.py

local function hide()
    local w = hl.get_active_window()
    if not w or w.class ~= CLASS then return end
    hl.dispatch(hl.dsp.window.move({ workspace = "special:panels", follow = false, window = "address:" .. w.address }))
    local f = io.open(DOCK .. "/" .. w.address, "w")   -- in memory, not on a drive; no folder before the first minimize: a plain icon
    if f then f:write(SHIELD); f:close() end
    hl.exec_cmd("LD_PRELOAD=/usr/lib/libgtk4-layer-shell.so GSK_RENDERER=cairo GDK_DISABLE=vulkan,gl " ..
        "python3 ~/.local/lib/panels/windock.py")   -- ends at once if it's up
end

-- dont_inhibit: with the pointer on the VM's screen every other key of this desktop is the VM's
local binds = {
    hl.bind("F12", hide, { dont_inhibit = true, description = "Isolated VM: minimize and pause it" }),
    hl.bind("CTRL + ALT + code:58", hide, { dont_inhibit = true, description = "Isolated VM: minimize and pause it" }),   -- M
}

-- only while the VM has the keyboard: anywhere else F12 is the app's (a browser's developer tools)
local function follow(w)
    local on = w ~= nil and w.class == CLASS
    for _, b in ipairs(binds) do b:set_enabled(on) end
end
hl.on("window.active", follow)
follow(hl.get_active_window())   -- a config reload with the VM in front
