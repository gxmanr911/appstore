"""Tetris - classic block puzzle for esp-OS.

Rules:
  Move and rotate falling blocks to fill full rows.
  Full rows clear and give points. The game speeds up as you clear lines.
  A new block falls faster each level (10 lines per level).

Controls:
  Tap LEFT / RIGHT   - move the block
  Tap DOWN           - soft drop one cell
  Tap ROTATE         - turn the block
  Tap DROP           - hard drop to the bottom
  Tap PAUSE          - pause or resume
  Swipe left / right - move the block
  Swipe down         - hard drop
  Swipe up           - turn the block
  Tap screen         - restart after game over
  BOOT short         - rotate the block
  Hold BOOT          - exit to the app list

Score:
  1 row 100, 2 rows 300, 3 rows 500, 4 rows 800, times the level.
  Soft drop +1 per cell, hard drop +2 per cell.

The high score is saved in settings.json in this app folder:

  {"high": 0}
"""

import random
import time

_here = __file__.replace("\\", "/")
_app_dir = _here[: _here.rfind("/")] if "/" in _here else "."

import hardware as hw  # noqa: E402

hw.SETTINGS_PATH = (_app_dir + "/settings.json") if _app_dir else "settings.json"

DEFAULTS = {"high": 0}

COLS = 10
ROWS = 20
CELL = 14
BOARD_W = COLS * CELL
BOARD_H = ROWS * CELL
BOARD_X = 160
BOARD_Y = 76

_PAL = hw.palette()
BG = _PAL["bg"]
TEXT = _PAL["text"]
MUTED = _PAL["muted"]
ACCENT = _PAL["accent"]
LINE = _PAL["border"]
WARN = _PAL["danger"]
WHITE = _PAL["white"]

CELL_BG = hw.mix(BG, LINE, 0.35)

# Seven block colors, all mixed from the CSS theme.
COLORS = (
    CELL_BG,
    hw.mix(ACCENT, WHITE, 0.60),   # I
    hw.mix(ACCENT, WHITE, 0.25),   # O
    hw.mix(WARN, WHITE, 0.55),     # T
    hw.mix(ACCENT, WARN, 0.35),    # S
    hw.mix(WARN, WHITE, 0.15),     # Z
    hw.mix(ACCENT, BG, 0.35),      # J
    hw.mix(ACCENT, WHITE, 0.85),   # L
)

BTN_LEFT = (58, 120, 88, 42)
BTN_RIGHT = (58, 170, 88, 42)
BTN_DOWN = (58, 220, 88, 42)
BTN_ROTATE = (320, 120, 88, 42)
BTN_DROP = (320, 170, 88, 42)
BTN_PAUSE = (320, 220, 88, 42)

STATS_X = 48
STATS_Y = 290
STATS_W = 108
STATS_H = 66

PREVIEW_X = 332
PREVIEW_Y = 272
PREVIEW_W = 64
PREVIEW_H = 76

SCORE_TABLE = (0, 100, 300, 500, 800)

# Base shapes in a 4x4 box: I, O, T, S, Z, J, L.
BASE = (
    ((0, 1), (1, 1), (2, 1), (3, 1)),
    ((1, 0), (2, 0), (1, 1), (2, 1)),
    ((1, 0), (0, 1), (1, 1), (2, 1)),
    ((1, 0), (2, 0), (0, 1), (1, 1)),
    ((0, 0), (1, 0), (1, 1), (2, 1)),
    ((0, 0), (0, 1), (1, 1), (2, 1)),
    ((2, 0), (0, 1), (1, 1), (2, 1)),
)


def _rot_cells(cells):
    """Turn a shape one quarter clockwise in its 4x4 box."""
    out = []
    for x, y in cells:
        out.append((3 - y, x))
    out.sort()
    return tuple(out)


def _build_rots():
    rots = []
    for kind, base in enumerate(BASE):
        if kind == 1:  # O never changes
            rots.append((base, base, base, base))
            continue
        one = _rot_cells(base)
        two = _rot_cells(one)
        three = _rot_cells(two)
        rots.append((base, one, two, three))
    return tuple(rots)


ROTS = _build_rots()

KICK_OFFSETS = (0, -1, 1, -2, 2)


def empty_board():
    return [[0] * COLS for _ in range(ROWS)]


def collides(board, cells, px, py):
    """True when the shape at px, py hits a wall, the floor or a block."""
    for dx, dy in cells:
        x = px + dx
        y = py + dy
        if x < 0 or x >= COLS or y >= ROWS:
            return True
        if y >= 0 and board[y][x]:
            return True
    return False


def rotate_piece(board, kind, rot, px, py):
    """Return (new_rot, new_px) after a turn with wall kick, or None."""
    new_rot = (rot + 1) % 4
    cells = ROTS[kind][new_rot]
    for off in KICK_OFFSETS:
        nx = px + off
        if not collides(board, cells, nx, py):
            return new_rot, nx
    return None


def lock_piece(board, kind, rot, px, py):
    """Write the active block into the board grid."""
    color = kind + 1
    for dx, dy in ROTS[kind][rot]:
        x = px + dx
        y = py + dy
        if 0 <= y < ROWS and 0 <= x < COLS:
            board[y][x] = color


def clear_lines(board):
    """Remove full rows, add empty rows on top. Return rows cleared."""
    cleared = 0
    row = ROWS - 1
    while row >= 0:
        full = True
        for col in range(COLS):
            if not board[row][col]:
                full = False
                break
        if full:
            cleared += 1
            del board[row]
            board.insert(0, [0] * COLS)
        else:
            row -= 1
    return cleared


def score_for(cleared, level):
    if cleared < 0 or cleared >= len(SCORE_TABLE):
        return 0
    return SCORE_TABLE[cleared] * level


def level_for(lines):
    return 1 + lines // 10


def drop_interval(level):
    ms = 750 - (level - 1) * 70
    if ms < 110:
        ms = 110
    return ms


def _in_rect(rect, x, y):
    return (rect[0] <= x < rect[0] + rect[2] and
            rect[1] <= y < rect[1] + rect[3])


def _button(screen, rect, label, active):
    border = ACCENT if active else LINE
    color = ACCENT if active else TEXT
    screen.rect(rect[0], rect[1], rect[2], rect[3], border, 2)
    screen.center_text(label, rect[1] + (rect[3] - 14) // 2, color, 2,
                       cx=rect[0] + rect[2] // 2)


def draw_frame(screen):
    """Draw the static screen parts: title, buttons, labels, empty board."""
    screen.clear(BG)
    screen.center_text("TETRIS", 26, ACCENT, 2)
    _button(screen, BTN_LEFT, "LEFT", False)
    _button(screen, BTN_RIGHT, "RIGHT", False)
    _button(screen, BTN_DOWN, "DOWN", False)
    _button(screen, BTN_ROTATE, "ROTATE", False)
    _button(screen, BTN_DROP, "DROP", False)
    _button(screen, BTN_PAUSE, "PAUSE", False)
    screen.center_text("SCORE", 274, MUTED, 2, cx=102)
    screen.center_text("NEXT", 276, MUTED, 2, cx=364)
    for r in range(ROWS):
        y = BOARD_Y + r * CELL
        for c in range(COLS):
            screen.fill_rect(BOARD_X + c * CELL, y, CELL, CELL, CELL_BG)
    screen.rect(BOARD_X - 2, BOARD_Y - 2, BOARD_W + 4, BOARD_H + 4, LINE, 2)
    screen.show()


def draw_board(screen, board):
    for r in range(ROWS):
        y = BOARD_Y + r * CELL
        for c in range(COLS):
            screen.fill_rect(BOARD_X + c * CELL, y, CELL, CELL,
                             COLORS[board[r][c]])
    screen.show()


def draw_stats(screen, score, level, lines):
    screen.fill_rect(STATS_X, STATS_Y, STATS_W, STATS_H, BG)
    screen.center_text(str(score), 292, ACCENT, 2, cx=102)
    screen.center_text("LEVEL %d" % level, 318, TEXT, 2, cx=102)
    screen.center_text("LINES %d" % lines, 342, MUTED, 2, cx=102)
    screen.show()


def draw_next(screen, next_kind):
    screen.fill_rect(PREVIEW_X, PREVIEW_Y, PREVIEW_W, PREVIEW_H, BG)
    screen.center_text("NEXT", 276, MUTED, 2, cx=364)
    cells = ROTS[next_kind][0]
    minx = 4
    maxx = -1
    miny = 4
    maxy = -1
    for x, y in cells:
        if x < minx:
            minx = x
        if x > maxx:
            maxx = x
        if y < miny:
            miny = y
        if y > maxy:
            maxy = y
    size = 12
    box = 48
    w = (maxx - minx + 1) * size
    h = (maxy - miny + 1) * size
    ox = 340 + (box - w) // 2 - minx * size
    oy = 298 + (box - h) // 2 - miny * size
    color = COLORS[next_kind + 1]
    for x, y in cells:
        screen.fill_rect(ox + x * size, oy + y * size, size, size, color)
    screen.show()


def draw_blocks(screen, piece, fill=None):
    """Draw or erase the four cells of the active block."""
    kind, rot, px, py = piece
    color = COLORS[kind + 1] if fill is None else fill
    for dx, dy in ROTS[kind][rot]:
        x = px + dx
        y = py + dy
        if 0 <= y < ROWS and 0 <= x < COLS:
            screen.fill_rect(BOARD_X + x * CELL, BOARD_Y + y * CELL,
                             CELL, CELL, color)
    screen.show()


def draw_pause_overlay(screen):
    screen.fill_rect(BOARD_X, 170, BOARD_W, 92, BG)
    screen.rect(BOARD_X, 170, BOARD_W, 92, ACCENT, 2)
    screen.center_text("PAUSED", 186, ACCENT, 2, cx=233)
    screen.center_text("TAP RESUME", 230, MUTED, 2, cx=233)
    screen.show()


def draw_game_over(screen, score, high):
    screen.clear(BG)
    screen.center_text("GAME OVER", 150, WARN, 3)
    screen.center_text("SCORE %d" % score, 202, ACCENT, 2)
    screen.center_text("HIGH %d" % high, 228, MUTED, 2)
    screen.center_text("TAP TO RESTART", 280, TEXT, 2)
    screen.center_text("HOLD BOOT: EXIT", 306, MUTED, 2)
    screen.show()


def main():
    screen = hw.Screen(auto_refresh=False)
    touch = hw.TouchPad()
    boot = hw.Button()
    settings = hw.load_settings(DEFAULTS)
    try:
        high = max(0, int(settings.get("high", 0)))
    except Exception:
        high = 0

    board = empty_board()
    cur = [0, 0, 3, -1]
    next_kind = 0
    score = 0
    lines = 0
    level = 1
    over = False
    paused = False
    last_drop = 0

    def abs_cells(piece):
        kind, rot, px, py = piece
        out = []
        for dx, dy in ROTS[kind][rot]:
            out.append((px + dx, py + dy))
        return out

    def spawn():
        nonlocal cur, next_kind, over
        kind = next_kind
        next_kind = random.randrange(7)
        cur = [kind, 0, 3, -1]
        if collides(board, ROTS[kind][0], 3, -1):
            over = True
            return False
        return True

    def save_high():
        settings["high"] = high
        try:
            hw.save_settings(settings)
        except Exception as e:
            print("[tetris] save failed:", e)

    def show_game_over():
        nonlocal high
        if score > high:
            high = score
            save_high()
        draw_game_over(screen, score, high)
        print("[tetris] game over, score:", score)

    def new_game():
        nonlocal board, score, lines, level, over, paused, last_drop
        board = empty_board()
        score = 0
        lines = 0
        level = 1
        over = False
        paused = False
        last_drop = time.ticks_ms()
        spawn()
        draw_frame(screen)
        draw_stats(screen, score, level, lines)
        draw_next(screen, next_kind)
        if not over:
            draw_blocks(screen, cur)
        print("[tetris] new game")

    def move(dx, dy):
        if over or paused:
            return False
        kind, rot, px, py = cur
        if collides(board, ROTS[kind][rot], px + dx, py + dy):
            return False
        old = abs_cells(cur)
        cur[2] = px + dx
        cur[3] = py + dy
        new = abs_cells(cur)
        for x, y in old:
            if (x, y) not in new and 0 <= y < ROWS:
                screen.fill_rect(BOARD_X + x * CELL, BOARD_Y + y * CELL,
                                 CELL, CELL, CELL_BG)
        for x, y in new:
            if (x, y) not in old and 0 <= y < ROWS:
                screen.fill_rect(BOARD_X + x * CELL, BOARD_Y + y * CELL,
                                 CELL, CELL, COLORS[kind + 1])
        screen.show()
        return True

    def turn():
        nonlocal score
        if over or paused:
            return
        kind, rot, px, py = cur
        res = rotate_piece(board, kind, rot, px, py)
        if res is None:
            return
        draw_blocks(screen, cur, CELL_BG)
        cur[1] = res[0]
        cur[2] = res[1]
        draw_blocks(screen, cur)

    def lock_and_spawn():
        nonlocal score, lines, level, last_drop
        lock_piece(board, cur[0], cur[1], cur[2], cur[3])
        cleared = clear_lines(board)
        if cleared:
            score += score_for(cleared, level)
            lines += cleared
            level = level_for(lines)
            draw_board(screen, board)
            draw_stats(screen, score, level, lines)
        if not spawn():
            show_game_over()
            return
        draw_next(screen, next_kind)
        draw_blocks(screen, cur)
        last_drop = time.ticks_ms()

    def add_score(pts):
        nonlocal score
        score += pts
        draw_stats(screen, score, level, lines)

    def soft_drop():
        if not move(0, 1):
            lock_and_spawn()
        else:
            add_score(1)

    def hard_drop():
        nonlocal score
        if over or paused:
            return
        kind, rot, px, py = cur
        steps = 0
        while not collides(board, ROTS[kind][rot], px, py + steps + 1):
            steps += 1
        if steps:
            draw_blocks(screen, cur, CELL_BG)
            cur[3] = py + steps
            draw_blocks(screen, cur)
            score += steps * 2
            draw_stats(screen, score, level, lines)
        lock_and_spawn()

    def pause_game():
        nonlocal paused
        paused = True
        draw_pause_overlay(screen)

    def resume_game():
        nonlocal paused, last_drop
        paused = False
        last_drop = time.ticks_ms()
        draw_board(screen, board)
        draw_stats(screen, score, level, lines)
        draw_next(screen, next_kind)
        draw_blocks(screen, cur)

    print("[tetris] start, high:", high)
    new_game()

    touching = False
    touch_down = None
    last_pos = None
    last_seen = 0
    max_d2 = 0
    boot_down = None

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
            if over:
                new_game()
            elif paused:
                if max_d2 <= 20 * 20:
                    resume_game()
            elif max_d2 > 20 * 20:
                if abs(dx) >= 30 and abs(dx) > abs(dy):
                    if dx < 0:
                        move(-1, 0)
                    else:
                        move(1, 0)
                elif dy >= 30:
                    hard_drop()
                elif dy <= -30:
                    turn()
            else:
                tx = touch_down[0]
                ty = touch_down[1]
                if _in_rect(BTN_LEFT, tx, ty):
                    move(-1, 0)
                elif _in_rect(BTN_RIGHT, tx, ty):
                    move(1, 0)
                elif _in_rect(BTN_DOWN, tx, ty):
                    soft_drop()
                elif _in_rect(BTN_ROTATE, tx, ty):
                    turn()
                elif _in_rect(BTN_DROP, tx, ty):
                    hard_drop()
                elif _in_rect(BTN_PAUSE, tx, ty):
                    pause_game()
            touching = False
            touch_down = None
            last_pos = None
            max_d2 = 0

        if boot.pressed():
            if boot_down is None:
                boot_down = now
            elif time.ticks_diff(now, boot_down) >= 1200:
                print("[tetris] exiting to app list")
                return
        else:
            if boot_down is not None:
                held = time.ticks_diff(now, boot_down)
                boot_down = None
                if held >= 40:
                    if over:
                        new_game()
                    elif paused:
                        resume_game()
                    else:
                        turn()

        if (not over and not paused and
                time.ticks_diff(now, last_drop) >= drop_interval(level)):
            last_drop = now
            if not move(0, 1):
                lock_and_spawn()

        time.sleep_ms(20)


if __name__ == "__main__":
    main()
