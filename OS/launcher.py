"""App launcher for esp-OS.

Dynamic app discovery:
  - scans app folders from config.APP_DIRS
  - no hard-coded app names/count
  - folder name is shown with underscores replaced by spaces

UI:
  - carousel-style selector (not grid), inspired by the reference image
  - round-screen safe layout
  - theme/layout loaded from config.json, colors can be overridden in home.css
  - hardware settings loaded from options.json
"""

import gc
import json
import os
import sys
import time

import settings as config
import display

_DAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
_MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN",
           "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")


class GoHome(Exception):
    pass


def home():
    raise GoHome()


_input = None
_PALETTE = None


def _theme():
    return config.THEME


def _color(name, fallback=(255, 255, 255)):
    v = _theme().get(name, fallback)
    if isinstance(v, (tuple, list)) and len(v) == 3:
        return display.color(v)
    if isinstance(v, int):
        return v
    return display.color(fallback)


def _palette():
    global _PALETTE
    # Rebuild each draw in case theme changed, but cheap.
    _PALETTE = {
        "bg": _color("bg", (0, 0, 0)),
        "card": _color("card", (4, 8, 4)),
        "card_pressed": _color("card_pressed", (10, 26, 10)),
        "border": _color("border", (31, 122, 51)),
        "text": _color("text", (51, 255, 102)),
        "muted": _color("muted", (31, 170, 68)),
        "accent": _color("accent", (0, 255, 102)),
        "accent_soft": _color("accent_soft", (11, 61, 26)),
        "danger": _color("danger", (255, 51, 85)),
        "shadow": _color("shadow", (0, 0, 0)),
    }
    return _PALETTE


def _is_dir(path):
    try:
        return bool(os.stat(path)[0] & 0x4000)
    except Exception:
        return False


def list_apps():
    """Return (apps, directory). Apps come only from real folders."""
    for directory in config.APP_DIRS:
        try:
            names = os.listdir(directory)
        except OSError:
            continue
        apps = []
        for name in names:
            if name.startswith(".") or name.startswith("__"):
                continue
            path = directory.rstrip("/") + "/" + name
            if not _is_dir(path):
                continue
            apps.append({
                "folder": name,
                "name": name.replace("_", " "),
                "path": path,
                "icon": path + "/" + config.APP_ICON,
            })
        # Insertion sort (MicroPython-friendly).
        for i in range(1, len(apps)):
            item = apps[i]
            j = i - 1
            while j >= 0 and apps[j]["name"].lower() > item["name"].lower():
                apps[j + 1] = apps[j]
                j -= 1
            apps[j + 1] = item
        return apps, directory
    return [], None


def _wrap(text, limit):
    words = str(text).split()
    if not words:
        return [""]
    lines = []
    cur = ""
    for w in words:
        if not cur:
            cur = w
        elif len(cur) + 1 + len(w) <= limit:
            cur += " " + w
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    out = []
    for line in lines[:2]:
        if len(line) > limit:
            line = line[: limit - 3] + "..."
        out.append(line)
    return out


def _center_text(s, cx, y, rgb):
    s = str(s)
    display.text(s, max(0, cx - display.text_width(s) // 2), y, rgb)


_battery_adc = None


def _battery_percent():
    """Read battery percent (0..100) from GPIO4 through a 1:2 divider."""
    global _battery_adc
    try:
        if _battery_adc is None:
            from machine import Pin, ADC
            adc = ADC(Pin(4))
            try:
                adc.atten(ADC.ATTN_11DB)
            except Exception:
                pass
            _battery_adc = adc
        adc = _battery_adc
        if hasattr(adc, "read_uv"):
            uv = adc.read_uv()
        elif hasattr(adc, "read_u16"):
            uv = adc.read_u16() * 3300000 // 65535
        else:
            uv = adc.read() * 3300000 // 4095
        volts = (uv * 2.0) / 1000000.0
        pct = int((volts - 3.0) * 100.0 / 1.2)
        if pct < 0:
            pct = 0
        if pct > 100:
            pct = 100
        return pct
    except Exception:
        return None


def _wait_tap(timeout_ms=5000):
    if _input is None:
        time.sleep_ms(min(timeout_ms, 1200))
        return
    start = time.ticks_ms()
    prev = False
    while time.ticks_diff(time.ticks_ms(), start) < timeout_ms:
        p = _input.read()
        down = p is not None
        if down and not prev:
            while _input.read() is not None:
                time.sleep_ms(20)
            return
        prev = down
        time.sleep_ms(20)


def show_message(title, detail=""):
    p = _palette()
    print("[os]", title, detail)
    if display.ready():
        display.fill(p["bg"])
        w, h = 320, 150
        x = (config.WIDTH - w) // 2
        y = (config.HEIGHT - h) // 2
        display.rounded_rect(x + 3, y + 4, w, h, 20, p["shadow"])
        display.rounded_rect(x, y, w, h, 20, p["card"])
        display.outline_round(x, y, w, h, 20, p["danger"], 3)
        display.text(str(title)[:22], x + 18, y + 28, p["danger"])
        for i, line in enumerate(_wrap(detail, 24)):
            display.text(line, x + 18, y + 64 + i * 18, p["text"])
        display.text("tap to continue", x + 18, y + 118, p["muted"])
        display.refresh()
    time.sleep_ms(config.ERROR_MIN_MS)
    _wait_tap()


def _ble_find_hardware():
    for directory in config.APP_DIRS:
        path = directory.rstrip("/") + "/settings/hardware.py"
        try:
            f = open(path, "r")
            f.close()
            return path
        except Exception:
            pass
    return None


def _start_bluetooth():
    """Start one shared BLE helper for the launcher and all apps."""
    global _ble_bt
    try:
        import ble_bus
    except Exception as e:
        print("[bt] ble_bus missing:", e)
        return None
    if not getattr(config, "BLUETOOTH_ENABLED", False):
        print("[bt] disabled")
        return None
    bt = ble_bus.get_bt()
    if bt is not None and getattr(bt, "ble", None) is not None:
        _ble_bt = bt
        return bt
    path = _ble_find_hardware()
    if path is None:
        print("[bt] hardware.py not found")
        return None
    try:
        with open(path, "r") as f:
            source = f.read()
        ns = {"__name__": "ble_hw", "__file__": path}
        exec(source, ns)
        ble_bus.set_hw(ns)
        name = str(getattr(config, "BLUETOOTH_NAME", "ESP-OS") or "ESP-OS")
        bt = ns["Bluetooth"](name)
        if getattr(bt, "ble", None) is None:
            print("[bt] init failed")
            return None
        _ble_bt = bt
        ble_bus.set_bt(bt)
        print("[bt] ready:", name)
        return bt
    except Exception as e:
        print("[bt] start failed:", e)
        return None


_HW_THEME_DEFAULTS = {
    "bg": (0, 0, 0),
    "card": (4, 8, 4),
    "card_pressed": (10, 26, 10),
    "border": (31, 122, 51),
    "text": (51, 255, 102),
    "muted": (31, 170, 68),
    "accent": (0, 255, 102),
    "accent_soft": (11, 61, 26),
    "danger": (255, 51, 85),
    "shadow": (0, 0, 0),
    "white": (217, 255, 230),
    "black": (0, 0, 0),
}


def _hw_rgb(value, default):
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("#"):
            text = text[1:]
        if len(text) == 6:
            try:
                return (int(text[0:2], 16), int(text[2:4], 16),
                        int(text[4:6], 16))
            except Exception:
                return default
        return default
    if isinstance(value, (tuple, list)) and len(value) == 3:
        return (int(value[0]), int(value[1]), int(value[2]))
    return default


def _ensure_hw_helpers(hw_mod):
    """Add palette() and mix() to an older hardware.py module."""
    if hasattr(hw_mod, "palette") and hasattr(hw_mod, "mix"):
        return

    def palette():
        cfg = getattr(hw_mod, "config", None)
        theme = getattr(cfg, "THEME", None)
        if not isinstance(theme, dict):
            theme = {}
        out = {}
        for key in _HW_THEME_DEFAULTS:
            out[key] = _hw_rgb(theme.get(key), _HW_THEME_DEFAULTS[key])
        return out

    def mix(c1, c2, amount):
        try:
            amount = float(amount)
        except Exception:
            amount = 0.5
        if amount < 0.0:
            amount = 0.0
        if amount > 1.0:
            amount = 1.0
        return (
            int(c1[0] + (c2[0] - c1[0]) * amount + 0.5),
            int(c1[1] + (c2[1] - c1[1]) * amount + 0.5),
            int(c1[2] + (c2[2] - c1[2]) * amount + 0.5),
        )

    if not hasattr(hw_mod, "palette"):
        hw_mod.palette = palette
    if not hasattr(hw_mod, "mix"):
        hw_mod.mix = mix


def _find_app(apps, text):
    want = str(text or "").strip().lower()
    if not want:
        return None
    norm = want.replace("_", " ").replace("-", " ").strip()
    folder_want = want.replace(" ", "_")
    for app in apps:
        if app["folder"].lower() == want or app["folder"].lower() == folder_want:
            return app
        if app["name"].lower() == norm:
            return app
    for app in apps:
        if (app["folder"].lower().startswith(folder_want) or
                app["name"].lower().startswith(norm)):
            return app
    return None


def _ble_clear_app():
    try:
        import ble_bus
        bt = ble_bus.get_bt()
        if bt is not None and getattr(bt, "ble", None) is not None:
            bt.clear_app_controls()
            bt.refresh_controls()
    except Exception as e:
        print("[bt] clear app controls failed:", e)


def _ble_home_controls(apps):
    try:
        import ble_bus
        bt = ble_bus.get_bt()
        if bt is None or getattr(bt, "ble", None) is None:
            return
        bt.clear_app_controls()
        default = "settings"
        for app in apps:
            if app["folder"].lower() == "blackjack":
                default = app["folder"]
                break
        else:
            if apps:
                default = apps[0]["folder"]
        bt.add_control("app", "text", label="App", value=default, max_bytes=24)
        bt.add_control("open", "button", label="Open App", value=0)
        bt.add_control("home", "button", label="Home", value=0)
        bt.add_control("status", "status", value="Apps: %d" % len(apps))
        bt.refresh_controls()
    except Exception as e:
        print("[bt] home controls failed:", e)


def _ble_poll_home(apps):
    pending = None
    try:
        import ble_bus
        bt = ble_bus.get_bt()
        while True:
            ev = ble_bus.poll_event()
            if ev is None:
                break
            key, _value = ev
            if bt is None or key != "open":
                continue
            app = _find_app(apps, bt.get_control_text("app"))
            if app is not None:
                pending = app
    except Exception as e:
        print("[bt] poll failed:", e)
    return pending


def run_app(app):
    src_path = app["path"] + "/" + config.APP_MODULE
    try:
        with open(src_path, "r") as f:
            source = f.read()
    except OSError as e:
        show_message("Cannot open app.py", str(e))
        return

    screen = display.init()
    ns = {
        "__name__": "esp_os_app",
        "__file__": src_path,
        "screen": screen,
        "display": display,
        "home": home,
    }
    old_path = list(sys.path)
    try:
        if app["path"] not in sys.path:
            sys.path.insert(0, app["path"])
        # Load this app folder's hardware.py fresh. An older copy may miss
        # palette() or mix(); add them here so the app still opens.
        sys.modules.pop("hardware", None)
        try:
            hw_mod = __import__("hardware")
            _ensure_hw_helpers(hw_mod)
        except Exception as e:
            print("[os] hardware preload failed:", e)
        exec(source, ns)
        main_fn = ns.get("main")
        if not callable(main_fn):
            show_message("No main() found", app["name"])
            return
        _splash(app)
        _ble_clear_app()
        print("[os] launching:", app["folder"])
        main_fn()
        print("[os] app returned:", app["folder"])
    except GoHome:
        print("[os] app requested home:", app["folder"])
    except KeyboardInterrupt:
        print("[os] app interrupted:", app["folder"])
    except Exception as e:
        print("[os] app crashed (%s): %s" % (app["folder"], e))
        try:
            sys.print_exception(e)
        except Exception:
            pass
        show_message("App error", "%s: %s" % (app["name"], str(e)[:34]))
    finally:
        while len(sys.path) > len(old_path):
            sys.path.pop()
        sys.modules.pop("app", None)
        sys.modules.pop("hardware", None)
        ns = None
        gc.collect()
        _ble_home_controls(list_apps()[0])


def _splash(app):
    p = _palette()
    if not display.ready():
        return
    display.fill(p["bg"])
    x, y, w, h = 62, 170, 342, 126
    display.rounded_rect(x + 3, y + 4, w, h, 22, p["shadow"])
    display.rounded_rect(x, y, w, h, 22, p["card"])
    display.outline_round(x, y, w, h, 22, p["accent"], 3)
    _center_text(app["name"][:22], config.WIDTH // 2, y + 30, p["accent"])
    _center_text("Starting...", config.WIDTH // 2, y + 74, p["muted"])
    display.refresh()
    time.sleep_ms(config.APP_SPLASH_MS)
    gc.collect()


def _draw_loading_screen(title, detail, progress, total):
    """Simple loading screen with progress bar."""
    p = _palette()
    title = str(title)
    detail = str(detail)
    total = max(1, int(total))
    progress = max(0, min(int(progress), total))

    if not display.ready():
        print("[os] %s (%d/%d) %s" % (title, progress, total, detail))
        return

    display.fill(p["bg"])
    safe = int(getattr(config, "SAFE_MARGIN", 58))
    card_w = min(340, config.WIDTH - safe * 2)
    card_h = 170
    x = (config.WIDTH - card_w) // 2
    y = (config.HEIGHT - card_h) // 2
    x -= (x % 2); y -= (y % 2); card_w -= (card_w % 2); card_h -= (card_h % 2)

    # card
    display.fill_rect(x, y, card_w, card_h, p["card"])
    bw = 2
    display.fill_rect(x, y, card_w, bw, p["border"])
    display.fill_rect(x, y + card_h - bw, card_w, bw, p["border"])
    display.fill_rect(x, y, bw, card_h, p["border"])
    display.fill_rect(x + card_w - bw, y, bw, card_h, p["border"])

    _center_text(title[:24], config.WIDTH // 2, y + 24, p["accent"])
    _center_text(detail[:30], config.WIDTH // 2, y + 58, p["muted"])

    # progress bar
    bar_x = x + 28
    bar_y = y + 96
    bar_w = card_w - 56
    bar_h = 18
    bar_x -= (bar_x % 2); bar_y -= (bar_y % 2); bar_w -= (bar_w % 2); bar_h -= (bar_h % 2)
    display.fill_rect(bar_x, bar_y, bar_w, bar_h, p["accent_soft"])
    fill_w = int((bar_w * progress) / total)
    fill_w -= (fill_w % 2)
    if fill_w > 0:
        display.fill_rect(bar_x, bar_y, fill_w, bar_h, p["accent"])
    # border
    display.fill_rect(bar_x, bar_y, bar_w, 2, p["border"])
    display.fill_rect(bar_x, bar_y + bar_h - 2, bar_w, 2, p["border"])
    display.fill_rect(bar_x, bar_y, 2, bar_h, p["border"])
    display.fill_rect(bar_x + bar_w - 2, bar_y, 2, bar_h, p["border"])

    pct = "%d%%" % int((progress * 100) / total)
    _center_text(pct + ("  (%d/%d)" % (progress, total)), config.WIDTH // 2, y + 126, p["text"])
    display.refresh()


class Launcher:
    def __init__(self, touch_device=None):
        global _input
        _input = touch_device
        self.input = touch_device
        self.apps, self.app_dir = list_apps()
        self.scroll_px = 0
        self.scroll_at_down = 0
        self.moved = False
        self.velocity = 0.0
        self.momentum = 0.0
        self.last_drag_point = None
        self.last_drag_ms = 0
        self.last_fling_ms = 0
        self.prev_down = False
        self.boot = None
        self.boot_was_down = False
        self.pending_app = None
        self.press_target = None
        self.last_point = None
        self.down_point = None
        self.targets = []
        self.last_minute = -1
        self.last_battery_ms = time.ticks_ms()
        self.last_input_ms = time.ticks_ms()
        self.dimmed = False
        try:
            self.normal_brightness = display.brightness_percent()
        except Exception:
            self.normal_brightness = 100
        print("[os] app directory:", self.app_dir)
        print("[os] found %d app(s): %s" % (len(self.apps), ", ".join(a["name"] for a in self.apps)))

    def preload(self):
        """No icons, so the full list is ready at once. No loading screen."""
        print("[os] preload: %d app(s) ready" % len(self.apps))
        gc.collect()

    def reload_apps(self):
        """Rescan app folders so new or removed apps show on home."""
        self.apps, self.app_dir = list_apps()
        self._clamp_scroll()
        print("[os] reload: %d app(s)" % len(self.apps))
        return self.apps

    def _list_geometry(self):
        safe = int(getattr(config, "SAFE_MARGIN", 58))
        top = int(getattr(config, "CAROUSEL_TOP", 132))
        row_w = int(getattr(config, "CAROUSEL_CARD_W", 350))
        row_h = int(getattr(config, "CAROUSEL_CARD_H", 52))
        gap = int(getattr(config, "CAROUSEL_GAP", 10))
        bottom = config.HEIGHT - safe - 24
        if row_h < 30:
            row_h = 30
        if gap < 0:
            gap = 0
        visible = (bottom - top + gap) // (row_h + gap)
        if visible < 1:
            visible = 1
        return safe, top, row_w, row_h, gap, visible

    def _visible_rows(self):
        return self._list_geometry()[5]

    def _max_scroll_px(self):
        safe, top, row_w, row_h, gap, visible = self._list_geometry()
        step = row_h + gap
        extra = len(self.apps) - visible
        if extra < 0:
            extra = 0
        return extra * step

    def _clamp_scroll(self):
        max_px = self._max_scroll_px()
        if self.scroll_px < 0:
            self.scroll_px = 0
        if self.scroll_px > max_px:
            self.scroll_px = max_px

    def update_momentum(self, now_ms):
        """Continue a flick scroll after the finger lifts. True if moved."""
        if self.momentum == 0.0:
            return False
        dt = time.ticks_diff(now_ms, self.last_fling_ms)
        if dt < 0:
            dt = 0
        self.last_fling_ms = now_ms
        if dt > 100:
            dt = 100
        before = self.scroll_px
        self.scroll_px += int(self.momentum * dt)
        # Slow down over time, like a scroll wheel that keeps turning.
        self.momentum *= (0.96 ** (dt / 20.0))
        if abs(self.momentum) < 0.02:
            self.momentum = 0.0
        self._clamp_scroll()
        if self.scroll_px == before:
            self.momentum = 0.0
            return False
        return True

    def _layout(self):
        self._clamp_scroll()
        targets = []
        safe, top, row_w, row_h, gap, visible = self._list_geometry()
        n = len(self.apps)
        if n == 0:
            return targets

        x = (config.WIDTH - row_w) // 2
        x -= (x % 2)
        row_w -= (row_w % 2)
        row_h -= (row_h % 2)
        top -= (top % 2)
        step = row_h + gap
        bottom = config.HEIGHT - safe - 24
        scroll = self.scroll_px // step
        off = self.scroll_px % step
        # Extra row only while the list is in a partial-scroll position.
        limit = visible + (1 if off > 0 else 0)
        for slot in range(limit):
            idx = scroll + slot
            if idx >= n:
                break
            y0 = top + slot * step - off
            y1 = y0 + row_h
            cy0 = y0 if y0 > top else top
            cy1 = y1 if y1 < bottom else bottom
            if cy1 - cy0 < 4:
                continue
            targets.append({
                "kind": "row",
                "index": idx,
                "app": self.apps[idx],
                "x": x, "y": cy0, "w": row_w, "h": cy1 - cy0,
                "clip_top": y0 < top,
                "clip_bottom": y1 > bottom,
            })
        return targets

    def _draw_status(self, p):
        safe = int(getattr(config, "SAFE_MARGIN", 58))
        try:
            now = time.localtime()
            clock = "%02d:%02d" % (now[3], now[4])
            self.last_minute = now[3] * 60 + now[4]
        except Exception:
            clock = "--:--"
        _center_text(clock, config.WIDTH // 2, 28, p["text"])
        pct = _battery_percent()
        if pct is not None:
            bat = "%d%%" % pct
            right = config.WIDTH - 136
            display.text(bat, right - display.text_width(bat), 28, p["muted"])
        # subtle top line
        display.fill_rect(safe + 10, 54, config.WIDTH - (safe + 10) * 2, 2, p["accent_soft"])

    def _draw_row(self, t, p):
        x, y, w, h = t["x"], t["y"], t["w"], t["h"]
        # Clip to screen and keep even geometry for this panel driver.
        if x < 0:
            w += x
            x = 0
        if y < 0:
            h += y
            y = 0
        if x + w > config.WIDTH:
            w = config.WIDTH - x
        if y + h > config.HEIGHT:
            h = config.HEIGHT - y
        x -= (x % 2); y -= (y % 2); w -= (w % 2); h -= (h % 2)
        if w < 60 or h < 24:
            return

        bw = 2
        display.fill_rect(x, y, w, h, p["card"])
        # Do not draw a border on an edge cut off by the list window.
        if not t.get("clip_top"):
            display.fill_rect(x, y, w, bw, p["border"])
        if not t.get("clip_bottom"):
            display.fill_rect(x, y + h - bw, w, bw, p["border"])
        display.fill_rect(x, y, bw, h, p["border"])
        display.fill_rect(x + w - bw, y, bw, h, p["border"])
        # Bright left bar: terminal cursor look.
        display.fill_rect(x + bw, y + bw, 6, h - bw * 2, p["accent"])

        # Hide text on rows that are mostly scrolled out of the list area.
        if h >= 40:
            scale = 3 if h >= 70 else 2
            ty = y + (h - 7 * scale) // 2
            idy = y + (h - 14) // 2
            idx_text = "[%02d]" % (t["index"] + 1)
            display.text(idx_text, x + 20, idy, p["muted"])

            name = t["app"]["name"]
            limit = int(getattr(config, "MAX_NAME_CHARS", 18))
            if len(name) > limit:
                name = name[:limit - 2] + ".."
            display.text(name, x + 82, ty, p["text"], scale=scale)
            display.text(">", x + w - 28, ty, p["accent"], scale=scale)

    def _draw_footer(self, p, visible):
        n = len(self.apps)
        if n <= visible:
            return
        safe, top, row_w, row_h, gap, _v = self._list_geometry()
        step = row_h + gap
        scroll = self.scroll_px // step
        first = scroll + 1
        last = scroll + visible
        if last > n:
            last = n
        txt = "ROWS %d-%d OF %d" % (first, last, n)
        tw = display.text_width(txt)
        display.text(txt, (config.WIDTH - tw) // 2, config.HEIGHT - 76, p["muted"])

    def draw(self):
        p = _palette()
        self.targets = self._layout()
        print("[os] draw: apps=%d scroll=%dpx targets=%d" % (len(self.apps), self.scroll_px, len(self.targets)))
        display.fill(p["bg"])
        self._draw_status(p)

        safe = int(getattr(config, "SAFE_MARGIN", 58))
        title = str(_theme().get("title", "ESP-OS // APPS"))
        hint = str(_theme().get("hint", "TAP TO RUN"))
        display.text(title, safe + 8, 72, p["accent"])
        hw = display.text_width(hint)
        display.text(hint, config.WIDTH - safe - hw - 8, 72, p["muted"])
        display.fill_rect(safe + 10, 104, config.WIDTH - (safe + 10) * 2, 2, p["accent_soft"])

        if not self.apps:
            _center_text("NO APPS FOUND", config.WIDTH // 2, 220, p["text"])
            _center_text("PUT FOLDERS IN /APPS", config.WIDTH // 2, 246, p["muted"])
        else:
            for t in self.targets:
                self._draw_row(t, p)
            self._draw_footer(p, len(self.targets))

        display.refresh()

    def _hit(self, point):
        if point is None:
            return None
        px, py = point
        for t in self.targets:
            if t["x"] <= px < t["x"] + t["w"] and t["y"] <= py < t["y"] + t["h"]:
                return t
        # Tap in a gap or edge: pick the nearest visible row.
        if self.targets:
            span_top = self.targets[0]["y"]
            span_bottom = self.targets[-1]["y"] + self.targets[-1]["h"]
            if span_top <= py < span_bottom:
                best = None
                best_d = 9999
                for t in self.targets:
                    if t["x"] <= px < t["x"] + t["w"]:
                        cy = t["y"] + t["h"] // 2
                        d = abs(py - cy)
                        if d < best_d:
                            best_d = d
                            best = t
                if best is not None:
                    return best
        # Fallback for a 180-degree touch/display offset.
        fx = config.WIDTH - 1 - px
        fy = config.HEIGHT - 1 - py
        for t in self.targets:
            if t["x"] <= fx < t["x"] + t["w"] and t["y"] <= fy < t["y"] + t["h"]:
                return t
        return None

    @staticmethod
    def _same(a, b):
        if a is None or b is None:
            return False
        if a.get("kind") != b.get("kind"):
            return False
        if a.get("kind") == "row":
            return a.get("index") == b.get("index")
        return True

    def poll(self):
        point = self.input.read() if self.input is not None else None
        down = point is not None
        action = None
        now_ms = time.ticks_ms()
        if down:
            if not self.prev_down:
                # Finger touched down: stop any coasting and remember the row.
                self.down_point = point
                self.last_point = point
                self.last_drag_point = point
                self.last_drag_ms = now_ms
                self.press_target = self._hit(point)
                print("[os] touch down", point, "row",
                      self.press_target.get("index") if self.press_target else None)
                self.moved = False
                self.velocity = 0.0
                self.momentum = 0.0
                self.scroll_at_down = self.scroll_px
            elif self.down_point is not None:
                # Finger is held down: scroll with the finger in real time.
                dx_total = point[0] - self.down_point[0]
                dy_total = point[1] - self.down_point[1]
                if (not self.moved) and (abs(dx_total) > 36 or abs(dy_total) > 36):
                    # Finger passed the tap slop: start a scroll from here.
                    self.moved = True
                    print("[os] drag start", self.down_point, "->", point)
                    self.down_point = point
                    self.scroll_at_down = self.scroll_px
                    self.last_drag_point = point
                    self.last_drag_ms = now_ms
                    dx_total = 0
                    dy_total = 0
                if self.moved:
                    # Measure finger speed for flick scrolling after release.
                    if self.last_drag_point is not None:
                        dt = time.ticks_diff(now_ms, self.last_drag_ms)
                        if dt >= 8:
                            inst = -(point[1] - self.last_drag_point[1]) / dt
                            self.velocity = self.velocity * 0.6 + inst * 0.4
                            self.last_drag_point = point
                            self.last_drag_ms = now_ms
                    before = self.scroll_px
                    self.scroll_px = self.scroll_at_down - dy_total
                    self._clamp_scroll()
                    if self.scroll_px != before:
                        action = {"kind": "scroll"}
                self.last_point = point
        elif self.prev_down:
            # Finger lifted: keep coasting on a fast flick, otherwise stop.
            if self.moved:
                # Stop as soon as the finger lifts. No coasting.
                print("[os] touch up", self.last_point, "after drag scroll=", self.scroll_px)
                self.momentum = 0.0
            else:
                # A tap opens the row that was pressed, even if the finger
                # drifted a little before lifting.
                released = self._hit(self.last_point)
                if self.press_target is not None:
                    action = self.press_target
                    print("[os] tap row", action.get("index"))
                else:
                    print("[os] tap missed", self.last_point, "hit",
                          released.get("index") if released else None)
            self.press_target = None
            self.down_point = None
            self.last_point = None
            self.last_drag_point = None
            self.moved = False
        self.prev_down = down
        return action

    def _console_loop(self):
        print("[os] Console launcher:")
        while True:
            for i, app in enumerate(self.apps):
                print("  [%d] %s" % (i + 1, app["name"]))
            if not self.apps:
                print("  (no app folders found)")
            try:
                choice = input("Select app number (q to quit): ").strip()
            except Exception:
                break
            if choice.lower() == "q":
                break
            try:
                idx = int(choice) - 1
                if 0 <= idx < len(self.apps):
                    run_app(self.apps[idx])
                else:
                    print("[os] invalid selection")
            except ValueError:
                print("[os] enter a number")

    def draw_idle(self):
        """Dimmed idle screen: black background with a large clock."""
        p = _palette()
        # Pure black RGB565 (0) so all other AMOLED pixels stay off.
        display.fill(0)
        clock = "--:--"
        date = "NO CLOCK"
        try:
            now = time.localtime()
            if len(now) >= 7:
                hh = int(now[3])
                mm = int(now[4])
                self.last_minute = hh * 60 + mm
                h12 = hh % 12
                if h12 == 0:
                    h12 = 12
                clock = "%d:%02d" % (h12, mm)
                wd = int(now[6]) % 7
                date = "%s %02d %s" % (
                    _DAYS[wd], int(now[2]), _MONTHS[(int(now[1]) - 1) % 12])
            else:
                self.last_minute = -1
        except Exception:
            self.last_minute = -1
        tw = display.text_width(clock, 8)
        display.text(clock, max(0, (config.WIDTH - tw) // 2), 158,
                     p["accent"], scale=8)
        dw = display.text_width(date, 3)
        display.text(date, max(0, (config.WIDTH - dw) // 2), 288,
                     p["text"], scale=3)
        hint = "TAP TO WAKE"
        hw = display.text_width(hint, 2)
        display.text(hint, max(0, (config.WIDTH - hw) // 2), 376,
                     p["muted"], scale=2)
        display.refresh()

    def enter_dim(self):
        self.dimmed = True
        self.press_target = None
        self.down_point = None
        self.last_point = None
        self.last_drag_point = None
        self.moved = False
        self.prev_down = False
        try:
            self.normal_brightness = display.brightness_percent()
            display.set_brightness(
                max(1, min(100, int(getattr(config, "DIM_BRIGHTNESS", 15)))))
        except Exception as e:
            print("[os] dim failed:", e)
        print("[os] idle dim")
        try:
            self.draw_idle()
        except Exception as e:
            print("[os] idle draw failed:", e)
            self.dimmed = False
            try:
                display.set_brightness(self.normal_brightness)
            except Exception:
                pass
            self.draw()

    def wake_from_dim(self):
        if not self.dimmed:
            return
        self.dimmed = False
        self.press_target = None
        self.down_point = None
        self.last_point = None
        self.last_drag_point = None
        self.moved = False
        self.last_input_ms = time.ticks_ms()
        try:
            display.set_brightness(self.normal_brightness)
        except Exception as e:
            print("[os] brightness restore failed:", e)
        print("[os] wake from idle")
        self.draw()

    def run(self):
        if not display.ready():
            self._console_loop()
            return
        self.draw()
        if self.input is None:
            print("[os] Touch unavailable; use serial launcher below")
            self._console_loop()
            return
        nav_lock_until = 0
        while True:
            try:
                found_board = False
                try:
                    import ble_bus
                    bt_now = ble_bus.get_bt()
                    if bt_now is not None:
                        bt_now.ensure_advertise()
                    found_board = _uart_poll(bt_now)
                except Exception:
                    pass
                if found_board:
                    if self.dimmed:
                        self.wake_from_dim()
                    else:
                        self.draw()
                self.pending_app = _ble_poll_home(self.apps)
                action = self.poll()
                now_ms = time.ticks_ms()
                boot_edge = False
                if self.boot is not None:
                    try:
                        down = (self.boot.value() == 0)
                    except Exception:
                        down = False
                    boot_edge = down and not self.boot_was_down
                    self.boot_was_down = down
                active = bool(self.prev_down or action is not None or
                              self.pending_app is not None or boot_edge)
                if self.dimmed:
                    if active:
                        self.wake_from_dim()
                        if self.pending_app is None:
                            action = None
                    else:
                        now_t = getattr(time, "localtime", lambda: ())()
                        minute = (now_t[3] * 60 + now_t[4]
                                  if len(now_t) >= 5 else -1)
                        if minute >= 0 and minute != self.last_minute:
                            self.draw_idle()
                    if self.dimmed:
                        time.sleep_ms(config.TOUCH_POLL_MS)
                        continue
                elif active:
                    self.last_input_ms = now_ms
                elif (not self.prev_down and self.momentum == 0.0 and
                      time.ticks_diff(now_ms, self.last_input_ms) >=
                      int(getattr(config, "DIM_MS", 30000))):
                    self.enter_dim()
                    time.sleep_ms(config.TOUCH_POLL_MS)
                    continue
                if boot_edge:
                    # BOOT on home: jump back to the top of the app list.
                    self.scroll_px = 0
                    self.momentum = 0.0
                    self.last_input_ms = now_ms
                    action = None
                    self.draw()
                if (action is not None and action.get("kind") != "scroll"
                        and time.ticks_diff(now_ms, nav_lock_until) < 0):
                    # ignore tap actions during debounce; scrolling stays live
                    action = None
                if action is not None:
                    kind = action.get("kind")
                    print("[os] action:", kind, "scroll=", self.scroll_px)
                    if kind == "row":
                        self.momentum = 0.0
                        run_app(action["app"])
                        self.reload_apps()
                        self.prev_down = False
                        self.press_target = None
                        self.last_point = None
                        self.down_point = None
                        self.last_drag_point = None
                        self.last_input_ms = time.ticks_ms()
                        try:
                            self.normal_brightness = display.brightness_percent()
                        except Exception:
                            pass
                        self.draw()
                        nav_lock_until = time.ticks_ms() + 250
                    elif kind == "scroll":
                        self.draw()
                elif not self.prev_down and self.momentum != 0.0:
                    # Coast to a stop after a fast flick.
                    if self.update_momentum(now_ms):
                        self.draw()
                if self.pending_app is None:
                    try:
                        import ble_bus
                        wanted = ble_bus.take_open()
                        if wanted:
                            self.pending_app = _find_app(self.apps, wanted)
                    except Exception:
                        pass
                if self.pending_app is not None:
                    app = self.pending_app
                    self.pending_app = None
                    self.momentum = 0.0
                    run_app(app)
                    self.reload_apps()
                    self.prev_down = False
                    self.press_target = None
                    self.last_point = None
                    self.down_point = None
                    self.last_drag_point = None
                    self.last_input_ms = time.ticks_ms()
                    try:
                        self.normal_brightness = display.brightness_percent()
                    except Exception:
                        pass
                    self.draw()
                    nav_lock_until = time.ticks_ms() + 250
                if self.last_minute >= 0:
                    now = getattr(time, "localtime", lambda: ())()
                    minute = now[3] * 60 + now[4] if len(now) >= 5 else -1
                    if minute >= 0 and minute != self.last_minute:
                        self.draw()
                if time.ticks_diff(now_ms, self.last_battery_ms) >= 30000:
                    self.last_battery_ms = now_ms
                    self.draw()
            except KeyboardInterrupt:
                print("[os] stopped")
                break
            except Exception as e:
                print("[os] loop error:", e)
                try:
                    sys.print_exception(e)
                except Exception:
                    pass
                if self.dimmed:
                    self.dimmed = False
                    try:
                        display.set_brightness(self.normal_brightness)
                    except Exception:
                        pass
                # recover UI instead of crashing
                try:
                    self._clamp_scroll()
                    self.prev_down = False
                    self.press_target = None
                    self.last_point = None
                    self.down_point = None
                    time.sleep_ms(150)
                    self.draw()
                except Exception:
                    pass
            time.sleep_ms(config.TOUCH_POLL_MS)


# ---------------------------------------------------------------------------
# BLE UART manager protocol (phone app: file manager, apps, WiFi)
# ---------------------------------------------------------------------------
_uart_buf = bytearray()
_PROTECTED_APPS = ("settings",)


def _os_root_dir():
    here = __file__.replace("\\", "/")
    return here[:here.rfind("/")] if "/" in here else ""


def _apps_fs_root():
    root = _os_root_dir()
    cands = []
    if root:
        cands.append(root + "/apps")
    for d in config.APP_DIRS:
        cands.append(str(d).rstrip("/"))
    for cand in cands:
        try:
            st = os.stat(cand)
            if st[0] & 0x4000:
                return cand
        except Exception:
            pass
    return cands[0] if cands else "apps"


def _safe_app_rel(rel):
    """Check a path relative to the apps folder. Return clean text or None."""
    text = str(rel or "").strip().replace("\\", "/")
    if not text or text.startswith("/") or len(text) > 160:
        return None
    parts = []
    for part in text.split("/"):
        if part in ("", ".", "..") or ":" in part:
            return None
        parts.append(part)
    if not parts:
        return None
    return "/".join(parts)


def _app_path(rel):
    clean = _safe_app_rel(rel)
    if clean is None:
        return None
    return _apps_fs_root() + "/" + clean


def _mkdirs(path):
    text = str(path)
    pos = text.rfind("/")
    if pos <= 0:
        return
    target = text[:pos]
    cur = "/" if target.startswith("/") else ""
    for part in target.lstrip("/").split("/"):
        if not part:
            continue
        if cur and not cur.endswith("/"):
            cur += "/"
        cur += part
        try:
            os.mkdir(cur)
        except OSError:
            pass


def _write_file_at(path, offset, data):
    _mkdirs(path)
    if offset == 0:
        with open(path, "wb") as f:
            f.write(data)
        return
    cur_size = -1
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            cur_size = f.tell()
    except Exception:
        cur_size = -1
    if offset == cur_size:
        with open(path, "ab") as f:
            f.write(data)
        return
    tmp_path = path + ".part"
    try:
        with open(path, "rb") as f:
            old = f.read()
    except Exception:
        old = b""
    out = bytearray(old)
    if offset > len(out):
        out.extend(b"\x00" * (offset - len(out)))
    out[offset:offset + len(data)] = data
    with open(tmp_path, "wb") as f:
        f.write(out)
    try:
        os.rename(tmp_path, path)
    except Exception:
        with open(path, "wb") as f:
            f.write(out)
        try:
            os.remove(tmp_path)
        except Exception:
            pass


def _rm_tree(path):
    try:
        names = os.listdir(path)
    except Exception:
        names = None
    if names is None:
        try:
            os.remove(path)
            return True
        except Exception:
            return False
    ok = True
    for name in names:
        if not _rm_tree(path + "/" + name):
            ok = False
    try:
        os.rmdir(path)
    except Exception:
        ok = False
    return ok


def _uart_send(bt, text):
    if bt is None:
        return
    data = str(text).encode() + b"\n"
    i = 0
    while i < len(data):
        if not bt.send(data[i:i + 20]):
            return
        i += 20
        time.sleep_ms(2)


def _list_app_folders():
    base = _apps_fs_root()
    try:
        names = os.listdir(base)
    except Exception:
        return []
    out = []
    for name in names:
        if name.startswith(".") or name.startswith("__"):
            continue
        path = base + "/" + name
        if _is_dir(path):
            try:
                f = open(path + "/" + config.APP_MODULE, "rb")
                f.close()
                out.append(name)
            except Exception:
                pass
    # Simple insertion sort, MicroPython-friendly.
    for i in range(1, len(out)):
        item = out[i]
        j = i - 1
        while j >= 0 and out[j].lower() > item.lower():
            out[j + 1] = out[j]
            j -= 1
        out[j + 1] = item
    return out


def _handle_wifi_cmd(ssid, password):
    ssid = str(ssid or "").strip()
    password = str(password or "")
    if not ssid:
        return "ERR NO SSID"
    opts_path = (_os_root_dir() + "/options.json").replace("/./", "/")
    if not _os_root_dir():
        opts_path = "options.json"
    try:
        with open(opts_path, "r") as f:
            opts = json.load(f)
        if not isinstance(opts, dict):
            opts = {}
    except Exception:
        opts = {}
    wifi_sec = opts.get("wifi")
    if not isinstance(wifi_sec, dict):
        wifi_sec = {}
    wifi_sec["enabled"] = True
    wifi_sec["ssid"] = ssid
    wifi_sec["password"] = password
    opts["wifi"] = wifi_sec
    try:
        tmp = opts_path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(opts, f)
        try:
            os.rename(tmp, opts_path)
        except Exception:
            with open(opts_path, "w") as f:
                json.dump(opts, f)
            try:
                os.remove(tmp)
            except Exception:
                pass
        config.WIFI_ENABLED = True
        config.WIFI_SSID = ssid
        config.WIFI_PASSWORD = password
    except Exception as e:
        print("[os] wifi save failed:", e)
        return "ERR SAVE"
    try:
        import network
        sta = network.WLAN(network.STA_IF)
        sta.active(True)
        try:
            sta.disconnect()
        except Exception:
            pass
        sta.connect(ssid, password)
        start = time.ticks_ms()
        timeout = int(getattr(config, "WIFI_TIMEOUT_MS", 10000))
        while not sta.isconnected():
            if time.ticks_diff(time.ticks_ms(), start) >= timeout:
                break
            time.sleep_ms(200)
        if sta.isconnected():
            ip = sta.ifconfig()[0]
            print("[os] wifi connected:", ip)
            return "OK WIFI " + str(ip)
    except Exception as e:
        print("[os] wifi connect failed:", e)
        return "ERR WIFI"
    return "ERR WIFI TIMEOUT"


def _handle_find_cmd(bt):
    """Phone asked to find the board: beep and flash the screen."""
    _uart_send(bt, "OK FIND")
    print("[os] find board")
    spk = None
    try:
        import ble_bus
        ns = ble_bus.get_hw()
        if ns is not None:
            spk = ns["Speaker"](volume=90)
    except Exception as e:
        print("[os] find speaker failed:", e)
        spk = None
    try:
        p = _palette()
        ready = False
        try:
            ready = display.ready()
        except Exception:
            ready = False
        for _ in range(5):
            if ready:
                try:
                    display.fill(p["accent"])
                    display.refresh()
                except Exception:
                    ready = False
            time.sleep_ms(120)
            if spk is not None:
                try:
                    spk.tone(1320, 160)
                except Exception:
                    pass
            if ready:
                try:
                    display.fill(p["bg"])
                    display.refresh()
                except Exception:
                    ready = False
            time.sleep_ms(90)
            if spk is not None:
                try:
                    spk.tone(880, 160)
                except Exception:
                    pass
    except Exception as e:
        print("[os] find failed:", e)
    finally:
        if spk is not None:
            try:
                spk.close()
            except Exception:
                pass
        try:
            if display.ready():
                p = _palette()
                display.fill(p["bg"])
                display.refresh()
        except Exception:
            pass


def _uart_handle_line(bt, line_bytes):
    try:
        line = bytes(line_bytes).decode().strip()
    except Exception:
        return False
    if not line:
        return False
    parts = line.split(" ", 3)
    cmd = parts[0].upper()
    if cmd == "PING":
        _uart_send(bt, "PONG")
        return False
    if cmd == "FIND":
        _handle_find_cmd(bt)
        return True
    if cmd == "APPS":
        folders = _list_app_folders()
        _uart_send(bt, "APPS " + ",".join(folders))
        return
    if cmd == "OPEN" and len(parts) >= 2:
        folder = parts[1]
        try:
            import ble_bus
            ble_bus.request_open(folder)
        except Exception:
            pass
        _uart_send(bt, "OK OPEN")
        return
    if cmd == "SIZE" and len(parts) >= 2:
        path = _app_path(parts[1])
        if path is None:
            _uart_send(bt, "ERR BAD PATH")
            return
        try:
            with open(path, "rb") as f:
                size = len(f.read())
            _uart_send(bt, "SIZE %d" % size)
        except Exception:
            _uart_send(bt, "ERR NOT FOUND")
        return
    if cmd == "GET" and len(parts) >= 3:
        path = _app_path(parts[1])
        if path is None:
            _uart_send(bt, "ERR BAD PATH")
            return
        try:
            offset = int(parts[2])
            limit = int(parts[3]) if len(parts) >= 4 else 96
            if limit < 1:
                limit = 1
            if limit > 192:
                limit = 192
            import ubinascii
            with open(path, "rb") as f:
                f.seek(offset)
                data = f.read(limit)
            b64 = ubinascii.b2a_base64(data).strip().decode()
            _uart_send(bt, "DATA %d %d %s" % (offset, len(data), b64))
        except Exception as e:
            print("[os] uart get failed:", e)
            _uart_send(bt, "ERR GET")
        return
    if cmd == "PUT" and len(parts) >= 3:
        path = _app_path(parts[1])
        if path is None:
            _uart_send(bt, "ERR BAD PATH")
            return
        try:
            offset = int(parts[2])
            if offset < 0:
                offset = 0
            if len(parts) >= 4 and parts[3]:
                import ubinascii
                data = ubinascii.a2b_base64(parts[3].encode())
            else:
                data = b""
            _write_file_at(path, offset, data)
            _uart_send(bt, "OK PUT")
        except Exception as e:
            print("[os] uart put failed:", e)
            _uart_send(bt, "ERR PUT")
        return
    if cmd == "DEL" and len(parts) >= 2:
        clean = _safe_app_rel(parts[1])
        if clean is None:
            _uart_send(bt, "ERR BAD PATH")
            return
        top = clean.split("/")[0]
        if top in _PROTECTED_APPS:
            _uart_send(bt, "ERR PROTECTED")
            return
        path = _app_path(clean)
        try:
            os.stat(path)
        except Exception:
            _uart_send(bt, "ERR NOT FOUND")
            return
        if _rm_tree(path):
            _uart_send(bt, "OK DEL")
        else:
            _uart_send(bt, "ERR DEL")
        return
    if cmd == "WIFI":
        rest = line[4:].lstrip(" ")
        if "\t" in rest:
            ssid, password = rest.split("\t", 1)
        else:
            ssid, password = rest, ""
        _uart_send(bt, _handle_wifi_cmd(ssid, password))
        return
    _uart_send(bt, "ERR UNKNOWN")


def _uart_poll(bt):
    """Read bytes from BLE UART and run line commands. True if FIND ran."""
    global _uart_buf
    if bt is None:
        return False
    rx = getattr(bt, "_received", None)
    if not rx:
        return False
    found = False
    while rx:
        try:
            data = bytes(rx.pop(0))
        except Exception:
            break
        for byte in data:
            if byte == 10:
                line = _uart_buf
                _uart_buf = bytearray()
                if line:
                    if _uart_handle_line(bt, line):
                        found = True
            elif byte != 13:
                if len(_uart_buf) < 900:
                    _uart_buf.append(byte)
    return found


def _connect_wifi():
    """Connect to WiFi from config.json. Never blocks boot when not set."""
    if not getattr(config, "WIFI_ENABLED", False):
        print("[wifi] disabled")
        return False
    ssid = getattr(config, "WIFI_SSID", "")
    if not ssid:
        print("[wifi] no SSID set in config.json")
        return False
    try:
        import network
    except Exception as e:
        print("[wifi] network module unavailable:", e)
        return False
    try:
        sta = network.WLAN(network.STA_IF)
        sta.active(True)
        hostname = getattr(config, "WIFI_HOSTNAME", "")
        if hostname:
            try:
                sta.config(hostname=hostname)
            except Exception:
                pass
        if not sta.isconnected():
            print("[wifi] connecting to", ssid)
            sta.connect(ssid, getattr(config, "WIFI_PASSWORD", ""))
            start = time.ticks_ms()
            timeout = getattr(config, "WIFI_TIMEOUT_MS", 10000)
            while not sta.isconnected():
                if time.ticks_diff(time.ticks_ms(), start) >= timeout:
                    print("[wifi] connect timeout")
                    return False
                time.sleep_ms(200)
        print("[wifi] connected, IP:", sta.ifconfig()[0])
        return True
    except Exception as e:
        print("[wifi] connect failed:", e)
        return False


def main():
    print("[os] starting...")
    display.init()
    _connect_wifi()
    _start_bluetooth()
    launcher = Launcher(touch_device=None)
    if getattr(config, "ENABLE_TOUCH", True):
        print("[os] init touch...")
        try:
            import touch as touch_module
            launcher.input = touch_module.Touch()
            print("[os] touch ready")
        except Exception as e:
            print("[os] touch unavailable: %s" % e)
            launcher.input = None
    else:
        print("[os] touch disabled by config")
        launcher.input = None
    try:
        from machine import Pin
        launcher.boot = Pin(0, Pin.IN, Pin.PULL_UP)
        print("[os] boot button ready")
    except Exception as e:
        print("[os] boot button unavailable:", e)
        launcher.boot = None
    global _input
    _input = launcher.input
    try:
        launcher.preload()
        _ble_home_controls(launcher.apps)
        launcher.run()
    except Exception as e:
        print("[os] FATAL in launcher: %s" % e)
        try:
            sys.print_exception(e)
        except Exception:
            pass
        try:
            while True:
                time.sleep_ms(1000)
        except Exception:
            pass
