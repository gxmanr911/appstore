"""Space Invaders - classic alien shooter for esp-OS.

Rules:
  Drag your ship left and right along the bottom.
  Tap the screen to fire a laser upward.
  Shoot every invader to reach the next wave.
  The invaders move faster after each hit and drop lower at the edge.
  If an invader reaches your row, or a bomb hits your ship, you lose
  one life. You have 3 lives.
  The best score is saved.

Controls:
  Drag finger      - move the ship
  Tap              - fire
  BOOT short       - start / pause / resume
  Hold BOOT 1.2 s  - exit to the app list

Best score is saved in settings.json in this app folder:

  {"best": 0}
"""

import random
import time

_here = __file__.replace("\\", "/")
_app_dir = _here[: _here.rfind("/")] if "/" in _here else "."

import hardware as hw  # noqa: E402

hw.SETTINGS_PATH = (_app_dir + "/settings.json") if _app_dir else "settings.json"

DEFAULTS = {"best": 0}

FIELD_X0 = 92
FIELD_Y0 = 96
FIELD_X1 = 374
FIELD_Y1 = 370

SHIP_W = 30
SHIP_H = 12
SHIP_Y = FIELD_Y1 - 24

INV_COLS = 6
INV_ROWS = 4
INV_TOTAL = INV_COLS * INV_ROWS
INV_W = 20
INV_H = 14
INV_PITCH_X = 36
INV_PITCH_Y = 28
INV_X0 = 133
INV_Y0 = 122
INV_EDGE = 8
INV_STEP_X = 6
INV_STEP_Y = 12

BUL_W = 4
BUL_H = 10
PB_SPEED = 460.0

LIVES_START = 3
STEP_START_MS = 560
STEP_MIN_MS = 110
FIRE_DELAY_MS = 900

HUD_Y = 62
TITLE_Y = 26
HINT1_Y = 382
HINT2_Y = 408

STATE_START = "start"
STATE_PLAY = "play"
STATE_PAUSE = "pause"
STATE_OVER = "over"

_PAL = hw.palette()
BG = _PAL["bg"]
TEXT = _PAL["text"]
MUTED = _PAL["muted"]
ACCENT = _PAL["accent"]
LINE = _PAL["border"]
WARN = _PAL["danger"]
WHITE = _PAL["white"]

PB_COLOR = WHITE
EB_COLOR = WARN
SHIP_C = ACCENT
INV_COLORS = (
    WARN,
    hw.mix(WARN, WHITE, 0.5),
    ACCENT,
    hw.mix(ACCENT, WHITE, 0.5),
)


def _clamp(v, lo, hi):
    if v < lo:
        return lo
    if v > hi:
        return hi
    return v


def _step_ms(wave, killed):
    ms = STEP_START_MS - killed * 15 - (wave - 1) * 50
    if ms < STEP_MIN_MS:
        ms = STEP_MIN_MS
    return ms


def _inv_xy(ox, oy, r, c):
    return ox + c * INV_PITCH_X, oy + r * INV_PITCH_Y


def _draw_invader(screen, x, y, color):
    screen.fill_rect(x, y, INV_W, INV_H, color)
    screen.fill_rect(x + 4, y + 5, INV_W - 8, 4, BG)


def _erase_invader(screen, x, y):
    screen.fill_rect(x, y, INV_W, INV_H, BG)


def _draw_ship(screen, x):
    x = int(x)
    screen.fill_rect(x, SHIP_Y + 4, SHIP_W, SHIP_H - 4, SHIP_C)
    screen.fill_rect(x + SHIP_W // 2 - 3, SHIP_Y, 6, 4, SHIP_C)


def _erase_ship(screen, x):
    screen.fill_rect(int(x), SHIP_Y, SHIP_W, SHIP_H, BG)


def draw_hud(screen, score, wave, lives):
    screen.fill_rect(82, HUD_Y - 2, 122, 18, BG)
    screen.fill_rect(266, HUD_Y - 2, 118, 18, BG)
    screen.center_text("SCORE %d" % score, HUD_Y, TEXT, 2, cx=142)
    screen.center_text("W%d L%d" % (wave, lives), HUD_Y, ACCENT, 2, cx=326)


def draw_field(screen):
    screen.clear(BG)
    screen.center_text("INVADERS", TITLE_Y, ACCENT, 3)
    screen.rect(FIELD_X0, FIELD_Y0, FIELD_X1 - FIELD_X0,
                FIELD_Y1 - FIELD_Y0, LINE, 2)
    screen.center_text("DRAG: MOVE  TAP: FIRE", HINT1_Y, MUTED, 2)
    screen.center_text("BOOT: PAUSE", HINT2_Y, MUTED, 2)


def draw_start(screen, best):
    screen.clear(BG)
    screen.center_text("INVADERS", 100, ACCENT, 3)
    screen.center_text("BEST %d" % best, 160, TEXT, 2)
    screen.center_text("TAP TO START", 222, ACCENT, 2)
    screen.center_text("DRAG: MOVE SHIP", 272, MUTED, 2)
    screen.center_text("TAP: FIRE", 304, MUTED, 2)
    screen.center_text("BOOT: PAUSE", 336, MUTED, 2)
    screen.center_text("HOLD BOOT: EXIT", 368, MUTED, 2)
    screen.show()


def draw_over(screen, score, best, new_best):
    screen.clear(BG)
    screen.center_text("GAME OVER", 112, WARN, 3)
    screen.center_text("SCORE %d" % score, 170, TEXT, 2)
    if new_best:
        screen.center_text("NEW BEST %d" % best, 202, ACCENT, 2)
    else:
        screen.center_text("BEST %d" % best, 202, ACCENT, 2)
    screen.center_text("TAP TO PLAY AGAIN", 286, ACCENT, 2)
    screen.center_text("HOLD BOOT: EXIT", 340, MUTED, 2)
    screen.show()


def main():
    screen = hw.Screen(auto_refresh=False)
    touch = hw.TouchPad()
    boot = hw.Button()
    settings = hw.load_settings(DEFAULTS)
    try:
        best = max(0, int(settings.get("best", 0)))
    except Exception:
        best = 0

    state = STATE_START
    score = 0
    lives = LIVES_START
    wave = 1
    alive = [[True] * INV_COLS for _ in range(INV_ROWS)]
    ox = INV_X0
    oy = INV_Y0
    direction = 1
    killed = 0
    ship_x = (FIELD_X0 + FIELD_X1) // 2 - SHIP_W // 2
    drawn_ship_x = ship_x
    pb = None
    eb = []
    last_step = 0
    step_ms = STEP_START_MS
    next_fire = 0
    new_best = False
    dirty = True

    def save_best():
        settings["best"] = best
        try:
            hw.save_settings(settings)
        except Exception as e:
            print("[invaders] save failed:", e)

    def start_game():
        nonlocal state, score, lives, wave, alive, ox, oy, direction
        nonlocal killed, ship_x, drawn_ship_x, pb, eb, last_step
        nonlocal step_ms, next_fire, new_best, dirty
        score = 0
        lives = LIVES_START
        wave = 1
        alive = [[True] * INV_COLS for _ in range(INV_ROWS)]
        ox = INV_X0
        oy = INV_Y0
        direction = 1
        killed = 0
        ship_x = (FIELD_X0 + FIELD_X1) // 2 - SHIP_W // 2
        drawn_ship_x = ship_x
        pb = None
        eb = []
        last_step = time.ticks_ms()
        step_ms = _step_ms(wave, killed)
        next_fire = last_step + FIRE_DELAY_MS
        new_best = False
        state = STATE_PLAY
        dirty = True

    def next_wave(now):
        nonlocal wave, killed, alive, ox, oy, direction, pb, eb
        nonlocal last_step, step_ms, next_fire, dirty
        wave += 1
        killed = 0
        alive = [[True] * INV_COLS for _ in range(INV_ROWS)]
        ox = INV_X0
        oy = INV_Y0
        direction = 1
        pb = None
        eb = []
        last_step = now
        step_ms = _step_ms(wave, killed)
        next_fire = now + FIRE_DELAY_MS
        dirty = True
        print("[invaders] wave", wave)

    def end_game():
        nonlocal state, best, new_best, dirty
        if score > best:
            best = score
            new_best = True
            save_best()
        state = STATE_OVER
        dirty = True
        print("[invaders] game over score:", score, "wave:", wave)

    print("[invaders] start, best:", best)
    draw_start(screen, best)
    dirty = False

    touching = False
    touch_down = None
    last_seen = 0
    max_d2 = 0
    boot_down = None
    last_frame = time.ticks_ms()

    while True:
        now = time.ticks_ms()

        # ---- Touch input ----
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
            if state == STATE_PLAY:
                ship_x = int(_clamp(p[0] - SHIP_W // 2,
                                    FIELD_X0 + 4,
                                    FIELD_X1 - 4 - SHIP_W))
        elif touching and time.ticks_diff(now, last_seen) >= 90:
            if max_d2 <= 20 * 20:
                if state == STATE_START or state == STATE_OVER:
                    start_game()
                    last_frame = now
                elif state == STATE_PAUSE:
                    state = STATE_PLAY
                    last_frame = now
                    dirty = True
                elif state == STATE_PLAY and pb is None:
                    pb = [ship_x + SHIP_W // 2 - BUL_W // 2,
                          SHIP_Y - BUL_H]
            touching = False
            touch_down = None
            max_d2 = 0

        # ---- BOOT button ----
        if boot.pressed():
            if boot_down is None:
                boot_down = now
            elif time.ticks_diff(now, boot_down) >= 1200:
                print("[invaders] exiting")
                return
        else:
            if boot_down is not None:
                held = time.ticks_diff(now, boot_down)
                boot_down = None
                if held >= 40:
                    if state == STATE_START or state == STATE_OVER:
                        start_game()
                        last_frame = now
                    elif state == STATE_PLAY:
                        state = STATE_PAUSE
                        dirty = True
                    elif state == STATE_PAUSE:
                        state = STATE_PLAY
                        last_frame = now
                        dirty = True

        # ---- Game update ----
        if state == STATE_PLAY:
            dt_ms = time.ticks_diff(now, last_frame)
            if dt_ms < 0:
                dt_ms = 0
            if dt_ms > 35:
                dt_ms = 35
            last_frame = now
            dt = dt_ms / 1000.0
            need_show = False

            # Ship follows the finger.
            if int(drawn_ship_x) != int(ship_x):
                _erase_ship(screen, drawn_ship_x)
                _draw_ship(screen, ship_x)
                drawn_ship_x = ship_x
                need_show = True

            # Enemy fire.
            if now >= next_fire and len(eb) < 2:
                cols_alive = []
                for c in range(INV_COLS):
                    for r in range(INV_ROWS - 1, -1, -1):
                        if alive[r][c]:
                            cols_alive.append((r, c))
                            break
                if cols_alive:
                    r, c = cols_alive[random.randrange(len(cols_alive))]
                    ex = ox + c * INV_PITCH_X + INV_W // 2 - BUL_W // 2
                    ey = oy + r * INV_PITCH_Y + INV_H
                    eb.append([ex, ey])
                    screen.fill_rect(int(ex), int(ey), BUL_W, BUL_H,
                                     EB_COLOR)
                    need_show = True
                interval = 1100 - wave * 80
                if interval < 500:
                    interval = 500
                next_fire = now + random.randint(interval // 2, interval)

            # Player laser.
            if pb is not None:
                oldx = pb[0]
                oldy = pb[1]
                pb[1] -= PB_SPEED * dt
                screen.fill_rect(int(oldx), int(oldy), BUL_W, BUL_H, BG)
                hit_r = -1
                hit_c = -1
                if pb[1] + BUL_H >= FIELD_Y0 + 2:
                    for r in range(INV_ROWS):
                        if hit_r >= 0:
                            break
                        for c in range(INV_COLS):
                            if not alive[r][c]:
                                continue
                            ix, iy = _inv_xy(ox, oy, r, c)
                            if (pb[0] + BUL_W > ix and
                                    pb[0] < ix + INV_W and
                                    pb[1] < iy + INV_H and
                                    pb[1] + BUL_H > iy):
                                hit_r = r
                                hit_c = c
                                break
                if hit_r >= 0:
                    alive[hit_r][hit_c] = False
                    killed += 1
                    score += 10
                    ix, iy = _inv_xy(ox, oy, hit_r, hit_c)
                    _erase_invader(screen, ix, iy)
                    pb = None
                    draw_hud(screen, score, wave, lives)
                    step_ms = _step_ms(wave, killed)
                    need_show = True
                    if INV_TOTAL - killed <= 0:
                        next_wave(now)
                elif pb[1] + BUL_H < FIELD_Y0 + 2:
                    pb = None
                    need_show = True
                else:
                    screen.fill_rect(int(pb[0]), int(pb[1]), BUL_W, BUL_H,
                                     PB_COLOR)
                    need_show = True

            # Enemy bombs.
            if state == STATE_PLAY:
                eb_speed = 190.0 + (wave - 1) * 15.0
                if eb_speed > 300.0:
                    eb_speed = 300.0
                i = 0
                while i < len(eb):
                    b = eb[i]
                    oldx = b[0]
                    oldy = b[1]
                    b[1] += eb_speed * dt
                    screen.fill_rect(int(oldx), int(oldy), BUL_W, BUL_H,
                                     BG)
                    if (b[0] + BUL_W > ship_x and
                            b[0] < ship_x + SHIP_W and
                            b[1] + BUL_H > SHIP_Y and
                            b[1] < SHIP_Y + SHIP_H):
                        eb.pop(i)
                        lives -= 1
                        draw_hud(screen, score, wave, lives)
                        need_show = True
                        if lives <= 0:
                            end_game()
                            break
                        _erase_ship(screen, drawn_ship_x)
                        _draw_ship(screen, ship_x)
                        continue
                    if b[1] > FIELD_Y1 - 2:
                        eb.pop(i)
                        need_show = True
                        continue
                    screen.fill_rect(int(b[0]), int(b[1]), BUL_W, BUL_H,
                                     EB_COLOR)
                    need_show = True
                    i += 1

            # Move the formation in steps.
            if (state == STATE_PLAY and
                    time.ticks_diff(now, last_step) >= step_ms):
                last_step = now
                new_ox = ox + direction * INV_STEP_X
                new_oy = oy
                if (new_ox < FIELD_X0 + INV_EDGE or
                        new_ox + (INV_COLS - 1) * INV_PITCH_X + INV_W >
                        FIELD_X1 - INV_EDGE):
                    direction = -direction
                    new_ox = ox
                    new_oy = oy + INV_STEP_Y
                for r in range(INV_ROWS):
                    for c in range(INV_COLS):
                        if alive[r][c]:
                            ix, iy = _inv_xy(ox, oy, r, c)
                            _erase_invader(screen, ix, iy)
                ox = new_ox
                oy = new_oy
                for r in range(INV_ROWS):
                    for c in range(INV_COLS):
                        if alive[r][c]:
                            ix, iy = _inv_xy(ox, oy, r, c)
                            _draw_invader(screen, ix, iy, INV_COLORS[r])
                if pb is not None:
                    screen.fill_rect(int(pb[0]), int(pb[1]), BUL_W, BUL_H,
                                     PB_COLOR)
                for b in eb:
                    screen.fill_rect(int(b[0]), int(b[1]), BUL_W, BUL_H,
                                     EB_COLOR)
                need_show = True
                if (oy + (INV_ROWS - 1) * INV_PITCH_Y + INV_H >= SHIP_Y):
                    end_game()

            if state == STATE_PLAY:
                if dirty:
                    draw_field(screen)
                    draw_hud(screen, score, wave, lives)
                    for r in range(INV_ROWS):
                        for c in range(INV_COLS):
                            if alive[r][c]:
                                ix, iy = _inv_xy(ox, oy, r, c)
                                _draw_invader(screen, ix, iy, INV_COLORS[r])
                    _draw_ship(screen, ship_x)
                    drawn_ship_x = ship_x
                    if pb is not None:
                        screen.fill_rect(int(pb[0]), int(pb[1]),
                                         BUL_W, BUL_H, PB_COLOR)
                    for b in eb:
                        screen.fill_rect(int(b[0]), int(b[1]), BUL_W,
                                         BUL_H, EB_COLOR)
                    screen.show()
                    dirty = False
                elif need_show:
                    screen.show()

        elif dirty:
            if state == STATE_START:
                draw_start(screen, best)
            elif state == STATE_OVER:
                draw_over(screen, score, best, new_best)
            elif state == STATE_PAUSE:
                screen.fill_rect(150, 196, 166, 74, BG)
                screen.rect(150, 196, 166, 74, ACCENT, 2)
                screen.center_text("PAUSED", 218, ACCENT, 3)
                screen.center_text("TAP TO RESUME", 386, MUTED, 2)
                screen.show()
            dirty = False

        time.sleep_ms(15)


if __name__ == "__main__":
    main()
