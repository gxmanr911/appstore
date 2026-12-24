"""Pong - classic paddle game for esp-OS.

Rules:
  You are the left paddle. The computer is the right paddle.
  Hit the ball with a paddle to bounce it back.
  The ball speeds up a little on each paddle hit.
  The bounce angle depends on where the ball hits the paddle.
  First to 7 points wins the match.

Controls:
  Drag finger      - move your paddle up and down
  Tap              - start a match / play again / resume
  BOOT short       - start / pause / resume
  Hold BOOT 1.2 s  - exit to the app list

Wins and losses are saved in settings.json in this app folder:

  {"wins": 0, "losses": 0}
"""

import random
import time

_here = __file__.replace("\\", "/")
_app_dir = _here[: _here.rfind("/")] if "/" in _here else "."

import hardware as hw  # noqa: E402

hw.SETTINGS_PATH = (_app_dir + "/settings.json") if _app_dir else "settings.json"

DEFAULTS = {"wins": 0, "losses": 0}
WIN_SCORE = 7

_PAL = hw.palette()
BG = _PAL["bg"]
TEXT = _PAL["text"]
MUTED = _PAL["muted"]
ACCENT = _PAL["accent"]
LINE = _PAL["border"]
WARN = _PAL["danger"]
WHITE = _PAL["white"]
BALL_C = hw.mix(_PAL["text"], _PAL["white"], 0.5)

# Playfield: all corners stay inside the round screen (center 233,233 r=228).
FIELD_X0 = 92
FIELD_Y0 = 96
FIELD_X1 = 374
FIELD_Y1 = 370

PADDLE_W = 10
PADDLE_H = 64
PADDLE_X0 = FIELD_X0 + 8
PADDLE_X1 = FIELD_X1 - 8 - PADDLE_W
BALL = 12

SCORE_Y = 66
HINT1_Y = 382
HINT2_Y = 408

BASE_SPEED = 280.0
MAX_SPEED = 540.0
SERVE_MS = 600

STATE_START = "start"
STATE_PLAY = "play"
STATE_PAUSE = "pause"
STATE_OVER = "over"


def _clamp(v, lo, hi):
    if v < lo:
        return lo
    if v > hi:
        return hi
    return v


def draw_start(screen, wins, losses):
    screen.clear(BG)
    screen.center_text("PONG", 110, ACCENT, 3)
    screen.center_text("WINS %d  LOSSES %d" % (wins, losses),
                       174, TEXT, 2)
    screen.center_text("TAP TO START", 236, ACCENT, 2)
    screen.center_text("DRAG: MOVE PADDLE", 290, MUTED, 2)
    screen.center_text("BOOT: PAUSE", 324, MUTED, 2)
    screen.center_text("HOLD BOOT: EXIT", 358, MUTED, 2)
    screen.show()


def draw_over(screen, won, player, cpu):
    screen.clear(BG)
    if won:
        screen.center_text("YOU WIN!", 130, ACCENT, 3)
    else:
        screen.center_text("CPU WINS", 130, WARN, 3)
    screen.center_text("%d - %d" % (player, cpu), 196, TEXT, 3)
    screen.center_text("TAP TO PLAY AGAIN", 268, ACCENT, 2)
    screen.center_text("HOLD BOOT: EXIT", 330, MUTED, 2)
    screen.show()


def draw_field(screen):
    """Draw the static playfield and the bottom hint."""
    screen.clear(BG)
    screen.rect(FIELD_X0, FIELD_Y0, FIELD_X1 - FIELD_X0,
                FIELD_Y1 - FIELD_Y0, LINE, 2)
    # Center dashed line.
    y = FIELD_Y0 + 8
    while y < FIELD_Y1 - 8:
        screen.fill_rect(232, y, 2, 12, LINE)
        y += 26
    screen.center_text("BOOT: PAUSE", HINT1_Y, MUTED, 2)
    screen.center_text("HOLD BOOT: EXIT", HINT2_Y, MUTED, 2)
    screen.show()


def draw_scores(screen, player, cpu):
    screen.fill_rect(92, SCORE_Y - 4, 112, 24, BG)
    screen.fill_rect(262, SCORE_Y - 4, 112, 24, BG)
    screen.center_text("YOU %d" % player, SCORE_Y, ACCENT, 2, cx=143)
    screen.center_text("CPU %d" % cpu, SCORE_Y, TEXT, 2, cx=323)
    screen.show()


def draw_paddles(screen, player_y, ai_y):
    screen.fill_rect(PADDLE_X0, int(player_y), PADDLE_W, PADDLE_H, ACCENT)
    screen.fill_rect(PADDLE_X1, int(ai_y), PADDLE_W, PADDLE_H, WHITE)
    screen.show()


def draw_ball(screen, bx, by):
    screen.fill_rect(int(bx), int(by), BALL, BALL, BALL_C)
    screen.show()


def save_progress(settings):
    try:
        hw.save_settings(settings)
    except Exception as e:
        print("[pong] save failed:", e)


def main():
    screen = hw.Screen(auto_refresh=False)
    touch = hw.TouchPad()
    boot = hw.Button()
    settings = hw.load_settings(DEFAULTS)
    try:
        wins = max(0, int(settings.get("wins", 0)))
    except Exception:
        wins = 0
    try:
        losses = max(0, int(settings.get("losses", 0)))
    except Exception:
        losses = 0
    settings["wins"] = wins
    settings["losses"] = losses

    state = STATE_START
    player_score = 0
    cpu_score = 0
    rally = 0

    player_y = (FIELD_Y1 - FIELD_Y0 - PADDLE_H) // 2 + FIELD_Y0
    ai_y = player_y
    bx = 233.0 - BALL / 2
    by = 233.0 - BALL / 2
    vx = 0.0
    vy = 0.0
    speed = BASE_SPEED
    serve_at = None
    serve_dir = -1

    dirty = True
    touching = False
    touch_down = None
    last_seen = 0
    max_d2 = 0
    boot_down = None
    last_frame = time.ticks_ms()

    draw_start(screen, wins, losses)
    dirty = False
    print("[pong] start wins:", wins, "losses:", losses)

    def reset_ball(direction):
        nonlocal bx, by, vx, vy, speed, rally, serve_at, serve_dir
        bx = 233.0 - BALL / 2
        by = 233.0 - BALL / 2
        speed = BASE_SPEED
        rally = 0
        serve_dir = direction
        vx = 0.0
        vy = 0.0
        serve_at = time.ticks_ms() + SERVE_MS

    def serve():
        nonlocal vx, vy, serve_at
        vx = serve_dir * speed * 0.82
        vy = random.randint(-140, 140)
        if vy > -40 and vy < 40:
            vy = 40 if vy >= 0 else -40
        serve_at = None

    def start_match():
        nonlocal state, player_score, cpu_score, player_y, ai_y, dirty
        player_score = 0
        cpu_score = 0
        player_y = (FIELD_Y1 - FIELD_Y0 - PADDLE_H) // 2 + FIELD_Y0
        ai_y = player_y
        state = STATE_PLAY
        reset_ball(random.choice((-1, 1)))
        dirty = True

    def point(who):
        """Award a point to 'player' or 'cpu'."""
        nonlocal player_score, cpu_score, state, wins, losses, dirty
        if who == "player":
            player_score += 1
        else:
            cpu_score += 1
        print("[pong] score player:", player_score, "cpu:", cpu_score)
        if player_score >= WIN_SCORE or cpu_score >= WIN_SCORE:
            won = player_score > cpu_score
            if won:
                wins += 1
            else:
                losses += 1
            settings["wins"] = wins
            settings["losses"] = losses
            save_progress(settings)
            state = STATE_OVER
            dirty = True
            print("[pong] match over, won:", won)
            return
        # Serve toward the player who lost the point.
        reset_ball(1 if who == "cpu" else -1)

    while True:
        now = time.ticks_ms()
        dt_ms = time.ticks_diff(now, last_frame)
        if dt_ms < 0:
            dt_ms = 0
        if dt_ms > 60:
            dt_ms = 60
        last_frame = now
        dt = dt_ms / 1000.0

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
                new_y = _clamp(p[1] - PADDLE_H // 2,
                               FIELD_Y0, FIELD_Y1 - PADDLE_H)
                if int(new_y) != int(player_y):
                    # Erase old paddle, move, redraw.
                    screen.fill_rect(PADDLE_X0, int(player_y),
                                     PADDLE_W, PADDLE_H, BG)
                    player_y = new_y
                    screen.fill_rect(PADDLE_X0, int(player_y),
                                     PADDLE_W, PADDLE_H, ACCENT)
                    screen.show()
        elif touching and time.ticks_diff(now, last_seen) >= 90:
            if max_d2 <= 20 * 20:
                if state == STATE_START:
                    start_match()
                elif state == STATE_OVER:
                    start_match()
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
                print("[pong] exiting")
                return
        else:
            if boot_down is not None:
                held = time.ticks_diff(now, boot_down)
                boot_down = None
                if held >= 40:
                    if state == STATE_START:
                        start_match()
                    elif state == STATE_OVER:
                        start_match()
                    elif state == STATE_PLAY:
                        state = STATE_PAUSE
                        dirty = True
                    elif state == STATE_PAUSE:
                        state = STATE_PLAY
                        last_frame = now
                        dirty = True

        # ---- Game update ----
        if state == STATE_PLAY:
            if serve_at is not None:
                if time.ticks_diff(now, serve_at) >= 0:
                    serve()
            else:
                old_bx = bx
                old_by = by
                old_ai_y = ai_y
                old_player_y = player_y

                # Move the ball.
                bx += vx * dt
                by += vy * dt

                # Top and bottom walls.
                if by < FIELD_Y0:
                    by = FIELD_Y0
                    vy = abs(vy)
                elif by + BALL > FIELD_Y1:
                    by = FIELD_Y1 - BALL
                    vy = -abs(vy)

                # Player paddle (left).
                if (vx < 0 and bx <= PADDLE_X0 + PADDLE_W and
                        bx + BALL >= PADDLE_X0 and
                        by + BALL >= player_y and by <= player_y + PADDLE_H):
                    bx = PADDLE_X0 + PADDLE_W
                    rel = ((by + BALL / 2.0) -
                           (player_y + PADDLE_H / 2.0)) / (PADDLE_H / 2.0)
                    rel = _clamp(rel, -1.0, 1.0)
                    speed = min(speed * 1.05, MAX_SPEED)
                    vx = abs(speed) * 0.82
                    vy = rel * speed * 0.62
                    rally += 1

                # Computer paddle (right).
                if (vx > 0 and bx + BALL >= PADDLE_X1 and
                        bx <= PADDLE_X1 + PADDLE_W and
                        by + BALL >= ai_y and by <= ai_y + PADDLE_H):
                    bx = PADDLE_X1 - BALL
                    rel = ((by + BALL / 2.0) -
                           (ai_y + PADDLE_H / 2.0)) / (PADDLE_H / 2.0)
                    rel = _clamp(rel, -1.0, 1.0)
                    speed = min(speed * 1.05, MAX_SPEED)
                    vx = -abs(speed) * 0.82
                    vy = rel * speed * 0.62
                    rally += 1

                # Move the computer paddle toward the ball.
                if vx > 0:
                    # Small aim error keeps the ball angled and lets the
                    # computer miss fast shots.
                    wobble = ((rally * 3 + player_score * 5 +
                               cpu_score * 2) % 5 - 2) * 9.0
                    target = by + BALL / 2.0 + wobble
                else:
                    target = 233.0
                ai_max = 170.0 + min(rally, 10) * 8.0 + \
                    max(player_score, cpu_score) * 6.0
                if ai_max > 270.0:
                    ai_max = 270.0
                step = ai_max * dt
                ai_center = ai_y + PADDLE_H / 2.0
                diff = target - ai_center
                if diff > step:
                    ai_y += step
                elif diff < -step:
                    ai_y -= step
                else:
                    ai_y += diff
                ai_y = _clamp(ai_y, FIELD_Y0, FIELD_Y1 - PADDLE_H)

                # Scoring.
                if bx + BALL < FIELD_X0:
                    point("cpu")
                elif bx > FIELD_X1:
                    point("player")

                # Partial redraw only.
                if state == STATE_PLAY:
                    changed = False
                    if int(old_by) != int(by) or int(old_bx) != int(bx):
                        screen.fill_rect(int(old_bx), int(old_by),
                                         BALL, BALL, BG)
                        changed = True
                    if int(old_ai_y) != int(ai_y):
                        screen.fill_rect(PADDLE_X1, int(old_ai_y),
                                         PADDLE_W, PADDLE_H, BG)
                        screen.fill_rect(PADDLE_X1, int(ai_y),
                                         PADDLE_W, PADDLE_H, WHITE)
                        changed = True
                    if int(old_player_y) != int(player_y):
                        screen.fill_rect(PADDLE_X0, int(old_player_y),
                                         PADDLE_W, PADDLE_H, BG)
                        screen.fill_rect(PADDLE_X0, int(player_y),
                                         PADDLE_W, PADDLE_H, ACCENT)
                        changed = True
                    if int(old_bx) != int(bx) or int(old_by) != int(by):
                        screen.fill_rect(int(bx), int(by), BALL, BALL,
                                         BALL_C)
                    if changed:
                        screen.show()
                if dirty and state == STATE_PLAY:
                    draw_field(screen)
                    draw_scores(screen, player_score, cpu_score)
                    draw_paddles(screen, player_y, ai_y)
                    draw_ball(screen, bx, by)
                    dirty = False

        elif dirty:
            if state == STATE_START:
                draw_start(screen, wins, losses)
            elif state == STATE_OVER:
                draw_over(screen, player_score > cpu_score,
                          player_score, cpu_score)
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
