"""Roku remote for esp-OS.

Finds a Roku device on the same WiFi with SSDP, then sends remote keys with
the Roku External Control Protocol on port 8060.

Controls:
  Tap a button  - send that key to the Roku
  BOOT short    - find Roku again
  Hold BOOT     - exit back to the app list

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

BG = (0, 0, 0)
TEXT = (51, 255, 102)
MUTED = (31, 170, 68)
ACCENT = (0, 255, 102)
LINE = (0, 70, 30)
WARN = (255, 80, 110)

# (label, Roku key name, rect x, y, w, h)
BUTTONS = (
    ("POWER", "Power", 62, 96, 100, 46),
    ("HOME", "Home", 170, 96, 100, 46),
    ("BACK", "Back", 278, 96, 100, 46),
    ("UP", "Up", 181, 150, 70, 44),
    ("LEFT", "Left", 101, 198, 70, 44),
    ("OK", "Select", 181, 198, 70, 44),
    ("RIGHT", "Right", 261, 198, 70, 44),
    ("DOWN", "Down", 181, 246, 70, 44),
    ("PLAY", "Play", 62, 298, 86, 42),
    ("REV", "Rev", 156, 298, 70, 42),
    ("FWD", "Fwd", 234, 298, 70, 42),
    ("MUTE", "VolumeMute", 312, 298, 70, 42),
    ("VOL-", "VolumeDown", 122, 346, 84, 40),
    ("VOL+", "VolumeUp", 212, 346, 84, 40),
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


def discover_roku(timeout_ms=1500):
    """Find a Roku by SSDP. Returns (ip, error)."""
    if socket is None:
        return None, "NO SOCKET"
    sock = None
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(0.35)
        targets = ("urn:lcd:device:roku:ecp", "ssdp:all")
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
            if ip:
                return ip, None
        return None, "NO ROKU FOUND"
    except Exception as e:
        print("[roku] discovery failed:", e)
        return None, "DISCOVERY FAILED"
    finally:
        try:
            if sock is not None:
                sock.close()
        except Exception:
            pass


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
    screen.center_text("ROKU", 16, ACCENT, 3)
    if ip:
        screen.center_text("ROKU " + str(ip), 44, MUTED, 2)
    else:
        screen.center_text("NO DEVICE", 44, WARN, 2)
    if message:
        screen.center_text(_clip(screen, message, 320), 66,
                           WARN if warn else MUTED, 2)
    for label, _key, x, y, w, h in BUTTONS:
        screen.rect(x, y, w, h, LINE, 2)
        screen.center_text(label, y + 14, TEXT, 2, cx=x + w // 2)
    screen.center_text("KEYS SENT %d" % int(keys_sent), 388, MUTED, 2)
    screen.center_text("BOOT: FIND  HOLD: EXIT", 408, MUTED, 2)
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
    dirty = True

    wifi = None
    try:
        wifi = hw.WiFi()
    except Exception:
        wifi = None

    def find_device():
        nonlocal ip, message, warn
        draw_remote(screen, "", "FINDING ROKU...", False, keys_sent)
        if wifi is not None:
            try:
                if not wifi.is_connected():
                    wifi.connect()
            except Exception as e:
                print("[roku] wifi error:", e)
        found, err = discover_roku(timeout_ms)
        if found:
            ip = found
            message = "FOUND ROKU"
            warn = False
            settings["roku_ip"] = ip
            try:
                hw.save_settings(settings)
            except Exception:
                pass
        else:
            ip = ""
            message = err or "NO ROKU FOUND"
            warn = True

    if ip:
        message = "READY"
    else:
        find_device()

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
                key = _button_at(touch_down[0], touch_down[1])
                if key is not None:
                    if not ip:
                        find_device()
                    if ip:
                        ok, err = send_key(ip, key, port)
                        if ok:
                            keys_sent += 1
                            message = "SENT " + key
                            warn = False
                        else:
                            message = err or "SEND FAILED"
                            warn = True
                    dirty = True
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
                    find_device()
                    dirty = True

        if dirty:
            draw_remote(screen, ip, message, warn, keys_sent)
            dirty = False

        time.sleep_ms(20)


if __name__ == "__main__":
    main()
