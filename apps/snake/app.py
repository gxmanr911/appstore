"""Snake - classic snake game for esp-OS.

Rules:
  Guide the snake to the food. Each food makes the snake longer and adds
  one point. The snake speeds up as the score grows. Hitting a wall or
  your own body ends the game. The best score is saved.

Controls:
  Swipe            - turn the snake up, down, left or right
  Tap              - start, pause or resume (tap again on game over)
  BOOT short       - pause or resume (also starts and restarts)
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

COLS = 15
ROWS = 15
CELL = 18
GRID_X = (466 - COLS * CELL) // 2
GRID_Y = 108

STEP_START_MS = 220
STEP_MIN_MS = 80
STEP_FASTEN_MS = 8

STATE_READY = 0
STATE_PLAYING = 1
STATE_PAUSED = 2
STATE_OVER = 3

_PAL = hw.palette()
BG = _PAL["bg"]
TEXT = _PAL["text"]
MUTED = _PAL["muted"]
ACCENT = _PAL["accent"]
LINE = _PAL["border"]
WARN = _PAL["danger"]
WHITE = _PAL["white"]

GRID_LINE = hw.mix(BG, LINE, 0.5)
HEAD = ACCENT
BODY = hw.mix(ACCENT, BG, 0.35)
FOOD = WARN
FOOD_EDGE = hw.mix(WARN, WHITE, 0.45)

UP = (0, -1)
DOWN = (0, 1)
LEFT = (-1, 0)
RIGHT = (1, 0)

OVERLAY_READY = (83, 172, 300, 108)
OVERLAY_PAUSE = (103, 190, 260, 90)
OVERLAY_OVER = (83, 156, 300, 148)


def _in_rect(rect, x, y):
    return (rect[0] <= x < rect[0] + rect[2] and
            rect[1] <= y < rect[1] + rect[3])


def _cell_xy(cx, cy):
    return GRID_X + cx * CELL, GRID_Y + cy * CELL


def _draw_cell(screen, cx, cy, color):
    x, y = _cell_xy(cx, cy)
    screen.fill_rect(x + 2, y + 2, CELL - 4, CELL - 4, color)


def _draw_food(screen, food):
    if food is None:
        return
    x, y = _cell_xy(food[0], food[1])
    cx = x + CELL // 2
    cy = y + CELL // 2
    screen.circle(cx, cy, CELL // 2 - 3, FOOD_EDGE, True)
    screen.circle(cx, cy, CELL // 2 - 5, FOOD, True)


def _draw_score(screen, score, best):
    screen.fill_rect(120, 58, 226, 18, BG)
    screen.center_text("SCORE %d  BEST %d" % (score, best), 60,
                       TEXT, 2)


def _draw_board(screen):
    """Draw the background, grid lines, frame, title and hint."""
    screen.clear(BG)
    screen.center_text("SNAKE", 26, ACCENT, 3)
    screen.center_text("SWIPE: TURN  TAP: PAUSE", 398, MUTED, 2)
    side_w = COLS * CELL
    side_h = ROWS * CELL
    for i in range(1, COLS):
        screen.fill_rect(GRID_X + i * CELL, GRID_Y, 2, side_h,
                         GRID_LINE)
    for j in range(1, ROWS):
        screen.fill_rect(GRID_X, GRID_Y + j * CELL, side_w, 2,
                         GRID_LINE)
    screen.rect(GRID_X, GRID_Y, side_w, side_h, LINE, 2)


def _draw_snake(screen, snake):
    for i, seg in enumerate(snake):
        _draw_cell(screen, seg[0], seg[1], HEAD if i == 0 else BODY)


def _draw_overlay(screen, state, score, best, new_best, won):
    if state == STATE_PLAYING:
        return
    if state == STATE_READY:
        r = OVERLAY_READY
        screen.fill_rect(r[0], r[1], r[2], r[3], BG)
        screen.rect(r[0], r[1], r[2], r[3], ACCENT, 2)
        screen.center_text("TAP TO START", 190, ACCENT, 2)
        screen.center_text("SWIPE TO TURN", 218, MUTED, 2)
        screen.center_text("BOOT: PAUSE", 246, MUTED, 2)
    elif state == STATE_PAUSED:
        r = OVERLAY_PAUSE
        screen.fill_rect(r[0], r[1], r[2], r[3], BG)
        screen.rect(r[0], r[1], r[2], r[3], ACCENT, 2)
        screen.center_text("PAUSED", 204, ACCENT, 3)
        screen.center_text("TAP: RESUME", 250, MUTED, 2)
    else:
        r = OVERLAY_OVER
        screen.fill_rect(r[0], r[1], r[2], r[3], BG)
        screen.rect(r[0], r[1], r[2], r[3], ACCENT, 2)
        if won:
            title = "YOU WIN!"
        else:
            title = "GAME OVER"
        screen.center_text(title, 170, ACCENT, 3)
        screen.center_text("SCORE %d  BEST %d" % (score, best),
                           212, TEXT, 2)
        if new_best:
            screen.center_text("NEW BEST!", 236, ACCENT, 2)
        screen.center_text("TAP TO RESTART", 264, MUTED, 2)


def _draw_all(screen, snake, food, score, best, state,
              new_best=False, won=False):
    _draw_board(screen)
    _draw_score(screen, score, best)
    if not won:
        _draw_food(screen, food)
    _draw_snake(screen, snake)
    _draw_overlay(screen, state, score, best, new_best, won)
    screen.show()


def _new_snake():
    cy = ROWS // 2
    cx = COLS // 2
    return [(cx + 1, cy), (cx, cy), (cx - 1, cy)]


def _spawn_food(snake):
    taken = {}
    for seg in snake:
        taken[(seg[0], seg[1])] = True
    free = []
    for y in range(ROWS):
        for x in range(COLS):
            if (x, y) not in taken:
                free.append((x, y))
    if not free:
        return None
    return free[random.randrange(len(free))]


def _turn_ok(cur, new):
    if new == cur:
        return False
    if new[0] == -cur[0] and new[1] == -cur[1]:
        return False
    return True


def _dir_from_swipe(dx, dy):
    if abs(dx) > abs(dy):
        return RIGHT if dx > 0 else LEFT
    return DOWN if dy > 0 else UP


def _step_delay(score):
    ms = STEP_START_MS - score * STEP_FASTEN_MS
    if ms < STEP_MIN_MS:
        ms = STEP_MIN_MS
    return ms


def main():
    screen = hw.Screen(auto_refresh=False)
    touch = hw.TouchPad()
    boot = hw.Button()
    settings = hw.load_settings(DEFAULTS)
    try:
        best = max(0, int(settings.get("best", 0)))
    except Exception:
        best = 0

    state = STATE_READY
    snake = _new_snake()
    direction = RIGHT
    pending = []
    food = _spawn_food(snake)
    score = 0
    step_ms = STEP_START_MS
    new_best = False
    won = False
    dirty = True

    def save_best():
        settings["best"] = best
        try:
            hw.save_settings(settings)
        except Exception as e:
            print("[snake] save failed:", e)

    def start_game():
        nonlocal snake, direction, pending, food, score, step_ms
        nonlocal state, new_best, won, dirty
        snake = _new_snake()
        direction = RIGHT
        pending = []
        food = _spawn_food(snake)
        score = 0
        step_ms = STEP_START_MS
        new_best = False
        won = False
        state = STATE_PLAYING
        dirty = True

    def end_game(win=False):
        nonlocal state, best, new_best, won, dirty
        won = win
        new_best = False
        if score > best:
            best = score
            new_best = True
            save_best()
        state = STATE_OVER
        dirty = True
        print("[snake] game over score:", score, "best:", best)

    def do_step():
        nonlocal snake, direction, food, score, step_ms, state
        while pending:
            nd = pending.pop(0)
            if _turn_ok(direction, nd):
                direction = nd
                break
        hx, hy = snake[0]
        nx = hx + direction[0]
        ny = hy + direction[1]
        if nx < 0 or nx >= COLS or ny < 0 or ny >= ROWS:
            end_game(False)
            return
        growing = (food is not None and nx == food[0] and
                   ny == food[1])
        limit = len(snake) if growing else len(snake) - 1
        for i in range(limit):
            if snake[i][0] == nx and snake[i][1] == ny:
                end_game(False)
                return
        tail = None
        if not growing:
            tail = snake.pop()
        prev = snake[0]
        snake.insert(0, (nx, ny))
        if tail is not None and tail != (nx, ny) and tail != prev:
            _draw_cell(screen, tail[0], tail[1], BG)
        _draw_cell(screen, prev[0], prev[1], BODY)
        _draw_cell(screen, nx, ny, HEAD)
        if growing:
            score += 1
            step_ms = _step_delay(score)
            _draw_score(screen, score, best)
            food = _spawn_food(snake)
            if food is None:
                end_game(True)
                return
            _draw_food(screen, food)
        screen.show()

    print("[snake] start, best:", best)

    touching = False
    touch_down = None
    last_pos = None
    last_seen = 0
    max_d2 = 0
    boot_down = None
    last_step = time.ticks_ms()

    while True:
        now = time.ticks_ms()
        p = touch.read()
        if p is not None:
            last_seen = now
            if not touching:
                touching = True
                touch_down = p
                last_pos = p
                max_d2 = 0
            else:
                last_pos = p
                dx = p[0] - touch_down[0]
                dy = p[1] - touch_down[1]
                d2 = dx * dx + dy * dy
                if d2 > max_d2:
                    max_d2 = d2
        elif touching and time.ticks_diff(now, last_seen) >= 90:
            dx = last_pos[0] - touch_down[0]
            dy = last_pos[1] - touch_down[1]
            swipe = max_d2 >= 24 * 24
            if swipe and state == STATE_PLAYING:
                nd = _dir_from_swipe(dx, dy)
                ref = pending[-1] if pending else direction
                if _turn_ok(ref, nd) and len(pending) < 2:
                    pending.append(nd)
            elif max_d2 <= 20 * 20:
                if state == STATE_READY or state == STATE_OVER:
                    start_game()
                elif state == STATE_PLAYING:
                    state = STATE_PAUSED
                    dirty = True
                elif state == STATE_PAUSED:
                    state = STATE_PLAYING
                    last_step = now
                    dirty = True
            touching = False
            touch_down = None
            last_pos = None
            max_d2 = 0

        if boot.pressed():
            if boot_down is None:
                boot_down = now
            elif time.ticks_diff(now, boot_down) >= 1200:
                print("[snake] exiting")
                return
        else:
            if boot_down is not None:
                held = time.ticks_diff(now, boot_down)
                boot_down = None
                if held >= 40:
                    if state == STATE_READY or state == STATE_OVER:
                        start_game()
                    elif state == STATE_PLAYING:
                        state = STATE_PAUSED
                        dirty = True
                    elif state == STATE_PAUSED:
                        state = STATE_PLAYING
                        last_step = now
                        dirty = True

        if dirty:
            _draw_all(screen, snake, food, score, best, state,
                      new_best, won)
            dirty = False
            last_step = now

        if state == STATE_PLAYING:
            if time.ticks_diff(now, last_step) >= step_ms:
                last_step = now
                do_step()

        time.sleep_ms(15)


if __name__ == "__main__":
    main()
