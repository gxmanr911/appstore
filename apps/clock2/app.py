"""Clock 2 - Oats Jenkins' better clock for esp-OS.

Concept by Oats Jenkins (YouTube: "I Made a BETTER Clock").
App for esp-OS by Freebuff.

How it shows the time:
  The day has 20 hours instead of 24.
  Each hour has 20 minutes instead of 60.
  Each minute has 20 seconds instead of 60.
  One "clock 2" hour is 72 real minutes.
  One "clock 2" minute is 3.6 real minutes (216 real seconds).

  The screen shows the time like H:MM:SSS, where:
    H   = 1..20
    MM  = 01..20
    SSS = 001..216 (real seconds left in this "minute")

  Two markers move on loops around the clock:
    inner loop marker = hours
    outer loop marker = minutes

  Day is 06:00 to 18:00 real time. Night is 18:00 to 06:00.
  A sun shows in the day. A moon shows at night.
  The colors change between day and night (from the CSS theme).

Controls:
  BOOT short  - redraw the clock now
  Hold BOOT   - exit to the app list
"""

import time

_here = __file__.replace("\\", "/")
_app_dir = _here[: _here.rfind("/")] if "/" in _here else "."

import hardware as hw  # noqa: E402

hw.SETTINGS_PATH = (_app_dir + "/settings.json") if _app_dir else "settings.json"

import math  # noqa: E402

_PAL = hw.palette()
BG = _PAL["bg"]
TEXT = _PAL["text"]
MUTED = _PAL["muted"]
ACCENT = _PAL["accent"]
LINE = _PAL["border"]
WARN = _PAL["danger"]
WHITE = _PAL["white"]
BLACK = _PAL["black"]

SEC_PER_HOUR = 4320      # 72 real minutes
SEC_PER_MINUTE = 216     # 3.6 real minutes
MINUTES_PER_HOUR = 20
HOURS_PER_DAY = 20

# Outer loop (minutes) and inner loop (hours). Both are horizontal capsules.
OUT_X = 39
OUT_Y = 81
OUT_W = 388
OUT_H = 304
IN_X = 75
IN_Y = 109
IN_W = 316
IN_H = 248

CX = 233
CY = 233

TITLE_Y = 42
HINT_Y = 406
ICON_Y = 162
DIGITS_Y = 206
CREDIT_Y = 256

DIGIT_SCALE = 4


def clock_parts(tod):
    """Split seconds since midnight into Clock 2 values.

    Returns (hrs, mins, secs, text, is_night, hrs_frac, mins_frac).
    hrs and mins are floats as on the original Clock 2 page.
    """
    if tod < 0:
        tod = 0
    hours = tod / float(SEC_PER_HOUR)
    hi = int(hours)
    if hi > HOURS_PER_DAY - 1:
        hi = HOURS_PER_DAY - 1
    left = tod - hi * SEC_PER_HOUR
    minutes = left / float(SEC_PER_MINUTE)
    mi = int(minutes)
    if mi > MINUTES_PER_HOUR - 1:
        mi = MINUTES_PER_HOUR - 1
    secs = left - mi * SEC_PER_MINUTE
    si = int(secs)
    text = "%d:%02d:%03d" % (hi + 1, mi + 1, si + 1)
    # Same day/night rule as the original Clock 2 page.
    is_night = hours < 5 or hours > 15
    h_frac = hours / 20.0
    if h_frac < 0.0:
        h_frac = 0.0
    if h_frac > 1.0:
        h_frac = 1.0
    m_frac = minutes / 20.0
    if m_frac < 0.0:
        m_frac = 0.0
    if m_frac > 1.0:
        m_frac = 1.0
    return hours, minutes, secs, text, is_night, h_frac, m_frac


def stadium_point(x, y, w, h, frac):
    """Point on a horizontal capsule outline. frac 0..1.

    Starts at bottom center and moves right, up the right side, left along
    the top, down the left side and back to bottom center. This is the same
    path direction as the original Clock 2 hands.
    """
    r = h / 2.0
    half = (w - h) / 2.0
    total = 2.0 * (w - h) + 2.0 * math.pi * r
    t = frac * total
    if t < 0.0:
        t = 0.0
    if t > total:
        t = total
    cx = x + w / 2.0
    cy = y + h / 2.0
    # 1. bottom straight: from center to the right arc start
    if t <= half:
        return cx + t, cy + r
    t -= half
    # 2. right half circle: bottom -> right -> top
    arc = math.pi * r
    if t <= arc:
        ang = math.pi / 2.0 - t / r
        return cx + half + r * math.cos(ang), cy + r * math.sin(ang)
    t -= arc
    # 3. top straight: right -> left
    if t <= 2.0 * half:
        return cx + half - t, cy - r
    t -= 2.0 * half
    # 4. left half circle: top -> left -> bottom
    if t <= arc:
        ang = -math.pi / 2.0 + t / r
        return cx - half + r * math.cos(ang), cy + r * math.sin(ang)
    t -= arc
    # 5. bottom straight: left arc end -> center
    return cx - half + t, cy + r


def _colors(is_night):
    """Return (bg, ink, soft, track, track2, hours_c, mins_c, sun_c)."""
    if is_night:
        bg = BG
        ink = TEXT
        soft = MUTED
        track = hw.mix(BG, ACCENT, 0.35)
        track2 = hw.mix(BG, WHITE, 0.22)
        hours_c = ACCENT
        mins_c = WARN
        sun_c = hw.mix(ACCENT, WHITE, 0.5)
    else:
        bg = hw.mix(BG, WHITE, 0.92)
        ink = BG
        soft = hw.mix(BG, WHITE, 0.45)
        track = hw.mix(BLACK, WHITE, 0.35)
        track2 = hw.mix(BLACK, WHITE, 0.55)
        hours_c = hw.mix(ACCENT, BLACK, 0.35)
        mins_c = hw.mix(WARN, BLACK, 0.15)
        sun_c = hw.mix(WARN, WHITE, 0.35)
    return bg, ink, soft, track, track2, hours_c, mins_c, sun_c


def _draw_sun(screen, cx, cy, color):
    screen.circle(cx, cy, 18, color, filled=True)
    for i in range(8):
        ang = i * math.pi / 4.0
        c = math.cos(ang)
        s = math.sin(ang)
        screen.line(int(cx + c * 25), int(cy + s * 25),
                    int(cx + c * 34), int(cy + s * 34), color, 4)


def _draw_moon(screen, cx, cy, color, bg):
    screen.circle(cx, cy, 22, color, filled=True)
    screen.circle(cx + 10, cy - 6, 19, bg, filled=True)


def draw_clock(screen, tod):
    hours, minutes, secs, text, is_night, h_frac, m_frac = clock_parts(tod)
    (bg, ink, soft, track, track2, hours_c, mins_c, sun_c) = _colors(is_night)
    screen.clear(bg)
    screen.center_text("CLOCK 2", TITLE_Y, ink, 3)
    screen.center_text("BY OATS JENKINS", HINT_Y - 2, soft, 2)
    # Loops
    screen.outline_round(OUT_X, OUT_Y, OUT_W, OUT_H, OUT_H // 2, track, 6)
    screen.outline_round(IN_X, IN_Y, IN_W, IN_H, IN_H // 2, track2, 6)
    # Sun or moon
    if is_night:
        _draw_moon(screen, CX, ICON_Y, sun_c, bg)
    else:
        _draw_sun(screen, CX, ICON_Y, sun_c)
    # Digital readout
    screen.center_text(text, DIGITS_Y, ink, DIGIT_SCALE)
    screen.center_text("H:MM:SSS", CREDIT_Y, soft, 2)
    # Markers (hours inner, minutes outer)
    hx, hy = stadium_point(IN_X, IN_Y, IN_W, IN_H, h_frac)
    mx, my = stadium_point(OUT_X, OUT_Y, OUT_W, OUT_H, m_frac)
    screen.circle(int(hx), int(hy), 13, hours_c, filled=True)
    screen.circle(int(hx), int(hy), 5, bg, filled=True)
    screen.circle(int(mx), int(my), 15, mins_c, filled=True)
    screen.circle(int(mx), int(my), 6, bg, filled=True)
    screen.show()
    return text


def _now_tod():
    t = time.localtime()
    return t[3] * 3600 + t[4] * 60 + t[5]


def main():
    screen = hw.Screen(auto_refresh=False)
    boot = hw.Button()
    last_text = None
    last_night = None
    force = True
    print("[clock2] start")
    boot_down = None

    while True:
        now_ms = time.ticks_ms()
        tod = _now_tod()
        _h, _m, _s, text, is_night, _hf, _mf = clock_parts(tod)
        if force or text != last_text or is_night != last_night:
            draw_clock(screen, tod)
            last_text = text
            last_night = is_night
            force = False

        if boot.pressed():
            if boot_down is None:
                boot_down = now_ms
            elif time.ticks_diff(now_ms, boot_down) >= 1200:
                print("[clock2] exiting")
                return
        else:
            if boot_down is not None:
                held = time.ticks_diff(now_ms, boot_down)
                boot_down = None
                if held >= 40:
                    force = True

        time.sleep_ms(100)


if __name__ == "__main__":
    main()
