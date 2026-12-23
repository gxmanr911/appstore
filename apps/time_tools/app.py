"""Timer, alarm and stopwatch in one app for esp-OS.

Pages (tap the tab at the top):
  TIMER     - countdown timer with minute/second adjust and beep
  ALARM     - 3 daily alarms with hour/minute adjust and on/off
  STOPWATCH - start/stop, lap and reset

Controls:
  Tap tabs        - switch page
  Tap buttons     - change values or control the tool
  BOOT short      - switch page (STOP on alarm ring)
  Hold BOOT       - exit back to the app list
"""

import time

_here = __file__.replace("\\", "/")
_app_dir = _here[: _here.rfind("/")] if "/" in _here else "."

import hardware as hw  # noqa: E402

hw.SETTINGS_PATH = (_app_dir + "/settings.json") if _app_dir else "settings.json"

DEFAULTS = {
    "alarms": [[7, 0, False], [8, 0, False], [12, 0, False]],
    "tz_offset_hours": 0,
}

_PAL = hw.palette()
BG = _PAL["bg"]
TEXT = _PAL["text"]
MUTED = _PAL["muted"]
ACCENT = _PAL["accent"]
LINE = _PAL["border"]
WARN = _PAL["danger"]

TAB_W = 96
TAB_H = 34
TAB_Y = 56
TAB_GAP = 6
TABS = (
    ("TIMER", 233 - TAB_W - TAB_GAP - TAB_W // 2),
    ("ALARM", 233 - TAB_W // 2),
    ("WATCH", 233 + TAB_GAP + TAB_W // 2),
)

# Timer buttons
T_MIN_P = (64, 168, 162, 48)
T_MIN_M = (240, 168, 162, 48)
T_SEC_P = (64, 226, 162, 48)
T_SEC_M = (240, 226, 162, 48)
T_START = (153, 294, 160, 52)
T_RESET = (178, 358, 110, 36)

# Alarm buttons
A_PREV = (64, 150, 76, 46)
A_NEXT = (326, 150, 76, 46)
A_H_P = (64, 214, 162, 46)
A_H_M = (240, 214, 162, 46)
A_M_P = (64, 270, 162, 46)
A_M_M = (240, 270, 162, 46)
A_TOGGLE = (153, 332, 160, 46)

# Stopwatch buttons
S_START = (64, 220, 162, 54)
S_LAP = (240, 220, 162, 54)


def _in_rect(rect, x, y):
    return (rect[0] <= x < rect[0] + rect[2] and
            rect[1] <= y < rect[1] + rect[3])


def _draw_tabs(screen, tab):
    for i, (label, x) in enumerate(TABS):
        border = ACCENT if i == tab else LINE
        color = ACCENT if i == tab else MUTED
        screen.rect(x, TAB_Y, TAB_W, TAB_H, border, 2)
        screen.center_text(label, TAB_Y + 10, color, 2, cx=x + TAB_W // 2)


def _fmt_mmss(ms):
    if ms < 0:
        ms = 0
    total = int(ms) // 1000
    mm = total // 60
    ss = total % 60
    return "%02d:%02d" % (mm, ss)


def _fmt_sw(ms):
    if ms < 0:
        ms = 0
    cs = int(ms) // 10
    mm = cs // 6000
    ss = (cs // 100) % 60
    cc = cs % 100
    return "%02d:%02d.%02d" % (mm, ss, cc)


class Beeps:
    """Small speaker helper. Opens the speaker at start, like Radio."""

    def __init__(self):
        self.spk = None
        self._table = None
        self.open()

    def open(self):
        for _try in range(2):
            try:
                spk = hw.Speaker(volume=85)
                if getattr(spk, "ready_flag", True):
                    self.spk = spk
                    try:
                        spk.volume(85)
                    except Exception:
                        pass
                    print("[time_tools] speaker ready")
                    return True
                try:
                    spk.close()
                except Exception:
                    pass
            except Exception as e:
                print("[time_tools] speaker try failed:", e)
            time.sleep_ms(150)
        self.spk = None
        print("[time_tools] speaker NOT ready")
        return False

    def _pcm(self, freq, ms):
        """Make 16 kHz mono 16-bit PCM for a sine tone (fast table look-up)."""
        try:
            import math
        except Exception:
            return None
        if self._table is None:
            tab = []
            for i in range(64):
                tab.append(int(11000.0 * math.sin(
                    6.283185307179586 * i / 64.0)))
            self._table = tab
        tab = self._table
        rate = 16000
        total = int(rate * int(ms) // 1000)
        if total <= 0:
            return b""
        buf = bytearray(total * 2)
        step = freq * 64.0 / rate
        idx = 0.0
        for i in range(total):
            v = tab[int(idx) & 63]
            buf[i * 2] = v & 0xFF
            buf[i * 2 + 1] = (v >> 8) & 0xFF
            idx += step
        return buf

    def tone(self, freq=880, ms=200):
        if self.spk is None or not getattr(self.spk, "ready_flag", True):
            self.open()
        if self.spk is not None:
            pcm = self._pcm(freq, ms)
            if pcm is not None:
                try:
                    self.spk.write(pcm)
                    return True
                except Exception as e:
                    print("[time_tools] pcm write failed:", e)
            try:
                self.spk.tone(freq, ms)
                return True
            except Exception as e:
                print("[time_tools] tone failed:", e)
        time.sleep_ms(ms)
        return False

    def pattern(self, count=3):
        for _i in range(count):
            self.tone(880, 160)
            time.sleep_ms(120)


def draw_timer(screen, tab, left_ms, running, message):
    screen.clear(BG)
    screen.center_text("TIME TOOLS", 18, ACCENT, 3)
    _draw_tabs(screen, tab)
    screen.center_text(_fmt_mmss(left_ms), 96, ACCENT, 5, cx=233)
    if message:
        screen.center_text(message, 142, MUTED, 2)
    for rect, label in (
            (T_MIN_P, "MIN +"), (T_MIN_M, "MIN -"),
            (T_SEC_P, "SEC +"), (T_SEC_M, "SEC -")):
        screen.rect(rect[0], rect[1], rect[2], rect[3], LINE, 2)
        screen.center_text(label, rect[1] + 16, TEXT, 2,
                           cx=rect[0] + rect[2] // 2)
    border = WARN if running else ACCENT
    screen.rect(T_START[0], T_START[1], T_START[2], T_START[3], border, 2)
    screen.center_text("PAUSE" if running else "START",
                       T_START[1] + 17, border, 2, cx=233)
    screen.rect(T_RESET[0], T_RESET[1], T_RESET[2], T_RESET[3], LINE, 2)
    screen.center_text("RESET", T_RESET[1] + 10, MUTED, 2, cx=233)
    screen.center_text("BOOT: PAGE  HOLD: EXIT", 410, MUTED, 2)
    screen.show()


def draw_alarm(screen, tab, alarms, index, now_text, message):
    screen.clear(BG)
    screen.center_text("TIME TOOLS", 18, ACCENT, 3)
    _draw_tabs(screen, tab)
    if now_text:
        screen.center_text("NOW " + now_text, 102, MUTED, 2)
    else:
        screen.center_text("CLOCK NOT SET", 102, WARN, 2)
    if message:
        screen.center_text(message, 122, MUTED, 2)
    hh, mm, on = alarms[index]
    a_text = "%02d:%02d" % (int(hh), int(mm))
    screen.rect(A_PREV[0], A_PREV[1], A_PREV[2], A_PREV[3], LINE, 2)
    screen.center_text("<", A_PREV[1] + 16, ACCENT, 2,
                       cx=A_PREV[0] + A_PREV[2] // 2)
    screen.rect(A_NEXT[0], A_NEXT[1], A_NEXT[2], A_NEXT[3], LINE, 2)
    screen.center_text(">", A_NEXT[1] + 16, ACCENT, 2,
                       cx=A_NEXT[0] + A_NEXT[2] // 2)
    screen.center_text(a_text, 156, ACCENT if on else MUTED, 4, cx=233)
    screen.center_text("%d/3" % (index + 1), 188, MUTED, 2, cx=233)
    for rect, label in (
            (A_H_P, "H +"), (A_H_M, "H -"),
            (A_M_P, "M +"), (A_M_M, "M -")):
        screen.rect(rect[0], rect[1], rect[2], rect[3], LINE, 2)
        screen.center_text(label, rect[1] + 15, TEXT, 2,
                           cx=rect[0] + rect[2] // 2)
    border = ACCENT if on else LINE
    screen.rect(A_TOGGLE[0], A_TOGGLE[1], A_TOGGLE[2], A_TOGGLE[3], border, 2)
    screen.center_text("ON" if on else "OFF", A_TOGGLE[1] + 15, border, 2,
                       cx=233)
    screen.center_text("BOOT: PAGE  HOLD: EXIT", 418, MUTED, 1)
    screen.show()


def update_timer_time(screen, left_ms):
    """Redraw only the big timer digits while counting down."""
    screen.fill_rect(63, 90, 340, 44, BG)
    screen.center_text(_fmt_mmss(left_ms), 96, ACCENT, 5, cx=233)
    screen.show()


def update_sw_time(screen, sw_ms):
    """Redraw only the big stopwatch digits while running."""
    screen.fill_rect(63, 92, 340, 44, BG)
    screen.center_text(_fmt_sw(sw_ms), 104, ACCENT, 4, cx=233)
    screen.show()


def update_timer_set(screen, left_ms, message):
    """Redraw only the timer digits and message after MIN/SEC change."""
    screen.fill_rect(63, 90, 340, 44, BG)
    screen.center_text(_fmt_mmss(left_ms), 96, ACCENT, 5, cx=233)
    screen.fill_rect(60, 138, 346, 20, BG)
    if message:
        screen.center_text(message, 142, MUTED, 2)
    screen.show()


def update_alarm_view(screen, alarms, index, message):
    """Redraw only alarm time, index, ON/OFF and message."""
    hh, mm, on = alarms[index]
    a_text = "%02d:%02d" % (int(hh), int(mm))
    screen.fill_rect(63, 148, 340, 46, BG)
    screen.center_text(a_text, 156, ACCENT if on else MUTED, 4, cx=233)
    screen.fill_rect(180, 184, 106, 22, BG)
    screen.center_text("%d/3" % (index + 1), 188, MUTED, 2, cx=233)
    screen.fill_rect(150, 329, 166, 52, BG)
    border = ACCENT if on else LINE
    screen.rect(A_TOGGLE[0], A_TOGGLE[1], A_TOGGLE[2], A_TOGGLE[3],
                border, 2)
    screen.center_text("ON" if on else "OFF", A_TOGGLE[1] + 15, border, 2,
                       cx=233)
    screen.fill_rect(60, 118, 346, 20, BG)
    if message:
        screen.center_text(message, 122, MUTED, 2)
    screen.show()


def draw_sw(screen, tab, sw_ms, running, laps, message):
    screen.clear(BG)
    screen.center_text("TIME TOOLS", 18, ACCENT, 3)
    _draw_tabs(screen, tab)
    screen.center_text(_fmt_sw(sw_ms), 104, ACCENT, 4, cx=233)
    border = WARN if running else ACCENT
    screen.rect(S_START[0], S_START[1], S_START[2], S_START[3], border, 2)
    screen.center_text("STOP" if running else "START",
                       S_START[1] + 19, border, 2, cx=145)
    screen.rect(S_LAP[0], S_LAP[1], S_LAP[2], S_LAP[3], LINE, 2)
    screen.center_text("LAP" if running else "RESET",
                       S_LAP[1] + 19, TEXT, 2, cx=321)
    if message:
        screen.center_text(message, 150, MUTED, 2)
    y = 294
    for i, lap in enumerate(laps[:3]):
        screen.center_text("L%d  %s" % (len(laps) - i, _fmt_sw(lap)),
                           y, TEXT, 2)
        y += 24
    screen.center_text("BOOT: PAGE  HOLD: EXIT", 410, MUTED, 2)
    screen.show()


def _clock_now(time_helper):
    try:
        t = time.localtime()
        if t[0] < 2020:
            return None
        return (t[0], t[1], t[2], t[3], t[4], t[5])
    except Exception:
        return None


def main():
    screen = hw.Screen(auto_refresh=False)
    touch = hw.TouchPad()
    boot = hw.Button()
    settings = hw.load_settings(DEFAULTS)
    alarms = settings.get("alarms")
    if not isinstance(alarms, list) or len(alarms) < 3:
        alarms = [list(a) for a in DEFAULTS["alarms"]]
    alarms = [list(a) + [False, False, False][:3 - len(a)] for a in alarms[:3]]
    try:
        tz = float(settings.get("tz_offset_hours", 0))
    except Exception:
        tz = 0.0
    time_helper = hw.Time(tz)
    beeps = Beeps()

    # Sync the clock with NTP once if WiFi is available.
    try:
        wifi = hw.WiFi()
    except Exception:
        wifi = None
    if wifi is not None:
        try:
            if not wifi.is_connected():
                wifi.connect()
            time_helper.sync(tz_offset_hours=tz, timeout_s=4)
        except Exception as e:
            print("[time_tools] ntp skip:", e)

    tab = 0
    dirty = True
    message = ""

    # Timer state
    timer_left_ms = 5 * 60 * 1000
    timer_running = False
    timer_start_tick = 0
    timer_done = False

    # Alarm state
    alarm_index = 0
    last_fire_key = None
    ringing = False
    ring_start = 0
    ring_phase = 0
    ring_next = 0

    # Stopwatch state
    sw_running = False
    sw_accum_ms = 0
    sw_start_tick = 0
    laps = []

    def save_alarms():
        settings["alarms"] = [[int(a[0]), int(a[1]), bool(a[2])]
                              for a in alarms]
        try:
            hw.save_settings(settings)
        except Exception as e:
            print("[time_tools] save failed:", e)

    def current_timer_left():
        if not timer_running:
            return timer_left_ms
        dt = time.ticks_diff(time.ticks_ms(), timer_start_tick)
        left = timer_left_ms - dt
        return left if left > 0 else 0

    def pause_timer():
        nonlocal timer_left_ms, timer_running
        if timer_running:
            timer_left_ms = current_timer_left()
            timer_running = False

    def current_sw_ms():
        if not sw_running:
            return sw_accum_ms
        return sw_accum_ms + time.ticks_diff(time.ticks_ms(), sw_start_tick)

    touching = False
    touch_down = None
    last_seen = 0
    max_d2 = 0
    boot_down = None
    last_tick_draw = 0
    last_second = -1

    while True:
        now = time.ticks_ms()

        # Timer countdown.
        if timer_running and current_timer_left() <= 0:
            timer_left_ms = 0
            timer_running = False
            timer_done = True
            message = "TIME UP"
            dirty = True
            print("[time_tools] timer done")
            beeps.pattern(3)


        # Alarm check once per second.
        clock = _clock_now(time_helper)
        if clock is not None:
            y, mo, d, hh, mm, ss = clock
            if ss != last_second:
                last_second = ss
                if tab == 1:
                    dirty = True
                if not ringing and ss < 5:
                    for i, alarm in enumerate(alarms):
                        if bool(alarm[2]) and alarm[0] == hh and alarm[1] == mm:
                            key = (y, mo, d, hh, mm, i)
                            if key != last_fire_key:
                                last_fire_key = key
                                ringing = True
                                ring_start = now
                                ring_phase = 0
                                ring_next = now
                                print("[time_tools] alarm ring", i + 1)
                                dirty = True
                            break

        # Alarm ring loop: beep until tap, BOOT or 60 seconds.
        if ringing:
            if time.ticks_diff(now, ring_start) >= 60000:
                ringing = False
                message = "ALARM STOPPED"
                dirty = True
            elif time.ticks_diff(now, ring_next) >= 0:
                ring_phase += 1
                ring_next = time.ticks_ms() + 380
                beeps.tone(880 if (ring_phase % 2) else 620, 260)
            p = touch.read()
            if p is not None:
                while touch.read() is not None:
                    time.sleep_ms(20)
                ringing = False
                message = "ALARM STOPPED"
                dirty = True
            if boot.pressed():
                ringing = False
                message = "ALARM STOPPED"
                dirty = True
                boot_down = time.ticks_ms()
                time.sleep_ms(200)
            # Draw the alarm banner over the current page.
            if dirty:
                y, mo, d, hh, mm, ss = clock if clock else (0, 0, 0, 0, 0, 0)
                screen.clear(BG)
                screen.center_text("ALARM!", 150, WARN, 4)
                screen.center_text("%02d:%02d" % (hh, mm), 220,
                                   ACCENT, 4)
                screen.center_text("TAP TO STOP", 290, MUTED, 2)
                screen.show()
                dirty = False
            time.sleep_ms(20)
            continue

        # Touch.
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
                if TAB_Y <= ty < TAB_Y + TAB_H:
                    new_tab = None
                    for i, (label, x) in enumerate(TABS):
                        if x <= tx < x + TAB_W:
                            new_tab = i
                            break
                    if new_tab is not None and new_tab != tab:
                        tab = new_tab
                        message = ""
                        dirty = True
                elif tab == 0:
                    if _in_rect(T_START, tx, ty):
                        if timer_running:
                            pause_timer()
                        elif timer_left_ms <= 0:
                            timer_left_ms = 0
                            timer_running = False
                        else:
                            timer_running = True
                            timer_done = False
                            timer_start_tick = now
                            message = ""
                        dirty = True
                    elif _in_rect(T_RESET, tx, ty):
                        timer_running = False
                        timer_left_ms = 5 * 60 * 1000
                        timer_done = False
                        message = ""
                        dirty = True
                    elif not timer_running:
                        changed = 0
                        if _in_rect(T_MIN_P, tx, ty):
                            changed = 60000
                        elif _in_rect(T_MIN_M, tx, ty):
                            changed = -60000
                        elif _in_rect(T_SEC_P, tx, ty):
                            changed = 10000
                        elif _in_rect(T_SEC_M, tx, ty):
                            changed = -10000
                        if changed:
                            timer_left_ms += changed
                            if timer_left_ms < 0:
                                timer_left_ms = 0
                            if timer_left_ms > 99 * 60000:
                                timer_left_ms = 99 * 60000
                            timer_done = False
                            message = ""
                            update_timer_set(screen, timer_left_ms, message)
                elif tab == 1:
                    if _in_rect(A_PREV, tx, ty):
                        alarm_index = (alarm_index - 1) % 3
                        message = ""
                        update_alarm_view(screen, alarms, alarm_index, message)
                    elif _in_rect(A_NEXT, tx, ty):
                        alarm_index = (alarm_index + 1) % 3
                        message = ""
                        update_alarm_view(screen, alarms, alarm_index, message)
                    else:
                        alarm = alarms[alarm_index]
                        if _in_rect(A_H_P, tx, ty):
                            alarm[0] = (int(alarm[0]) + 1) % 24
                            save_alarms()
                            update_alarm_view(screen, alarms, alarm_index,
                                              message)
                        elif _in_rect(A_H_M, tx, ty):
                            alarm[0] = (int(alarm[0]) - 1) % 24
                            save_alarms()
                            update_alarm_view(screen, alarms, alarm_index,
                                              message)
                        elif _in_rect(A_M_P, tx, ty):
                            alarm[1] = (int(alarm[1]) + 5) % 60
                            save_alarms()
                            update_alarm_view(screen, alarms, alarm_index,
                                              message)
                        elif _in_rect(A_M_M, tx, ty):
                            alarm[1] = (int(alarm[1]) - 5) % 60
                            save_alarms()
                            update_alarm_view(screen, alarms, alarm_index,
                                              message)
                        elif _in_rect(A_TOGGLE, tx, ty):
                            alarm[2] = not bool(alarm[2])
                            save_alarms()
                            message = "ALARM %d ON" % (alarm_index + 1) \
                                if alarm[2] else "ALARM %d OFF" % (alarm_index + 1)
                            update_alarm_view(screen, alarms, alarm_index,
                                              message)
                else:
                    if _in_rect(S_START, tx, ty):
                        if sw_running:
                            sw_accum_ms = current_sw_ms()
                            sw_running = False
                        else:
                            sw_start_tick = now
                            sw_running = True
                        message = ""
                        dirty = True
                    elif _in_rect(S_LAP, tx, ty):
                        if sw_running:
                            laps.insert(0, current_sw_ms())
                            if len(laps) > 3:
                                laps = laps[:3]
                            dirty = True
                        else:
                            if sw_accum_ms > 0:
                                sw_accum_ms = 0
                                laps = []
                                message = "RESET"
                            dirty = True
            touching = False
            touch_down = None
            max_d2 = 0

        # BOOT: short switches page; hold exits.
        if boot.pressed():
            if boot_down is None:
                boot_down = now
            elif time.ticks_diff(now, boot_down) >= 1200:
                print("[time_tools] exiting")
                return
        else:
            if boot_down is not None:
                held = time.ticks_diff(now, boot_down)
                boot_down = None
                if held >= 40:
                    tab = (tab + 1) % 3
                    message = ""
                    dirty = True

        if dirty:
            if tab == 0:
                draw_timer(screen, tab, current_timer_left(),
                           timer_running, message)
            elif tab == 1:
                now_text = ""
                if clock is not None:
                    now_text = "%02d:%02d" % (clock[3], clock[4])
                draw_alarm(screen, tab, alarms, alarm_index,
                           now_text, message)
            else:
                draw_sw(screen, tab, current_sw_ms(), sw_running,
                        laps, message)
            dirty = False
            last_tick_draw = now
        elif tab == 2 and sw_running:
            # Only refresh the digits area. No full screen redraw.
            if time.ticks_diff(now, last_tick_draw) >= 80:
                last_tick_draw = now
                update_sw_time(screen, current_sw_ms())
        elif tab == 0 and timer_running:
            if time.ticks_diff(now, last_tick_draw) >= 500:
                last_tick_draw = now
                update_timer_time(screen, current_timer_left())

        time.sleep_ms(20)


if __name__ == "__main__":
    main()
