"""Christmas - festive tree scene for esp-OS.

Shows a Christmas tree with twinkling ornaments, falling snow, a star and
a countdown to December 25.

Controls:
  Tap or BOOT (short) - change light mode (TWINKLE / CHASE / STEADY)
  BOOT (hold 1.2s)    - exit back to the app list

Only the changing parts (snow, ornaments, star pulse, countdown text and
mode label) redraw. The tree and background draw one time.
"""

import random
import time

import hardware as hw

_PAL = hw.palette()
BG = _PAL["bg"]
TEXT = _PAL["text"]
MUTED = _PAL["muted"]
ACCENT = _PAL["accent"]
WARN = _PAL["danger"]
WHITE = _PAL["white"]

W = 466
H = 466
CX = 233

# Theme-derived tree colors.
TREE_DARK = hw.mix(BG, ACCENT, 0.42)
TREE_MID = hw.mix(BG, ACCENT, 0.62)
TREE_LIGHT = hw.mix(BG, ACCENT, 0.84)
TRUNK = hw.mix(BG, hw.mix(WARN, ACCENT, 0.35), 0.58)
GROUND = hw.mix(BG, WHITE, 0.78)

# Ornament colors come from theme colors mixed with white or black.
_BASE_ORN = (
    hw.mix(WARN, WHITE, 0.30),
    hw.mix(hw.mix(WARN, ACCENT, 0.45), WHITE, 0.40),
    hw.mix(ACCENT, WHITE, 0.75),
)
ORN_BRIGHT = []
ORN_DIM = []
for _c in _BASE_ORN:
    ORN_BRIGHT.append(hw.color(_c))
    ORN_DIM.append(hw.color(hw.mix(BG, _c, 0.38)))

FLAKE_BRIGHT = hw.color(hw.mix(BG, WHITE, 0.95))
FLAKE_SOFT = hw.color(hw.mix(BG, WHITE, 0.65))

STAR_BASE = hw.color(hw.mix(BG, hw.mix(WARN, WHITE, 0.65), 0.90))
STAR_PULSE = hw.color(hw.mix(WHITE, BG, 0.08))

# Tree tiers: (apex_y, base_y, max_half_width, color)
TIERS = (
    (118, 200, 60, TREE_LIGHT),
    (180, 284, 86, TREE_MID),
    (252, 382, 112, TREE_DARK),
)

# Ornaments: (x, y, radius, color index)
ORNAMENTS = (
    (233, 150, 6, 0),
    (216, 182, 6, 1),
    (250, 182, 6, 2),
    (233, 208, 6, 0),
    (204, 250, 7, 2),
    (262, 250, 7, 1),
    (233, 270, 7, 0),
    (190, 340, 8, 1),
    (276, 340, 8, 0),
    (233, 362, 8, 2),
    (162, 368, 7, 0),
    (304, 368, 7, 1),
)

STAR_X = CX
STAR_Y = 100
STAR_R = 10

LIGHT_MODES = ("TWINKLE", "CHASE", "STEADY")

# Snow strips stay outside the tree so a clear with BG is safe.
SNOW_STRIPS = ((86, 108), (358, 380))
SNOW_TOP = 82
SNOW_BOTTOM = 398
SNOW_PER_STRIP = 16


def countdown_text(year, month, day):
    """Return the countdown line for a date."""
    if year < 2024:
        return "SEASON'S GREETINGS"
    if month == 12 and day == 25:
        return "MERRY CHRISTMAS!"
    if month == 12 and day > 25:
        return "SEE YOU NEXT YEAR"
    days = _days_until_christmas(year, month, day)
    if days == 1:
        return "1 DAY TO CHRISTMAS"
    return "%d DAYS TO CHRISTMAS" % days


def _days_until_christmas(year, month, day):
    if month == 12:
        return 25 - day
    month_len = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
    leap = (year % 4 == 0 and (year % 100 != 0 or year % 400 == 0))
    cur_len = month_len[month - 1]
    if month == 2 and leap:
        cur_len = 29
    total = cur_len - day
    for m in range(month + 1, 12):
        d = month_len[m - 1]
        if m == 2 and leap:
            d = 29
        total += d
    return total + 25


def current_countdown():
    try:
        t = time.localtime()
        return countdown_text(t[0], t[1], t[2])
    except Exception as e:
        print("[christmas] time read failed:", e)
        return "SEASON'S GREETINGS"


def init_snow():
    flakes = []
    for lo, hi in SNOW_STRIPS:
        span = hi - lo
        for _ in range(SNOW_PER_STRIP):
            size = 2 + random.randint(0, 1)
            flakes.append([
                lo + random.random() * (span - size),
                SNOW_TOP + random.random() * (SNOW_BOTTOM - SNOW_TOP),
                (random.random() - 0.5) * 0.5,
                1.4 + random.random() * 2.2,
                lo,
                hi - size,
                size,
                random.randint(0, 1),
            ])
    return flakes


def update_snow(screen, flakes):
    """Move all flakes. Returns True when the screen changed."""
    moved = False
    for f in flakes:
        ox = int(f[0])
        oy = int(f[1])
        f[0] += f[2]
        f[1] += f[3]
        if f[0] < f[4]:
            f[0] = f[4]
            f[2] = abs(f[2])
        elif f[0] > f[5]:
            f[0] = f[5]
            f[2] = -abs(f[2])
        if f[1] > SNOW_BOTTOM:
            f[1] = SNOW_TOP
            f[0] = f[4] + random.random() * (f[5] - f[4])
        nx = int(f[0])
        ny = int(f[1])
        if nx == ox and ny == oy:
            continue
        size = f[6]
        screen.fill_rect(ox, oy, size, size, BG)
        color = FLAKE_BRIGHT if f[7] == 0 else FLAKE_SOFT
        screen.fill_rect(nx, ny, size, size, color)
        moved = True
    return moved


def _draw_ornament(screen, orn, lit):
    x, y, r, ci = orn
    if lit:
        screen.circle(x, y, r, ORN_BRIGHT[ci], filled=True)
        screen.fill_rect(x - r // 3 - 1, y - r // 3 - 1, 2, 2, WHITE)
    else:
        screen.circle(x, y, r, ORN_DIM[ci], filled=True)


def update_ornaments(screen, ornaments, lit, mode, now):
    """Redraw only ornaments whose lit state changed."""
    changed = False
    count = len(ornaments)
    if mode == 2:
        for i in range(count):
            if not lit[i]:
                lit[i] = True
                _draw_ornament(screen, ornaments[i], True)
                changed = True
        return changed
    if mode == 0:
        step = now // 450
        for i in range(count):
            want = ((step + i) % 2) == 0
            if want != lit[i]:
                lit[i] = want
                _draw_ornament(screen, ornaments[i], want)
                changed = True
        return changed
    active = (now // 140) % count
    for i in range(count):
        want = (i == active)
        if want != lit[i]:
            lit[i] = want
            _draw_ornament(screen, ornaments[i], want)
            changed = True
    return changed


def update_star(screen, pulse):
    """Redraw only the small center circle of the star."""
    screen.circle(STAR_X, STAR_Y, 4,
                  STAR_PULSE if pulse else STAR_BASE, filled=True)


def update_countdown(screen, text):
    screen.fill_rect(100, 56, 266, 20, BG)
    screen.center_text(text, 58, ACCENT, 2)


def update_mode_label(screen, text):
    screen.fill_rect(160, 408, 146, 22, GROUND)
    screen.center_text(text, 412, BG, 2)


def _circle_half(y):
    dy = y - 233
    r2 = 225 * 225 - dy * dy
    if r2 <= 0:
        return 0
    return int(r2 ** 0.5)


def draw_scene(screen, countdown):
    """Draw the static scene and first frame parts one time."""
    screen.clear(BG)

    # Ground snow. Use 2-pixel rows at even y so the display driver does
    # not expand odd 1-pixel boxes out of place.
    for y in range(404, 438, 2):
        half = _circle_half(y) - 6
        if half > 0:
            screen.fill_rect(CX - half, y, half * 2, 2, GROUND)

    # Tree tiers as horizontal rows (even y, 2-pixel rows).
    for apex, base, max_half, color in TIERS:
        span = base - apex
        y = apex
        while y <= base:
            half = (y - apex) * max_half // span
            screen.fill_rect(CX - half, y, half * 2 + 2, 2, color)
            y += 2

    # Trunk.
    screen.fill_rect(CX - 13, 382, 26, 24, TRUNK)

    # All ornaments start lit (update_ornaments dims them as needed).
    lit = []
    for orn in ORNAMENTS:
        _draw_ornament(screen, orn, True)
        lit.append(True)

    # Star base and rays.
    for dx, dy in ((1, 0), (0, 1), (1, 1), (1, -1)):
        screen.line(STAR_X - dx * 16, STAR_Y - dy * 16,
                    STAR_X + dx * 16, STAR_Y + dy * 16, STAR_BASE, 2)
    screen.circle(STAR_X, STAR_Y, STAR_R, STAR_BASE, filled=True)
    update_star(screen, True)

    # Top texts (scale 2 only: scale 1 pixels smear on this driver).
    screen.center_text("BOOT: MODE", 14, MUTED, 2)
    screen.center_text("MERRY CHRISTMAS", 34, TEXT, 2)
    update_countdown(screen, countdown)
    update_mode_label(screen, LIGHT_MODES[0])
    screen.show()
    return lit


def main():
    screen = hw.Screen(auto_refresh=False)
    touch = hw.TouchPad()
    boot = hw.Button()

    flakes = init_snow()
    mode = 0
    countdown = current_countdown()
    lit = draw_scene(screen, countdown)

    boot_down = None
    touch_down = False
    pulse = True
    last_pulse = time.ticks_ms()
    last_count = time.ticks_ms()
    last_mode = mode

    while True:
        now = time.ticks_ms()
        changed = False

        # Tap changes the light mode.
        p = touch.read()
        if p is not None:
            if not touch_down:
                touch_down = True
                mode = (mode + 1) % 3
        else:
            touch_down = False

        if mode != last_mode:
            update_mode_label(screen, LIGHT_MODES[mode])
            last_mode = mode
            changed = True

        if update_snow(screen, flakes):
            changed = True

        if update_ornaments(screen, ORNAMENTS, lit, mode, now):
            changed = True

        if time.ticks_diff(now, last_pulse) >= 600:
            last_pulse = now
            pulse = not pulse
            update_star(screen, pulse)
            changed = True

        if time.ticks_diff(now, last_count) >= 1000:
            last_count = now
            new_count = current_countdown()
            if new_count != countdown:
                countdown = new_count
                update_countdown(screen, countdown)
                changed = True

        if changed:
            screen.show()

        # BOOT: short press changes mode, long hold exits.
        if boot.pressed():
            if boot_down is None:
                boot_down = now
            elif time.ticks_diff(now, boot_down) >= 1200:
                print("[christmas] exiting to app list")
                return
        else:
            if boot_down is not None:
                held = time.ticks_diff(now, boot_down)
                boot_down = None
                if held >= 40:
                    mode = (mode + 1) % 3

        time.sleep_ms(35)


if __name__ == "__main__":
    main()
