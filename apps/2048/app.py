"""2048 game for esp-OS.

Controls:
  Swipe left/right/up/down - slide the tiles
  Press BOOT (short)      - start a new game
  Hold BOOT               - exit back to the app list

The best score is saved to best.json in this app folder.
"""

import json
import random
import sys
import time

_here = __file__.replace("\\", "/")
_app_dir = _here[: _here.rfind("/")] if "/" in _here else "."

import hardware as hw  # noqa: E402

BEST_PATH = _app_dir + "/best.json"

_PAL = hw.palette()
BG = _PAL["bg"]
TEXT = _PAL["text"]
MUTED = _PAL["muted"]
ACCENT = _PAL["accent"]
WARN = _PAL["danger"]
GRID_LINE = _PAL["accent_soft"]
TILE_LINE = _PAL["border"]
EMPTY_BG = _PAL["card"]

# Grid geometry: 4 tiles of 70 px with 8 px gaps.
CELL = 70
GAP = 8
STEP = CELL + GAP
GRID_X = (466 - (4 * CELL + 3 * GAP)) // 2
GRID_Y = 84

_TILE_LOW = _PAL["card_pressed"]
_TILE_HIGH = hw.mix(_PAL["accent"], _PAL["white"], 0.35)
TILE_COLORS = {
    2: hw.mix(_TILE_LOW, ACCENT, 0.15),
    4: hw.mix(_TILE_LOW, ACCENT, 0.28),
    8: hw.mix(_TILE_LOW, ACCENT, 0.42),
    16: hw.mix(_TILE_LOW, ACCENT, 0.56),
    32: hw.mix(_TILE_LOW, _TILE_HIGH, 0.45),
    64: hw.mix(_TILE_LOW, _TILE_HIGH, 0.55),
    128: hw.mix(_TILE_LOW, _TILE_HIGH, 0.65),
    256: hw.mix(_TILE_LOW, _TILE_HIGH, 0.75),
    512: hw.mix(_TILE_LOW, _TILE_HIGH, 0.85),
    1024: hw.mix(_TILE_LOW, _TILE_HIGH, 0.95),
    2048: _TILE_HIGH,
}
HIGH_TILE = _PAL["white"]


def _load_best():
    try:
        with open(BEST_PATH, "r") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return max(0, int(data.get("best", 0)))
    except Exception:
        pass
    return 0


def _save_best(best):
    try:
        with open(BEST_PATH, "w") as f:
            json.dump({"best": int(best)}, f)
    except Exception as e:
        print("[2048] save best failed:", e)


def add_tile(board):
    empties = []
    for r in range(4):
        for c in range(4):
            if board[r][c] == 0:
                empties.append((r, c))
    if not empties:
        return False
    r, c = empties[random.randint(0, len(empties) - 1)]
    board[r][c] = 4 if random.randint(1, 10) == 1 else 2
    return True


def new_board():
    board = [[0, 0, 0, 0] for _ in range(4)]
    add_tile(board)
    add_tile(board)
    return board


def _slide_line(line):
    vals = [v for v in line if v != 0]
    out = []
    score = 0
    i = 0
    while i < len(vals):
        if i + 1 < len(vals) and vals[i] == vals[i + 1]:
            v = vals[i] * 2
            out.append(v)
            score += v
            i += 2
        else:
            out.append(vals[i])
            i += 1
    while len(out) < 4:
        out.append(0)
    return out, score


def move(board, direction):
    """Slide tiles. direction: 0 left, 1 right, 2 up, 3 down.

    Returns (moved, gained_score). Does not add a new tile.
    """
    new = [row[:] for row in board]
    moved = False
    gained = 0

    if direction == 0 or direction == 1:
        for r in range(4):
            line = board[r][:]
            if direction == 1:
                line.reverse()
            out, score = _slide_line(line)
            if direction == 1:
                out.reverse()
            if out != board[r]:
                moved = True
            new[r] = out
            gained += score
    else:
        for c in range(4):
            line = [board[r][c] for r in range(4)]
            if direction == 3:
                line.reverse()
            out, score = _slide_line(line)
            if direction == 3:
                out.reverse()
            for r in range(4):
                if new[r][c] != out[r]:
                    moved = True
                new[r][c] = out[r]
            gained += score

    if moved:
        for r in range(4):
            board[r] = new[r]
    return moved, gained


def has_won(board):
    for r in range(4):
        for c in range(4):
            if board[r][c] >= 2048:
                return True
    return False


def can_move(board):
    for r in range(4):
        for c in range(4):
            v = board[r][c]
            if v == 0:
                return True
            if c + 1 < 4 and board[r][c + 1] == v:
                return True
            if r + 1 < 4 and board[r + 1][c] == v:
                return True
    return False


def _tile_colors(value):
    if value == 0:
        return EMPTY_BG, GRID_LINE
    bg = TILE_COLORS.get(value, HIGH_TILE)
    fg = TEXT if value <= 16 else BG
    return bg, fg


def _draw_overlay(screen, title, detail, color):
    x = (466 - 274) // 2
    y = 196
    screen.fill_rect(x, y, 274, 80, BG)
    screen.rect(x, y, 274, 80, color, 2)
    screen.center_text(title, y + 8, color, 3)
    screen.center_text(detail, y + 36, TEXT, 2)


def _draw_score(screen, score, best):
    screen.fill_rect(70, 52, 326, 20, BG)
    score_text = "SCORE %d  BEST %d" % (score, best)
    if screen.text_width(score_text, 2) > 290:
        score_text = "S %d  BEST %d" % (score, best)
    screen.center_text(score_text, 56, TEXT, 2)


def _draw_tile(screen, r, c, value):
    x = GRID_X + c * STEP
    y = GRID_Y + r * STEP
    bg, fg = _tile_colors(value)
    screen.fill_rect(x, y, CELL, CELL, bg)
    screen.rect(x, y, CELL, CELL, TILE_LINE if value else GRID_LINE, 2)
    if value:
        text = str(value)
        scale = 3
        if screen.text_width(text, 3) > 62:
            scale = 2
        ty = y + (CELL - 7 * scale) // 2
        screen.center_text(text, ty, fg, scale, cx=x + CELL // 2)


def draw_board(screen, board):
    for r in range(4):
        for c in range(4):
            _draw_tile(screen, r, c, board[r][c])


def draw_game(screen, board, score, best, game_over=False, win_msg=False):
    screen.clear(BG)
    screen.center_text("2048", 22, ACCENT, 3)
    _draw_score(screen, score, best)
    draw_board(screen, board)

    if game_over:
        _draw_overlay(screen, "GAME OVER", "BOOT: NEW GAME", WARN)
    elif win_msg:
        _draw_overlay(screen, "YOU WIN!", "SWIPE TO CONTINUE", ACCENT)

    screen.center_text("SWIPE: MOVE  BOOT: NEW", 404, MUTED, 2)
    screen.center_text("HOLD BOOT: EXIT", 426, MUTED, 2)
    screen.show()


def main():
    screen = hw.Screen(auto_refresh=False)
    touch = hw.TouchPad()
    boot = hw.Button()

    best = _load_best()
    board = new_board()
    score = 0
    game_over = False
    win_shown = False
    win_msg = False
    need_full = True
    shown_overlay = None
    last_score = 0
    last_best = best

    touch_down = None
    swipe_done = False
    boot_down = None
    SWIPE_DIST2 = 30 * 30

    while True:
        now = time.ticks_ms()

        # Swipe detection: fire when the finger moves past the threshold,
        # then ignore the rest of that drag until release.
        p = touch.read()
        if p is not None:
            if touch_down is None:
                touch_down = p
                swipe_done = False
            elif not swipe_done:
                dx = p[0] - touch_down[0]
                dy = p[1] - touch_down[1]
                if dx * dx + dy * dy >= SWIPE_DIST2:
                    swipe_done = True
                    if abs(dx) >= abs(dy):
                        direction = 1 if dx > 0 else 0
                    else:
                        direction = 3 if dy > 0 else 2
                    before = [row[:] for row in board]
                    moved = False
                    if win_msg:
                        win_msg = False
                    if not game_over:
                        moved, gained = move(board, direction)
                        if moved:
                            score += gained
                            add_tile(board)
                            if score > best:
                                best = score
                                _save_best(best)
                            if has_won(board) and not win_shown:
                                win_shown = True
                                win_msg = True
                            if not can_move(board):
                                game_over = True

                    # Redraw only the changed tiles, score, or overlay.
                    overlay = "game_over" if game_over else (
                        "win" if win_msg else None)
                    restore = (overlay != shown_overlay and
                               shown_overlay is not None)
                    drew = False
                    if restore:
                        draw_board(screen, board)
                        drew = True
                    if moved and not restore:
                        for r in range(4):
                            for c in range(4):
                                if before[r][c] != board[r][c]:
                                    _draw_tile(screen, r, c, board[r][c])
                                    drew = True
                    if overlay != shown_overlay:
                        if overlay == "game_over":
                            _draw_overlay(screen, "GAME OVER",
                                          "BOOT: NEW GAME", WARN)
                            drew = True
                        elif overlay == "win":
                            _draw_overlay(screen, "YOU WIN!",
                                          "SWIPE TO CONTINUE", ACCENT)
                            drew = True
                        shown_overlay = overlay
                    if score != last_score or best != last_best:
                        _draw_score(screen, score, best)
                        last_score = score
                        last_best = best
                        drew = True
                    if drew:
                        screen.show()
        else:
            touch_down = None
            swipe_done = False

        # BOOT: short press starts a new game; hold exits to the app list.
        if boot.pressed():
            if boot_down is None:
                boot_down = now
            elif time.ticks_diff(now, boot_down) >= 1200:
                print("[2048] exiting to app list")
                return
        else:
            if boot_down is not None:
                held = time.ticks_diff(now, boot_down)
                boot_down = None
                if held >= 40:
                    board = new_board()
                    score = 0
                    game_over = False
                    win_shown = False
                    win_msg = False
                    need_full = True

        if need_full:
            draw_game(screen, board, score, best, game_over, win_msg)
            shown_overlay = "game_over" if game_over else (
                "win" if win_msg else None)
            last_score = score
            last_best = best
            need_full = False

        time.sleep_ms(20)


if __name__ == "__main__":
    main()
