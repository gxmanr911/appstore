"""Phone - control your phone from the board.

The board and the phone talk over Bluetooth. Open the ESP-OS Manager app on
the phone and connect it to the board first.

Buttons:
  FIND PHONE  - the phone rings and vibrates for 10 seconds
  TORCH       - turn the phone flashlight on or off
  VIBRATE     - make the phone vibrate
  PREV / PLAY / NEXT - control phone media
  VOL - / VOL +      - change the phone media volume
  BATTERY     - show the phone battery level

Controls:
  Tap a button     - send that command to the phone
  BOOT (short)     - find the phone (same as FIND PHONE)
  BOOT (hold 1.2s) - exit back to the app list

Only the status line redraws after a command. The buttons draw one time.
"""

import time

import hardware as hw

_PAL = hw.palette()
BG = _PAL["bg"]
TEXT = _PAL["text"]
MUTED = _PAL["muted"]
ACCENT = _PAL["accent"]
LINE = _PAL["border"]
WARN = _PAL["danger"]
PRESS = _PAL["card_pressed"]

# Layout (x, y, w, h) on the 466x466 round screen.
B_FIND = (133, 70, 200, 54)
B_TORCH = (67, 142, 156, 46)
B_VIB = (243, 142, 156, 46)
B_PREV = (67, 204, 96, 46)
B_PLAY = (185, 204, 96, 46)
B_NEXT = (303, 204, 96, 46)
B_VOLM = (67, 266, 156, 46)
B_VOLP = (243, 266, 156, 46)
B_BATT = (133, 328, 200, 46)

BUTTONS = (
    ("find", B_FIND, "FIND PHONE", True),
    ("torch", B_TORCH, "TORCH", False),
    ("vibrate", B_VIB, "VIBRATE", False),
    ("prev", B_PREV, "PREV", False),
    ("play", B_PLAY, "PLAY", False),
    ("next", B_NEXT, "NEXT", False),
    ("volm", B_VOLM, "VOL -", False),
    ("volp", B_VOLP, "VOL +", False),
    ("batt", B_BATT, "BATTERY", False),
)

COMMANDS = {
    "find": "PHONE FIND",
    "torch": "PHONE TORCH",
    "vibrate": "PHONE VIBRATE",
    "prev": "PHONE PREV",
    "play": "PHONE PLAY",
    "next": "PHONE NEXT",
    "volm": "PHONE VOLDOWN",
    "volp": "PHONE VOLUP",
    "batt": "PHONE BATTERY",
}

_STATUS_RECT = (58, 28, 350, 22)
_rx_buf = bytearray()


def _in_rect(rect, x, y):
    return (rect[0] <= x < rect[0] + rect[2] and
            rect[1] <= y < rect[1] + rect[3])


def _button_at(x, y):
    for key, rect, _label, _big in BUTTONS:
        if _in_rect(rect, x, y):
            return key
    return None


def _get_bt():
    """Return the shared BLE helper when the phone is connected."""
    try:
        import ble_bus
        bt = ble_bus.get_bt()
    except Exception:
        return None
    if bt is None or getattr(bt, "ble", None) is None:
        return None
    try:
        if not bt.is_connected():
            return None
    except Exception:
        pass
    return bt


def _send(bt, text):
    data = str(text).encode() + b"\n"
    i = 0
    while i < len(data):
        try:
            if not bt.send(data[i:i + 20]):
                return False
        except Exception:
            return False
        i += 20
        time.sleep_ms(2)
    return True


def _poll_lines(bt):
    """Return complete text lines received from the phone."""
    lines = []
    rx = getattr(bt, "_received", None)
    if rx:
        while rx:
            try:
                data = bytes(rx.pop(0))
            except Exception:
                break
            _rx_buf.extend(data)
    while True:
        pos = _rx_buf.find(b"\n")
        if pos < 0:
            break
        line = bytes(_rx_buf[:pos]).decode().strip()
        del _rx_buf[:pos + 1]
        if line:
            lines.append(line)
    return lines


def parse_reply(line):
    """Turn a phone reply line into (status text, color), or None."""
    up = str(line).upper()
    if up.startswith("PHONE FIND OK"):
        return "RINGING PHONE", ACCENT
    if up.startswith("PHONE VIBRATE OK"):
        return "PHONE VIBRATING", ACCENT
    if up.startswith("PHONE TORCH"):
        parts = up.split()
        if len(parts) >= 3 and parts[2] == "1":
            return "TORCH ON", ACCENT
        if len(parts) >= 3 and parts[2] == "0":
            return "TORCH OFF", TEXT
        return "TORCH NOT AVAILABLE", WARN
    if up.startswith("PHONE VOL"):
        parts = up.split()
        if len(parts) >= 3:
            return "VOLUME " + parts[2] + "%", TEXT
        return "VOLUME OK", TEXT
    if up.startswith("PHONE BATTERY"):
        parts = up.split()
        if len(parts) >= 4:
            text = "BATTERY " + parts[2] + "%"
            if parts[3] == "1":
                text += " CHARGING"
            return text, TEXT
        return "BATTERY ?", MUTED
    if up.startswith("PHONE MEDIA OK"):
        return "MEDIA SENT", TEXT
    if up.startswith("PHONE ERR"):
        msg = str(line)[10:].strip()
        if not msg:
            msg = "ERROR"
        return ("PHONE ERR " + msg)[:26], WARN
    return None


def _board_find(screen, bt):
    """The phone asked to find the board: reply, beep and flash."""
    if bt is not None:
        try:
            _send(bt, "OK FIND")
        except Exception:
            pass
    spk = None
    try:
        speaker_cls = getattr(hw, "Speaker", None)
        if speaker_cls is not None:
            spk = speaker_cls(volume=90)
    except Exception:
        spk = None
    try:
        for _ in range(4):
            screen.clear(ACCENT)
            screen.show()
            if spk is not None:
                try:
                    spk.tone(1320, 160)
                except Exception:
                    pass
            time.sleep_ms(110)
            screen.clear(BG)
            screen.show()
            time.sleep_ms(90)
            if spk is not None:
                try:
                    spk.tone(880, 160)
                except Exception:
                    pass
    except Exception as e:
        print("[phone] board find failed:", e)
    finally:
        if spk is not None:
            try:
                spk.close()
            except Exception:
                pass


def do_action(key, bt):
    """Send one command. Returns (status text, color) or None."""
    if bt is None:
        return "NO BLE LINK", WARN
    cmd = COMMANDS.get(key)
    if cmd is None:
        return None
    if not _send(bt, cmd):
        return "SEND FAILED", WARN
    if key == "find":
        return "RINGING PHONE...", ACCENT
    if key == "vibrate":
        return "PHONE VIBRATING...", ACCENT
    if key == "torch":
        return "TORCH...", MUTED
    if key == "batt":
        return "READING BATTERY...", MUTED
    if key == "volm" or key == "volp":
        return "VOLUME...", MUTED
    return "MEDIA...", MUTED


def draw_status(screen, text, color):
    rect = _STATUS_RECT
    screen.fill_rect(rect[0], rect[1], rect[2], rect[3], BG)
    if text:
        screen.center_text(str(text)[:28], rect[1] + 4, color, 2)


def draw_button(screen, rect, label, big, pressed):
    x, y, w, h = rect
    if pressed:
        screen.rounded_rect(x, y, w, h, 10, PRESS)
    border = ACCENT if big else LINE
    screen.outline_round(x, y, w, h, 10, border, 2)
    scale = 2
    ty = y + (h - 14) // 2 - 1
    screen.center_text(label, ty, ACCENT if big else TEXT, scale,
                       cx=x + w // 2)


def draw_ui(screen, status, color, pressed_key=None):
    screen.clear(BG)
    screen.center_text("PHONE", 8, ACCENT, 2)
    draw_status(screen, status, color)
    for key, rect, label, big in BUTTONS:
        draw_button(screen, rect, label, big, key == pressed_key)
    screen.center_text("BOOT: FIND  HOLD: EXIT", 408, MUTED, 2)
    screen.show()


def main():
    screen = hw.Screen(auto_refresh=False)
    touch = hw.TouchPad()
    boot = hw.Button()

    bt = _get_bt()
    if bt is not None:
        status, status_color = "CHECKING PHONE...", MUTED
    else:
        status, status_color = "NO BLE LINK", WARN
    # CONNECTED is shown only after the phone app answers a ping.
    link = False
    print("[phone] start, ble handle:", bt is not None)

    # Drop stale bytes from before the app opened.
    if bt is not None:
        try:
            _poll_lines(bt)
            _rx_buf[:] = b""
        except Exception:
            pass

    pressed_key = None
    draw_ui(screen, status, status_color, None)

    touching = False
    touch_down = None
    last_seen = 0
    max_d2 = 0
    boot_down = None
    now = time.ticks_ms()
    last_ping = now - 3000
    last_pong = now

    while True:
        now = time.ticks_ms()
        cur_bt = _get_bt()

        if cur_bt is None:
            if link or status == "CHECKING PHONE...":
                link = False
                status, status_color = "NO BLE LINK", WARN
                draw_status(screen, status, status_color)
                screen.show()
        else:
            # Ping the phone app so CONNECTED is always true.
            if time.ticks_diff(now, last_ping) >= 2000:
                last_ping = now
                try:
                    _send(cur_bt, "PHONE PING")
                except Exception:
                    pass
            for line in _poll_lines(cur_bt):
                up = line.upper()
                if up.startswith("PHONE PONG"):
                    last_pong = now
                    if not link:
                        link = True
                        if status in ("NO BLE LINK", "CHECKING PHONE..."):
                            status, status_color = "CONNECTED", ACCENT
                            draw_status(screen, status, status_color)
                            screen.show()
                    continue
                if up.strip() == "FIND":
                    _board_find(screen, cur_bt)
                    last_pong = time.ticks_ms()
                    draw_ui(screen, status, status_color, None)
                    continue
                parsed = parse_reply(line)
                if parsed is not None:
                    status, status_color = parsed
                    draw_status(screen, status, status_color)
                    screen.show()
                    print("[phone] reply:", line)
            if link and time.ticks_diff(now, last_pong) >= 6000:
                link = False
                status, status_color = "NO BLE LINK", WARN
                draw_status(screen, status, status_color)
                screen.show()

        p = touch.read()
        if p is not None:
            last_seen = now
            if not touching:
                touching = True
                touch_down = p
                max_d2 = 0
                pressed_key = _button_at(p[0], p[1])
                if pressed_key is not None:
                    for key, rect, label, big in BUTTONS:
                        if key == pressed_key:
                            draw_button(screen, rect, label, big, True)
                    screen.show()
            else:
                dx = p[0] - touch_down[0]
                dy = p[1] - touch_down[1]
                d2 = dx * dx + dy * dy
                if d2 > max_d2:
                    max_d2 = d2
        elif touching and time.ticks_diff(now, last_seen) >= 90:
            touching = False
            key = pressed_key
            pressed_key = None
            tx = touch_down[0]
            ty = touch_down[1]
            if key is not None and max_d2 <= 20 * 20:
                if _button_at(tx, ty) == key:
                    result = do_action(key, cur_bt if link else None)
                    if result is not None:
                        status, status_color = result
            # Redraw all buttons to clear the pressed look.
            for bkey, rect, label, big in BUTTONS:
                draw_button(screen, rect, label, big, False)
            draw_status(screen, status, status_color)
            screen.show()

        # BOOT: short press finds the phone, long hold exits.
        if boot.pressed():
            if boot_down is None:
                boot_down = now
            elif time.ticks_diff(now, boot_down) >= 1200:
                print("[phone] exiting to app list")
                return
        else:
            if boot_down is not None:
                held = time.ticks_diff(now, boot_down)
                boot_down = None
                if held >= 40:
                    cur_bt = _get_bt()
                    result = do_action("find", cur_bt if link else None)
                    if result is not None:
                        status, status_color = result
                        draw_status(screen, status, status_color)
                        screen.show()

        time.sleep_ms(35)


if __name__ == "__main__":
    main()
