"""Tick-oat-Two - tic-tac-toe twist for esp-OS.

Concept by Oats Jenkins (YouTube: "I Made BETTER Tic-Tac-Toe").
App for esp-OS by Freebuff.

Rules:
  Player 1 (X turn) draws HORIZONTAL lines.
  Player 2 (O turn) draws VERTICAL lines.
  A cell can hold one line from each player. Both lines make a plus (+).
  You cannot draw in a cell the other player just played.
  The first player to make 3 plus cells in a row, column or diagonal wins.
  If a player has no legal cell left, the game is a draw.

Controls:
  Tap a cell      - draw your line there
  BOOT short      - start a new round
  Hold BOOT       - exit to the app list

Score is saved in settings.json in this app folder:

  {"p1": 0, "p2": 0, "draws": 0}
"""

import time

_here = __file__.replace("\\", "/")
_app_dir = _here[: _here.rfind("/")] if "/" in _here else "."

import hardware as hw  # noqa: E402

hw.SETTINGS_PATH = (_app_dir + "/settings.json") if _app_dir else "settings.json"

DEFAULTS = {"p1": 0, "p2": 0, "draws": 0}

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
    screen.center_text("P1 %d  P2 %d  DRAW %d" % (wins, losses, draws),
                       SCORES_Y, MUTED, 2)


def _draw_status(screen, text, color):
    screen.fill_rect(60, 74, 346, 22, BG)
    screen.center_text(text, STATUS_Y, color, 2)


def _status_for(player):
    if player == P1:
        return "P1: HORIZONTAL", P1_C
    return "P2: VERTICAL", P2_C


def draw_screen(screen, board, prev, player, win_cells, status, status_color,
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
        p1_wins = max(0, int(settings.get("p1", 0)))
        p2_wins = max(0, int(settings.get("p2", 0)))
        draws = max(0, int(settings.get("draws", 0)))
    except Exception:
        p1_wins = 0
        p2_wins = 0
        draws = 0

    board = [0] * 9
    player = P1
    prev = -1
    win_cells = ()
    over = False
    status, status_color = _status_for(player)
    scores_dirty = True
    status_dirty = True

    def save():
        settings["p1"] = p1_wins
        settings["p2"] = p2_wins
        settings["draws"] = draws
        try:
            hw.save_settings(settings)
        except Exception as e:
            print("[tickoat] save failed:", e)

    def new_round():
        nonlocal board, player, prev, win_cells, over
        nonlocal status, status_color
        board = [0] * 9
        player = P1
        prev = -1
        win_cells = ()
        over = False
        status, status_color = _status_for(player)
        _draw_status(screen, status, status_color)
        _draw_board(screen, board, prev, win_cells)
        screen.show()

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
                    elif not can_play(board, player, idx, prev):
                        if idx == prev:
                            _draw_status(screen, "LAST CELL - PICK AGAIN",
                                         WARN)
                        else:
                            _draw_status(screen, "YOU HAVE A LINE THERE",
                                         WARN)
                        screen.show()
                    else:
                        play_move(board, player, idx, prev)
                        prev = idx
                        line = win_line(board)
                        if line is not None:
                            win_cells = line
                            over = True
                            if player == P1:
                                p1_wins += 1
                                status, status_color = "P1 WINS!", ACCENT
                            else:
                                p2_wins += 1
                                status, status_color = "P2 WINS!", ACCENT
                            save()
                            scores_dirty = True
                        else:
                            next_player = P2 if player == P1 else P1
                            if not legal_moves(board, next_player, prev):
                                over = True
                                draws += 1
                                status = "DRAW!"
                                status_color = WARN
                                save()
                                scores_dirty = True
                            else:
                                player = next_player
                                status, status_color = _status_for(player)
                        _draw_status(screen, status, status_color)
                        _draw_board(screen, board, prev, win_cells)
                        if scores_dirty:
                            _draw_scores(screen, p1_wins, p2_wins, draws)
                            scores_dirty = False
                        screen.show()
                        print("[tickoat] move", idx, "player", player,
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

        if status_dirty or scores_dirty:
            draw_screen(screen, board, prev, player, win_cells, status,
                        status_color, p1_wins, p2_wins, draws)
            status_dirty = False
            scores_dirty = False

        time.sleep_ms(20)


if __name__ == "__main__":
    main()
