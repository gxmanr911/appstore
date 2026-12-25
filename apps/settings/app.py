"""Settings app for esp-OS.

Edits the OS settings files in the root folder:
  config.json  - brightness, rotation, touch invert flags
  options.json - WiFi on/off, SSID, password, Bluetooth on/off and name

Pages:
  DISPLAY - brightness, rotation, touch X/Y flip
  NETWORK - WiFi on/off, SSID, password, IP address, signal strength
  BLUETOOTH - Bluetooth on/off, name, status, connected devices
  HOTSPOT - host your own WiFi network (name, password, status, clients)
  UPDATE - OS update info and UPDATE button
  CSS - pick a CSS theme from the css/ folder (reboots to apply)

Controls:
  Tap a row      - change the value (left half lowers, right half raises)
  Tap UPDATE     - pull the newest OS files from OS/ in the GitHub repo
                   and update all installed apps from the App Store repo
                   (UPDATE page only; the device reboots after an OS update)
  BOOT button    - switch page (DISPLAY / NETWORK / BLUETOOTH / HOTSPOT / UPDATE)
  Hold BOOT      - exit back to the app list

Changes apply at once and are saved to disk.
"""

import json
import os
import sys
import time

_here = __file__.replace("\\", "/")
_app_dir = _here[: _here.rfind("/")] if "/" in _here else "."
_root_dir = _app_dir + "/../.." if _app_dir else ".."

import hardware as hw  # noqa: E402

try:
    import settings as os_settings
except Exception:
    os_settings = getattr(hw, "config", None)

try:
    import display as os_display
except Exception:
    os_display = getattr(hw, "display", None)

CONFIG_PATH = _root_dir + "/config.json"
OPTIONS_PATH = _root_dir + "/options.json"
CSS_PATH = _root_dir + "/css"


_PAL = hw.palette()
BG = _PAL["bg"]
TEXT = _PAL["text"]
MUTED = _PAL["muted"]
ACCENT = _PAL["accent"]
LINE = _PAL["border"]
WARN = _PAL["danger"]

KEY_ROWS = (
    ("q", "w", "e", "r", "t", "y", "u", "i"),
    ("o", "p", "a", "s", "d", "f", "g", "h"),
    ("j", "k", "l", "z", "x", "c", "v", "b"),
    ("n", "m", ".", "_", "-", "@", "#", "!"),
    ("CASE", "SPC", "DEL", "123", "DONE", "ESC"),
)

SYMBOL_ROWS = (
    ("1", "2", "3", "4", "5", "6", "7", "8"),
    ("9", "0", "-", "_", ".", "@", "#", "!"),
    ("$", "%", "^", "&", "*", "(", ")", "+"),
    ("=", "/", ":", ";", "'", '"', ",", "?"),
    ("ABC", "SPC", "DEL", "DONE", "ESC"),
)


ROW_TOP = 82
ROW_STEP = 46
ROW_H = 38
BTN_UPDATE = (143, 300, 180, 42)
UPDATE_REPO = "gxmanr911/appstore"
UPDATE_BRANCH = "main"
UPDATE_OS_FILES = ("main.py", "launcher.py", "settings.py", "display.py",
                   "touch.py", "png.py", "ble_bus.py",
                   "css/hacker.css", "css/amber.css", "css/christmas.css",
                   "css/zelda.css", "css/mario.css", "css/pokemon.css",
                   "css/neon.css", "debug_hw.py")
UPDATE_SKIP = ()
_update_msg = ""
_update_ok = True


def _row_at(x, y):
    if not (64 <= x < 402 and ROW_TOP <= y < ROW_TOP + 5 * ROW_STEP):
        return -1
    row = (y - ROW_TOP) // ROW_STEP
    if row < 0 or row > 4:
        return -1
    top = ROW_TOP + row * ROW_STEP
    if y >= top + ROW_H:
        return -1
    return row


def _in_update_button(x, y):
    return (BTN_UPDATE[0] <= x < BTN_UPDATE[0] + BTN_UPDATE[2] and
            BTN_UPDATE[1] <= y < BTN_UPDATE[1] + BTN_UPDATE[3])


def _load_json(path, fallback):
    try:
        with open(path, "r") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return data
    except Exception as e:
        print("[settings] load failed:", path, e)
    return fallback


def _save_json(path, data):
    try:
        tmp = path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(data, f)
        try:
            import os
            os.rename(tmp, path)
        except Exception:
            with open(path, "w") as f:
                json.dump(data, f)
            try:
                os.remove(tmp)
            except Exception:
                pass
        return True
    except Exception as e:
        print("[settings] save failed:", path, e)
        return False


def _clip(screen, text, max_width):
    text = str(text)
    if screen.text_width(text, 2) <= max_width:
        return text
    if max_width <= screen.text_width("..", 2):
        return ".."
    cut = len(text)
    while cut > 1:
        cut -= 1
        test = text[:cut] + ".."
        if screen.text_width(test, 2) <= max_width:
            return test
    return ".."


def _draw_header(screen, page_name):
    screen.clear(BG)
    screen.center_text("SETTINGS", 34, ACCENT, 3)
    screen.center_text(page_name, 58, MUTED, 2)
    screen.fill_rect(78, 76, 310, 2, LINE)


def _draw_adjust_row(screen, index, label, value):
    y = ROW_TOP + index * ROW_STEP
    screen.rect(64, y, 338, ROW_H, LINE, 2)
    screen.text(label, 78, y + 12, MUTED, None, 2)
    screen.text("<", 210, y + 12, ACCENT, None, 2)
    screen.center_text(_clip(screen, value, 70), y + 12, TEXT, 2, cx=300)
    screen.text(">", 374, y + 12, ACCENT, None, 2)


def _draw_value_row(screen, index, label, value, value_color=TEXT):
    y = ROW_TOP + index * ROW_STEP
    screen.rect(64, y, 338, ROW_H, LINE, 2)
    screen.text(label, 78, y + 12, MUTED, None, 2)
    max_w = 390 - (78 + screen.text_width(label, 2) + 8)
    value = _clip(screen, value, max_w)
    screen.text_right(value, 390, y + 12, value_color, None, 2)


def _draw_footer(screen):
    screen.center_text("TAP/SWIPE: CHANGE", 362, MUTED, 2)
    screen.center_text("BOOT: PAGE   HOLD: EXIT", 386, MUTED, 2)


def draw_display(screen, brightness, rotation, touch_x, touch_y):
    _draw_header(screen, "DISPLAY")
    _draw_adjust_row(screen, 0, "BRIGHTNESS", "%d%%" % brightness)
    _draw_adjust_row(screen, 1, "ROTATION", "%d%s" % (rotation, chr(176)))
    _draw_value_row(screen, 2, "TOUCH X", "ON" if touch_x else "OFF",
                    ACCENT if touch_x else MUTED)
    _draw_value_row(screen, 3, "TOUCH Y", "ON" if touch_y else "OFF",
                    ACCENT if touch_y else MUTED)
    _draw_footer(screen)
    screen.show()


def draw_network(screen, wifi_on, ssid, connected, ip, rssi, password_set=False):
    _draw_header(screen, "NETWORK")
    _draw_value_row(screen, 0, "WIFI", "ON" if wifi_on else "OFF",
                    ACCENT if wifi_on else MUTED)
    _draw_value_row(screen, 1, "SSID", ssid if ssid else "NOT SET",
                    TEXT if ssid else MUTED)
    _draw_value_row(screen, 2, "PASSWORD", "SET" if password_set else "NOT SET",
                    TEXT if password_set else MUTED)
    if connected:
        ip_text = ip if ip else "--"
        sig_text = ("%d dBm" % rssi) if rssi else "--"
        sig_color = TEXT
    else:
        ip_text = "NO LINK" if wifi_on else "OFF"
        sig_text = "--"
        sig_color = MUTED
    _draw_value_row(screen, 3, "IP", ip_text, TEXT if connected else MUTED)
    _draw_value_row(screen, 4, "SIGNAL", sig_text, sig_color)
    _draw_footer(screen)
    screen.show()


def draw_hotspot(screen, ap_on, ap_ssid, ip, clients, password_set=False):
    _draw_header(screen, "HOTSPOT")
    _draw_value_row(screen, 0, "HOTSPOT", "ON" if ap_on else "OFF",
                    ACCENT if ap_on else MUTED)
    _draw_value_row(screen, 1, "SSID", ap_ssid if ap_ssid else "NOT SET",
                    TEXT if ap_ssid else MUTED)
    _draw_value_row(screen, 2, "PASSWORD", "SET" if password_set else "OPEN",
                    TEXT if password_set else MUTED)
    if ap_on:
        ip_text = ip if ip else "--"
        client_text = "%d" % int(clients)
    else:
        ip_text = "OFF"
        client_text = "--"
    _draw_value_row(screen, 3, "IP", ip_text, TEXT if ap_on else MUTED)
    _draw_value_row(screen, 4, "CLIENTS", client_text,
                    TEXT if ap_on else MUTED)
    _draw_footer(screen)
    screen.show()


def draw_update(screen):
    _draw_header(screen, "OS UPDATE")
    owner, repo, branch = _update_owner_repo()
    _draw_value_row(screen, 0, "SOURCE", "%s/%s" % (owner, repo))
    _draw_value_row(screen, 1, "BRANCH", branch)
    if _update_msg:
        _draw_value_row(screen, 2, "STATUS", _update_msg,
                        ACCENT if _update_ok else WARN)
    else:
        _draw_value_row(screen, 2, "STATUS", "NOT CHECKED", MUTED)
    _draw_value_row(screen, 3, "KEEP", "CONFIG FILES", TEXT)
    screen.rect(BTN_UPDATE[0], BTN_UPDATE[1],
                BTN_UPDATE[2], BTN_UPDATE[3], ACCENT, 2)
    screen.center_text("UPDATE", BTN_UPDATE[1] + 14, ACCENT, 2, cx=233)
    screen.center_text("BOOT: PAGE   HOLD: EXIT", 386, MUTED, 2)
    screen.show()


def _list_css_files():
    try:
        names = os.listdir(CSS_PATH)
    except Exception:
        return []
    out = []
    for name in names:
        name = str(name)
        if name.lower().endswith(".css") and not name.startswith("."):
            out.append(name)
    i = 1
    while i < len(out):
        j = i
        while j > 0 and out[j - 1] > out[j]:
            out[j - 1], out[j] = out[j], out[j - 1]
            j -= 1
        i += 1
    return out


def _css_current(cfg):
    try:
        name = str(cfg["theme"].get("css", "hacker.css") or "hacker.css")
        if not name.lower().endswith(".css"):
            name += ".css"
        return name
    except Exception:
        return "hacker.css"


def draw_css(screen, files, current, scroll):
    _draw_header(screen, "CSS THEME")
    if not files:
        screen.center_text("NO CSS FILES IN css/", 160, MUTED, 2)
        screen.center_text("ADD .css FILES THERE", 190, MUTED, 2)
    else:
        for slot in range(4):
            idx = scroll + slot
            if idx >= len(files):
                break
            name = files[idx]
            active = (name == current)
            label = name[:-4].upper() if name.lower().endswith(".css") else name.upper()
            if len(label) > 8:
                label = label[:8]
            _draw_value_row(screen, slot, label,
                            "ACTIVE" if active else "SELECT",
                            ACCENT if active else MUTED)
        if len(files) > 4:
            pages = (len(files) + 3) // 4
            page_no = scroll // 4 + 1
            if page_no > pages:
                page_no = pages
            _draw_value_row(screen, 4, "MORE", "%d/%d" % (page_no, pages),
                            ACCENT)
        else:
            _draw_value_row(screen, 4, "FILES", str(len(files)), TEXT)
    screen.center_text("TAP: SELECT  BOOT: PAGE", 362, MUTED, 2)
    screen.center_text("HOLD: EXIT", 386, MUTED, 2)
    screen.show()


def apply_css_theme(screen, cfg, name):
    """Save the selected CSS file in config.json and reboot to apply it."""
    if "theme" not in cfg or not isinstance(cfg["theme"], dict):
        cfg["theme"] = {}
    cfg["theme"]["css"] = name
    if not _save_json(CONFIG_PATH, cfg):
        return False
    print("[settings] css theme set:", name)
    screen.clear(BG)
    screen.center_text("CSS THEME", 170, ACCENT, 3)
    screen.center_text(_clip(screen, name, 330), 222, TEXT, 2)
    screen.center_text("REBOOTING...", 270, MUTED, 2)
    screen.show()
    time.sleep_ms(1200)
    _reboot()
    return True


def _tail_clip(screen, text, max_width):
    text = str(text) + "_"
    if screen.text_width(text, 2) <= max_width:
        return text
    for cut in range(len(text)):
        test = ".." + text[cut:]
        if screen.text_width(test, 2) <= max_width:
            return test
    return text[-1:]


def draw_keyboard(screen, title, text, mode, shift):
    screen.clear(BG)
    screen.center_text(title, 22, ACCENT, 2)
    screen.fill_rect(64, 42, 338, 36, _PAL["card"])
    screen.rect(64, 42, 338, 36, LINE, 2)
    screen.text(_tail_clip(screen, text, 316), 74, 53, TEXT, None, 2)

    rows = SYMBOL_ROWS if mode == "symbols" else KEY_ROWS
    x0 = 53
    total_w = 360
    gap = 5
    kh = 46
    y = 92
    rects = []
    for row in rows:
        n = len(row)
        kw = (total_w - gap * (n - 1)) // n
        x = x0
        for label in row:
            shown = label
            if mode == "letters" and len(label) == 1 and "a" <= label <= "z":
                shown = label.upper() if shift else label
            if label == "DONE":
                fill = ACCENT
                fg = BG
                edge = ACCENT
            elif label == "ESC":
                fill = hw.mix(BG, WARN, 0.30)
                fg = WARN
                edge = WARN
            elif label == "CASE" and shift:
                fill = LINE
                fg = BG
                edge = ACCENT
            elif len(label) > 1:
                fill = _PAL["accent_soft"]
                fg = ACCENT
                edge = LINE
            else:
                fill = _PAL["card_pressed"]
                fg = TEXT
                edge = LINE
            screen.fill_rect(x, y, kw, kh, fill)
            screen.rect(x, y, kw, kh, edge, 2)
            screen.center_text(shown, y + (kh - 14) // 2, fg, 2, cx=x + kw // 2)
            rects.append((x, y, kw, kh, label))
            x += kw + gap
        y += kh + gap
    screen.center_text("DONE: SAVE  ESC: CANCEL", 354, MUTED, 2)
    screen.show()
    return rects


def update_keyboard_text(screen, text):
    """Redraw only the text field while typing."""
    screen.fill_rect(64, 42, 338, 36, _PAL["card"])
    screen.rect(64, 42, 338, 36, LINE, 2)
    screen.text(_tail_clip(screen, text, 316), 74, 53, TEXT, None, 2)
    screen.show()


def _key_at(rects, x, y):
    for rect in rects:
        if rect[0] <= x < rect[0] + rect[2] and rect[1] <= y < rect[1] + rect[3]:
            return rect[4]
    return None


def run_keyboard(screen, touch, boot, title, text, max_len=64):
    mode = "letters"
    shift = False
    dirty = True
    text_dirty = False
    rects = []
    touch_down = None
    max_d2 = 0
    release_count = 0
    boot_down = None
    tap_slop2 = 45 * 45

    while True:
        now = time.ticks_ms()
        p = touch.read()
        if p is not None:
            release_count = 0
            if touch_down is None:
                touch_down = p
                max_d2 = 0
            else:
                dx = p[0] - touch_down[0]
                dy = p[1] - touch_down[1]
                d2 = dx * dx + dy * dy
                if d2 > max_d2:
                    max_d2 = d2
        elif touch_down is not None:
            release_count += 1
            if release_count >= 2:
                if max_d2 <= tap_slop2:
                    key = _key_at(rects, touch_down[0], touch_down[1])
                    if key is not None:
                        if key == "DONE":
                            return ("save", text)
                        if key == "ESC":
                            return ("cancel", text)
                        if key == "CASE":
                            shift = not shift
                            dirty = True
                        elif key == "123":
                            mode = "symbols"
                            shift = False
                            dirty = True
                        elif key == "ABC":
                            mode = "letters"
                            dirty = True
                        elif key == "SPC":
                            if len(text) < max_len:
                                text += " "
                                text_dirty = True
                        elif key == "DEL":
                            if text:
                                text = text[:-1]
                                text_dirty = True
                        else:
                            ch = key
                            if mode == "letters" and shift and "a" <= key <= "z":
                                ch = key.upper()
                            if len(text) < max_len:
                                text += ch
                                text_dirty = True
                touch_down = None
                release_count = 0
                max_d2 = 0

        if boot.pressed():
            if boot_down is None:
                boot_down = now
            elif time.ticks_diff(now, boot_down) >= 1200:
                return ("exit", text)
        else:
            boot_down = None

        if dirty:
            rects = draw_keyboard(screen, title, text, mode, shift)
            dirty = False
            text_dirty = False
        elif text_dirty:
            update_keyboard_text(screen, text)
            text_dirty = False
        time.sleep_ms(30)


def set_wifi_credentials(opts, ssid, password):
    try:
        if "wifi" not in opts or not isinstance(opts["wifi"], dict):
            opts["wifi"] = {}
        opts["wifi"]["ssid"] = str(ssid)
        opts["wifi"]["password"] = str(password)
    except Exception:
        pass
    _save_json(OPTIONS_PATH, opts)
    try:
        if hw.config is not None:
            hw.config.WIFI_SSID = str(ssid)
            hw.config.WIFI_PASSWORD = str(password)
    except Exception:
        pass


def draw_bluetooth(screen, bt_on, name, status, connections, address="--"):
    _draw_header(screen, "BLUETOOTH")
    _draw_value_row(screen, 0, "BLUETOOTH", "ON" if bt_on else "OFF",
                    ACCENT if bt_on else MUTED)
    _draw_value_row(screen, 1, "NAME", name if name else "ESP-OS", TEXT)
    active = bt_on and status not in ("OFF", "UNAVAILABLE", "ERROR")
    _draw_value_row(screen, 2, "STATUS", status, TEXT if active else MUTED)
    _draw_value_row(screen, 3, "DEVICES", str(int(connections)), TEXT)
    addr_text = str(address) if address else "--"
    _draw_value_row(screen, 4, "ADDRESS", addr_text,
                    TEXT if addr_text not in ("--", "") else MUTED)
    screen.center_text("BLEMANAGER: CONTROLS", 314, MUTED, 2)
    screen.center_text("TAP NAME TO EDIT", 338, MUTED, 2)
    _draw_footer(screen)
    screen.show()


def bluetooth_address(bt):
    """Return the BLE device address, or -- when Bluetooth is off."""
    if bt is None:
        return "--"
    try:
        if hasattr(bt, "address"):
            addr = bt.address()
            if addr:
                return str(addr).upper()
    except Exception:
        pass
    try:
        ble = getattr(bt, "ble", None)
        if ble is not None:
            mac = ble.config("mac")
            if isinstance(mac, (tuple, list)):
                mac = mac[-1] if mac else None
            if mac and len(mac) == 6:
                return ":".join("%02X" % int(b) for b in mac)
    except Exception:
        pass
    return "--"


def bluetooth_status(bt_on, bt):
    if not bt_on or bt is None:
        return "OFF", 0
    try:
        if getattr(bt, "ble", None) is None:
            return "UNAVAILABLE", 0
        count = int(bt.connections()) if hasattr(bt, "connections") else 0
        if bt.is_connected():
            return "CONNECTED", count
        return "ADVERTISING", count
    except Exception:
        return "ERROR", 0


def _stop_wifi(wifi):
    if wifi is not None:
        try:
            wifi.disconnect()
        except Exception:
            pass
        try:
            if wifi.sta is not None:
                wifi.sta.active(False)
        except Exception:
            pass
    return None


def send_ble_status(bt, brightness, rotation, wifi_on, wifi, bt_on):
    """Send short status lines. Each line fits a default BLE notification."""
    if bt is None:
        return
    try:
        bt.send("bright=%d" % int(brightness))
        bt.send("rot=%d" % int(rotation))
        bt.send("wifi=%s" % ("on" if wifi_on else "off"))
        if wifi_on and wifi is not None:
            try:
                if wifi.is_connected():
                    ip = wifi.ip()
                    if ip:
                        bt.send("ip=" + str(ip)[:17])
            except Exception:
                pass
        bt.send("bt=%s" % ("on" if bt_on else "off"))
    except Exception:
        pass


def setup_ble_controls(bt, ssid, password, ap_ssid="", ap_pass=""):
    """Add WiFi and hotspot controls to BLEManager."""
    if bt is None or getattr(bt, "ble", None) is None:
        return
    try:
        bt.clear_app_controls()
        bt.add_control("ssid", "text", label="WiFi Name",
                       value=ssid or "", max_bytes=32)
        bt.add_control("pass", "text", label="WiFi Password",
                       value=password or "", max_bytes=64)
        bt.add_control("wifi_connect", "button", label="Connect WiFi", value=0)
        bt.add_control("wifi_status", "status", value="WIFI IDLE")
        bt.add_control("ap_toggle", "button", label="Hotspot ON/OFF", value=0)
        bt.add_control("ap_ssid", "text", label="Hotspot Name",
                       value=ap_ssid or "", max_bytes=32)
        bt.add_control("ap_pass", "text", label="Hotspot Pass",
                       value=ap_pass or "", max_bytes=64)
        bt.add_control("ap_status", "status", value="HOTSPOT OFF")
        bt.refresh_controls()
    except Exception as e:
        print("[settings] BLE wifi controls failed:", e)


def handle_ble_command(data, screen, cfg, opts, brightness, rotation,
                       wifi_on, wifi, bt_on, bt):
    """Apply one text command from the BLE UART RX characteristic."""
    changed = False
    try:
        text = bytes(data).decode()
    except Exception:
        try:
            text = str(data)
        except Exception:
            text = ""
    text = text.replace("\x00", "").strip().lower()
    text = text.replace("=", " ").replace(":", " ").replace(",", " ")
    parts = text.split()
    if not parts:
        if bt is not None:
            bt.send("ERR empty")
        return (brightness, rotation, wifi_on, wifi, bt_on, bt, changed)
    cmd = parts[0]
    arg = parts[1] if len(parts) > 1 else ""

    def _reply(line):
        if bt is not None:
            try:
                bt.send(line)
            except Exception:
                pass

    if cmd in ("bright", "brightness", "b"):
        try:
            value = max(0, min(100, int(arg)))
        except Exception:
            _reply("ERR bright 0-100")
            return (brightness, rotation, wifi_on, wifi, bt_on, bt, changed)
        brightness = set_brightness(screen, cfg, value)
        _reply("OK bright=%d" % brightness)
        changed = True
    elif cmd in ("rot", "rotation", "r"):
        try:
            value = int(arg)
        except Exception:
            _reply("ERR rot")
            return (brightness, rotation, wifi_on, wifi, bt_on, bt, changed)
        if value not in (0, 90, 180, 270):
            _reply("ERR rot 0/90/180/270")
            return (brightness, rotation, wifi_on, wifi, bt_on, bt, changed)
        rotation = set_rotation(cfg, value)
        _reply("OK rot=%d" % rotation)
        changed = True
    elif cmd in ("wifi", "w"):
        if arg == "on":
            if not wifi_on:
                wifi_on = True
                set_wifi_enabled(opts, True)
                if wifi is None:
                    try:
                        wifi = hw.WiFi()
                    except Exception as e:
                        print("[settings] wifi init failed:", e)
                        wifi = None
                if wifi is not None:
                    try:
                        wifi.connect()
                    except Exception as e:
                        print("[settings] wifi connect failed:", e)
                changed = True
            _reply("OK wifi=on")
        elif arg == "off":
            if wifi_on:
                wifi_on = False
                set_wifi_enabled(opts, False)
                wifi = _stop_wifi(wifi)
                changed = True
            _reply("OK wifi=off")
        else:
            _reply("ERR wifi on/off")
    elif cmd in ("bt", "bluetooth", "t"):
        if arg == "off":
            if bt_on:
                bt_on = False
                set_bluetooth_enabled(opts, False)
                _reply("OK bt=off")
                time.sleep_ms(150)
                if bt is not None:
                    try:
                        bt.close()
                    except Exception:
                        pass
                bt = None
                changed = True
            else:
                _reply("OK bt=off")
        elif arg == "on":
            if not bt_on:
                bt_on = True
                set_bluetooth_enabled(opts, True)
                if bt is None:
                    try:
                        section = opts.get("bluetooth") or {}
                        name = str(section.get("name", "ESP-OS")) or "ESP-OS"
                        bt = hw.get_bluetooth(name)
                    except Exception as e:
                        print("[settings] bluetooth start failed:", e)
                        bt = None
                changed = True
            _reply("OK bt=on")
        else:
            _reply("ERR bt on/off")
    elif cmd in ("status", "s", "?"):
        send_ble_status(bt, brightness, rotation, wifi_on, wifi, bt_on)
    else:
        _reply("ERR unknown")
    return (brightness, rotation, wifi_on, wifi, bt_on, bt, changed)


def set_brightness(screen, cfg, value):
    value = max(0, min(100, int(value)))
    try:
        cfg["display"]["brightness"] = value
    except Exception:
        pass
    _save_json(CONFIG_PATH, cfg)
    try:
        if screen is not None:
            screen.brightness(value)
    except Exception as e:
        print("[settings] brightness apply failed:", e)
    return value


def set_rotation(cfg, value):
    rot = int(value) % 360
    if rot not in (0, 90, 180, 270):
        rot = 0
    try:
        cfg["display"]["rotation"] = rot
    except Exception:
        pass
    _save_json(CONFIG_PATH, cfg)
    mode = "software"
    try:
        mode = str(cfg["display"].get("rotation_mode", "software")).lower()
    except Exception:
        pass
    try:
        if os_settings is not None:
            os_settings.ROTATION_MODE = mode
    except Exception:
        pass
    try:
        disp = os_display if os_display is not None else getattr(hw, "display", None)
        if disp is not None and hasattr(disp, "set_rotation"):
            disp.set_rotation(rot)
        else:
            wanted = rot in (90, 180, 270)
            soft = (mode == "software" and wanted)
            effective = rot if (soft or mode == "driver") else 0
            if disp is not None:
                disp._rot = rot
                disp._soft_rot = soft
            for c in (os_settings, getattr(hw, "config", None)):
                if c is not None:
                    c.DISPLAY_ROTATION = rot
                    c.EFFECTIVE_ROTATION = effective
    except Exception as e:
        print("[settings] rotation apply failed:", e)
    # Keep all config references in sync.
    try:
        eff = int(getattr(os_settings, "EFFECTIVE_ROTATION", rot))
        for c in (os_settings, getattr(hw, "config", None)):
            if c is not None:
                c.DISPLAY_ROTATION = rot
                c.EFFECTIVE_ROTATION = eff
    except Exception:
        pass
    return rot


def set_touch_flags(cfg, touch_x, touch_y):
    try:
        cfg["touch"]["invert_x"] = bool(touch_x)
        cfg["touch"]["invert_y"] = bool(touch_y)
    except Exception:
        pass
    _save_json(CONFIG_PATH, cfg)
    try:
        if hw.config is not None:
            hw.config.TOUCH_INVERT_X = bool(touch_x)
            hw.config.TOUCH_INVERT_Y = bool(touch_y)
    except Exception:
        pass


def set_wifi_enabled(opts, enabled):
    try:
        if "wifi" not in opts or not isinstance(opts["wifi"], dict):
            opts["wifi"] = {}
        opts["wifi"]["enabled"] = bool(enabled)
    except Exception:
        pass
    _save_json(OPTIONS_PATH, opts)
    try:
        if hw.config is not None:
            hw.config.WIFI_ENABLED = bool(enabled)
    except Exception:
        pass


def set_bluetooth_enabled(opts, enabled):
    try:
        if "bluetooth" not in opts or not isinstance(opts["bluetooth"], dict):
            opts["bluetooth"] = {}
        opts["bluetooth"]["enabled"] = bool(enabled)
    except Exception:
        pass
    _save_json(OPTIONS_PATH, opts)
    try:
        if hw.config is not None:
            hw.config.BLUETOOTH_ENABLED = bool(enabled)
    except Exception:
        pass


def set_bluetooth_name(opts, name):
    name = str(name).strip() if name else "ESP-OS"
    if not name:
        name = "ESP-OS"
    try:
        if "bluetooth" not in opts or not isinstance(opts["bluetooth"], dict):
            opts["bluetooth"] = {}
        opts["bluetooth"]["name"] = name
    except Exception:
        pass
    _save_json(OPTIONS_PATH, opts)
    try:
        if hw.config is not None:
            hw.config.BLUETOOTH_NAME = name
    except Exception:
        pass


def _fresh_url(url):
    try:
        stamp = str(time.ticks_ms())
    except Exception:
        stamp = "1"
    return url + ("&" if "?" in url else "?") + "cb=" + stamp


def _update_owner_repo():
    """Read the App Store source. Fall back to the default repo."""
    owner, repo, branch = UPDATE_REPO.split("/")[0], UPDATE_REPO.split("/")[1], UPDATE_BRANCH
    try:
        root = _app_dir[: _app_dir.rfind("/")] if "/" in _app_dir else "."
        with open(root + "/appstore/settings.json", "r") as f:
            cfg = json.load(f)
        sources = cfg.get("sources") or []
        if isinstance(sources, dict):
            sources = [sources]
        if sources:
            src = sources[0]
            branch = str(src.get("branch") or branch)
            text = str(src.get("repo") or "")
            for prefix in ("https://", "http://"):
                if text.startswith(prefix):
                    text = text[len(prefix):]
            if text.startswith("github.com/"):
                text = text[len("github.com/"):]
            text = text.split("?")[0].split("#")[0].strip("/")
            if text.endswith(".git"):
                text = text[:-4]
            parts = text.split("/")
            if len(parts) >= 2 and parts[0] and parts[1]:
                owner, repo = parts[0], parts[1]
    except Exception as e:
        print("[settings] update source fallback:", e)
    return owner, repo, branch


def _list_os_files(owner, repo, ref, sub=""):
    """List file names in OS/ and OS/css/ of the repo."""
    path = "OS" if not sub else "OS/" + sub
    url = "https://api.github.com/repos/%s/%s/contents/%s?ref=%s" % (
        owner, repo, path, ref)
    try:
        text = hw.http_get(_fresh_url(url), timeout=15, headers={
            "User-Agent": "esp-OS", "Accept": "application/vnd.github+json"})
        data = json.loads(text)
    except Exception as e:
        print("[settings] OS list failed:", e)
        return None
    names = []
    if isinstance(data, dict) and "name" in data:
        name = str(data["name"])
        names.append((sub + "/" + name) if sub else name)
    elif isinstance(data, list):
        for item in data:
            if not isinstance(item, dict):
                continue
            kind = item.get("type")
            name = str(item.get("name") or "").strip()
            if (not name or "/" in name or "\\" in name or
                    name.startswith(".")):
                continue
            if kind == "dir":
                if not sub and name == "css":
                    child = _list_os_files(owner, repo, ref, "css")
                    if child:
                        names.extend(child)
                continue
            if kind not in (None, "file"):
                continue
            names.append((sub + "/" + name) if sub else name)
    if not names:
        return None
    return names


def _list_repo_css(owner, repo, ref):
    """List CSS theme files in the repo's root css/ folder."""
    url = "https://api.github.com/repos/%s/%s/contents/css?ref=%s" % (
        owner, repo, ref)
    try:
        text = hw.http_get(_fresh_url(url), timeout=15, headers={
            "User-Agent": "esp-OS", "Accept": "application/vnd.github+json"})
        data = json.loads(text)
    except Exception as e:
        print("[settings] CSS list failed:", e)
        return None
    names = []
    if isinstance(data, dict) and "name" in data:
        name = str(data["name"])
        if name.lower().endswith(".css"):
            names.append("css/" + name)
    elif isinstance(data, list):
        for item in data:
            if not isinstance(item, dict):
                continue
            if item.get("type") not in (None, "file"):
                continue
            name = str(item.get("name") or "").strip()
            if (not name or "/" in name or "\\" in name or
                    name.startswith(".") or
                    not name.lower().endswith(".css")):
                continue
            names.append("css/" + name)
    if not names:
        return None
    return names


def _reboot():
    """Restart the OS. Soft reset keeps the USB link up for Thonny."""
    try:
        import machine
        if hasattr(machine, "soft_reset"):
            print("[settings] soft reboot")
            machine.soft_reset()
    except Exception as e:
        print("[settings] soft reboot failed:", e)
    try:
        hw.Power().reset()
    except Exception as e:
        print("[settings] reboot failed:", e)


def _merge_json(local, remote):
    """Keep local setting values and add new keys from the OS file."""
    if isinstance(local, dict) and isinstance(remote, dict):
        out = {}
        for key in remote:
            out[key] = remote[key]
        for key in local:
            if (key in remote and isinstance(local[key], dict) and
                    isinstance(remote[key], dict)):
                out[key] = _merge_json(local[key], remote[key])
            else:
                out[key] = local[key]
        return out
    return local


UPDATE_APPS_FALLBACK = [{"repo": "gxmanr911/appstore", "branch": "main"}]


def _url_path(text):
    return str(text).replace(" ", "%20")


def _parse_repo_source(source):
    """Return (owner, repo, branch, path) for a GitHub repo source."""
    if not isinstance(source, dict):
        return None
    text = str(source.get("repo") or "").strip()
    if not text:
        return None
    for prefix in ("https://", "http://"):
        if text.startswith(prefix):
            text = text[len(prefix):]
    if text.startswith("github.com/"):
        text = text[len("github.com/"):]
    text = text.split("?")[0].split("#")[0].strip("/")
    if text.endswith(".git"):
        text = text[:-4]
    parts = text.split("/")
    if len(parts) < 2 or not parts[0] or not parts[1]:
        return None
    branch = str(source.get("branch") or "main")
    path = str(source.get("path") or "").strip("/")
    return parts[0], parts[1], branch, path


def _github_sha(owner, repo, branch):
    url = "https://api.github.com/repos/%s/%s/commits/%s" % (
        owner, repo, _url_path(branch))
    try:
        text = hw.http_get(_fresh_url(url), timeout=10, headers={
            "User-Agent": "esp-OS", "Accept": "application/vnd.github+json"})
        sha = str((json.loads(text) or {}).get("sha", ""))
        if len(sha) >= 7:
            return sha
    except Exception as e:
        print("[settings] app commit lookup failed:", e)
    return ""


def _app_update_sources(root_dir):
    """Read the App Store sources, or use the default repo."""
    try:
        with open(root_dir + "/apps/appstore/settings.json", "r") as f:
            cfg = json.load(f)
        sources = cfg.get("sources") or []
        if isinstance(sources, dict):
            sources = [sources]
        out = [s for s in sources if isinstance(s, dict)]
        if out:
            return out
    except Exception as e:
        print("[settings] app sources fallback:", e)
    return [dict(s) for s in UPDATE_APPS_FALLBACK]


def _fetch_apps_manifest(source):
    """Return a list of apps with file URLs, or None on error."""
    parsed = _parse_repo_source(source)
    if parsed is None:
        return None
    owner, repo, branch, path = parsed
    sha = _github_sha(owner, repo, branch)
    ref = sha if sha else branch
    base = "https://raw.githubusercontent.com/%s/%s/%s/" % (
        owner, repo, _url_path(ref))
    if path:
        base += _url_path(path) + "/"
    murl = source.get("url")
    if murl:
        murl = str(murl)
    else:
        murl = base + "appstore.json"
    print("[settings] apps manifest:", murl)
    text = hw.http_get(_fresh_url(murl), timeout=15)
    if text is None:
        print("[settings] apps manifest failed")
        return None
    try:
        data = json.loads(text)
    except Exception as e:
        print("[settings] apps manifest json failed:", e)
        return None
    apps_dir = ""
    if isinstance(data, dict):
        items = data.get("apps", [])
        raw_dir = data.get("apps_dir") or data.get("apps_path") or ""
        if raw_dir:
            text_dir = str(raw_dir).strip("/")
            if text_dir and ".." not in text_dir:
                apps_dir = text_dir
    elif isinstance(data, list):
        items = data
    else:
        items = []
    if not isinstance(items, list):
        return []
    pos = murl.rfind("/")
    apps_base = murl[:pos + 1] if pos >= 0 else base
    if apps_dir:
        apps_base += _url_path(apps_dir) + "/"
    apps = []
    for item in items:
        if isinstance(item, str):
            item = {"folder": item}
        if not isinstance(item, dict):
            continue
        folder = str(item.get("folder") or "").strip()
        if (not folder or "/" in folder or "\\" in folder or
                ".." in folder or folder.startswith(".")):
            continue
        files = item.get("files")
        if files is None:
            files = ["app.py"]
        elif isinstance(files, str):
            files = [files]
        elif not isinstance(files, list):
            files = []
        entries = []
        for entry in files:
            if isinstance(entry, str):
                rel = entry
                furl = apps_base + _url_path(folder + "/" + rel)
            elif isinstance(entry, dict):
                rel = str(entry.get("path") or "")
                furl = str(entry.get("url") or
                           (apps_base + _url_path(folder + "/" + rel)))
            else:
                continue
            rel = rel.replace("\\", "/").strip()
            if (not rel or rel.startswith("/") or ".." in rel or
                    "\\" in rel):
                continue
            entries.append((rel, furl))
        if not entries:
            entries.append(("app.py",
                            apps_base + _url_path(folder + "/app.py")))
        apps.append({"folder": folder, "files": entries})
    return apps


def _write_app_file(path, data):
    pos = path.rfind("/")
    if pos > 0:
        cur = "/" if path.startswith("/") else ""
        parts = path[:pos].lstrip("/").split("/") if cur else path[:pos].split("/")
        for part in parts:
            if not part:
                continue
            if cur and not cur.endswith("/"):
                cur += "/"
            cur += part
            try:
                os.mkdir(cur)
            except OSError:
                pass
        tmp = path + ".tmp"
        with open(tmp, "wb") as f:
            f.write(data)
        try:
            os.rename(tmp, path)
        except Exception:
            with open(path, "wb") as f:
                f.write(data)
            try:
                os.remove(tmp)
            except Exception:
                pass
    else:
        with open(path, "wb") as f:
            f.write(data)


def update_apps_from_github(root_dir):
    """Update every installed app that has a changed file.

    Returns (updated_count, failed_count).
    """
    apps_root = root_dir + "/apps"
    updated = 0
    failed = 0
    checked = 0
    seen = set()
    for source in _app_update_sources(root_dir):
        apps = _fetch_apps_manifest(source)
        if not apps:
            continue
        for app in apps:
            folder = app["folder"]
            if folder in seen:
                continue
            seen.add(folder)
            app_dir = apps_root + "/" + folder
            try:
                f = open(app_dir + "/app.py", "rb")
                f.close()
            except Exception:
                continue  # Not installed, skip.
            checked += 1
            changed = False
            ok = True
            has_hw = False
            for rel, url in app["files"]:
                if rel.lower() == "hardware.py":
                    has_hw = True
                data = hw.http_get_bytes(_fresh_url(url), timeout=20)
                if data is None:
                    print("[settings] app fetch failed:", folder + "/" + rel)
                    ok = False
                    break
                path = app_dir + "/" + rel
                try:
                    with open(path, "rb") as f:
                        local = f.read()
                except Exception:
                    local = None
                if local == data:
                    continue
                try:
                    _write_app_file(path, data)
                    changed = True
                    print("[settings] app updated:", folder + "/" + rel)
                except Exception as e:
                    print("[settings] app write failed:", folder + "/" + rel, e)
                    ok = False
                    break
            if ok and not has_hw:
                try:
                    with open(apps_root + "/appstore/hardware.py",
                              "rb") as f:
                        hw_data = f.read()
                    hw_path = app_dir + "/hardware.py"
                    try:
                        with open(hw_path, "rb") as f:
                            cur_hw = f.read()
                    except Exception:
                        cur_hw = None
                    if cur_hw != hw_data:
                        _write_app_file(hw_path, hw_data)
                        changed = True
                        print("[settings] app updated:", folder + "/hardware.py")
                except Exception as e:
                    print("[settings] app hardware copy failed:", folder, e)
                    ok = False
            if not ok:
                failed += 1
            elif changed:
                updated += 1
    print("[settings] apps update: checked", checked,
          "updated", updated, "failed", failed)
    return updated, failed


def update_os_from_github(root_dir):
    """Pull the newest OS files from OS/ in the App Store repo.

    JSON files are merged: local values stay, new keys are added.
    """
    owner, repo, branch = _update_owner_repo()
    print("[settings] OS update repo:", owner, repo, branch)
    try:
        gar = "https://api.github.com/repos/%s/%s/commits/%s" % (
            owner, repo, branch.replace(" ", "%20"))
        text = hw.http_get(_fresh_url(gar), timeout=10, headers={
            "User-Agent": "esp-OS", "Accept": "application/vnd.github+json"})
        sha = str((json.loads(text) or {}).get("sha", ""))
    except Exception as e:
        print("[settings] update sha failed:", e)
        sha = ""
    ref = sha if len(sha) >= 7 else branch
    base = "https://raw.githubusercontent.com/%s/%s/%s/" % (owner, repo, ref)
    names = _list_os_files(owner, repo, ref)
    css_names = _list_repo_css(owner, repo, ref)
    if css_names:
        names = (list(names) if names else []) + css_names
    if not names:
        names = list(UPDATE_OS_FILES)
    changed = 0
    checked = 0
    for name in names:
        name = str(name or "").strip()
        if (not name or ".." in name or name.startswith(".") or
                "\\" in name or name in UPDATE_SKIP):
            continue
        if "/" in name:
            parts = name.split("/")
            if (len(parts) != 2 or parts[0] != "css" or not parts[1] or
                    parts[1].startswith(".")):
                continue
        checked += 1
        rel_url = name if name.startswith("css/") else ("OS/" + name)
        data_bytes = hw.http_get_bytes(_fresh_url(base + rel_url),
                                       timeout=20)
        if data_bytes is None:
            print("[settings] OS file missing:", name)
            continue
        path = root_dir + "/" + name
        try:
            with open(path, "rb") as f:
                old = f.read()
        except Exception:
            old = None
        if name.lower().endswith(".json"):
            try:
                remote_obj = json.loads(data_bytes)
            except Exception as e:
                print("[settings] OS json invalid:", name, e)
                continue
            local_obj = None
            if old is not None:
                try:
                    local_obj = json.loads(old)
                except Exception:
                    local_obj = None
            if local_obj is None:
                merged = remote_obj
            else:
                merged = _merge_json(local_obj, remote_obj)
            # The repo owns the touch calibration. Apply its flags so an OS
            # update fixes touch orientation on boards with old values.
            if name.lower() == "config.json":
                rt = remote_obj.get("touch") if isinstance(remote_obj, dict) else None
                mt = merged.get("touch") if isinstance(merged, dict) else None
                if isinstance(rt, dict) and isinstance(mt, dict):
                    for key in ("invert_x", "invert_y"):
                        if key in rt:
                            mt[key] = rt[key]
            if local_obj == merged:
                continue
            new_bytes = json.dumps(merged).encode()
        else:
            new_bytes = data_bytes
            if old == data_bytes:
                continue
        try:
            pos = name.rfind("/")
            if pos > 0:
                import os
                try:
                    os.mkdir(root_dir + "/" + name[:pos])
                except Exception:
                    pass
            tmp = path + ".tmp"
            with open(tmp, "wb") as f:
                f.write(new_bytes)
            try:
                import os
                os.rename(tmp, path)
            except Exception:
                with open(path, "wb") as f:
                    f.write(new_bytes)
                try:
                    os.remove(tmp)
                except Exception:
                    pass
            changed += 1
            print("[settings] OS updated:", name)
        except Exception as e:
            print("[settings] OS write failed:", name, e)
            return False, "OS WRITE " + name
    apps_updated, apps_failed = update_apps_from_github(root_dir)
    if checked == 0:
        return False, "OS: NO FILES"
    if changed:
        msg = "OS UPDATED %d FILES" % changed
        if apps_updated:
            msg += ", %d APPS" % apps_updated
        if apps_failed:
            msg += ", %d APPS FAIL" % apps_failed
        return True, msg + " - REBOOT"
    if apps_failed:
        return False, "OS UP TO DATE, APPS FAIL %d" % apps_failed
    if apps_updated:
        return True, "OS UP TO DATE, %d APPS UPDATED" % apps_updated
    return True, "OS UP TO DATE"


def set_hotspot_enabled(opts, enabled):
    try:
        if "hotspot" not in opts or not isinstance(opts["hotspot"], dict):
            opts["hotspot"] = {}
        opts["hotspot"]["enabled"] = bool(enabled)
    except Exception:
        pass
    _save_json(OPTIONS_PATH, opts)
    try:
        if hw.config is not None:
            hw.config.WIFI_AP_ENABLED = bool(enabled)
    except Exception:
        pass


def set_hotspot_credentials(opts, ssid, password):
    try:
        if "hotspot" not in opts or not isinstance(opts["hotspot"], dict):
            opts["hotspot"] = {}
        opts["hotspot"]["ssid"] = str(ssid)
        opts["hotspot"]["password"] = str(password)
    except Exception:
        pass
    _save_json(OPTIONS_PATH, opts)
    try:
        if hw.config is not None:
            hw.config.WIFI_AP_SSID = str(ssid)
            hw.config.WIFI_AP_PASSWORD = str(password)
    except Exception:
        pass


def main():
    cfg = _load_json(CONFIG_PATH, {})
    opts = _load_json(OPTIONS_PATH, {})

    try:
        brightness = max(0, min(100, int(cfg["display"]["brightness"])))
    except Exception:
        brightness = 100
    try:
        rotation = int(cfg["display"]["rotation"]) % 360
        if rotation not in (0, 90, 180, 270):
            rotation = 0
    except Exception:
        rotation = 0
    try:
        touch_x = bool(cfg["touch"]["invert_x"])
    except Exception:
        touch_x = False
    try:
        touch_y = bool(cfg["touch"]["invert_y"])
    except Exception:
        touch_y = False
    wifi_on = False
    ssid = ""
    password = ""
    try:
        wifi_section = opts.get("wifi") or {}
        wifi_on = bool(wifi_section.get("enabled", False))
        ssid = str(wifi_section.get("ssid", ""))
        password = str(wifi_section.get("password", ""))
    except Exception:
        wifi_on = False
        ssid = ""
        password = ""
    bt_on = False
    bt_name = "ESP-OS"
    try:
        bt_section = opts.get("bluetooth") or {}
        bt_on = bool(bt_section.get("enabled", False))
        bt_name = str(bt_section.get("name", "ESP-OS")) or "ESP-OS"
    except Exception:
        bt_on = False
        bt_name = "ESP-OS"
    ap_on = False
    ap_ssid = "ESP-OS-AP"
    ap_pass = "esp-os-1234"
    try:
        ap_section = opts.get("hotspot") or {}
        ap_on = bool(ap_section.get("enabled", False))
        ap_ssid = str(ap_section.get("ssid", "ESP-OS-AP")) or "ESP-OS-AP"
        ap_pass = str(ap_section.get("password", "esp-os-1234"))
    except Exception:
        ap_on = False
        ap_ssid = "ESP-OS-AP"
        ap_pass = "esp-os-1234"

    screen = hw.Screen(auto_refresh=False)
    touch = hw.TouchPad()
    boot = hw.Button()
    wifi = hw.WiFi() if (wifi_on or ap_on) else None
    bt = None
    if bt_on:
        try:
            bt = hw.get_bluetooth(bt_name)
        except Exception as e:
            print("[settings] bluetooth init failed:", e)
            bt = None

    setup_ble_controls(bt, ssid, password, ap_ssid, ap_pass)

    def start_ap_now(ssid_value, pass_value):
        nonlocal ap_on, ap_ssid, ap_pass, wifi
        ap_ssid = str(ssid_value).strip() or "ESP-OS-AP"
        ap_pass = str(pass_value or "")
        if ap_pass and len(ap_pass) < 8:
            return False, "PASS NEEDS 8+ CHARS"
        set_hotspot_credentials(opts, ap_ssid, ap_pass)
        if wifi is None:
            try:
                wifi = hw.WiFi()
            except Exception as e:
                print("[settings] wifi init failed:", e)
                wifi = None
        if wifi is None:
            return False, "NO WIFI"
        ok = wifi.start_ap(ap_ssid, ap_pass)
        ap_on = bool(ok)
        set_hotspot_enabled(opts, ap_on)
        if ok:
            try:
                ip = wifi.ap_ip()
            except Exception:
                ip = ""
            return True, "HOTSPOT " + (str(ip) if ip else ap_ssid)
        return False, "HOTSPOT FAIL"

    def stop_ap_now():
        nonlocal ap_on
        if wifi is not None:
            try:
                wifi.stop_ap()
            except Exception:
                pass
        ap_on = False
        set_hotspot_enabled(opts, False)
        return True, "HOTSPOT OFF"

    if ap_on and wifi is not None:
        try:
            wifi.start_ap(ap_ssid, ap_pass)
        except Exception as e:
            print("[settings] hotspot start failed:", e)

    def connect_wifi_now(ssid_value, password_value):
        nonlocal wifi_on, wifi, ssid, password
        ssid = str(ssid_value).strip()
        password = str(password_value)
        if not ssid:
            return False, "NO WIFI NAME"
        wifi_on = True
        set_wifi_enabled(opts, True)
        set_wifi_credentials(opts, ssid, password)
        if wifi is None:
            try:
                wifi = hw.WiFi()
            except Exception as e:
                print("[settings] wifi init failed:", e)
                wifi = None
        if wifi is None:
            return False, "NO WIFI"
        try:
            ok = wifi.connect(ssid, password, timeout_ms=6000)
        except Exception as e:
            print("[settings] wifi connect failed:", e)
            ok = False
        if ok:
            try:
                ip = wifi.ip()
            except Exception:
                ip = ""
            return True, "WIFI OK " + (str(ip) if ip else ssid)
        return False, "WIFI FAIL"

    def do_update():
        global _update_msg, _update_ok
        nonlocal dirty
        try:
            uwifi = hw.WiFi()
            if not uwifi.is_connected():
                uwifi.connect()
        except Exception as e:
            print("[settings] update wifi error:", e)
        screen.clear(BG)
        screen.center_text("OS UPDATE", 180, ACCENT, 3)
        screen.center_text("UPDATING OS + APPS...", 236, MUTED, 2)
        screen.show()
        ok, msg = update_os_from_github(_root_dir)
        _update_ok = ok
        _update_msg = msg
        print("[settings] update:", msg)
        if bt is not None:
            try:
                bt.send(("OK " if ok else "ERR ") + msg)
                bt.set_control("status", msg[:64])
            except Exception:
                pass
        dirty = True
        if ok and msg.startswith("OS UPDATED"):
            print("[settings] update done, rebooting")
            screen.clear(BG)
            screen.center_text("OS UPDATED", 180, ACCENT, 3)
            screen.center_text(msg, 236, TEXT, 2)
            screen.center_text("REBOOTING...", 276, MUTED, 2)
            screen.show()
            time.sleep_ms(1500)
            _reboot()
            return

    page = 0
    css_scroll = 0
    dirty = True
    touch_down = None
    touch_last = None
    max_dx = 0
    max_dy = 0
    max_d2 = 0
    release_count = 0
    boot_down = None
    last_bt_conn = 0
    TAP_SLOP2 = 45 * 45
    SWIPE_DIST = 60

    while True:
        now = time.ticks_ms()

        # Read touch. Wait for two empty reads in a row so a short I2C
        # dropout does not split one gesture into two.
        p = touch.read()
        if p is not None:
            release_count = 0
            if touch_down is None:
                touch_down = p
                touch_last = p
                max_dx = 0
                max_dy = 0
                max_d2 = 0
            elif touch_down is not None:
                touch_last = p
                dx = p[0] - touch_down[0]
                dy = p[1] - touch_down[1]
                d2 = dx * dx + dy * dy
                if d2 > max_d2:
                    max_d2 = d2
                    max_dx = dx
                    max_dy = dy
        elif touch_down is not None:
            release_count += 1
            if release_count >= 2:
                tx = touch_down[0]
                ty = touch_down[1]
                row = _row_at(tx, ty)
                direction = 0
                is_tap = max_d2 <= TAP_SLOP2
                if row >= 0:
                    if is_tap:
                        if tx < 233:
                            direction = -1
                        else:
                            direction = 1
                    elif abs(max_dx) >= SWIPE_DIST and abs(max_dx) > abs(max_dy):
                        direction = 1 if max_dx > 0 else -1
                if page == 4 and is_tap and _in_update_button(tx, ty):
                    do_update()
                    dirty = True
                elif row >= 0 and direction != 0:
                    if page == 0:
                        if row == 0:
                            brightness += 10 * direction
                            brightness = set_brightness(screen, cfg, brightness)
                            dirty = True
                        elif row == 1:
                            steps = (0, 90, 180, 270)
                            try:
                                idx = steps.index(rotation)
                            except ValueError:
                                idx = 0
                            idx = (idx + direction) % 4
                            rotation = set_rotation(cfg, steps[idx])
                            dirty = True
                        elif row == 2:
                            touch_x = not touch_x
                            set_touch_flags(cfg, touch_x, touch_y)
                            dirty = True
                        elif row == 3:
                            touch_y = not touch_y
                            set_touch_flags(cfg, touch_x, touch_y)
                            dirty = True
                    elif page == 1:
                        if row == 0:
                            wifi_on = not wifi_on
                            set_wifi_enabled(opts, wifi_on)
                            if wifi_on:
                                if wifi is None:
                                    wifi = hw.WiFi()
                                try:
                                    wifi.connect()
                                except Exception as e:
                                    print("[settings] wifi connect failed:", e)
                            else:
                                if wifi is not None:
                                    try:
                                        wifi.disconnect()
                                    except Exception:
                                        pass
                                    try:
                                        if wifi.sta is not None:
                                            wifi.sta.active(False)
                                    except Exception:
                                        pass
                                wifi = None
                            dirty = True
                        elif is_tap and row == 1:
                            result = run_keyboard(screen, touch, boot,
                                                  "EDIT SSID", ssid, 32)
                            if result[0] == "exit":
                                print("[settings] exiting to app list")
                                return
                            if result[0] == "save":
                                ssid = result[1]
                                set_wifi_credentials(opts, ssid, password)
                            dirty = True
                        elif is_tap and row == 2:
                            result = run_keyboard(screen, touch, boot,
                                                  "EDIT PASSWORD", password, 64)
                            if result[0] == "exit":
                                print("[settings] exiting to app list")
                                return
                            if result[0] == "save":
                                password = result[1]
                                set_wifi_credentials(opts, ssid, password)
                            dirty = True
                    elif page == 2:
                        if row == 0:
                            bt_on = not bt_on
                            set_bluetooth_enabled(opts, bt_on)
                            if bt_on:
                                try:
                                    bt = hw.get_bluetooth(bt_name)
                                except Exception as e:
                                    print("[settings] bluetooth start failed:", e)
                                    bt = None
                            else:
                                if bt is not None:
                                    try:
                                        bt.close()
                                    except Exception:
                                        pass
                                bt = None
                            dirty = True
                        elif is_tap and row == 1:
                            result = run_keyboard(screen, touch, boot,
                                                  "EDIT BT NAME", bt_name, 16)
                            if result[0] == "exit":
                                print("[settings] exiting to app list")
                                return
                            if result[0] == "save":
                                bt_name = result[1].strip() or "ESP-OS"
                                set_bluetooth_name(opts, bt_name)
                                if bt_on:
                                    if bt is not None:
                                        try:
                                            bt.close()
                                        except Exception:
                                            pass
                                    try:
                                        bt = hw.get_bluetooth(bt_name)
                                    except Exception as e:
                                        print("[settings] bluetooth restart failed:", e)
                                        bt = None
                            dirty = True
                    elif page == 3:
                        if row == 0:
                            if ap_on:
                                ok, msg = stop_ap_now()
                            else:
                                ok, msg = start_ap_now(ap_ssid, ap_pass)
                            msg = "HOTSPOT %s" % ("ON" if ap_on else "OFF")
                            if bt is not None:
                                try:
                                    bt.set_control("ap_status", msg)
                                except Exception:
                                    pass
                            dirty = True
                        elif is_tap and row == 1:
                            result = run_keyboard(screen, touch, boot,
                                                  "EDIT HOTSPOT", ap_ssid, 32)
                            if result[0] == "exit":
                                print("[settings] exiting to app list")
                                return
                            if result[0] == "save":
                                ap_ssid = result[1].strip() or "ESP-OS-AP"
                                set_hotspot_credentials(opts, ap_ssid, ap_pass)
                                if ap_on:
                                    start_ap_now(ap_ssid, ap_pass)
                            dirty = True
                        elif is_tap and row == 2:
                            result = run_keyboard(screen, touch, boot,
                                                  "EDIT AP PASS", ap_pass, 64)
                            if result[0] == "exit":
                                print("[settings] exiting to app list")
                                return
                            if result[0] == "save":
                                ap_pass = result[1]
                                set_hotspot_credentials(opts, ap_ssid, ap_pass)
                                if ap_on:
                                    start_ap_now(ap_ssid, ap_pass)
                            dirty = True
                    elif page == 5:
                        files = _list_css_files()
                        current = _css_current(cfg)
                        if is_tap and row == 4 and len(files) > 4:
                            pages = (len(files) + 3) // 4
                            css_scroll = ((css_scroll // 4 + 1) % pages) * 4
                            dirty = True
                        elif is_tap and 0 <= row < 4:
                            idx = css_scroll + row
                            if idx < len(files):
                                name = files[idx]
                                if name != current:
                                    if apply_css_theme(screen, cfg, name):
                                        return
                                    dirty = True
                touch_down = None
                touch_last = None
                max_dx = 0
                max_dy = 0
                max_d2 = 0
                release_count = 0

        # BOOT: press switches page; hold exits to the app list.
        if boot.pressed():
            if boot_down is None:
                boot_down = now
            elif time.ticks_diff(now, boot_down) >= 1200:
                print("[settings] exiting to app list")
                return
        else:
            if boot_down is not None:
                held = time.ticks_diff(now, boot_down)
                boot_down = None
                if held >= 40:
                    page = (page + 1) % 6
                    dirty = True

        # BLEManager App/Open/Home controls shared by the launcher.
        if bt is not None:
            try:
                while True:
                    ev = bt.poll_control()
                    if ev is None:
                        break
                    key, value = ev
                    if key == "home":
                        print("[settings] BLE home")
                        return
                    if key == "open":
                        name = bt.get_control_text("app")
                        try:
                            import ble_bus
                            ble_bus.request_open(name)
                        except Exception:
                            pass
                        print("[settings] BLE open:", name)
                        return
                    if key in ("ssid", "pass"):
                        text = bt.get_control_text(key)
                        if key == "ssid":
                            ssid = text
                        else:
                            password = text
                        continue
                    if key == "wifi_connect":
                        got_ssid = bt.get_control_text("ssid") or ssid
                        got_pass = bt.get_control_text("pass")
                        ok, msg = connect_wifi_now(got_ssid, got_pass)
                        try:
                            bt.set_control("wifi_status", msg)
                            bt.set_control("ssid", ssid)
                            bt.set_control("pass", password)
                        except Exception:
                            pass
                        dirty = True
                        print("[settings] BLE wifi:", msg)
                    if key in ("ap_ssid", "ap_pass"):
                        text = bt.get_control_text(key)
                        if key == "ap_ssid":
                            ap_ssid = text.strip() or "ESP-OS-AP"
                        else:
                            ap_pass = text
                        continue
                    if key == "ap_toggle":
                        if ap_on:
                            ok, msg = stop_ap_now()
                            status = "HOTSPOT OFF"
                        else:
                            got_ssid = bt.get_control_text("ap_ssid") or ap_ssid
                            got_pass = bt.get_control_text("ap_pass")
                            ok, msg = start_ap_now(got_ssid, got_pass)
                            status = msg if ok else ("ERR " + msg)
                        try:
                            bt.set_control("ap_status", status)
                            bt.set_control("ap_ssid", ap_ssid)
                            bt.set_control("ap_pass", ap_pass)
                        except Exception:
                            pass
                        dirty = True
                        print("[settings] BLE hotspot:", status)
            except Exception as e:
                print("[settings] BLE control poll failed:", e)

        # BLEManager can write text commands to the UART RX characteristic.
        if bt is not None:
            try:
                while bt is not None:
                    data = bt.wait_receive(0)
                    if data is None:
                        break
                    try:
                        raw = bytes(data).decode().replace("\x00", "").strip()
                    except Exception:
                        raw = ""
                    low = raw.lower()
                    if low.startswith("wifi ssid "):
                        ssid = raw[10:].strip()
                        set_wifi_credentials(opts, ssid, password)
                        try:
                            bt.set_control("ssid", ssid)
                        except Exception:
                            pass
                        bt.send("OK wifi ssid")
                        continue
                    if low.startswith("wifi pass "):
                        password = raw[10:].strip()
                        set_wifi_credentials(opts, ssid, password)
                        try:
                            bt.set_control("pass", password)
                        except Exception:
                            pass
                        bt.send("OK wifi pass")
                        continue
                    if low in ("wifi connect", "wifi join"):
                        ok, msg = connect_wifi_now(ssid, password)
                        try:
                            bt.set_control("wifi_status", msg)
                        except Exception:
                            pass
                        bt.send(("OK " if ok else "ERR ") + msg)
                        dirty = True
                        continue
                    if low.startswith("ap ssid ") or low.startswith("hotspot ssid "):
                        cut = 8 if low.startswith("ap ssid ") else 13
                        ap_ssid = raw[cut:].strip() or "ESP-OS-AP"
                        set_hotspot_credentials(opts, ap_ssid, ap_pass)
                        try:
                            bt.set_control("ap_ssid", ap_ssid)
                        except Exception:
                            pass
                        bt.send("OK ap ssid")
                        continue
                    if low.startswith("ap pass ") or low.startswith("hotspot pass "):
                        cut = 8 if low.startswith("ap pass ") else 13
                        ap_pass = raw[cut:].strip()
                        set_hotspot_credentials(opts, ap_ssid, ap_pass)
                        try:
                            bt.set_control("ap_pass", ap_pass)
                        except Exception:
                            pass
                        bt.send("OK ap pass")
                        continue
                    if low in ("ap on", "hotspot on", "ap start", "hotspot start"):
                        ok, msg = start_ap_now(ap_ssid, ap_pass)
                        try:
                            bt.set_control("ap_status", msg)
                        except Exception:
                            pass
                        bt.send(("OK " if ok else "ERR ") + msg)
                        dirty = True
                        continue
                    if low in ("ap off", "hotspot off", "ap stop", "hotspot stop"):
                        ok, msg = stop_ap_now()
                        try:
                            bt.set_control("ap_status", msg)
                        except Exception:
                            pass
                        bt.send("OK " + msg)
                        dirty = True
                        continue
                    if low in ("update", "settings update", "update settings"):
                        do_update()
                        continue
                    (brightness, rotation, wifi_on, wifi, bt_on, bt,
                     changed) = handle_ble_command(
                        data, screen, cfg, opts, brightness, rotation,
                        wifi_on, wifi, bt_on, bt)
                    if changed:
                        dirty = True
            except Exception as e:
                print("[settings] bluetooth command failed:", e)
            if bt is not None:
                try:
                    conn = int(bt.connections())
                except Exception:
                    conn = 0
                if conn > last_bt_conn:
                    send_ble_status(bt, brightness, rotation, wifi_on,
                                    wifi, bt_on)
                last_bt_conn = conn
            else:
                last_bt_conn = 0
        else:
            last_bt_conn = 0

        if dirty:
            if page == 0:
                draw_display(screen, brightness, rotation, touch_x, touch_y)
            elif page == 1:
                connected = False
                ip = ""
                rssi = 0
                if wifi_on and wifi is not None:
                    try:
                        connected = wifi.is_connected()
                        if connected:
                            ip = wifi.ip()
                            rssi = wifi.rssi()
                    except Exception:
                        connected = False
                draw_network(screen, wifi_on, ssid, connected, ip, rssi,
                             bool(password))
            elif page == 2:
                status, count = bluetooth_status(bt_on, bt)
                addr = bluetooth_address(bt) if bt_on else "--"
                draw_bluetooth(screen, bt_on, bt_name, status, count, addr)
            elif page == 3:
                ap_ip = ""
                ap_clients = 0
                active_ap = False
                if wifi is not None:
                    try:
                        active_ap = bool(ap_on and wifi.is_ap_active())
                        if active_ap:
                            ap_ip = wifi.ap_ip()
                            ap_clients = len(wifi.ap_clients())
                    except Exception:
                        active_ap = False
                draw_hotspot(screen, active_ap, ap_ssid, ap_ip, ap_clients,
                             bool(ap_pass))
            elif page == 4:
                draw_update(screen)
            else:
                draw_css(screen, _list_css_files(), _css_current(cfg),
                         css_scroll)
            if bt is not None:
                state_text = "WiFi %s  BT %s" % (
                    "on" if wifi_on else "off",
                    "on" if bt_on else "off")
                if wifi_on and wifi is not None:
                    try:
                        if wifi.is_connected():
                            ip = wifi.ip()
                            if ip:
                                state_text = "IP " + str(ip)
                    except Exception:
                        pass
                if ap_on and wifi is not None:
                    try:
                        if wifi.is_ap_active():
                            ip = wifi.ap_ip()
                            if ip:
                                state_text = "HOTSPOT " + str(ip)
                                bt.set_control("ap_status", state_text)
                    except Exception:
                        pass
                try:
                    bt.update_controls(brightness, rotation, wifi_on,
                                       bt_on, state_text)
                except Exception:
                    pass
            dirty = False

        time.sleep_ms(30)


if __name__ == "__main__":
    main()
