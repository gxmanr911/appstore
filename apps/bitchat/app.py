"""BitChat public chat for esp-OS.

Speaks the BitChat BLE public mesh protocol used by the BitChat phone apps:
- advertises the BitChat service UUID
- sends signed announce packets with our nickname and Ed25519 key
- sends and receives public broadcast messages (type 0x02)
- reassembles incoming fragment packets

Private encrypted messages need the Noise XX handshake and are not supported.

Controls:
  On-screen HELLO / PING / CLEAR buttons
  BLEManager "Message" text box + SEND and CLEAR buttons
  BOOT short - clear chat
  Hold BOOT  - exit back to the app list
"""

import sys
import time

_here = __file__.replace("\\", "/")
_app_dir = _here[: _here.rfind("/")] if "/" in _here else "."

import hardware as hw  # noqa: E402
import bitproto as bp  # noqa: E402

_PAL = hw.palette()
BG = _PAL["bg"]
TEXT = _PAL["text"]
MUTED = _PAL["muted"]
ACCENT = _PAL["accent"]
LINE = _PAL["border"]
WARN = _PAL["danger"]

MAX_MESSAGES = 5
MAX_TEXT_BYTES = 120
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
        screen.center_text("BITCHAT LINK UP", 46, MUTED, 2)
    else:
        screen.center_text("WAITING FOR BITCHAT", 46, MUTED, 2)
    if status:
        screen.center_text(_clip(screen, status, 340), 68,
                           WARN if "NO " in str(status) or "WAIT" in str(status)
                           else MUTED, 2)

    screen.rect(58, 92, 350, 230, LINE, 2)
    y = 104
    if not messages:
        screen.center_text("PUBLIC CHAT", 170, MUTED, 2)
        screen.center_text("CHAT WITH BITCHAT APPS", 198, MUTED, 1)
        screen.center_text("ON PHONES AND TABLETS", 214, MUTED, 1)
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


def update_chat_status(screen, connected, status):
    """Redraw only the link and status lines."""
    screen.fill_rect(40, 40, 386, 44, BG)
    if connected:
        screen.center_text("BITCHAT LINK UP", 46, MUTED, 2)
    else:
        screen.center_text("WAITING FOR BITCHAT", 46, MUTED, 2)
    if status:
        screen.center_text(_clip(screen, status, 340), 68,
                           WARN if "NO " in str(status) or "WAIT" in str(status)
                           else MUTED, 2)
    screen.show()


def update_chat_messages(screen, messages):
    """Redraw only the inside of the chat box."""
    screen.fill_rect(60, 94, 346, 226, BG)
    y = 104
    if not messages:
        screen.center_text("PUBLIC CHAT", 170, MUTED, 2)
        screen.center_text("CHAT WITH BITCHAT APPS", 198, MUTED, 1)
        screen.center_text("ON PHONES AND TABLETS", 214, MUTED, 1)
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
    screen.show()


def _make_identity(bt):
    raw = b""
    try:
        import machine
        raw = bytes(machine.unique_id())
    except Exception:
        raw = b""
    if not raw and bt is not None:
        try:
            raw = str(bt.address()).encode()
        except Exception:
            raw = b""
    if not raw:
        raw = b"esp-os-bitchat"
    seed = bp.sha256(b"esp-os-bitchat-v1\x00" + raw)
    expanded, signing_pub = bp.keypair(seed)
    noise_pub = signing_pub
    peer_id = bp.sha256(noise_pub)[:8]
    nickname = "ESP-" + peer_id[:2].hex().upper()
    return expanded, signing_pub, noise_pub, peer_id, nickname


def open_bitchat_ble(hw, bt_name):
    """Return (bt, ready). Rebuild the shared BLE object if it is old."""
    bt = None
    ready = False
    try:
        bt = hw.get_bluetooth(bt_name)
    except Exception as e:
        print("[bitchat] BLE get failed:", e)
        bt = None

    def is_ready(obj):
        if obj is None or getattr(obj, "ble", None) is None:
            return False
        try:
            return bool(getattr(obj, "bitchat_ready", lambda: False)())
        except Exception:
            return False

    if is_ready(bt):
        return bt, True

    cfg = getattr(hw, "config", None)
    try:
        if (bt is None and cfg is not None and
                hasattr(cfg, "BLUETOOTH_ENABLED") and
                not bool(cfg.BLUETOOTH_ENABLED)):
            return None, False
    except Exception:
        pass

    # The shared BLE object may come from an older settings/hardware.py that
    # has no BitChat service. Close it and start BLE with this app's copy.
    if bt is not None:
        print("[bitchat] rebuilding BLE for BitChat GATT")
        try:
            bt.close()
        except Exception as e:
            print("[bitchat] close old BLE failed:", e)
    try:
        new_bt = hw.Bluetooth(bt_name)
    except Exception as e:
        print("[bitchat] BLE rebuild failed:", e)
        return None, False
    if getattr(new_bt, "ble", None) is None:
        print("[bitchat] BLE rebuild init failed")
        return None, False
    try:
        import ble_bus
        ble_bus.clear_bt()
        ble_bus.set_bt(new_bt)
    except Exception as e:
        print("[bitchat] ble_bus update failed:", e)
    ready = is_ready(new_bt)
    print("[bitchat] BLE rebuilt, ready:", ready)
    return new_bt, ready


def main():
    screen = hw.Screen(auto_refresh=False)
    touch = hw.TouchPad()
    boot = hw.Button()
    messages = []
    status = ""
    peers = {}
    dirty = True
    msg_dirty = False
    status_dirty = False

    bt = None
    ble_ok = False
    try:
        bt_name = str(getattr(getattr(hw, "config", None),
                              "BLUETOOTH_NAME", "ESP-OS") or "ESP-OS")
        bt, ble_ok = open_bitchat_ble(hw, bt_name)
        if bt is not None and getattr(bt, "ble", None) is not None:
            bt.clear_app_controls()
            bt.add_control("msg", "text", label="Message", max_bytes=64)
            bt.add_control("send", "button", label="SEND", value=0)
            bt.add_control("clear", "button", label="CLEAR", value=0)
            bt.set_control("status", "BITCHAT READY")
            bt.refresh_controls()
        else:
            bt = None
            ble_ok = False
    except Exception as e:
        print("[bitchat] BLE setup failed:", e)
        bt = None
        ble_ok = False
    if bt is None:
        status = "BLE OFF"
    elif not ble_ok:
        status = "NO BITCHAT GATT"
    else:
        status = "STARTING"

    expanded, signing_pub, noise_pub, peer_id, nickname = _make_identity(bt)
    announce_frame = None
    announce_ts = 0
    clock_base_ms = None
    clock_ticks = None
    last_announce_send = None
    was_connected = False
    rx_buf = bytearray()
    frags = {}

    def clock_set():
        return clock_base_ms is not None

    def now_ms():
        if clock_base_ms is None:
            return 0
        try:
            dt = time.ticks_diff(time.ticks_ms(), clock_ticks)
        except Exception:
            dt = 0
        return clock_base_ms + max(0, dt)

    def set_clock_from_packet(ts):
        nonlocal clock_base_ms, clock_ticks, announce_frame, announce_ts
        try:
            ts = int(ts)
        except Exception:
            return
        if ts < 1500000000000:
            return
        if clock_base_ms is None:
            clock_base_ms = ts
            clock_ticks = time.ticks_ms()
            announce_frame = None
            announce_ts = 0
            print("[bitchat] clock from peer:", ts)
        else:
            diff = ts - now_ms()
            if diff > 30000 or diff < -30000:
                clock_base_ms = ts
                clock_ticks = time.ticks_ms()
                announce_frame = None
                announce_ts = 0

    def send_announce(force=False):
        nonlocal announce_frame, announce_ts, last_announce_send, status
        if bt is None or not ble_ok or not clock_set():
            return False
        now = time.ticks_ms()
        ts = now_ms()
        if (announce_frame is None or abs(ts - announce_ts) > 240000):
            payload = bp.announce_payload(nickname, noise_pub, signing_pub)
            announce_frame = bp.sign_and_encode(
                expanded, bp.TYPE_ANNOUNCE, peer_id, ts, payload,
                ttl=bp.MESSAGE_TTL)
            announce_ts = ts
            print("[bitchat] signed announce", nickname)
        if (not force and last_announce_send is not None and
                time.ticks_diff(now, last_announce_send) < 1800):
            return False
        sent = bt.bitchat_send(announce_frame)
        last_announce_send = now
        if sent:
            print("[bitchat] announce sent")
        return sent > 0

    def send_text(text):
        nonlocal status, msg_dirty, status_dirty
        text = _clean_text(text, 100)
        if not text:
            return
        if bt is None or not ble_ok:
            status = "NO BLE"
            status_dirty = True
            return
        if not clock_set():
            status = "WAIT FOR BITCHAT APP"
            status_dirty = True
            return
        data = text.encode("utf-8")
        if len(data) > MAX_TEXT_BYTES:
            data = data[:MAX_TEXT_BYTES]
            text = data.decode("utf-8", "ignore")
        status = "SIGNING..."
        update_chat_status(screen, bt.bitchat_connected(), status)
        send_announce(force=True)
        frame = bp.sign_and_encode(
            expanded, bp.TYPE_MESSAGE, peer_id, now_ms(), data,
            ttl=bp.MESSAGE_TTL)
        try:
            sent = bt.bitchat_send(frame)
        except Exception as e:
            print("[bitchat] send failed:", e)
            sent = 0
        add_message(messages, "ME: " + text)
        if sent:
            status = "SENT"
        else:
            status = "NO BLE LINK"
            add_message(messages, "NO BLE LINK")
        try:
            bt.set_control("status", status)
        except Exception:
            pass
        msg_dirty = True
        status_dirty = True

    def handle_fragment(pkt):
        payload = pkt.get("payload") or b""
        if len(payload) < 13:
            return None
        fid = bytes(payload[:8])
        idx = int.from_bytes(payload[8:10], "big")
        total = int.from_bytes(payload[10:12], "big")
        if total <= 0 or total > 64:
            return None
        if len(frags) > 16:
            frags.clear()
        key = bytes(pkt.get("sender") or b"") + fid
        entry = frags.get(key)
        if entry is None or entry.get("total") != total:
            entry = {"total": total, "type": payload[12], "chunks": {}}
            frags[key] = entry
        entry["chunks"][idx] = bytes(payload[13:])
        if len(entry["chunks"]) < total:
            return None
        try:
            inner = b"".join(entry["chunks"][i] for i in range(total))
        except Exception:
            frags.pop(key, None)
            return None
        frags.pop(key, None)
        return bp.decode_packet(inner)

    def handle_packet(pkt, depth=0):
        nonlocal status, msg_dirty, status_dirty
        if pkt is None:
            return
        ptype = pkt.get("type")
        sender = pkt.get("sender") or b""
        set_clock_from_packet(pkt.get("timestamp", 0))
        if ptype == bp.TYPE_FRAGMENT:
            if depth < 2:
                inner = handle_fragment(pkt)
                if inner is not None:
                    handle_packet(inner, depth + 1)
            return
        if sender == peer_id:
            return
        if ptype == bp.TYPE_ANNOUNCE:
            nick, noise, signing = bp.parse_announcement(pkt.get("payload") or b"")
            if noise is None:
                return
            pid = bp.sha256(noise)[:8]
            if nick:
                peers[pid] = nick
                status = "PEER " + _clean_text(nick, 20)
                print("[bitchat] peer:", nick, pid[:4].hex())
                send_announce(force=True)
            status_dirty = True
        elif ptype == bp.TYPE_MESSAGE:
            content = _clean_text(pkt.get("payload") or b"", 160)
            if not content:
                return
            name = peers.get(sender)
            if not name:
                name = "PEER-" + sender[:2].hex().upper()
            add_message(messages, name + ": " + content)
            status = "NEW MESSAGE"
            msg_dirty = True
            status_dirty = True
        elif ptype in (bp.TYPE_NOISE_HANDSHAKE, bp.TYPE_NOISE_ENCRYPTED):
            # Encrypted private messages are not supported.
            return

    def process_rx():
        nonlocal msg_dirty, status_dirty, status
        while len(rx_buf) > 0:
            first = rx_buf[0]
            if first not in (1, 2):
                # Drop leading padding bytes from long BLE frames.
                pad = first
                if (1 <= pad <= 255 and len(rx_buf) >= pad and
                        all(b == pad for b in rx_buf[:pad])):
                    del rx_buf[:pad]
                    continue
                del rx_buf[0]
                continue
            size = bp.expected_frame_size(rx_buf)
            if size is None or len(rx_buf) < size:
                if len(rx_buf) > 4096:
                    del rx_buf[:]
                return
            frame = bytes(rx_buf[:size])
            del rx_buf[:size]
            pkt = bp.decode_packet(frame)
            if pkt is not None:
                handle_packet(pkt)

    # Initial draw before first loop.
    draw_chat(screen, messages, False, status)
    msg_dirty = False
    status_dirty = False

    touching = False
    touch_down = None
    last_seen = 0
    max_d2 = 0
    boot_down = None
    dirty = False
    last_conn = None
    last_clock = None
    last_announce_check = 0

    while True:
        now = time.ticks_ms()

        if bt is not None and ble_ok:
            try:
                while True:
                    chunk = bt.bitchat_receive()
                    if chunk is None:
                        break
                    rx_buf.extend(chunk)
                if len(rx_buf) > 0:
                    process_rx()
            except Exception as e:
                print("[bitchat] rx failed:", e)

            try:
                connected = bool(bt.bitchat_connected())
            except Exception:
                connected = False
            if connected != was_connected:
                was_connected = connected
                if connected:
                    status = "LINK UP"
                    last_announce_send = None
                else:
                    status = "LINK LOST"
                status_dirty = True
            if connected and clock_set():
                if (last_announce_send is None or
                        time.ticks_diff(now, last_announce_send) >= 1800):
                    send_announce()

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
                    msg_dirty = True
                    status_dirty = True
            touching = False
            touch_down = None
            max_d2 = 0

        if bt is not None:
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
                    elif key == "clear":
                        messages[:] = []
                        status = "CLEARED"
                        msg_dirty = True
                        status_dirty = True
            except Exception as e:
                print("[bitchat] BLE poll failed:", e)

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
                    msg_dirty = True
                    status_dirty = True

        if dirty:
            connected = bool(bt is not None and ble_ok and was_connected)
            draw_chat(screen, messages, connected, status)
            dirty = False
            msg_dirty = False
            status_dirty = False
        else:
            connected = bool(bt is not None and ble_ok and was_connected)
            if msg_dirty:
                update_chat_messages(screen, messages)
                msg_dirty = False
            if status_dirty:
                update_chat_status(screen, connected, status)
                status_dirty = False

        time.sleep_ms(15)


if __name__ == "__main__":
    main()
