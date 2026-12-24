"""Flappy - Flappy Bird style game for esp-OS.

Rules:
  The bird falls all the time. Tap (or press BOOT) to flap up.
  Fly through the gaps between the pipes. Do not hit a pipe, the top or
  the ground. Each pipe you pass gives 1 point.
  The gap gets a little smaller and the pipes move a little faster as
  your score goes up.

Controls:
  Tap screen      - flap (start or retry on the title and game over pages)
  BOOT short      - flap (start or retry on the title and game over pages)
  Hold BOOT       - exit back to the app list

The best score is saved in settings.json in this app folder:

  {"best": 0}
"""

import random
import time

_here = __file__.replace("\\", "/")
_app_dir = _here[: _here.rfind("/")] if "/" in _here else "."

import hardware as hw  # noqa: E402

hw.SETTINGS_PATH = (_app_dir + "/settings.json") if _app_dir else "settings.json"

DEFAULTS = {"best": 0}

_PAL = hw.palette()
BG = _PAL["bg"]
TEXT = _PAL["text"]
MUTED = _PAL["muted"]
ACCENT = _PAL["accent"]
WARN = _PAL["danger"]
WHITE = _PAL["white"]

BIRD_BODY = hw.mix(ACCENT, WHITE, 0.40)
BIRD_WING = hw.mix(BG, ACCENT, 0.55)
BEAK = hw.mix(WARN, WHITE, 0.25)
PIPE = hw.mix(BG, ACCENT, 0.34)
PIPE_EDGE = hw.mix(BG, ACCENT, 0.72)
PIPE_CAP = hw.mix(BG, ACCENT, 0.85)
GROUND = hw.mix(BG, MUTED, 0.45)
GROUND_LINE = hw.mix(BG, ACCENT, 0.60)

# Playfield: kept inside the round screen (center 233,233 radius ~228).
PLAY_X = 62
PLAY_Y = 88
PLAY_W = 344
PLAY_H = 292
GROUND_Y = 372

BIRD_X = 132
BIRD_R = 11

PIPE_W = 56
PIPE_CAP_H = 14
PIPE_CAP_OUT = 4
PIPE_GAP = 152
PIPE_GAP_MIN = 116
PIPE_SPACING = 196
PIPE_SPEED = 150.0
PIPE_SPEED_STEP = 5.0
PIPE_SPEED_MAX = 240.0

GRAVITY = 1350.0
FLAP_V = -430.0
MAX_FALL = 520.0


def gap_for(score):
    """Gap height in pixels for a score. Gets smaller with score."""
    gap = PIPE_GAP - int(score) * 4
    if gap < PIPE_GAP_MIN:
        gap = PIPE_GAP_MIN
    return gap


def speed_for(score):
    """Pipe speed in pixels per second for a score."""
    speed = PIPE_SPEED + int(score) * PIPE_SPEED_STEP
    if speed > PIPE_SPEED_MAX:
        speed = PIPE_SPEED_MAX
    return speed


def new_game():
    return {
        "bird_y": 210.0,
        "vy": 0.0,
        "pipes": [],
        "score": 0,
        "dead": False,
        "elapsed": 0,
    }


def flap(state):
    """Flap the bird up. Returns True if the bird is alive."""
    if state["dead"]:
        return False
    state["vy"] = FLAP_V
    return True


def add_pipe(state, x=None):
    """Add one pipe. Each pipe is [x, gap_y, scored, gap]."""
    gap = gap_for(state["score"])
    min_top = PLAY_Y + 34
    max_top = GROUND_Y - gap - 28
    if max_top < min_top:
        max_top = min_top
    gaps = (max_top - min_top) // 2 + 1
    gap_y = min_top + random.randrange(gaps) * 2
    if gap_y > max_top:
        gap_y = max_top
    if x is None:
        if state["pipes"]:
            x = state["pipes"][-1][0] + PIPE_SPACING
        else:
            x = PLAY_X + PLAY_W + 4
    pipe = [x, gap_y, False, gap]
    state["pipes"].append(pipe)
    return pipe


def step(state, dt_ms):
    """Move the game forward by dt_ms milliseconds."""
    if state["dead"]:
        return
    dt_ms = int(dt_ms)
    if dt_ms < 0:
        dt_ms = 0
    if dt_ms > 60:
        dt_ms = 60
    state["elapsed"] += dt_ms
    dt = dt_ms / 1000.0

    state["vy"] += GRAVITY * dt
    if state["vy"] > MAX_FALL:
        state["vy"] = MAX_FALL
    state["bird_y"] += state["vy"] * dt

    speed = speed_for(state["score"])
    pipes = state["pipes"]
    i = 0
    while i < len(pipes):
        p = pipes[i]
        p[0] -= speed * dt
        if p[0] + PIPE_W < PLAY_X:
            pipes.pop(i)
            continue
        i += 1

    if not pipes or pipes[-1][0] <= PLAY_X + PLAY_W - PIPE_SPACING:
        add_pipe(state)

    bx0 = BIRD_X - BIRD_R
    by0 = state["bird_y"] - BIRD_R
    bx1 = BIRD_X + BIRD_R
    by1 = state["bird_y"] + BIRD_R
    for p in pipes:
        if not p[2] and p[0] + PIPE_W < BIRD_X:
            p[2] = True
            state["score"] += 1
        if p[0] < bx1 and p[0] + PIPE_W > bx0:
            if by0 < p[1] or by1 > p[1] + p[3]:
                state["dead"] = True

    if state["bird_y"] - BIRD_R <= PLAY_Y:
        state["dead"] = True
    if state["bird_y"] + BIRD_R >= GROUND_Y:
        state["dead"] = True


def _clip_rect(x, y, w, h):
    """Cut a rectangle to the playfield. Returns None if nothing is left."""
    x0 = x
    y0 = y
    x1 = x + w
    y1 = y + h
    if x0 < PLAY_X:
        x0 = PLAY_X
    if x1 > PLAY_X + PLAY_W:
        x1 = PLAY_X + PLAY_W
    if y0 < PLAY_Y:
        y0 = PLAY_Y
    if y1 > GROUND_Y:
        y1 = GROUND_Y
    if x1 <= x0 or y1 <= y0:
        return None
    return (x0, y0, x1 - x0, y1 - y0)


def _draw_bird(screen, cx, cy, r):
    screen.circle(cx, cy, r, BIRD_BODY, filled=True)
    wing_r = max(4, r // 2)
    screen.circle(cx - r // 3, cy + 2, wing_r, BIRD_WING, filled=True)
    eye_r = max(3, r // 3 + 1)
    pupil_r = max(2, eye_r // 2)
    ey = cy - r // 3
    ex = cx + r // 3
    screen.circle(ex, ey, eye_r, WHITE, filled=True)
    screen.circle(ex + 1, ey, pupil_r, BG, filled=True)
    screen.fill_rect(cx + r - 2, cy - 2, 8, 6, BEAK)


def _draw_pipe(screen, x, y, h, top):
    if h <= 0:
        return
    box = _clip_rect(x, y, PIPE_W, h)
    if box is None:
        return
    screen.fill_rect(box[0], box[1], box[2], box[3], PIPE)
    screen.rect(box[0], box[1], box[2], box[3], PIPE_EDGE, 2)
    if h < PIPE_CAP_H + 6:
        return
    if top:
        cy = y + h - PIPE_CAP_H
    else:
        cy = y
    if y < PLAY_Y:
        cy = PLAY_Y
    if cy + PIPE_CAP_H > GROUND_Y:
        cy = GROUND_Y - PIPE_CAP_H
    if cy < PLAY_Y:
        return
    cbox = _clip_rect(x - PIPE_CAP_OUT, cy, PIPE_W + PIPE_CAP_OUT * 2,
                      PIPE_CAP_H)
    if cbox is None:
        return
    screen.fill_rect(cbox[0], cbox[1], cbox[2], cbox[3], PIPE_CAP)
    screen.rect(cbox[0], cbox[1], cbox[2], cbox[3], PIPE_EDGE, 2)


def draw_playfield(screen, state):
    """Redraw only the playfield: pipes, ground and the bird."""
    screen.fill_rect(PLAY_X, PLAY_Y, PLAY_W, PLAY_H, BG)
    screen.fill_rect(PLAY_X, GROUND_Y, PLAY_W, PLAY_Y + PLAY_H - GROUND_Y,
                     GROUND)
    screen.fill_rect(PLAY_X, GROUND_Y, PLAY_W, 2, GROUND_LINE)
    for p in state["pipes"]:
        x = int(p[0])
        gy = int(p[1])
        gap = int(p[3])
        _draw_pipe(screen, x, PLAY_Y, gy - PLAY_Y, True)
        _draw_pipe(screen, x, gy + gap, GROUND_Y - (gy + gap), False)
    _draw_bird(screen, BIRD_X, int(state["bird_y"]), BIRD_R)


def draw_hud(screen, score):
    """Redraw only the score line at the top."""
    screen.fill_rect(118, 50, 230, 24, BG)
    screen.center_text("SCORE %d" % int(score), 56, TEXT, 2)


def draw_play_full(screen, state):
    screen.clear(BG)
    screen.center_text("FLAPPY", 18, ACCENT, 3)
    draw_hud(screen, state["score"])
    draw_playfield(screen, state)
    screen.center_text("TAP: FLAP  HOLD: EXIT", 394, MUTED, 2)
    screen.show()


def draw_start(screen, best):
    screen.clear(BG)
    screen.center_text("FLAPPY", 92, ACCENT, 3)
    _draw_bird(screen, 233, 196, 18)
    screen.center_text("TAP TO START", 276, TEXT, 3)
    screen.center_text("BEST %d" % int(best), 326, MUTED, 2)
    screen.center_text("HOLD BOOT: EXIT", 362, MUTED, 2)
    screen.show()


def draw_over(screen, score, best):
    screen.clear(BG)
    screen.center_text("GAME OVER", 130, WARN, 3)
    screen.center_text("SCORE %d" % int(score), 206, TEXT, 3)
    screen.center_text("BEST %d" % int(best), 246, MUTED, 3)
    screen.center_text("TAP TO RETRY", 316, ACCENT, 2)
    screen.center_text("HOLD BOOT: EXIT", 346, MUTED, 2)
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
    settings["best"] = best

    mode = "start"
    state = new_game()
    need_full = False
    prev_score = 0
    last_tick = time.ticks_ms()
    touching = False
    boot_down = None

    print("[flappy] start, best:", best)
    draw_start(screen, best)

    while True:
        now = time.ticks_ms()
        act = False

        # Tap anywhere: flap or start or retry.
        p = touch.read()
        if p is not None:
            if not touching:
                touching = True
                act = True
        else:
            touching = False

        # BOOT short: same as a tap. Hold: exit.
        if boot.pressed():
            if boot_down is None:
                boot_down = now
            elif time.ticks_diff(now, boot_down) >= 1200:
                print("[flappy] exiting to app list")
                return
        else:
            if boot_down is not None:
                held = time.ticks_diff(now, boot_down)
                boot_down = None
                if held >= 40:
                    act = True

        if act:
            if mode == "play":
                flap(state)
            else:
                state = new_game()
                mode = "play"
                need_full = True
                prev_score = 0
                last_tick = now

        if mode == "play":
            dt = time.ticks_diff(now, last_tick)
            if dt < 0:
                dt = 0
            if dt > 0:
                step(state, dt)
                last_tick = now
            if state["dead"]:
                score = state["score"]
                if score > best:
                    best = score
                    settings["best"] = best
                    try:
                        hw.save_settings(settings)
                    except Exception as e:
                        print("[flappy] save failed:", e)
                mode = "over"
                print("[flappy] game over, score:", score, "best:", best)
                draw_over(screen, score, best)
            elif need_full:
                draw_play_full(screen, state)
                prev_score = state["score"]
                need_full = False
            else:
                draw_playfield(screen, state)
                if state["score"] != prev_score:
                    draw_hud(screen, state["score"])
                    prev_score = state["score"]
                screen.show()

        time.sleep_ms(16)


if __name__ == "__main__":
    main()
