"""Roku remote for esp-OS.

Finds a Roku device on the same WiFi with SSDP, then sends remote keys with
the Roku External Control Protocol on port 8060.

Controls:
  Tap a button  - send that key to the Roku
  Tap SELECT DEVICE - scan the WiFi and pick a Roku from a list
  BOOT short    - find Roku again
  Hold BOOT     - exit back to the app list

If a key fails with HTTP 403, turn on the Roku setting:
  Settings > System > Advanced system settings >
  Control by mobile apps > Network access > Enabled (or Permissive)

Set "roku_ip" in settings.json to skip discovery.
"""

import sys
import time

_here = __file__.replace("\\", "/")
_app_dir = _here[: _here.rfind("/")] if "/" in _here else "."

import hardware as hw  # noqa: E402

hw.SETTINGS_PATH = (_app_dir + "/settings.json") if _app_dir else "settings.json"

try:
    import socket
except Exception:
    socket = None

DEFAULTS = {
    "roku_ip": "",
    "port": 8060,
    "discovery_timeout_ms": 1500,
}

_PAL = hw.palette()
BG = _PAL["bg"]
TEXT = _PAL["text"]
MUTED = _PAL["muted"]
ACCENT = _PAL["accent"]
LINE = _PAL["border"]
WARN = _PAL["danger"]

# (label, Roku key name, rect x, y, w, h)
BUTTONS = (
    ("POWER", "Power", 62, 110, 100, 44),
    ("HOME", "Home", 170, 110, 100, 44),
    ("BACK", "Back", 278, 110, 100, 44),
    ("UP", "Up", 181, 160, 70, 40),
    ("LEFT", "Left", 101, 204, 70, 40),
    ("OK", "Select", 181, 204, 70, 40),
    ("RIGHT", "Right", 261, 204, 70, 40),
    ("DOWN", "Down", 181, 248, 70, 40),
    ("PLAY", "Play", 62, 294, 86, 38),
    ("REV", "Rev", 156, 294, 70, 38),
    ("FWD", "Fwd", 234, 294, 70, 38),
    ("MUTE", "VolumeMute", 312, 294, 70, 38),
    ("VOL-", "VolumeDown", 122, 336, 84, 36),
    ("VOL+", "VolumeUp", 212, 336, 84, 36),
)

BTN_SELECT = (128, 72, 210, 28)
BTN_RESCAN = (153, 390, 160, 30)
DEVICE_Y0 = 88
DEVICE_STEP = 44
DEVICE_H = 36
DEVICE_MAX = 6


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


def _in_rect(rect, x, y):
    return (rect[0] <= x < rect[0] + rect[2] and
            rect[1] <= y < rect[1] + rect[3])


def _button_at(x, y):
    for label, key, bx, by, bw, bh in BUTTONS:
        if _in_rect((bx, by, bw, bh), x, y):
            return key
    return None


def parse_location_ip(text):
    """Return the IP address from a Roku SSDP LOCATION header."""
    for line in str(text).replace("\r", "").split("\n"):
        low = line.strip().lower()
        if not low.startswith("location:"):
            continue
        url = line.split(":", 1)[1].strip()
        pos = url.find("://")
        if pos >= 0:
            url = url[pos + 3:]
        end = len(url)
        for ch in ("/", ":", " ", "\t"):
            p = url.find(ch)
            if p >= 0 and p < end:
                end = p
        ip = url[:end].strip()
        if ip:
            return ip
    return None


def discover_rokus(timeout_ms=1500):
    """Find Roku devices by SSDP. Returns (list of IPs, error)."""
    if socket is None:
        return [], "NO SOCKET"
    sock = None
    found = []
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(0.35)
        targets = ("roku:ecp", "urn:lcd:device:roku:ecp", "ssdp:all")
        for st in targets:
            msg = ("M-SEARCH * HTTP/1.1\r\n"
                   "HOST: 239.255.255.250:1900\r\n"
                   "MAN: \"ssdp:discover\"\r\n"
                   "MX: 1\r\n"
                   "ST: " + st + "\r\n\r\n")
            try:
                sock.sendto(msg.encode(), ("239.255.255.250", 1900))
            except Exception as e:
                print("[roku] ssdp send failed:", e)
        deadline = time.ticks_ms() + max(400, int(timeout_ms))
        while time.ticks_diff(deadline, time.ticks_ms()) > 0:
            try:
                data, addr = sock.recvfrom(1024)
            except OSError:
                continue
            except Exception as e:
                print("[roku] ssdp recv failed:", e)
                break
            text = data.decode("utf-8", "ignore") if hasattr(data, "decode") else str(data)
            ip = parse_location_ip(text)
            if ip is None and addr:
                try:
                    ip = str(addr[0])
                except Exception:
                    pass
            if ip and ip not in found:
                found.append(ip)
                print("[roku] found:", ip)
        if not found:
            return [], "NO ROKU FOUND"
        return found, None
    except Exception as e:
        print("[roku] discovery failed:", e)
        return [], "DISCOVERY FAILED"
    finally:
        try:
            if sock is not None:
                sock.close()
        except Exception:
            pass


def discover_roku(timeout_ms=1500):
    """Find one Roku by SSDP. Returns (ip, error)."""
    ips, err = discover_rokus(timeout_ms)
    if ips:
        return ips[0], None
    return None, err


def send_key(ip, key, port=8060, timeout=3):
    """Send a Roku ECP keypress. Returns (ok, error)."""
    if socket is None:
        return False, "NO SOCKET"
    ip = str(ip or "").strip()
    if not ip:
        return False, "NO ROKU"
    sock = None
    try:
        addr = socket.getaddrinfo(ip, int(port))[0][-1]
        sock = socket.socket()
        sock.settimeout(timeout)
        sock.connect(addr)
        req = ("POST /keypress/" + str(key) + " HTTP/1.1\r\n"
               "Host: " + ip + ":" + str(port) + "\r\n"
               "Content-Length: 0\r\n"
               "Connection: close\r\n\r\n")
        if hasattr(sock, "write"):
            sock.write(req.encode())
        else:
            sock.sendall(req.encode())
        resp = b""
        try:
            resp = sock.recv(128)
        except Exception:
            pass
        head = resp.split(b"\r\n", 1)[0]
        if head.startswith(b"HTTP/1.") and b" 200 " not in head and not head.endswith(b" 200"):
            print("[roku] reply:", head)
            if b" 403 " in head:
                print("[roku] BLOCKED: on the Roku open Settings > System >"
                      " Advanced system settings > Control by mobile apps >"
                      " Network access, then choose Enabled or Permissive")
                return False, "ROKU ACCESS OFF"
            if b" 401 " in head:
                print("[roku] UNAUTHORIZED: enable Control by mobile apps")
                return False, "ROKU ACCESS OFF"
            return False, "KEY FAILED"
        return True, None
    except Exception as e:
        print("[roku] key failed:", e)
        return False, "SEND FAILED"
    finally:
        try:
            if sock is not None:
                sock.close()
        except Exception:
            pass


def draw_remote(screen, ip, message, warn=False, keys_sent=0):
    screen.clear(BG)
    screen.center_text("ROKU", 10, ACCENT, 3)
    if ip:
        screen.center_text("ROKU " + str(ip), 36, MUTED, 2)
    else:
        screen.center_text("NO DEVICE", 36, WARN, 2)
    if message:
        screen.center_text(_clip(screen, message, 330), 56,
                           WARN if warn else MUTED, 2)
    screen.rect(BTN_SELECT[0], BTN_SELECT[1],
                BTN_SELECT[2], BTN_SELECT[3], ACCENT, 2)
    screen.center_text("SELECT DEVICE", BTN_SELECT[1] + 7, ACCENT, 2, cx=233)
    for label, _key, x, y, w, h in BUTTONS:
        screen.rect(x, y, w, h, LINE, 2)
        screen.center_text(label, y + (h - 14) // 2, TEXT, 2, cx=x + w // 2)
    screen.center_text("KEYS SENT %d" % int(keys_sent), 384, MUTED, 2)
    screen.center_text("BOOT: FIND  HOLD: EXIT", 406, MUTED, 2)
    screen.show()


def update_remote_status(screen, message, warn, keys_sent):
    """Redraw only the message line and the key count."""
    screen.fill_rect(63, 52, 340, 24, BG)
    if message:
        screen.center_text(_clip(screen, message, 330), 56,
                           WARN if warn else MUTED, 2)
    screen.fill_rect(110, 380, 246, 22, BG)
    screen.center_text("KEYS SENT %d" % int(keys_sent), 384, MUTED, 2)
    screen.show()


def _device_at(x, y, count):
    if not (128 <= x < 338 and DEVICE_Y0 <= y < DEVICE_Y0 + DEVICE_MAX * DEVICE_STEP):
        return None
    row = (y - DEVICE_Y0) // DEVICE_STEP
    if row < 0 or row >= count:
        return None
    top = DEVICE_Y0 + row * DEVICE_STEP
    if y >= top + DEVICE_H:
        return None
    return row


def draw_devices(screen, ip, devices, message, warn=False):
    screen.clear(BG)
    screen.center_text("SELECT DEVICE", 22, ACCENT, 3)
    if message:
        screen.center_text(_clip(screen, message, 340), 56,
                           WARN if warn else MUTED, 2)
    if not devices:
        screen.center_text("NO ROKU FOUND", 190, MUTED, 2)
    for i, addr in enumerate(devices[:DEVICE_MAX]):
        y = DEVICE_Y0 + i * DEVICE_STEP
        border = ACCENT if str(addr) == str(ip) else LINE
        screen.rect(128, y, 210, DEVICE_H, border, 2)
        mark = "* " if str(addr) == str(ip) else ""
        screen.center_text(_clip(screen, mark + str(addr), 190),
                           y + (DEVICE_H - 14) // 2, TEXT, 2, cx=233)
    screen.rect(BTN_RESCAN[0], BTN_RESCAN[1],
                BTN_RESCAN[2], BTN_RESCAN[3], ACCENT, 2)
    screen.center_text("RESCAN", BTN_RESCAN[1] + 8, ACCENT, 2, cx=233)
    screen.center_text("TAP: PICK  HOLD: EXIT", 432, MUTED, 2)
    screen.show()


def main():
    screen = hw.Screen(auto_refresh=False)
    touch = hw.TouchPad()
    boot = hw.Button()
    settings = hw.load_settings(DEFAULTS)

    try:
        port = int(settings.get("port", 8060))
    except Exception:
        port = 8060
    try:
        timeout_ms = int(settings.get("discovery_timeout_ms", 1500))
    except Exception:
        timeout_ms = 1500

    ip = str(settings.get("roku_ip", "") or "").strip()
    message = ""
    warn = False
    keys_sent = 0
    devices = []
    view = "remote"
    dirty = True

    wifi = None
    try:
        wifi = hw.WiFi()
    except Exception:
        wifi = None

    def ensure_link():
        if wifi is not None:
            try:
                if not wifi.is_connected():
                    wifi.connect()
            except Exception as e:
                print("[roku] wifi error:", e)

    def save_ip(value):
        settings["roku_ip"] = value
        try:
            hw.save_settings(settings)
        except Exception:
            pass

    def scan_devices():
        nonlocal devices, message, warn, view
        view = "devices"
        draw_devices(screen, ip, devices, "FINDING ROKU...", False)
        ensure_link()
        devices, err = discover_rokus(timeout_ms)
        if devices:
            message = "%d FOUND" % len(devices)
            warn = False
        else:
            message = err or "NO ROKU FOUND"
            warn = True

    def find_device():
        nonlocal ip, message, warn, view
        draw_remote(screen, "", "FINDING ROKU...", False, keys_sent)
        ensure_link()
        found, err = discover_roku(timeout_ms)
        if found:
            ip = found
            message = "FOUND ROKU"
            warn = False
            save_ip(ip)
        else:
            ip = ""
            message = err or "NO ROKU FOUND"
            warn = True
        view = "remote"

    if ip:
        message = "READY"
    else:
        scan_devices()

    touching = False
    touch_down = None
    last_seen = 0
    max_d2 = 0
    boot_down = None

    while True:
        now = time.ticks_ms()
        p = touch.read()
        if p is not None:
            last_seen = now
            if not touching:
                touching = True
                touch_down = p
                max_d2 = 0
            else:
                dx = p[0] - touch_down[0]
                dy = p[1] - touch_down[1]
                d2 = dx * dx + dy * dy
                if d2 > max_d2:
                    max_d2 = d2
        elif touching and time.ticks_diff(now, last_seen) >= 90:
            if max_d2 <= 20 * 20:
                tx = touch_down[0]
                ty = touch_down[1]
                if view == "devices":
                    if _in_rect(BTN_RESCAN, tx, ty):
                        scan_devices()
                        dirty = True
                    else:
                        row = _device_at(tx, ty, len(devices))
                        if row is not None:
                            ip = str(devices[row])
                            save_ip(ip)
                            message = "SELECTED " + ip
                            warn = False
                            view = "remote"
                            dirty = True
                else:
                    if _in_rect(BTN_SELECT, tx, ty):
                        scan_devices()
                        dirty = True
                    else:
                        key = _button_at(tx, ty)
                        if key is not None:
                            if not ip:
                                scan_devices()
                                dirty = True
                            else:
                                message = "SENDING..."
                                warn = False
                                update_remote_status(screen, message, False,
                                                     keys_sent)
                                ok, err = send_key(ip, key, port)
                                if ok:
                                    keys_sent += 1
                                    message = "SENT " + key
                                    warn = False
                                else:
                                    message = err or "SEND FAILED"
                                    warn = True
                                update_remote_status(screen, message, warn,
                                                     keys_sent)
            touching = False
            touch_down = None
            max_d2 = 0

        if boot.pressed():
            if boot_down is None:
                boot_down = now
            elif time.ticks_diff(now, boot_down) >= 1200:
                print("[roku] exiting")
                return
        else:
            if boot_down is not None:
                held = time.ticks_diff(now, boot_down)
                boot_down = None
                if held >= 40:
                    if view == "devices":
                        scan_devices()
                    else:
                        find_device()
                    dirty = True

        if dirty:
            if view == "devices":
                draw_devices(screen, ip, devices, message, warn)
            else:
                draw_remote(screen, ip, message, warn, keys_sent)
            dirty = False

        time.sleep_ms(20)


if __name__ == "__main__":
    main()
