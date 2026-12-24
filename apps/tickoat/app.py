"""Tick-oat-Two - tic-tac-toe twist for esp-OS.

Concept by Oats Jenkins (YouTube: "I Made BETTER Tic-Tac-Toe").
App for esp-OS by Freebuff.

Rules:
  You (Player 1) draw HORIZONTAL lines.
  The CPU (Player 2) draws VERTICAL lines.
  A cell can hold one line from each player. Both lines make a plus (+).
  You cannot draw in a cell the other player just played.
  The first player to make 3 plus cells in a row, column or diagonal wins.
  If a player has no legal cell left, the game is a draw.

Controls:
  Tap a cell      - draw your line there
  BOOT short      - start a new round
  Hold BOOT       - exit to the app list

Score is saved in settings.json in this app folder:

  {"wins": 0, "losses": 0, "draws": 0}
"""

import time

_here = __file__.replace("\\", "/")
_app_dir = _here[: _here.rfind("/")] if "/" in _here else "."

import hardware as hw  # noqa: E402

hw.SETTINGS_PATH = (_app_dir + "/settings.json") if _app_dir else "settings.json"

DEFAULTS = {"wins": 0, "losses": 0, "draws": 0}

_PAL = hw.palette()
BG = _PAL["bg"]
TEXT = _PAL["text"]
MUTED = _PAL["muted"]
ACCENT = _PAL["accent"]
LINE = _PAL["border"]
WARN = _PAL["danger"]
WHITE = _PAL["white"]

P1 = 1
P2 = 2
P1_C = ACCENT
P2_C = hw.mix(_PAL["accent"], _PAL["white"], 0.55)
WIN_BG = hw.mix(BG, ACCENT, 0.22)
PREV_BG = hw.mix(BG, WARN, 0.14)

TITLE_Y = 32
SUB_Y = 56
STATUS_Y = 78
GX = 92
GY = 96
CELL = 94
SIDE = CELL * 3
SCORES_Y = 388
HINT_Y = 406

CPU_DEPTH = 4
WIN_SCORE = 1000
MOVE_ORDER = (4, 0, 2, 6, 8, 1, 3, 5, 7)

LINES = (
    (0, 1, 2), (3, 4, 5), (6, 7, 8),
    (0, 3, 6), (1, 4, 7), (2, 5, 8),
    (0, 4, 8), (2, 4, 6),
)


def legal_moves(board, player, prev):
    """Cells where this player can draw a line now."""
    out = []
    for i in range(9):
        if i != prev and (board[i] & player) == 0:
            out.append(i)
    return out


def can_play(board, player, idx, prev):
    if idx < 0 or idx > 8:
        return False
    if idx == prev:
        return False
    return (board[idx] & player) == 0


def play_move(board, player, idx, prev):
    """Place a line. Returns True when the move is legal."""
    if not can_play(board, player, idx, prev):
        return False
    board[idx] |= player
    return True


def win_line(board):
    """Return the winning line (3 plus cells) or None."""
    for line in LINES:
        if board[line[0]] == 3 and board[line[1]] == 3 and board[line[2]] == 3:
            return line
    return None


def _ordered(moves):
    out = []
    for i in MOVE_ORDER:
        if i in moves:
            out.append(i)
    return out


def _eval(board):
    """Board score from the CPU (Player 2) point of view."""
    score = 0
    for line in LINES:
        plus = 0
        cpu_t = 0
        hum_t = 0
        for i in line:
            v = board[i]
            if v == 3:
                plus += 1
            elif v == 1:
                cpu_t += 1    # CPU can add a vertical line here
            elif v == 2:
                hum_t += 1    # you can add a horizontal line here
        if plus == 2:
            if hum_t >= 1:
                score -= 60
            elif cpu_t >= 1:
                score += 50
            else:
                score += 12
        elif plus == 1:
            score += 10 + cpu_t * 2 - hum_t * 3
        else:
            score += cpu_t * 2 - hum_t * 3
    return score


def _search(board, player, prev, depth, alpha, beta):
    moves = legal_moves(board, player, prev)
    if not moves:
        return 0
    if depth <= 0:
        return _eval(board)
    if player == P2:
        value = -100000
        for idx in _ordered(moves):
            old = board[idx]
            board[idx] = old | player
            if win_line(board) is not None:
                sc = WIN_SCORE + depth
            else:
                sc = _search(board, P1, idx, depth - 1, alpha, beta)
            board[idx] = old
            if sc > value:
                value = sc
            if value > alpha:
                alpha = value
            if alpha >= beta:
                break
        return value
    value = 100000
    for idx in _ordered(moves):
        old = board[idx]
        board[idx] = old | player
        if win_line(board) is not None:
            sc = -WIN_SCORE - depth
        else:
            sc = _search(board, P2, idx, depth - 1, alpha, beta)
        board[idx] = old
        if sc < value:
            value = sc
        if value < beta:
            beta = value
        if alpha >= beta:
            break
    return value


def cpu_choose(board, prev):
    """Pick the CPU move (Player 2). Returns a cell index or None."""
    moves = legal_moves(board, P2, prev)
    if not moves:
        return None
    # Take an immediate win at once.
    for idx in _ordered(moves):
        old = board[idx]
        board[idx] = old | P2
        won = win_line(board) is not None
        board[idx] = old
        if won:
            return idx
    best = None
    best_score = -100000
    alpha = -100000
    beta = 100000
    for idx in _ordered(moves):
        old = board[idx]
        board[idx] = old | P2
        sc = _search(board, P1, idx, CPU_DEPTH - 1, alpha, beta)
        board[idx] = old
        if sc > best_score:
            best_score = sc
            best = idx
        if best_score > alpha:
            alpha = best_score
    return best


def _draw_cell(screen, idx, board, prev, win_cells):
    val = board[idx]
    x = GX + (idx % 3) * CELL
    y = GY + (idx // 3) * CELL
    fill = BG
    if win_cells and idx in win_cells:
        fill = WIN_BG
    elif idx == prev:
        fill = PREV_BG
    screen.fill_rect(x + 4, y + 4, CELL - 8, CELL - 8, fill)
    cx = x + CELL // 2
    cy = y + CELL // 2
    if val & P1:
        screen.fill_rect(cx - 31, cy - 7, 62, 14, P1_C)
    if val & P2:
        screen.fill_rect(cx - 7, cy - 31, 14, 62, P2_C)


def _draw_board(screen, board, prev, win_cells):
    screen.rect(GX, GY, SIDE, SIDE, LINE, 4)
    screen.fill_rect(GX + CELL - 2, GY, 4, SIDE, LINE)
    screen.fill_rect(GX + 2 * CELL - 2, GY, 4, SIDE, LINE)
    screen.fill_rect(GX, GY + CELL - 2, SIDE, 4, LINE)
    screen.fill_rect(GX, GY + 2 * CELL - 2, SIDE, 4, LINE)
    for i in range(9):
        _draw_cell(screen, i, board, prev, win_cells)


def _draw_scores(screen, wins, losses, draws):
    screen.fill_rect(110, 384, 246, 22, BG)
    screen.center_text("YOU %d  CPU %d  DRAW %d" % (wins, losses, draws),
                       SCORES_Y, MUTED, 2)


def _draw_status(screen, text, color):
    screen.fill_rect(60, 74, 346, 22, BG)
    screen.center_text(text, STATUS_Y, color, 2)


def draw_screen(screen, board, prev, win_cells, status, status_color,
                wins, losses, draws):
    screen.clear(BG)
    screen.center_text("TICK-OAT-TWO", TITLE_Y, ACCENT, 3)
    screen.center_text("BY OATS JENKINS", SUB_Y, MUTED, 2)
    screen.center_text(status, STATUS_Y, status_color, 2)
    _draw_board(screen, board, prev, win_cells)
    _draw_scores(screen, wins, losses, draws)
    screen.center_text("BOOT: NEW  HOLD: EXIT", HINT_Y, MUTED, 2)
    screen.show()


def _hit_cell(x, y):
    if x < GX or x >= GX + SIDE or y < GY or y >= GY + SIDE:
        return None
    return ((y - GY) // CELL) * 3 + ((x - GX) // CELL)


def main():
    screen = hw.Screen(auto_refresh=False)
    touch = hw.TouchPad()
    boot = hw.Button()
    settings = hw.load_settings(DEFAULTS)
    try:
        wins = max(0, int(settings.get("wins", 0)))
        losses = max(0, int(settings.get("losses", 0)))
        draws = max(0, int(settings.get("draws", 0)))
    except Exception:
        wins = 0
        losses = 0
        draws = 0

    board = [0] * 9
    prev = -1
    win_cells = ()
    over = False
    status = "YOUR TURN: TAP A CELL"
    status_color = P1_C
    scores_dirty = True
    full_dirty = True

    def save():
        settings["wins"] = wins
        settings["losses"] = losses
        settings["draws"] = draws
        try:
            hw.save_settings(settings)
        except Exception as e:
            print("[tickoat] save failed:", e)

    def new_round():
        nonlocal board, prev, win_cells, over, status, status_color
        board = [0] * 9
        prev = -1
        win_cells = ()
        over = False
        status = "YOUR TURN: TAP A CELL"
        status_color = P1_C
        _draw_status(screen, status, status_color)
        _draw_board(screen, board, prev, win_cells)
        screen.show()

    def finish_line(line):
        """Handle a winning move by Player 1."""
        nonlocal win_cells, over, status, status_color, wins, losses, draws
        nonlocal scores_dirty
        win_cells = line
        over = True
        wins += 1
        status, status_color = "YOU WIN!", ACCENT
        save()
        scores_dirty = True

    print("[tickoat] start")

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
                idx = _hit_cell(touch_down[0], touch_down[1])
                if idx is not None:
                    if over:
                        new_round()
                    elif idx == prev:
                        _draw_status(screen, "LAST CELL - PICK AGAIN", WARN)
                        screen.show()
                    elif not can_play(board, P1, idx, prev):
                        _draw_status(screen, "YOU HAVE A LINE THERE", WARN)
                        screen.show()
                    else:
                        # Your move (horizontal line).
                        play_move(board, P1, idx, prev)
                        prev = idx
                        line = win_line(board)
                        if line is not None:
                            finish_line(line)
                            _draw_status(screen, status, status_color)
                            _draw_board(screen, board, prev, win_cells)
                        elif not legal_moves(board, P2, prev):
                            over = True
                            draws += 1
                            status, status_color = "DRAW!", WARN
                            save()
                            scores_dirty = True
                            _draw_status(screen, status, status_color)
                            _draw_board(screen, board, prev, win_cells)
                        else:
                            # CPU turn.
                            status = "CPU THINKING..."
                            status_color = P2_C
                            _draw_status(screen, status, status_color)
                            _draw_board(screen, board, prev, win_cells)
                            screen.show()
                            cidx = cpu_choose(board, prev)
                            if cidx is None:
                                over = True
                                draws += 1
                                status, status_color = "DRAW!", WARN
                                save()
                                scores_dirty = True
                            else:
                                play_move(board, P2, cidx, prev)
                                prev = cidx
                                cline = win_line(board)
                                if cline is not None:
                                    win_cells = cline
                                    over = True
                                    losses += 1
                                    status, status_color = "CPU WINS!", WARN
                                    save()
                                    scores_dirty = True
                                elif not legal_moves(board, P1, prev):
                                    over = True
                                    draws += 1
                                    status, status_color = "DRAW!", WARN
                                    save()
                                    scores_dirty = True
                                else:
                                    status = "YOUR TURN: TAP A CELL"
                                    status_color = P1_C
                            _draw_status(screen, status, status_color)
                            _draw_board(screen, board, prev, win_cells)
                        if scores_dirty:
                            _draw_scores(screen, wins, losses, draws)
                            scores_dirty = False
                        screen.show()
                        print("[tickoat] state", board, "prev", prev,
                              "over", over, status)
            touching = False
            touch_down = None
            max_d2 = 0

        if boot.pressed():
            if boot_down is None:
                boot_down = now
            elif time.ticks_diff(now, boot_down) >= 1200:
                print("[tickoat] exiting")
                return
        else:
            if boot_down is not None:
                held = time.ticks_diff(now, boot_down)
                boot_down = None
                if held >= 40:
                    new_round()

        if full_dirty:
            draw_screen(screen, board, prev, win_cells, status, status_color,
                        wins, losses, draws)
            full_dirty = False
            scores_dirty = False

        time.sleep_ms(20)


if __name__ == "__main__":
    main()
