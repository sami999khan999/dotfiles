-- The VM has no graphics card (it is not given the PC one, for isolation): the CPU draws everything, so no blur,
-- shadows or animations. The rest of the look stays
hl.config({
    animations = { enabled = false },
    decoration = { blur = { enabled = false }, shadow = { enabled = false } },
    cursor = { no_hardware_cursors = 1 },
    input = { sensitivity = 0, accel_profile = "flat" },   -- the pointer comes from the PC, already with its speed
    render = { direct_scanout = 0 },
    misc = { vrr = 0 },
})
