"""Breakout - classic brick breaker for esp-OS.

Rules:
  Drag your paddle left and right.
  Bounce the ball up and break every brick.
  Each brick gives 10 points and makes the ball a little faster.
  If the ball falls past the paddle, you lose one life. You have 3 lives.
  Clear all bricks to start the next level.
  The best score is saved.

Controls:
  Drag finger      - move the paddle
  Tap              - start / resume / play again
  BOOT short       - start / pause / resume
  Hold BOOT 1.2 s  - exit to the app list

Best score is saved in settings.json in this app folder:

  {"best": 0}
"""

import math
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

PADDLE_W = 64
PADDLE_H = 10
PADDLE_Y = FIELD_Y1 - 18

BALL = 10

BRICK_COLS = 7
BRICK_ROWS = 5
BRICK_TOTAL = BRICK_COLS * BRICK_ROWS
BRICK_W = 36
BRICK_H = 14
BRICK_GAP = 3
BRICK_X0 = 233 - (BRICK_COLS * (BRICK_W + BRICK_GAP) - BRICK_GAP) // 2
BRICK_Y0 = 110
BRICK_PITCH_Y = BRICK_H + BRICK_GAP

LIVES_START = 3
BASE_SPEED = 300.0
SPEED_STEP = 6.0
MAX_SPEED = 420.0
LEVEL_STEP = 30.0

SCORE_Y = 62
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

BALL_C = hw.mix(TEXT, WHITE, 0.5)
PADDLE_C = ACCENT
BRICK_COLORS = (
    ACCENT,
    hw.mix(ACCENT, WHITE, 0.45),
    WHITE,
    hw.mix(WARN, WHITE, 0.45),
    WARN,
)
BRICK_TOP = []
for _c in BRICK_COLORS:
    BRICK_TOP.append(hw.mix(_c, WHITE, 0.35))


def _clamp(v, lo, hi):
    if v < lo:
        return lo
    if v > hi:
        return hi
    return v


def _brick_xy(i):
    col = i % BRICK_COLS
    row = i // BRICK_COLS
    return (BRICK_X0 + col * (BRICK_W + BRICK_GAP),
            BRICK_Y0 + row * BRICK_PITCH_Y)


def draw_start(screen, best):
    screen.clear(BG)
    screen.center_text("BREAKOUT", 104, ACCENT, 3)
    screen.center_text("BEST %d" % best, 162, TEXT, 2)
    screen.center_text("TAP TO START", 224, ACCENT, 2)
    screen.center_text("DRAG: MOVE PADDLE", 276, MUTED, 2)
    screen.center_text("BOOT: PAUSE", 310, MUTED, 2)
    screen.center_text("HOLD BOOT: EXIT", 344, MUTED, 2)
    screen.show()


def draw_over(screen, score, best, new_best):
    screen.clear(BG)
    screen.center_text("GAME OVER", 120, WARN, 3)
    screen.center_text("SCORE %d" % score, 178, TEXT, 2)
    if new_best:
        screen.center_text("NEW BEST %d" % best, 210, ACCENT, 2)
    else:
        screen.center_text("BEST %d" % best, 210, ACCENT, 2)
    screen.center_text("TAP TO PLAY AGAIN", 286, ACCENT, 2)
    screen.center_text("HOLD BOOT: EXIT", 340, MUTED, 2)
    screen.show()


def draw_field(screen):
    screen.clear(BG)
    screen.rect(FIELD_X0, FIELD_Y0, FIELD_X1 - FIELD_X0,
                FIELD_Y1 - FIELD_Y0, LINE, 2)
    screen.center_text("BOOT: PAUSE", HINT1_Y, MUTED, 2)
    screen.center_text("HOLD: EXIT", HINT2_Y, MUTED, 2)


def draw_scores(screen, score, lives):
    screen.fill_rect(84, SCORE_Y - 2, 118, 18, BG)
    screen.fill_rect(266, SCORE_Y - 2, 116, 18, BG)
    screen.center_text("SCORE %d" % score, SCORE_Y, TEXT, 2, cx=143)
    screen.center_text("%d LIVES" % lives, SCORE_Y, ACCENT, 2, cx=325)


def _draw_bricks(screen, bricks):
    for i in range(BRICK_TOTAL):
        if not bricks[i]:
            continue
        x, y = _brick_xy(i)
        row = i // BRICK_COLS
        screen.fill_rect(x, y, BRICK_W, BRICK_H, BRICK_COLORS[row])
        screen.fill_rect(x, y, BRICK_W, 3, BRICK_TOP[row])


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
    level = 1
    speed = BASE_SPEED
    bricks = [True] * BRICK_TOTAL
    px = (FIELD_X0 + FIELD_X1) // 2 - PADDLE_W // 2
    bx = 0.0
    by = 0.0
    vx = 0.0
    vy = 0.0
    serve_at = None
    serve_dir = -1
    new_best = False
    dirty = True

    def save_best():
        settings["best"] = best
        try:
            hw.save_settings(settings)
        except Exception as e:
            print("[breakout] save failed:", e)

    def reset_ball():
        nonlocal bx, by, vx, vy, serve_at, serve_dir
        bx = px + PADDLE_W / 2.0 - BALL / 2.0
        by = PADDLE_Y - BALL
        vx = 0.0
        vy = 0.0
        serve_at = time.ticks_ms() + 600
        serve_dir = random.choice((-1, 1))

    def serve():
        nonlocal vx, vy, serve_at
        vx = serve_dir * speed * 0.36
        rem = speed * speed - vx * vx
        if rem < 0:
            rem = 0
        vy = -math.sqrt(rem)
        serve_at = None

    def start_game():
        nonlocal state, score, lives, level, speed, bricks, new_best, dirty
        nonlocal px
        score = 0
        lives = LIVES_START
        level = 1
        speed = BASE_SPEED
        bricks = [True] * BRICK_TOTAL
        px = (FIELD_X0 + FIELD_X1) // 2 - PADDLE_W // 2
        new_best = False
        state = STATE_PLAY
        reset_ball()
        dirty = True

    def level_up():
        nonlocal level, speed, bricks, dirty
        level += 1
        speed = BASE_SPEED + (level - 1) * LEVEL_STEP
        if speed > MAX_SPEED:
            speed = MAX_SPEED
        bricks = [True] * BRICK_TOTAL
        reset_ball()
        dirty = True
        print("[breakout] level", level)

    def end_game():
        nonlocal state, best, new_best, dirty
        if score > best:
            best = score
            new_best = True
            save_best()
        state = STATE_OVER
        dirty = True
        print("[breakout] game over score:", score, "best:", best)

    print("[breakout] start, best:", best)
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
                px = _clamp(p[0] - PADDLE_W // 2,
                            FIELD_X0 + 2, FIELD_X1 - 2 - PADDLE_W)
        elif touching and time.ticks_diff(now, last_seen) >= 90:
            if max_d2 <= 20 * 20:
                if state == STATE_START or state == STATE_OVER:
                    start_game()
                    last_frame = now
                elif state == STATE_PAUSE:
                    state = STATE_PLAY
                    last_frame = now
                    dirty = True
            touching = False
            touch_down = None
            max_d2 = 0

        # ---- BOOT button ----
        if boot.pressed():
            if boot_down is None:
                boot_down = now
            elif time.ticks_diff(now, boot_down) >= 1200:
                print("[breakout] exiting")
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

            prev_px = px
            prev_bx = bx
            prev_by = by
            need_show = False

            if serve_at is not None:
                bx = px + PADDLE_W / 2.0 - BALL / 2.0
                by = PADDLE_Y - BALL
                if time.ticks_diff(now, serve_at) >= 0:
                    serve()
            else:
                steps = 1
                if speed * dt > 8.0:
                    steps = 2
                sdt = dt / steps
                for _ in range(steps):
                    if state != STATE_PLAY or serve_at is not None:
                        break
                    sbx = bx
                    sby = by
                    bx += vx * sdt
                    by += vy * sdt

                    # Walls.
                    if bx < FIELD_X0 + 2:
                        bx = FIELD_X0 + 2
                        vx = abs(vx)
                    elif bx + BALL > FIELD_X1 - 2:
                        bx = FIELD_X1 - 2 - BALL
                        vx = -abs(vx)
                    if by < FIELD_Y0 + 2:
                        by = FIELD_Y0 + 2
                        vy = abs(vy)

                    # Paddle.
                    if (vy > 0 and by + BALL >= PADDLE_Y and
                            by <= PADDLE_Y + PADDLE_H and
                            bx + BALL >= px and bx <= px + PADDLE_W):
                        by = PADDLE_Y - BALL
                        rel = ((bx + BALL / 2.0) -
                               (px + PADDLE_W / 2.0)) / (PADDLE_W / 2.0)
                        rel = _clamp(rel, -1.0, 1.0)
                        vx = speed * 0.82 * rel
                        rem = speed * speed - vx * vx
                        if rem < 0:
                            rem = 0
                        vy = -math.sqrt(rem)

                    # Bricks.
                    hit_i = -1
                    for i in range(BRICK_TOTAL):
                        if not bricks[i]:
                            continue
                        x, y = _brick_xy(i)
                        if (bx + BALL > x and bx < x + BRICK_W and
                                by + BALL > y and by < y + BRICK_H):
                            hit_i = i
                            break
                    if hit_i >= 0:
                        bricks[hit_i] = False
                        x, y = _brick_xy(hit_i)
                        screen.fill_rect(x, y, BRICK_W, BRICK_H, BG)
                        score += 10
                        if sby + BALL <= y or sby >= y + BRICK_H:
                            vy = -vy
                            if sby + BALL <= y:
                                by = y - BALL
                            else:
                                by = y + BRICK_H
                        else:
                            vx = -vx
                            if sbx + BALL <= x:
                                bx = x - BALL
                            else:
                                bx = x + BRICK_W
                        speed += SPEED_STEP
                        if speed > MAX_SPEED:
                            speed = MAX_SPEED
                        mag = math.sqrt(vx * vx + vy * vy)
                        if mag > 0.0:
                            vx = vx / mag * speed
                            vy = vy / mag * speed
                        draw_scores(screen, score, lives)
                        need_show = True
                        left = 0
                        for i in range(BRICK_TOTAL):
                            if bricks[i]:
                                left += 1
                        if left == 0:
                            level_up()
                            break

                    # Fell past the paddle.
                    if by > FIELD_Y1 - 2:
                        lives -= 1
                        draw_scores(screen, score, lives)
                        need_show = True
                        if lives <= 0:
                            end_game()
                        else:
                            reset_ball()
                        break

            if state == STATE_PLAY:
                if dirty:
                    draw_field(screen)
                    _draw_bricks(screen, bricks)
                    draw_scores(screen, score, lives)
                    screen.fill_rect(int(px), PADDLE_Y, PADDLE_W,
                                     PADDLE_H, PADDLE_C)
                    screen.fill_rect(int(bx), int(by), BALL, BALL, BALL_C)
                    screen.show()
                    dirty = False
                else:
                    if int(prev_px) != int(px):
                        screen.fill_rect(int(prev_px), PADDLE_Y, PADDLE_W,
                                         PADDLE_H, BG)
                        screen.fill_rect(int(px), PADDLE_Y, PADDLE_W,
                                         PADDLE_H, PADDLE_C)
                        need_show = True
                    if (int(prev_bx) != int(bx) or
                            int(prev_by) != int(by)):
                        screen.fill_rect(int(prev_bx), int(prev_by),
                                         BALL, BALL, BG)
                        screen.fill_rect(int(bx), int(by), BALL, BALL,
                                         BALL_C)
                        need_show = True
                    if need_show:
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
