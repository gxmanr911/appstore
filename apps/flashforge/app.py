"""FlashForge monitor for esp-OS.

Shows the status of a FlashForge Adventurer 5M / 5M Pro / AD5X printer on
the round AMOLED screen. It uses the printer's local HTTP API on port 8898.

Setup on the printer:
  1. On the printer screen, open Settings > Network.
  2. Turn on LAN-only mode.
  3. Note the Printer ID (the "check code").
  4. Find the serial number in Settings > About / Device.

Setup in this app (use BLE Manager on your phone, or edit settings.json):

  {
    "printer_ip": "192.168.1.50",
    "serial": "SNADVA5MXXXXX",
    "check_code": "12345",
    "port": 8898,
    "poll_ms": 2000
  }

The app shows: state, progress bar and percent, file name, nozzle and bed
temperatures (current/target), layer, time left, elapsed time.

The camera is not shown. The camera stream is MJPEG (JPEG frames). The
board firmware has no JPEG decoder, so an app cannot draw the video.

Controls:
  BOOT short      - refresh now
  Hold BOOT 1.2 s - exit to the app list
"""

import time

_here = __file__.replace("\\", "/")
_app_dir = _here[: _here.rfind("/")] if "/" in _here else "."

import hardware as hw  # noqa: E402

hw.SETTINGS_PATH = (_app_dir + "/settings.json") if _app_dir else "settings.json"

try:
    import socket
except Exception:
    socket = None

try:
    import json
except Exception:
    import ujson as json

DEFAULTS = {
    "printer_ip": "",
    "serial": "",
    "check_code": "",
    "port": 8898,
    "poll_ms": 2000,
}

_PAL = hw.palette()
BG = _PAL["bg"]
TEXT = _PAL["text"]
MUTED = _PAL["muted"]
ACCENT = _PAL["accent"]
LINE = _PAL["border"]
WARN = _PAL["danger"]

TITLE_Y = 24
BAR_X = 93
BAR_Y = 142
BAR_W = 280
BAR_H = 20
HINT_Y = 394
CX = 233

HTTP_TIMEOUT_S = 4

STATE_LABELS = {
    "ready": "READY",
    "printing": "PRINTING",
    "pause": "PAUSED",
    "paused": "PAUSED",
    "pausing": "PAUSING",
    "heating": "HEATING",
    "busy": "BUSY",
    "error": "ERROR",
    "completed": "DONE",
    "cancel": "CANCELLED",
    "canceling": "CANCELING",
    "calibrate_doing": "CALIBRATE",
    "downloading": "RECEIVING",
    "loading": "LOADING",
}

# (key, value, color, y, scale, max_width)
ROW_DEFS = (
    ("state", "state", None, 54, 3, 250),
    ("pct", "pct_text", TEXT, 86, 5, 130),
    ("file", "file", MUTED, 168, 2, 330),
    ("noz", "noz", TEXT, 204, 3, 240),
    ("bed", "bed", TEXT, 236, 3, 240),
    ("layer", "layer", TEXT, 266, 3, 240),
    ("left", "left", TEXT, 296, 3, 240),
    ("elap", "elap", MUTED, 324, 2, 300),
)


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


def _clip_scale(screen, text, max_width, scale):
    text = str(text)
    if screen.text_width(text, scale) <= max_width:
        return text
    if max_width <= screen.text_width("..", scale):
        return ".."
    cut = len(text)
    while cut > 1:
        cut -= 1
        test = text[:cut] + ".."
        if screen.text_width(test, scale) <= max_width:
            return test
    return ".."


def _num(value, default=0.0):
    try:
        return float(value)
    except Exception:
        return default


def _temp(value):
    n = _num(value, 0.0)
    if n < 0:
        n = 0.0
    return str(int(n + 0.5))


def _fmt_time(seconds):
    sec = int(_num(seconds, 0.0))
    if sec < 0:
        sec = 0
    h = sec // 3600
    m = (sec % 3600) // 60
    s = sec % 60
    if h > 0:
        return "%d:%02d:%02d" % (h, m, s)
    return "%d:%02d" % (m, s)


def _base_name(name):
    text = str(name or "").strip().replace("\\", "/")
    pos = text.rfind("/")
    if pos >= 0:
        text = text[pos + 1:]
    return text


def blank_info(configured=True):
    """Status used when the printer has no fresh data."""
    if configured:
        state = "OFFLINE"
    else:
        state = "NO CONFIG"
    return {
        "state": state,
        "state_color": WARN,
        "pct": 0,
        "pct_text": "--",
        "file": "",
        "noz": "--/--",
        "bed": "--/--",
        "layer": "--/--",
        "left": "--:--",
        "elap": "--:--",
    }


def build_info(detail):
    """Turn the /detail JSON dict into display fields."""
    st = str(detail.get("status", "") or "").strip().lower()
    label = STATE_LABELS.get(st, st.upper()[:14] if st else "UNKNOWN")
    if st == "printing":
        state_color = ACCENT
    elif st in ("error", "cancel", "canceling"):
        state_color = WARN
    else:
        state_color = TEXT

    p = _num(detail.get("printProgress", 0.0), 0.0)
    if p > 1.0:
        p = p / 100.0
    if p < 0.0:
        p = 0.0
    if p > 1.0:
        p = 1.0
    pct = int(p * 100.0 + 0.5)

    noz_c = detail.get("rightTemp", detail.get("leftTemp", 0))
    noz_g = detail.get("rightTargetTemp", detail.get("leftTargetTemp", 0))
    bed_c = detail.get("platTemp", 0)
    bed_g = detail.get("platTargetTemp", 0)
    layer = int(_num(detail.get("printLayer", 0), 0.0))
    total = int(_num(detail.get("targetPrintLayer", 0), 0.0))

    return {
        "state": label,
        "state_color": state_color,
        "pct": pct,
        "pct_text": "%d%%" % pct,
        "file": _base_name(detail.get("printFileName", "")),
        "noz": "NOZ " + _temp(noz_c) + "/" + _temp(noz_g),
        "bed": "BED " + _temp(bed_c) + "/" + _temp(bed_g),
        "layer": "LAYER %d/%d" % (layer, total),
        "left": "LEFT " + _fmt_time(detail.get("estimatedTime", 0)),
        "elap": "ELAPSED " + _fmt_time(detail.get("printDuration", 0)),
    }


def _dechunk(data):
    out = bytearray()
    i = 0
    n = len(data)
    while i < n:
        j = data.find(b"\r\n", i)
        if j < 0:
            break
        line = data[i:j].split(b";")[0].strip()
        try:
            size = int(line, 16)
        except Exception:
            break
        if size == 0:
            break
        start = j + 2
        end = start + size
        if end > n:
            out.extend(data[start:n])
            break
        out.extend(data[start:end])
        i = end + 2
    return bytes(out)


def _post_json(ip, port, path, body_bytes, timeout=HTTP_TIMEOUT_S):
    """POST JSON to the printer. Returns (body_bytes, error)."""
    if socket is None:
        return None, "NO SOCKET"
    sock = None
    try:
        addr = socket.getaddrinfo(ip, int(port))[0][-1]
        sock = socket.socket()
        sock.settimeout(timeout)
        sock.connect(addr)
        head = ("POST " + path + " HTTP/1.1\r\n"
                "Host: " + ip + ":" + str(port) + "\r\n"
                "Content-Type: application/json\r\n"
                "Content-Length: " + str(len(body_bytes)) + "\r\n"
                "Connection: close\r\n\r\n")
        if hasattr(sock, "write"):
            sock.write(head.encode())
            sock.write(body_bytes)
        else:
            sock.sendall(head.encode() + body_bytes)
        chunks = []
        while True:
            try:
                data = sock.recv(1024)
            except Exception:
                break
            if not data:
                break
            chunks.append(data)
        raw = b"".join(chunks)
    except Exception as e:
        print("[flashforge] request failed:", e)
        return None, "NO REPLY"
    finally:
        try:
            if sock is not None:
                sock.close()
        except Exception:
            pass
    sep = raw.find(b"\r\n\r\n")
    if sep < 0:
        return None, "BAD REPLY"
    head = raw[:sep]
    body = raw[sep + 4:]
    lines = head.split(b"\r\n")
    status = 0
    if lines:
        parts = lines[0].split()
        if len(parts) >= 2:
            try:
                status = int(parts[1])
            except Exception:
                status = 0
    if status != 200:
        return None, "HTTP %d" % status
    if b"transfer-encoding" in head.lower() and b"chunked" in head.lower():
        body = _dechunk(body)
    return body, None


def fetch_status(ip, serial, check_code, port=8898, timeout=HTTP_TIMEOUT_S):
    """Read /detail from the printer. Returns (info, message, warn)."""
    try:
        body = json.dumps({"serialNumber": serial,
                           "checkCode": check_code}).encode()
    except Exception:
        return None, "BAD CONFIG", True
    raw, err = _post_json(ip, port, "/detail", body, timeout)
    if raw is None:
        return None, err or "NO REPLY", True
    try:
        data = json.loads(raw.decode("utf-8"))
    except Exception:
        return None, "BAD REPLY", True
    if not isinstance(data, dict):
        return None, "BAD REPLY", True
    try:
        code = int(data.get("code", 0))
    except Exception:
        code = 0
    if code != 0:
        note = str(data.get("message", "") or "").lower()
        if "lan" in note:
            return None, "TURN ON LAN MODE", True
        if "access code" in note or "check" in note:
            return None, "CHECK CODE WRONG", True
        if "sn" in note or "serial" in note:
            return None, "SERIAL WRONG", True
        return None, "PRINTER ERROR %d" % code, True
    detail = data.get("detail")
    if not isinstance(detail, dict):
        return None, "BAD REPLY", True
    return build_info(detail), "", False


def _row_text(info, msg, msg_warn, row):
    key, field, fixed_color, _y, _sc, _mw = row
    if key == "state":
        return info["state"], info.get("state_color", TEXT)
    if key == "msg":
        return msg, (WARN if msg_warn else MUTED)
    text = info.get(field, "")
    if key == "pct":
        return text, fixed_color
    if key == "noz":
        text = info["noz"]
    elif key == "bed":
        text = info["bed"]
    elif key == "layer":
        text = info["layer"]
    elif key == "left":
        text = info["left"]
    elif key == "elap":
        text = info["elap"]
    return text, fixed_color


ROWS = ROW_DEFS + (("msg", "msg", None, 348, 2, 300),)


def _draw_bar_fill(screen, pct):
    pct = max(0, min(100, int(pct)))
    inner = BAR_W - 6
    w = int(inner * pct / 100.0 + 0.5)
    if w > 0:
        screen.fill_rect(BAR_X + 3, BAR_Y + 3, w, BAR_H - 6, ACCENT)


def draw_full(screen, info, msg, msg_warn):
    screen.clear(BG)
    screen.center_text("FLASHFORGE", TITLE_Y, ACCENT, 3)
    screen.rect(BAR_X, BAR_Y, BAR_W, BAR_H, LINE, 2)
    _draw_bar_fill(screen, info["pct"])
    for row in ROWS:
        key, _field, _col, y, sc, mw = row
        text, col = _row_text(info, msg, msg_warn, row)
        clipped = _clip_scale(screen, text, mw, sc)
        screen.center_text(clipped, y, col, sc)
    screen.center_text("BOOT: REFRESH  HOLD: EXIT", HINT_Y, MUTED, 2)
    screen.show()


def _row_map(info, msg, msg_warn):
    out = {"__bar": info["pct"]}
    for row in ROWS:
        out[row[0]] = _row_text(info, msg, msg_warn, row)
    return out


def update_values(screen, info, msg, msg_warn, prev):
    """Redraw only the rows and bar that changed."""
    for row in ROWS:
        key, _field, _col, y, sc, mw = row
        cur = _row_text(info, msg, msg_warn, row)
        if prev.get(key) == cur:
            continue
        screen.fill_rect(CX - (mw + 16) // 2, y - 2, mw + 16,
                         7 * sc + 6, BG)
        clipped = _clip_scale(screen, cur[0], mw, sc)
        screen.center_text(clipped, y, cur[1], sc)
        prev[key] = cur
    if prev.get("__bar") != info["pct"]:
        screen.fill_rect(BAR_X + 3, BAR_Y + 3, BAR_W - 6, BAR_H - 6, BG)
        _draw_bar_fill(screen, info["pct"])
        prev["__bar"] = info["pct"]
    screen.show()
    return prev


def setup_ble(bt):
    if bt is None or getattr(bt, "ble", None) is None:
        return False
    try:
        bt.clear_app_controls()
        bt.add_control("printer_ip", "text", label="Printer IP", max_bytes=40)
        bt.add_control("serial", "text", label="Serial Number", max_bytes=40)
        bt.add_control("check_code", "text", label="Check Code", max_bytes=24)
        bt.add_control("save", "button", label="SAVE", value=0)
        bt.add_control("refresh", "button", label="REFRESH", value=0)
        bt.add_control("forge_status", "status", value="READY")
        bt.refresh_controls()
        return True
    except Exception as e:
        print("[flashforge] BLE controls failed:", e)
        return False


def main():
    screen = hw.Screen(auto_refresh=False)
    boot = hw.Button()
    settings = hw.load_settings(DEFAULTS)

    try:
        poll_ms = int(settings.get("poll_ms", 2000))
    except Exception:
        poll_ms = 2000
    if poll_ms < 1000:
        poll_ms = 1000
    if poll_ms > 30000:
        poll_ms = 30000

    bt = None
    try:
        bt_name = str(getattr(getattr(hw, "config", None),
                              "BLUETOOTH_NAME", "ESP-OS") or "ESP-OS")
        bt = hw.get_bluetooth(bt_name)
        if not setup_ble(bt):
            bt = None
    except Exception as e:
        print("[flashforge] BLE setup failed:", e)
        bt = None

    wifi = None
    try:
        wifi = hw.WiFi()
    except Exception:
        wifi = None

    info = blank_info(False)
    msg = "SET IP SERIAL CODE IN BLE"
    msg_warn = False
    prev = None
    force_full = False
    need_poll = True
    last_poll = 0

    def ble_status(text):
        if bt is None:
            return
        try:
            bt.set_control("forge_status", str(text)[:60])
        except Exception:
            pass

    def ensure_wifi():
        if wifi is None:
            return False
        try:
            if not wifi.is_connected():
                wifi.connect()
        except Exception as e:
            print("[flashforge] wifi error:", e)
        try:
            return bool(wifi.is_connected())
        except Exception:
            return False

    def config():
        ip = str(settings.get("printer_ip", "") or "").strip()
        serial = str(settings.get("serial", "") or "").strip()
        code = str(settings.get("check_code", "") or "").strip()
        try:
            port = int(settings.get("port", 8898))
        except Exception:
            port = 8898
        return ip, serial, code, port

    def do_poll():
        nonlocal info, msg, msg_warn
        ip, serial, code, port = config()
        if not ip or not serial or not code:
            info = blank_info(False)
            msg = "SET IP SERIAL CODE IN BLE"
            msg_warn = False
            ble_status("NO CONFIG")
            return
        if not ensure_wifi():
            info = blank_info(True)
            msg = "NO WIFI"
            msg_warn = True
            ble_status("NO WIFI")
            return
        got, err, warn = fetch_status(ip, serial, code, port)
        if got is None:
            info = blank_info(True)
            msg = err or "NO REPLY"
            msg_warn = True
        else:
            info = got
            msg = ""
            msg_warn = False
        ble_status((info["state"] + " " + msg).strip())
        print("[flashforge] poll:", info["state"], info["pct_text"], msg)

    print("[flashforge] BLE:", bt is not None)

    boot_down = None

    while True:
        now = time.ticks_ms()

        # ---- BLE Manager controls ----
        if bt is not None:
            try:
                while True:
                    ev = bt.poll_control()
                    if ev is None:
                        break
                    key, _value = ev
                    if key == "home":
                        print("[flashforge] BLE home")
                        return
                    if key == "open":
                        name = bt.get_control_text("app")
                        try:
                            import ble_bus
                            ble_bus.request_open(name)
                        except Exception:
                            pass
                        return
                    if key in ("printer_ip", "serial", "check_code"):
                        continue
                    if key == "save":
                        changed = False
                        for ctrl, field in (("printer_ip", "printer_ip"),
                                            ("serial", "serial"),
                                            ("check_code", "check_code")):
                            try:
                                val = bt.get_control_text(ctrl).strip()
                            except Exception:
                                val = ""
                            if val:
                                settings[field] = val
                                changed = True
                        if changed:
                            try:
                                hw.save_settings(settings)
                            except Exception as e:
                                print("[flashforge] save failed:", e)
                            force_full = True
                            need_poll = True
                            ble_status("SAVED")
                            print("[flashforge] settings saved")
                        continue
                    if key == "refresh":
                        need_poll = True
                        continue
            except Exception as e:
                print("[flashforge] BLE poll failed:", e)

        # ---- BOOT button ----
        if boot.pressed():
            if boot_down is None:
                boot_down = now
            elif time.ticks_diff(now, boot_down) >= 1200:
                print("[flashforge] exiting")
                return
        else:
            if boot_down is not None:
                held = time.ticks_diff(now, boot_down)
                boot_down = None
                if held >= 40:
                    need_poll = True

        # ---- Poll the printer ----
        if need_poll or time.ticks_diff(now, last_poll) >= poll_ms:
            need_poll = False
            last_poll = now
            do_poll()

        # ---- Draw ----
        if prev is None or force_full:
            force_full = False
            draw_full(screen, info, msg, msg_warn)
            prev = _row_map(info, msg, msg_warn)
        else:
            update_values(screen, info, msg, msg_warn, prev)

        time.sleep_ms(20)


if __name__ == "__main__":
    main()
