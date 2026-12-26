-- The VM has no graphics card (it is not given the PC one, for isolation): the CPU draws everything. On a scrolling
-- page the browser drew 36 frames a second with see-through windows (each mixed with the wallpaper), 59 with solid ones. So no
-- opacity, round corners, blur, shadows, animations or colour management. The rest of the look stays
hl.config({
    animations = { enabled = false },
    decoration = { rounding = 0, active_opacity = 1.0, inactive_opacity = 1.0, blur = { enabled = false }, shadow = { enabled = false } },
    cursor = { no_hardware_cursors = 1 },
    input = { sensitivity = 0, accel_profile = "flat" },   -- the pointer comes from the PC, already with its speed
    render = { direct_scanout = 0, cm_enabled = false, keep_unmodified_copy = 0 },
    misc = { vrr = 0 },
})
hl.window_rule({ match = { class = ".*" }, opacity = "1.0 override 1.0 override", opaque = true })
hl.monitor({ output = "", mode = "1366x768@60", position = "auto", scale = 1 })   -- it offers 75: more work, not smoother
