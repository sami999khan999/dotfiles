-- Hyprland in the isolated VM (system/vm): this desktop modules, less what needs tools the VM lacks
require("modules.animations")
require("modules.autostart")
require("modules.colors")
require("modules.decorations")
require("modules.variables")
require("modules.environment")
require("modules.inputs")
require("modules.binds")
require("modules.apps")
require("modules.codepair")   -- wsgroups and binds use its pair functions; no VS Code here, so no pairs
require("modules.wsgroups")
require("modules.wallblur")
require("modules.barhide")
require("modules.misc")
require("modules.monitors")
require("modules.windowrules")
require("modules.settings")
require("modules.vm")   -- last: lighter, as there is no graphics card
