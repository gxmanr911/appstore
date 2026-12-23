"""Device info app for esp-OS.

Shows board, firmware, chip ID, CPU, flash, RAM, battery, and network info.

Controls:
  Tap screen  - switch page (SYSTEM / NETWORK)
  BOOT button - refresh values (redraw once)
  Hold BOOT   - exit back to the app list
"""

import sys
import time

_here = __file__.replace("\\", "/")
import hardware as hw  # noqa: E402


_PAL = hw.palette()
BG = _PAL["bg"]
TEXT = _PAL["text"]
MUTED = _PAL["muted"]
ACCENT = _PAL["accent"]
LINE = _PAL["border"]
WARN = _PAL["danger"]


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


def _firmware_short(info):
    try:
        version = sys.implementation.version
        if isinstance(version, tuple) and len(version) >= 3:
            return "MicroPython %d.%d.%d" % (
                version[0], version[1], version[2])
        if version:
            return "MicroPython " + str(version)
    except Exception:
        pass
    return info.firmware()


def _uptime_text(ms):
    try:
        seconds = int(ms) // 1000
    except Exception:
        return "--"
    if seconds < 0:
        seconds = 0
    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    secs = seconds % 60
    if hours > 0:
        return "%dh %02dm" % (hours, minutes)
    if minutes > 0:
        return "%dm %02ds" % (minutes, secs)
    return "%ds" % secs


def _draw_header(screen, page_name):
    screen.clear(BG)
    screen.center_text("DEVICE INFO", 34, ACCENT, 3)
    screen.center_text(page_name, 58, MUTED, 2)
    screen.fill_rect(78, 76, 310, 2, LINE)


def _draw_row(screen, index, label, value):
    y = 86 + index * 38
    screen.rect(64, y, 338, 30, LINE, 2)
    screen.text(label, 78, y + 8, MUTED, None, 2)
    max_w = 390 - (78 + screen.text_width(label, 2) + 8)
    value = _clip(screen, value, max_w)
    screen.text_right(value, 390, y + 8, TEXT, None, 2)


def _draw_footer(screen):
    screen.center_text("TAP: PAGE   BOOT: REFRESH", 372, MUTED, 2)
    screen.center_text("HOLD BOOT: EXIT", 394, MUTED, 2)


def draw_system(screen, info, battery):
    _draw_header(screen, "SYSTEM")
    st = info.storage("/")
    mem = info.memory()
    freq = info.frequency()
    cpu = ("%d MHz" % (freq // 1000000)) if freq else "--"
    flash = "%s/%s %d%%" % (
        hw.format_bytes(st.get("used", 0)),
        hw.format_bytes(st.get("total", 0)),
        st.get("percent", 0))
    ram = "%d/%d KB %d%%" % (
        mem.get("used", 0) // 1024,
        mem.get("total", 0) // 1024,
        mem.get("percent", 0))
    try:
        pct = battery.percent()
        volts = battery.voltage()
        bat = "%d%% %.2fV%s" % (
            pct, volts, " CHG" if battery.charging() else "")
    except Exception:
        bat = "--"
    rows = (
        ("BOARD", "ESP32-S3 " + str(info.board)),
        ("FW", _firmware_short(info)),
        ("CHIP ID", info.unique_id() or "--"),
        ("CPU", cpu),
        ("FLASH", flash),
        ("RAM", ram),
        ("BATTERY", bat),
    )
    for i in range(len(rows)):
        _draw_row(screen, i, rows[i][0], rows[i][1])
    _draw_footer(screen)
    screen.show()


def draw_network(screen, wifi):
    _draw_header(screen, "NETWORK")
    try:
        connected = wifi.is_connected()
        ip = wifi.ip() if connected else "--"
        rssi = ("%d dBm" % wifi.rssi()) if connected else "--"
    except Exception:
        connected = False
        ip = "--"
        rssi = "--"
    status = "CONNECTED" if connected else "OFFLINE"
    if connected:
        status_color = TEXT
    else:
        status_color = WARN
    rows = (
        ("WIFI", status, status_color),
        ("IP", ip, TEXT),
        ("SIGNAL", rssi, TEXT),
        ("UPTIME", _uptime_text(hw.DeviceInfo().uptime_ms()), TEXT),
    )
    for i in range(len(rows)):
        y = 86 + i * 38
        screen.rect(64, y, 338, 30, LINE, 2)
        screen.text(rows[i][0], 78, y + 8, MUTED, None, 2)
        max_w = 390 - (78 + screen.text_width(rows[i][0], 2) + 8)
        value = _clip(screen, rows[i][1], max_w)
        screen.text_right(value, 390, y + 8, rows[i][2], None, 2)
    _draw_footer(screen)
    screen.show()


def main():
    screen = hw.Screen(auto_refresh=False)
    touch = hw.TouchPad()
    boot = hw.Button()
    battery = hw.Battery()
    wifi = hw.WiFi()
    info = hw.DeviceInfo()

    page = 0
    dirty = True
    prev_touch = None
    touch_down = None
    touch_moved = False
    boot_down = None

    while True:
        now = time.ticks_ms()

        # Tap switches page.
        p = touch.read()
        if p is not None:
            if prev_touch is None:
                touch_down = p
                touch_moved = False
            elif touch_down is not None:
                dx = p[0] - touch_down[0]
                dy = p[1] - touch_down[1]
                if dx * dx + dy * dy > 900:
                    touch_moved = True
            prev_touch = p
        elif prev_touch is not None:
            if touch_down is not None and not touch_moved:
                page = 1 - page
                dirty = True
            prev_touch = None
            touch_down = None

        # BOOT: press refreshes; hold exits to the app list.
        if boot.pressed():
            if boot_down is None:
                boot_down = now
            elif time.ticks_diff(now, boot_down) >= 1200:
                print("[device_info] exiting to app list")
                return
        else:
            if boot_down is not None:
                held = time.ticks_diff(now, boot_down)
                boot_down = None
                if held >= 40:
                    dirty = True

        if dirty:
            if page == 0:
                draw_system(screen, info, battery)
            else:
                draw_network(screen, wifi)
            dirty = False

        time.sleep_ms(30)


if __name__ == "__main__":
    main()
