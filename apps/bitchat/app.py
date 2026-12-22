"""BitChat app for esp-OS.

A simple Bluetooth chat client. It uses the board's BLE UART service to
receive messages from a connected device and to send short messages back.
It does not use the encrypted BitChat mesh protocol.

Controls:
  On-screen HELLO / PING / CLEAR buttons
  BLEManager "Message" text box + SEND and CLEAR buttons
  Tap screen buttons to send quick messages
  BOOT short - clear chat
  Hold BOOT  - exit back to the app list
"""

import sys
import time

_here = __file__.replace("\\", "/")
_app_dir = _here[: _here.rfind("/")] if "/" in _here else "."

import hardware as hw  # noqa: E402

BG = (0, 0, 0)
TEXT = (51, 255, 102)
MUTED = (31, 170, 68)
ACCENT = (0, 255, 102)
LINE = (0, 70, 30)
WARN = (255, 80, 110)

MAX_MESSAGES = 5
BTN_HELLO = (62, 336, 110, 48)
BTN_PING = (178, 336, 110, 48)
BTN_CLEAR = (294, 336, 110, 48)


def _clip(screen, text, max_width, scale=2):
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


def _wrap(screen, text, max_width, max_lines=2, scale=2):
    words = str(text).split()
    lines = []
    cur = ""
    for word in words:
        test = word if not cur else cur + " " + word
        if screen.text_width(test, scale) <= max_width:
            cur = test
        else:
            if cur:
                lines.append(cur)
            cur = word
        if len(lines) >= max_lines:
            break
    if cur and len(lines) < max_lines:
        lines.append(cur)
    return [_clip(screen, line, max_width, scale) for line in lines]


def _in_rect(rect, x, y):
    return (rect[0] <= x < rect[0] + rect[2] and
            rect[1] <= y < rect[1] + rect[3])


def _clean_text(data, limit=120):
    try:
        if isinstance(data, (bytes, bytearray)):
            text = bytes(data).decode("utf-8", "ignore")
        else:
            text = str(data)
    except Exception:
        text = str(data)
    text = " ".join(text.split())
    if len(text) > limit:
        text = text[:limit - 2] + ".."
    return text


def add_message(messages, line):
    line = _clean_text(line, 130)
    if not line:
        return
    messages.append(line)
    while len(messages) > MAX_MESSAGES:
        messages.pop(0)


def draw_chat(screen, messages, connected, status):
    screen.clear(BG)
    screen.center_text("BITCHAT", 18, ACCENT, 3)
    if connected:
        screen.center_text("BLE CONNECTED", 46, MUTED, 2)
    else:
        screen.center_text("BLE WAITING", 46, MUTED, 2)
    if status:
        screen.center_text(_clip(screen, status, 340), 68,
                           WARN if "NO" in str(status) else MUTED, 2)

    screen.rect(58, 92, 350, 230, LINE, 2)
    y = 104
    if not messages:
        screen.center_text("NO MESSAGES", 190, MUTED, 2)
        screen.center_text("SEND HELLO OR USE BLE", 216, MUTED, 1)
    else:
        for line in messages:
            if y > 304:
                break
            parts = _wrap(screen, line, 322, 2, 2)
            for part in parts:
                if y > 304:
                    break
                screen.text(part, 74, y, TEXT, None, 2)
                y += 20
            y += 4

    for rect, label in ((BTN_HELLO, "HELLO"),
                        (BTN_PING, "PING"),
                        (BTN_CLEAR, "CLEAR")):
        x, by, w, h = rect
        screen.rect(x, by, w, h, LINE, 2)
        screen.center_text(label, by + 15, TEXT, 2, cx=x + w // 2)
    screen.center_text("BOOT: CLEAR  HOLD: EXIT", 398, MUTED, 2)
    screen.show()


def main():
    screen = hw.Screen(auto_refresh=False)
    touch = hw.TouchPad()
    boot = hw.Button()
    messages = []
    status = ""
    connected = False

    bt = None
    try:
        bt_name = str(getattr(getattr(hw, "config", None),
                              "BLUETOOTH_NAME", "ESP-OS") or "ESP-OS")
        bt = hw.get_bluetooth(bt_name)
        if bt is not None and getattr(bt, "ble", None) is not None:
            bt.clear_app_controls()
            bt.add_control("msg", "text", label="Message", max_bytes=64)
            bt.add_control("send", "button", label="SEND", value=0)
            bt.add_control("clear", "button", label="CLEAR", value=0)
            bt.set_control("status", "BITCHAT READY")
            bt.refresh_controls()
        else:
            bt = None
    except Exception as e:
        print("[bitchat] BLE setup failed:", e)
        bt = None
    if bt is None:
        status = "BLE OFF"

    def send_text(text):
        nonlocal status
        text = _clean_text(text, 96)
        if not text:
            return
        if bt is None:
            status = "NO BLE"
            return
        try:
            sent = bt.send(text)
            add_message(messages, "ME: " + text)
            status = "SENT %d" % int(sent)
            bt.set_control("status", status)
            if sent == 0:
                status = "NO PEER"
                add_message(messages, "NO BLE PEER")
        except Exception as e:
            print("[bitchat] send failed:", e)
            status = "SEND FAILED"
            add_message(messages, "SEND FAILED")

    touching = False
    touch_down = None
    last_seen = 0
    max_d2 = 0
    boot_down = None
    dirty = True
    last_conn = -1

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
            if max_d2 <= 22 * 22:
                x, y = touch_down[0], touch_down[1]
                if _in_rect(BTN_HELLO, x, y):
                    send_text("hello")
                elif _in_rect(BTN_PING, x, y):
                    send_text("ping")
                elif _in_rect(BTN_CLEAR, x, y):
                    messages[:] = []
                    status = "CLEARED"
                dirty = True
            touching = False
            touch_down = None
            max_d2 = 0

        if bt is not None:
            try:
                connected = bool(bt.is_connected())
            except Exception:
                connected = False
            try:
                while True:
                    ev = bt.poll_control()
                    if ev is None:
                        break
                    key, _value = ev
                    if key == "home":
                        print("[bitchat] BLE home")
                        return
                    if key == "open":
                        name = bt.get_control_text("app")
                        try:
                            import ble_bus
                            ble_bus.request_open(name)
                        except Exception:
                            pass
                        return
                    if key == "send":
                        text = bt.get_control_text("msg")
                        send_text(text)
                        try:
                            bt.set_control("msg", "")
                        except Exception:
                            pass
                        dirty = True
                    elif key == "clear":
                        messages[:] = []
                        status = "CLEARED"
                        dirty = True
            except Exception as e:
                print("[bitchat] BLE poll failed:", e)
            try:
                while True:
                    data = bt.wait_receive(0)
                    if data is None:
                        break
                    text = _clean_text(data, 120)
                    if text:
                        add_message(messages, "RX: " + text)
                        status = "NEW MESSAGE"
                        dirty = True
            except Exception as e:
                print("[bitchat] receive failed:", e)

        if boot.pressed():
            if boot_down is None:
                boot_down = now
            elif time.ticks_diff(now, boot_down) >= 1200:
                print("[bitchat] exiting")
                return
        else:
            if boot_down is not None:
                held = time.ticks_diff(now, boot_down)
                boot_down = None
                if held >= 40:
                    messages[:] = []
                    status = "CLEARED"
                    dirty = True

        if last_conn != (1 if connected else 0):
            last_conn = 1 if connected else 0
            if bt is not None:
                try:
                    bt.set_control("status",
                                   "CONNECTED" if connected else "WAITING")
                except Exception:
                    pass
            dirty = True

        if dirty:
            draw_chat(screen, messages, connected, status)
            dirty = False

        time.sleep_ms(20)


if __name__ == "__main__":
    main()
