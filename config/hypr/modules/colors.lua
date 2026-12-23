-- Tokyo Night (Omarchy theme palette)

THEME_ACCENT     = "rgba(6b8fe0ff)"
THEME_BACKGROUND = "rgba(1a1b26ff)"
THEME_FOREGROUND = "rgba(a9b1d6ff)"
THEME_MUTED      = "rgba(565f89ff)"
THEME_MAGENTA    = "rgba(bb9af7ff)"
THEME_CYAN       = "rgba(0db9d7ff)"
THEME_BORDER     = "rgba(3b4261b3)" -- same as the waybar islands
THEME_BORDER_DIM = "rgba(3b4261b3)"

-- window corners in px: the style's (config/themes/styles/, `theme style`); Terminal's are square
STYLE_ROUNDING = 0

-- the colour theme (local/bin/theme): its values for the names above, which stay when it's missing
pcall(dofile, os.getenv("HOME") .. "/.config/themes/current/hypr.lua")
