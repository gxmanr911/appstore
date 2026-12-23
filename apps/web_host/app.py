"""Web host app for esp-OS.

Serves the files in the site/ folder over WiFi on port 80.
It works on your router WiFi or on the board hotspot (see Settings - HOTSPOT).
The screen shows WiFi, IP, URL, page count, request count, and last request.
After 30 seconds with no touch, the screen turns black. Touch wakes it again.

Controls:
  Touch screen  - wake the screen / keep it awake
  Hold BOOT     - exit back to the app list

Drop your web pages in apps/web_host/site/.
"""

import os
import socket
import sys
import time

_here = __file__.replace("\\", "/")
_app_dir = _here[: _here.rfind("/")] if "/" in _here else "."

import hardware as hw  # noqa: E402

SITE_DIR = _app_dir + "/site"
PORT = 80
IDLE_MS = 30000

_PAL = hw.palette()
BG = _PAL["bg"]
TEXT = _PAL["text"]
MUTED = _PAL["muted"]
ACCENT = _PAL["accent"]
LINE = _PAL["border"]
WARN = _PAL["danger"]

CONTENT_TYPES = (
    (".html", "text/html; charset=utf-8"),
    (".htm", "text/html; charset=utf-8"),
    (".css", "text/css"),
    (".js", "application/javascript"),
    (".json", "application/json"),
    (".txt", "text/plain; charset=utf-8"),
    (".svg", "image/svg+xml"),
    (".png", "image/png"),
    (".jpg", "image/jpeg"),
    (".jpeg", "image/jpeg"),
    (".gif", "image/gif"),
    (".ico", "image/x-icon"),
)

NOT_FOUND_BODY = (
    "<!doctype html><html><head><meta charset='utf-8'>"
    "<title>404 Not Found</title></head><body>"
    "<h1>404 Not Found</h1><p>The page is not on this device.</p>"
    "</body></html>"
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


def _list_pages():
    try:
        names = os.listdir(SITE_DIR)
    except Exception:
        return []
    pages = []
    for name in names:
        if name.startswith("."):
            continue
        try:
            st = os.stat(SITE_DIR + "/" + name)
            # Skip directories (mode bit check where available).
            if len(st) > 0 and (st[0] & 0x4000):
                continue
        except Exception:
            pass
        pages.append(name)
    try:
        pages.sort()
    except Exception:
        pass
    return pages


def _unquote(text):
    out = ""
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "%" and i + 2 < n:
            try:
                code = int(text[i + 1:i + 3], 16)
                if code:
                    out += chr(code)
                    i += 3
                    continue
            except Exception:
                pass
        out += ch
        i += 1
    return out


def resolve_path(target, home_page="index.html"):
    """Turn a request path into (relative_name, full_path) or (None, None)."""
    if not target:
        return None, None
    target = target.split("?", 1)[0]
    target = target.split("#", 1)[0]
    target = _unquote(target)
    if not target.startswith("/"):
        return None, None
    rel = target.lstrip("/")
    if rel == "":
        home = str(home_page or "index.html").lstrip("/")
        if ".." in home or "\\" in home or not home:
            home = "index.html"
        rel = home
    elif target.endswith("/"):
        rel = rel + "index.html"
    if ".." in rel or "\\" in rel:
        return None, None
    full = SITE_DIR + "/" + rel
    if _file_exists(full):
        return rel, full
    # Allow a folder request without a trailing slash to serve its index.html.
    leaf = rel.rsplit("/", 1)[-1]
    if "." not in leaf:
        alt_rel = rel + "/index.html"
        alt = SITE_DIR + "/" + alt_rel
        if _file_exists(alt):
            return alt_rel, alt
    return None, None


def _file_exists(path):
    try:
        f = open(path, "rb")
        f.close()
        return True
    except Exception:
        return False


def content_type(rel):
    low = str(rel).lower()
    for ext, ctype in CONTENT_TYPES:
        if low.endswith(ext):
            return ctype
    return "application/octet-stream"


def _send(conn, data):
    if hasattr(conn, "sendall"):
        conn.sendall(data)
        return
    sent = 0
    total = len(data)
    while sent < total:
        n = conn.send(data[sent:])
        if not n:
            break
        sent += n


def _send_text_response(conn, status, ctype, body):
    header = (
        "HTTP/1.1 %s\r\n"
        "Content-Type: %s\r\n"
        "Content-Length: %d\r\n"
        "Cache-Control: no-store\r\n"
        "Connection: close\r\n"
        "\r\n" % (status, ctype, len(body))
    ).encode()
    _send(conn, header)
    if body:
        _send(conn, body)


def handle_client(conn, state):
    """Read one HTTP request and send one file or error page."""
    try:
        try:
            conn.settimeout(1.0)
        except Exception:
            pass
        data = b""
        while b"\r\n\r\n" not in data and len(data) < 2048:
            chunk = conn.recv(512)
            if not chunk:
                break
            data += chunk
        if not data:
            return
        first_line = data.split(b"\r\n", 1)[0].decode()
        parts = first_line.split(" ")
        if len(parts) < 2:
            return
        method = parts[0].upper()
        target = parts[1]

        state["requests"] = int(state.get("requests", 0)) + 1
        shown = target.split("?", 1)[0]
        state["last"] = shown if shown else "/"

        if method not in ("GET", "HEAD"):
            _send_text_response(
                conn, "405 Method Not Allowed", "text/html; charset=utf-8",
                b"<h1>405 Method Not Allowed</h1>")
            return

        rel, full = resolve_path(target, state.get("home_page", "index.html"))
        if full is None:
            state["last"] = state["last"] + " (404)"
            _send_text_response(
                conn, "404 Not Found", "text/html; charset=utf-8",
                NOT_FOUND_BODY.encode())
            return

        try:
            size = int(os.stat(full)[6])
        except Exception:
            size = 0
        ctype = content_type(rel)
        header = (
            "HTTP/1.1 200 OK\r\n"
            "Content-Type: %s\r\n"
            "Content-Length: %d\r\n"
            "Cache-Control: no-store\r\n"
            "Connection: close\r\n"
            "\r\n" % (ctype, size)
        ).encode()
        _send(conn, header)
        if method == "GET":
            with open(full, "rb") as f:
                while True:
                    chunk = f.read(1024)
                    if not chunk:
                        break
                    _send(conn, chunk)
    except Exception as e:
        print("[web] request failed:", e)
    finally:
        try:
            conn.close()
        except Exception:
            pass


def start_server(port=PORT):
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    except Exception:
        pass
    server.bind(("0.0.0.0", port))
    server.listen(4)
    server.settimeout(0.05)
    return server


def _wifi_ip(wifi):
    try:
        if wifi is not None and hasattr(wifi, "is_ap_active") and wifi.is_ap_active():
            ip = wifi.ap_ip()
            if ip and ip != "0.0.0.0":
                return str(ip)
    except Exception:
        pass
    try:
        if wifi is not None and wifi.is_connected():
            ip = wifi.ip()
            if ip and ip != "0.0.0.0":
                return str(ip)
    except Exception:
        pass
    return ""


def _network_setup():
    """Start the board hotspot or join router WiFi.

    Returns (wifi_obj_or_None, ip, label). The hotspot has priority when it
    is turned on in Settings.
    """
    wifi = None
    ip = ""
    label = "WIFI"
    try:
        hotspot = False
        if hw.config is not None:
            hotspot = bool(getattr(hw.config, "WIFI_AP_ENABLED", False))
        if hotspot:
            wifi = hw.WiFi()
            if wifi.start_ap():
                ssid = ""
                try:
                    ssid = wifi.ap_ssid()
                except Exception:
                    ssid = ""
                if not ssid and hw.config is not None:
                    ssid = str(getattr(hw.config, "WIFI_AP_SSID", ""))
                ip = wifi.ap_ip()
                label = "HOTSPOT " + (ssid or "ON")
                print("[web] hotspot:", label, ip)
                return wifi, ip, label
        enabled = True
        if hw.config is not None:
            enabled = bool(getattr(hw.config, "WIFI_ENABLED", True))
        if not enabled:
            return wifi, "", label
        if wifi is None:
            wifi = hw.WiFi()
        if not wifi.is_connected():
            wifi.connect()
        ip = _wifi_ip(wifi)
    except Exception as e:
        print("[web] wifi error:", e)
        ip = ""
    return wifi, ip, label


def draw_starting(screen):
    screen.clear(BG)
    screen.center_text("WEB HOST", 150, ACCENT, 3)
    screen.center_text("STARTING...", 200, MUTED, 2)
    screen.show()


def _draw_row(screen, index, label, value, value_color=TEXT):
    top = 86 + index * 42
    screen.rect(64, top, 338, 34, LINE, 2)
    screen.text(label, 78, top + 10, MUTED, None, 2)
    max_w = 390 - (78 + screen.text_width(label, 2) + 8)
    value = _clip(screen, value, max_w)
    screen.text_right(value, 390, top + 10, value_color, None, 2)


def draw_info(screen, state, pages, ip, error="", net_label="WIFI"):
    screen.clear(BG)
    screen.center_text("WEB HOST", 26, ACCENT, 3)
    screen.center_text("LOCAL SITE SERVER", 60, MUTED, 2)

    connected = bool(ip)
    _draw_row(screen, 0, "NET", _clip(screen, net_label, 200) if connected
              else "NO LINK", TEXT if connected else WARN)
    _draw_row(screen, 1, "IP", ip if ip else "--",
              TEXT if connected else MUTED)
    url = ("http://%s/" % ip) if connected else "--"
    _draw_row(screen, 2, "URL", url, ACCENT if connected else MUTED)
    _draw_row(screen, 3, "PAGES", "%d FILES" % len(pages), TEXT)
    _draw_row(screen, 4, "REQUESTS", str(int(state.get("requests", 0))), TEXT)
    _draw_row(screen, 5, "LAST", state.get("last", "--"), TEXT)

    if error:
        screen.center_text(_clip(screen, "ERROR: " + str(error), 320), 342,
                           WARN, 2)
    screen.center_text("TOUCH: WAKE  HOLD: EXIT", 372, MUTED, 2)
    screen.center_text("IDLE: SCREEN SLEEPS", 394, MUTED, 2)
    screen.show()


def update_info_rows(screen, state, pages):
    """Redraw only the request count and last request rows."""
    for index in (4, 5):
        top = 86 + index * 42
        screen.fill_rect(62, top - 1, 342, 36, BG)
    _draw_row(screen, 4, "REQUESTS", str(int(state.get("requests", 0))), TEXT)
    _draw_row(screen, 5, "LAST", state.get("last", "--"), TEXT)
    screen.show()


def _blank_screen(screen):
    screen.clear(BG)
    screen.show()


def main():
    screen = hw.Screen(auto_refresh=False)
    touch = hw.TouchPad()
    boot = hw.Button()

    state = {"requests": 0, "last": "--", "home_page": "index.html"}
    pages = _list_pages()

    bt = None
    try:
        bt_name = str(getattr(getattr(hw, "config", None), "BLUETOOTH_NAME", "ESP-OS") or "ESP-OS")
        bt = hw.get_bluetooth(bt_name)
        if bt is not None and getattr(bt, "ble", None) is not None:
            bt.clear_app_controls()
            bt.add_control("server", "button", label="Server ON/OFF", value=0)
            bt.add_control("reload", "button", label="Reload Pages", value=0)
            bt.add_control("wake", "button", label="Wake Screen", value=0)
            bt.add_control("start", "text", label="Home Page",
                           value=state["home_page"], max_bytes=32)
            bt.set_control("status", "Starting...")
            bt.refresh_controls()
        else:
            bt = None
    except Exception as e:
        print("[web] BLE setup failed:", e)
        bt = None

    draw_starting(screen)
    wifi, ip, net_label = _network_setup()
    state["net_label"] = net_label

    server = None
    error = ""
    try:
        server = start_server(PORT)
        print("[web] serving", SITE_DIR, "on port", PORT)
    except Exception as e:
        error = str(e)
        print("[web] server start failed:", e)

    last_activity = time.ticks_ms()
    screen_on = True
    dirty = True
    shown = False
    boot_down = None

    def send_ble_status():
        if bt is None:
            return
        try:
            status_text = "OFF" if server is None else "ON"
            if server is not None and ip:
                status_text += " " + ip
            status_text += " %d req %s" % (
                int(state.get("requests", 0)), state.get("home_page", ""))
            bt.set_control("status", status_text[:64])
        except Exception:
            pass

    while True:
        now = time.ticks_ms()

        # Any touch wakes the screen and resets the idle timer.
        p = touch.read()
        if p is not None:
            last_activity = now
            if not screen_on:
                screen_on = True
                dirty = True
                print("[web] screen on")

        # BLEManager controls: Server, Reload, Wake, Home Page, Home, Open App.
        exit_now = False
        if bt is not None:
            try:
                while True:
                    ev = bt.poll_control()
                    if ev is None:
                        break
                    key, value = ev
                    if key == "home":
                        print("[web] BLE home")
                        exit_now = True
                        break
                    if key == "open":
                        name = bt.get_control_text("app")
                        try:
                            import ble_bus
                            ble_bus.request_open(name)
                        except Exception:
                            pass
                        exit_now = True
                        break
                    if key == "server":
                        if server is None:
                            try:
                                server = start_server(PORT)
                                error = ""
                                print("[web] BLE server on")
                            except Exception as e:
                                error = str(e)
                                print("[web] BLE server start failed:", e)
                        else:
                            try:
                                server.close()
                            except Exception:
                                pass
                            server = None
                            print("[web] BLE server off")
                        last_activity = now
                        screen_on = True
                        dirty = True
                    elif key == "reload":
                        pages = _list_pages()
                        last_activity = now
                        screen_on = True
                        dirty = True
                    elif key == "wake":
                        last_activity = now
                        screen_on = True
                        dirty = True
                    elif key == "start":
                        try:
                            candidate = bytes(value).replace(b"\x00", b"").decode().strip()
                        except Exception:
                            candidate = ""
                        candidate = candidate.lstrip("/") or "index.html"
                        if (".." not in candidate and "\\" not in candidate and
                                _file_exists(SITE_DIR + "/" + candidate)):
                            state["home_page"] = candidate
                        bt.set_control("start", state["home_page"])
                        last_activity = now
                        screen_on = True
                        dirty = True
            except Exception as e:
                print("[web] BLE poll failed:", e)
        if exit_now:
            break

        # BOOT: press wakes; hold exits to the app list.
        if boot.pressed():
            if boot_down is None:
                boot_down = now
                last_activity = now
                if not screen_on:
                    screen_on = True
                    dirty = True
            elif time.ticks_diff(now, boot_down) >= 1200:
                print("[web] exiting to app list")
                break
        else:
            boot_down = None

        # Handle one web request when it arrives.
        if server is not None:
            conn = None
            try:
                conn, _addr = server.accept()
            except Exception:
                conn = None
            if conn is not None:
                before = int(state.get("requests", 0))
                handle_client(conn, state)
                if int(state.get("requests", 0)) != before and screen_on:
                    if shown:
                        update_info_rows(screen, state, pages)
                        send_ble_status()
                    else:
                        dirty = True

        # Idle: turn the screen black until the next touch.
        if screen_on and time.ticks_diff(now, last_activity) >= IDLE_MS:
            screen_on = False
            shown = False
            print("[web] screen off (idle)")
            try:
                _blank_screen(screen)
            except Exception as e:
                print("[web] blank failed:", e)

        if dirty and screen_on:
            ip = _wifi_ip(wifi)
            net_label = state.get("net_label", "WIFI")
            if wifi is not None:
                try:
                    if hasattr(wifi, "is_ap_active") and wifi.is_ap_active():
                        ssid = wifi.ap_ssid()
                        if ssid:
                            net_label = "HOTSPOT " + ssid
                    else:
                        net_label = "WIFI"
                except Exception:
                    pass
            draw_info(screen, state, pages, ip, error, net_label)
            send_ble_status()
            shown = True
            dirty = False

        time.sleep_ms(20)

    if server is not None:
        try:
            server.close()
        except Exception:
            pass


if __name__ == "__main__":
    main()
