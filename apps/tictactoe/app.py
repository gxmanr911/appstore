"""Tic Tac Toe - classic 3x3 game for esp-OS.

Rules:
  Two players take turns marking an empty cell with X or O.
  The first player with 3 marks in a row, column or diagonal wins.
  If all 9 cells are full with no line, the game is a draw.

Modes:
  1 PLAYER - you are X. The computer is O and plays a perfect game,
             so it never loses.
  2 PLAYER - pass and play on one board.

Controls:
  Tap a cell      - place your mark
  Tap MODE        - switch between 1 PLAYER and 2 PLAYER (new round)
  Tap NEW ROUND   - start a new round, scores stay
  BOOT short      - new round
  Hold BOOT       - exit to the app list

Scores are saved in settings.json in this app folder:

  {"x_wins": 0, "o_wins": 0, "draws": 0, "mode": "cpu"}
"""

import random
import time

_here = __file__.replace("\\", "/")
_app_dir = _here[: _here.rfind("/")] if "/" in _here else "."

import hardware as hw  # noqa: E402

hw.SETTINGS_PATH = (_app_dir + "/settings.json") if _app_dir else "settings.json"

DEFAULTS = {"x_wins": 0, "o_wins": 0, "draws": 0, "mode": "cpu"}

_PAL = hw.palette()
BG = _PAL["bg"]
TEXT = _PAL["text"]
MUTED = _PAL["muted"]
ACCENT = _PAL["accent"]
LINE = _PAL["border"]
WARN = _PAL["danger"]
WHITE = _PAL["white"]

X_COLOR = ACCENT
O_COLOR = WARN
WIN_COLOR = hw.mix(ACCENT, WHITE, 0.5)
CELL_BG = BG

X = 1
O = 2
EMPTY = 0

LINES = (
    (0, 1, 2), (3, 4, 5), (6, 7, 8),
    (0, 3, 6), (1, 4, 7), (2, 5, 8),
    (0, 4, 8), (2, 4, 6),
)

CELL = 84
BOARD = CELL * 3
GX = (466 - BOARD) // 2      # 107
GY = 102

BTN_MODE = (79, 364, 148, 36)
BTN_NEW = (239, 364, 148, 36)

CPU_DELAY_MS = 350


def _in_rect(rect, x, y):
    return (rect[0] <= x < rect[0] + rect[2] and
            rect[1] <= y < rect[1] + rect[3])


def _cell_rect(idx):
    r = idx // 3
    c = idx % 3
    return GX + c * CELL, GY + r * CELL


def _cell_center(idx):
    x, y = _cell_rect(idx)
    return x + CELL // 2, y + CELL // 2


def winner_of(board):
    """Return (player, line) or (0, None)."""
    for a, b, c in LINES:
        v = board[a]
        if v != EMPTY and v == board[b] and v == board[c]:
            return v, (a, b, c)
    return 0, None


def board_full(board):
    for v in board:
        if v == EMPTY:
            return False
    return True


def _minimax(board, player, depth):
    """Return (score, best_move). O (computer) maximizes, X minimizes."""
    w, _line = winner_of(board)
    if w == O:
        return 10 - depth, -1
    if w == X:
        return depth - 10, -1
    if board_full(board):
        return 0, -1
    if player == O:
        best = -99
        move = -1
        for i in range(9):
            if board[i] != EMPTY:
                continue
            board[i] = O
            score, _m = _minimax(board, X, depth + 1)
            board[i] = EMPTY
            if score > best:
                best = score
                move = i
        return best, move
    best = 99
    move = -1
    for i in range(9):
        if board[i] != EMPTY:
            continue
        board[i] = X
        score, _m = _minimax(board, O, depth + 1)
        board[i] = EMPTY
        if score < best:
            best = score
            move = i
    return best, move


def best_cpu_move(board):
    """Pick the best cell for O. Falls back to any empty cell."""
    score, move = _minimax(board, O, 0)
    if move is not None and move >= 0 and board[move] == EMPTY:
        return move
    free = []
    for i in range(9):
        if board[i] == EMPTY:
            free.append(i)
    if not free:
        return -1
    return free[random.randrange(len(free))]


def _draw_mark(screen, idx, player, color=None):
    """Clear one cell interior and draw its X or O."""
    x, y = _cell_rect(idx)
    screen.fill_rect(x + 4, y + 4, CELL - 8, CELL - 8, CELL_BG)
    cx, cy = x + CELL // 2, y + CELL // 2
    if player == X:
        col = X_COLOR if color is None else color
        pad = 24
        screen.line(cx - pad, cy - pad, cx + pad, cy + pad, col, 6)
        screen.line(cx - pad, cy + pad, cx + pad, cy - pad, col, 6)
    elif player == O:
        col = O_COLOR if color is None else color
        screen.circle(cx, cy, 27, col, False, 6)


def _draw_grid(screen):
    for i in range(1, 3):
        vx = GX + i * CELL
        screen.fill_rect(vx - 2, GY, 4, BOARD, LINE)
        hy = GY + i * CELL
        screen.fill_rect(GX, hy - 2, BOARD, 4, LINE)
    screen.rect(GX - 2, GY - 2, BOARD + 4, BOARD + 4, LINE, 4)


def _draw_win_line(screen, line_idx):
    x0, y0 = _cell_center(line_idx[0])
    x1, y1 = _cell_center(line_idx[2])
    sx = 0 if x1 == x0 else (1 if x1 > x0 else -1)
    sy = 0 if y1 == y0 else (1 if y1 > y0 else -1)
    ext = 30
    screen.line(x0 - sx * ext, y0 - sy * ext,
                x1 + sx * ext, y1 + sy * ext, WIN_COLOR, 8)


def status_text(board, turn, mode, over, winner, draw):
    if over:
        if winner == X:
            return "X WINS!"
        if winner == O:
            return "O WINS!"
        return "DRAW!"
    if mode == "cpu":
        if turn == X:
            return "YOUR TURN: X"
        return "CPU TURN: O"
    return "TURN: X" if turn == X else "TURN: O"


def draw_score(screen, scores):
    screen.center_text("X %d   O %d   DRAW %d" % (
        scores["x_wins"], scores["o_wins"], scores["draws"]),
        80, MUTED, 2)


def update_status_line(screen, text, over, draw):
    screen.fill_rect(87, 56, 292, 20, BG)
    color = ACCENT if over and not draw else (WARN if over else TEXT)
    screen.center_text(text, 58, color, 2)


def draw_game(screen, board, turn, mode, scores, over, winner, draw, win_line):
    screen.clear(BG)
    screen.center_text("TIC TAC TOE", 30, ACCENT, 3)
    _draw_grid(screen)
    for i in range(9):
        if board[i] != EMPTY:
            _draw_mark(screen, i, board[i])
    if win_line:
        _draw_win_line(screen, win_line)
    st = status_text(board, turn, mode, over, winner, draw)
    update_status_line(screen, st, over, draw)
    draw_score(screen, scores)

    screen.rect(BTN_MODE[0], BTN_MODE[1], BTN_MODE[2], BTN_MODE[3], LINE, 2)
    screen.center_text("1 PLAYER" if mode == "cpu" else "2 PLAYER",
                       BTN_MODE[1] + 11, TEXT, 2,
                       cx=BTN_MODE[0] + BTN_MODE[2] // 2)
    screen.rect(BTN_NEW[0], BTN_NEW[1], BTN_NEW[2], BTN_NEW[3], ACCENT, 2)
    screen.center_text("NEW ROUND", BTN_NEW[1] + 11, ACCENT, 2,
                       cx=BTN_NEW[0] + BTN_NEW[2] // 2)
    screen.center_text("BOOT: NEW  HOLD: EXIT", 412, MUTED, 2)
    screen.show()


def _save(settings):
    try:
        hw.save_settings(settings)
    except Exception as e:
        print("[tictactoe] save failed:", e)


def main():
    screen = hw.Screen(auto_refresh=False)
    touch = hw.TouchPad()
    boot = hw.Button()
    settings = hw.load_settings(DEFAULTS)
    scores = {"x_wins": 0, "o_wins": 0, "draws": 0}
    for key in scores:
        try:
            scores[key] = max(0, int(settings.get(key, 0)))
        except Exception:
            scores[key] = 0
    mode = settings.get("mode", "cpu")
    if mode not in ("cpu", "2p"):
        mode = "cpu"

    board = [EMPTY] * 9
    turn = X
    over = False
    winner = 0
    draw = False
    win_line = None
    cpu_at = None

    def new_round():
        nonlocal board, turn, over, winner, draw, win_line, cpu_at
        board = [EMPTY] * 9
        turn = X
        over = False
        winner = 0
        draw = False
        win_line = None
        cpu_at = None

    def check_end():
        nonlocal over, winner, draw, win_line, cpu_at
        w, line = winner_of(board)
        if w != 0:
            over = True
            winner = w
            win_line = line
            cpu_at = None
            if w == X:
                scores["x_wins"] += 1
            else:
                scores["o_wins"] += 1
            settings["x_wins"] = scores["x_wins"]
            settings["o_wins"] = scores["o_wins"]
            settings["draws"] = scores["draws"]
            _save(settings)
            return True
        if board_full(board):
            over = True
            winner = 0
            draw = True
            cpu_at = None
            scores["draws"] += 1
            settings["draws"] = scores["draws"]
            settings["x_wins"] = scores["x_wins"]
            settings["o_wins"] = scores["o_wins"]
            _save(settings)
            return True
        return False

    def place(idx, player):
        nonlocal turn, cpu_at
        board[idx] = player
        ended = check_end()
        if ended:
            return True
        turn = O if player == X else X
        if mode == "cpu" and turn == O:
            cpu_at = time.ticks_ms() + CPU_DELAY_MS
        return False

    dirty = True
    print("[tictactoe] start, mode:", mode)

    touching = False
    touch_down = None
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
                if _in_rect(BTN_MODE, tx, ty):
                    mode = "2p" if mode == "cpu" else "cpu"
                    settings["mode"] = mode
                    _save(settings)
                    new_round()
                    dirty = True
                elif _in_rect(BTN_NEW, tx, ty):
                    new_round()
                    dirty = True
                elif not over and not (mode == "cpu" and turn == O):
                    if GX <= tx < GX + BOARD and GY <= ty < GY + BOARD:
                        c = (tx - GX) // CELL
                        r = (ty - GY) // CELL
                        idx = r * 3 + c
                        if 0 <= idx < 9 and board[idx] == EMPTY:
                            player = turn
                            ended = place(idx, player)
                            if ended:
                                dirty = True
                            else:
                                _draw_mark(screen, idx, player)
                                st = status_text(board, turn, mode, over,
                                                 winner, draw)
                                update_status_line(screen, st, over, draw)
                                screen.show()
            touching = False
            touch_down = None
            max_d2 = 0

        if boot.pressed():
            if boot_down is None:
                boot_down = now
            elif time.ticks_diff(now, boot_down) >= 1200:
                print("[tictactoe] exiting")
                return
        else:
            if boot_down is not None:
                held = time.ticks_diff(now, boot_down)
                boot_down = None
                if held >= 40:
                    new_round()
                    dirty = True

        # Computer move in 1 PLAYER mode.
        if (not over and mode == "cpu" and turn == O and
                cpu_at is not None and time.ticks_diff(now, cpu_at) >= 0):
            cpu_at = None
            idx = best_cpu_move(board)
            if idx >= 0:
                player = O
                ended = place(idx, player)
                if ended:
                    dirty = True
                else:
                    _draw_mark(screen, idx, player)
                    st = status_text(board, turn, mode, over, winner, draw)
                    update_status_line(screen, st, over, draw)
                    screen.show()
            else:
                dirty = True

        if dirty:
            draw_game(screen, board, turn, mode, scores, over, winner, draw,
                      win_line)
            dirty = False

        time.sleep_ms(20)


if __name__ == "__main__":
    main()
