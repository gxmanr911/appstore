"""Settings loader for esp-OS (Waveshare ESP32-S3-Touch-AMOLED-1.43C).

This file holds NO settings. Every setting lives in a JSON file:

  options.json - permanent hardware and app-location settings:
                 board name, display/touch pins, screen size, app locations,
                 and WiFi network settings.
  config.json  - settings the user can change:
                 rotation, brightness, touch flags, theme, layout, timing.
  css/         - folder with CSS color themes (for example hacker.css).
                 config.json theme.css picks the active file. Any color
                 set in it replaces the value in config.json.

This module only loads those files and exposes their values as attributes
(WIDTH, BRIGHTNESS, THEME, ...). The number of apps is NEVER configured
here: apps are discovered from the folders inside the app directory at
runtime (see launcher.py).
"""

import json
import os


def _load(path):
    with open(path, "r") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError(path + " must contain a JSON object")
    return data


def _section(data, key):
    value = data.get(key)
    if not isinstance(value, dict):
        raise ValueError("Missing JSON section: " + key)
    return value


def _bool(value):
    if isinstance(value, bool):
        return value
    if value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        low = value.strip().lower()
        if low in ("1", "true", "yes", "on"):
            return True
        if low in ("0", "false", "no", "off"):
            return False
    raise ValueError("Expected a boolean value, got: %r" % (value,))


def _rgb(value):
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("#"):
            text = text[1:]
        if len(text) == 6:
            return (int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16))
    elif isinstance(value, (list, tuple)) and len(value) == 3:
        return (int(value[0]), int(value[1]), int(value[2]))
    raise ValueError("Expected a color like #rrggbb, got: %r" % (value,))


_CSS_COLOR_KEYS = ("bg", "card", "card_pressed", "border", "text", "muted",
                   "accent", "accent_soft", "danger", "shadow", "white", "black")


CSS_DIR = "css"
DEFAULT_CSS = "hacker.css"


def _css_name(value):
    """Return a safe CSS file name."""
    name = str(value or "").strip().replace("\\", "/")
    if (not name or "/" in name or ".." in name or
            name.startswith(".")):
        return DEFAULT_CSS
    if not name.lower().endswith(".css"):
        name += ".css"
    return name


def _load_css_colors(path="css/hacker.css"):
    """Read optional home.css and return color overrides as RGB tuples."""
    try:
        with open(path, "r") as f:
            text = f.read()
    except Exception:
        return {}

    # Strip /* ... */ comments.
    while "/*" in text:
        a = text.find("/*")
        b = text.find("*/", a + 2)
        if b < 0:
            text = text[:a]
            break
        text = text[:a] + " " + text[b + 2:]

    # If a :root { ... } block is used, keep only text inside braces.
    if "{" in text and "}" in text:
        parts = []
        rest = text
        while "{" in rest and "}" in rest:
            a = rest.find("{")
            b = rest.find("}", a + 1)
            if b < 0:
                break
            parts.append(rest[a + 1:b])
            rest = rest[b + 1:]
        text = "\n".join(parts)

    out = {}
    for line in text.replace(";", "\n").splitlines():
        line = line.strip()
        if not line or ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip().lower().replace("--", "").replace("-", "_").replace(" ", "_")
        if key not in _CSS_COLOR_KEYS:
            continue
        try:
            out[key] = _rgb(value.strip())
        except Exception:
            pass
    return out


# ---------------------------------------------------------------------------
# options.json: permanent hardware and app-location settings
# ---------------------------------------------------------------------------
_opts = _load("options.json")

BOARD = str(_opts["board"])

_d = _section(_opts, "display")
WIDTH = int(_d["width"])
HEIGHT = int(_d["height"])
LCD_CS = int(_d["lcd_cs"])
LCD_SCK = int(_d["lcd_sck"])
LCD_D0 = int(_d["lcd_d0"])
LCD_D1 = int(_d["lcd_d1"])
LCD_D2 = int(_d["lcd_d2"])
LCD_D3 = int(_d["lcd_d3"])
LCD_RST = int(_d["lcd_rst"])
PANEL_TYPES = tuple(int(p) for p in _d["panel_types"])
SPI_BUS = int(_d["spi_bus"])
SPI_BAUDRATE = int(_d["spi_baudrate"])

_t = _section(_opts, "touch")
TOUCH_SDA = int(_t["sda"])
TOUCH_SCL = int(_t["scl"])
TOUCH_RST = int(_t["rst"])
TOUCH_INT = int(_t["int"])
TOUCH_ADDR = int(_t["addr"])
TOUCH_I2C_BUS = int(_t["i2c_bus"])
TOUCH_I2C_FREQ = int(_t["i2c_freq"])

_a = _section(_opts, "apps")
APP_DIRS = tuple(str(p) for p in _a["dirs"])
APP_MODULE = str(_a["module"])
APP_ICON = str(_a["icon"])

# ---------------------------------------------------------------------------
# config.json: user-changeable settings
# ---------------------------------------------------------------------------
_cfg = _load("config.json")

_d = _section(_cfg, "display")
DISPLAY_ROTATION = int(_d["rotation"])  # 0, 90, 180 or 270
ROTATION_MODE = str(_d["rotation_mode"])  # "software", "driver", or "none"
BRIGHTNESS = max(0, min(100, int(_d["brightness"])))  # 0..100 percent

_t = _section(_cfg, "touch")
ENABLE_TOUCH = _bool(_t["enabled"])
TOUCH_INVERT_X = _bool(_t["invert_x"])
TOUCH_INVERT_Y = _bool(_t["invert_y"])
TOUCH_POLL_MS = max(1, int(_t["poll_ms"]))

_w = _opts.get("wifi", {})
WIFI_ENABLED = _bool(_w.get("enabled", False))
WIFI_SSID = str(_w.get("ssid", ""))
WIFI_PASSWORD = str(_w.get("password", ""))
WIFI_HOSTNAME = str(_w.get("hostname", "esp-os"))
WIFI_TIMEOUT_MS = max(1000, int(_w.get("timeout_ms", 10000)))

_h = _opts.get("hotspot", {})
if not isinstance(_h, dict):
    _h = {}
WIFI_AP_ENABLED = _bool(_h.get("enabled", False))
WIFI_AP_SSID = str(_h.get("ssid", "ESP-OS-AP"))
WIFI_AP_PASSWORD = str(_h.get("password", "esp-os-1234"))

_b = _opts.get("bluetooth", {})
BLUETOOTH_ENABLED = _bool(_b.get("enabled", False))
BLUETOOTH_NAME = str(_b.get("name", "ESP-OS"))

_th = _section(_cfg, "theme")
THEME = {
    "bg": _rgb(_th["bg"]),
    "card": _rgb(_th["card"]),
    "card_pressed": _rgb(_th["card_pressed"]),
    "border": _rgb(_th["border"]),
    "text": _rgb(_th["text"]),
    "muted": _rgb(_th["muted"]),
    "accent": _rgb(_th["accent"]),
    "accent_soft": _rgb(_th["accent_soft"]),
    "danger": _rgb(_th["danger"]),
    "shadow": _rgb(_th["shadow"]),
    "white": _rgb(_th["white"]),
    "black": _rgb(_th["black"]),
    "card_radius": max(0, int(_th["card_radius"])),
    "icon_size": max(1, int(_th["icon_size"])),
    "title": str(_th["title"]),
    "hint": str(_th["hint"]),
    "show_icons": _bool(_th["show_icons"]),
}
CSS_NAME = _css_name(_th.get("css", DEFAULT_CSS))
_css_colors = _load_css_colors(CSS_DIR + "/" + CSS_NAME)
if not _css_colors and CSS_NAME != DEFAULT_CSS:
    CSS_NAME = DEFAULT_CSS
    _css_colors = _load_css_colors(CSS_DIR + "/" + CSS_NAME)
if not _css_colors:
    # Older boards kept the CSS file in the OS root.
    _css_colors = _load_css_colors("home.css")
for _k in _css_colors:
    THEME[_k] = _css_colors[_k]

SHOW_ICONS = THEME["show_icons"]
ICON_BIG_ENDIAN = _bool(_th["icon_big_endian"])

_lay = _section(_cfg, "layout")
SAFE_MARGIN = int(_lay["safe_margin"])
CAROUSEL_TOP = int(_lay["carousel_top"])
CAROUSEL_CARD_W = int(_lay["card_width"])
CAROUSEL_CARD_H = int(_lay["card_height"])
CAROUSEL_GAP = int(_lay["card_gap"])
CAROUSEL_PEEK = int(_lay["card_peek"])
MAX_NAME_CHARS = max(1, int(_lay["max_name_chars"]))

_tm = _section(_cfg, "timing")
APP_SPLASH_MS = max(0, int(_tm["splash_ms"]))
ERROR_MIN_MS = max(0, int(_tm["error_min_ms"]))
DIM_MS = max(3000, int(_tm.get("dim_ms", 30000)))
DIM_BRIGHTNESS = max(1, min(100, int(_tm.get("dim_brightness", 15))))


# Runtime state (changed by display.init, not user settings)
ROTATION_APPLIED = False
EFFECTIVE_ROTATION = 0

# Convenience aliases used by older code paths.
C_BG = THEME["bg"]
C_CARD = THEME["card"]
C_CARD_PRESS = THEME["card_pressed"]
C_BORDER = THEME["border"]
C_TEXT = THEME["text"]
C_MUTED = THEME["muted"]
C_ACCENT = THEME["accent"]
C_ACCENT_SOFT = THEME["accent_soft"]
C_DANGER = THEME["danger"]
C_SHADOW = THEME["shadow"]
C_WHITE = THEME["white"]
C_BLACK = THEME["black"]
