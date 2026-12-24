"""Sudoku - classic 9x9 number puzzle for esp-OS.

Rules:
  Fill every empty cell with a digit from 1 to 9.
  Each row, each column and each 3x3 box must hold each digit once.
  Given cells cannot be changed. Wrong digits show in red.

Controls:
  Tap a cell      - select it
  Tap 1-9         - put that digit in the selected cell
  Tap ERASE       - clear the selected cell
  Tap NEW         - start a new puzzle
  BOOT short      - start a new puzzle
  Hold BOOT       - exit to the app list

Wins are saved in settings.json in this app folder:

  {"wins": 0}
"""

import random
import time

_here = __file__.replace("\\", "/")
_app_dir = _here[: _here.rfind("/")] if "/" in _here else "."

import hardware as hw  # noqa: E402

hw.SETTINGS_PATH = (_app_dir + "/settings.json") if _app_dir else "settings.json"

DEFAULTS = {"wins": 0}
REMOVE_CELLS = 48
SOLVED_MS = 2500

_PAL = hw.palette()
BG = _PAL["bg"]
TEXT = _PAL["text"]
MUTED = _PAL["muted"]
ACCENT = _PAL["accent"]
LINE = _PAL["border"]
WARN = _PAL["danger"]
BOX_LINE = hw.mix(_PAL["text"], _PAL["bg"], 0.35)
SEL_BG = hw.mix(_PAL["bg"], _PAL["accent"], 0.30)
BAD_BG = hw.mix(_PAL["bg"], _PAL["danger"], 0.25)
GIVEN_BG = hw.mix(_PAL["bg"], _PAL["white"], 0.08)

GRID_X = 107
GRID_Y = 76
CELL = 28
SIDE = CELL * 9

PAD_Y = 338
PAD_W = 30
PAD_H = 32
PAD_GAP = 4
PAD_X0 = (466 - (9 * PAD_W + 8 * PAD_GAP)) // 2
PAD_HITS = [(PAD_X0 + i * (PAD_W + PAD_GAP), PAD_Y, PAD_W, PAD_H)
            for i in range(9)]

BTN_ERASE = (126, 382, 92, 32)
BTN_NEW = (248, 382, 92, 32)


def _in_rect(rect, x, y):
    return (rect[0] <= x < rect[0] + rect[2] and
            rect[1] <= y < rect[1] + rect[3])


def _shuffled(n):
    items = list(range(n))
    i = n - 1
    while i > 0:
        j = random.randrange(i + 1)
        items[i], items[j] = items[j], items[i]
        i -= 1
    return items


def _shuffled_groups():
    """Shuffle 3 groups of 3 indices, keeping each group together."""
    groups = _shuffled(3)
    out = []
    for g in groups:
        for i in _shuffled(3):
            out.append(g * 3 + i)
    return out


def _make_solution():
    """Build a valid full Sudoku grid by shuffling a base pattern."""
    rows = _shuffled_groups()
    cols = _shuffled_groups()
    digits = [d + 1 for d in _shuffled(9)]
    grid = [[0] * 9 for _ in range(9)]
    for r in range(9):
        for c in range(9):
            base = (rows[r] * 3 + rows[r] // 3 + cols[c]) % 9
            grid[r][c] = digits[base]
    return grid


def _box_ok(grid, r, c, v):
    br = (r // 3) * 3
    bc = (c // 3) * 3
    for rr in range(br, br + 3):
        for cc in range(bc, bc + 3):
            if rr == r and cc == c:
                continue
            if grid[rr][cc] == v:
                return False
    return True


def _fits(grid, r, c, v):
    for i in range(9):
        if i != c and grid[r][i] == v:
            return False
        if i != r and grid[i][c] == v:
            return False
    return _box_ok(grid, r, c, v)


def make_puzzle(remove=REMOVE_CELLS):
    """Return (puzzle, solution). Puzzle keeps a subset of solution cells."""
    solution = _make_solution()
    puzzle = [row[:] for row in solution]
    order = [(r, c) for r in range(9) for c in range(9)]
    i = len(order) - 1
    while i > 0:
        j = random.randrange(i + 1)
        order[i], order[j] = order[j], order[i]
        i -= 1
    removed = 0
    for r, c in order:
        if removed >= remove:
            break
        puzzle[r][c] = 0
        removed += 1
    return puzzle, solution


def _cell_ok(board, r, c):
    """True when board[r][c] does not clash with its row, column or box."""
    v = board[r][c]
    if v == 0:
        return True
    for i in range(9):
        if i != c and board[r][i] == v:
            return False
        if i != r and board[i][c] == v:
            return False
    br = (r // 3) * 3
    bc = (c // 3) * 3
    for rr in range(br, br + 3):
        for cc in range(bc, bc + 3):
            if rr == r and cc == c:
                continue
            if board[rr][cc] == v:
                return False
    return True


def _cell_wrong(board, solution, r, c):
    v = board[r][c]
    if v == 0:
        return False
    if solution is not None and v != solution[r][c]:
        return True
    return not _cell_ok(board, r, c)


def is_solved(board, solution=None):
    for r in range(9):
        for c in range(9):
            if board[r][c] == 0:
                return False
    if solution is not None:
        return board == solution
    for r in range(9):
        for c in range(9):
            if not _cell_ok(board, r, c):
                return False
    return True


def _count_wrong(board, solution):
    n = 0
    for r in range(9):
        for c in range(9):
            if _cell_wrong(board, solution, r, c):
                n += 1
    return n


def _wrong_set(board, solution):
    out = set()
    for r in range(9):
        for c in range(9):
            if _cell_wrong(board, solution, r, c):
                out.add((r, c))
    return out


def draw_grid_lines(screen):
    for i in range(10):
        thick = 4 if i % 3 == 0 else 2
        off = (thick - 2) // 2
        x = GRID_X + i * CELL
        screen.fill_rect(x - off, GRID_Y - 1, thick, SIDE + 2, BOX_LINE)
        y = GRID_Y + i * CELL
        screen.fill_rect(GRID_X - 1, y - off, SIDE + 2, thick, BOX_LINE)


def draw_cell(screen, puzzle, board, solution, r, c, selected):
    """Redraw one cell: background, digit and inner lines stay intact."""
    x = GRID_X + c * CELL
    y = GRID_Y + r * CELL
    if selected is not None and selected[0] == r and selected[1] == c:
        bg = SEL_BG
    elif _cell_wrong(board, solution, r, c):
        bg = BAD_BG
    elif puzzle[r][c] != 0:
        bg = GIVEN_BG
    else:
        bg = BG
    screen.fill_rect(x + 3, y + 3, CELL - 6, CELL - 6, bg)
    v = board[r][c]
    if v == 0:
        return
    if _cell_wrong(board, solution, r, c):
        col = WARN
    elif puzzle[r][c] != 0:
        col = TEXT
    else:
        col = ACCENT
    screen.center_text(str(v), y + 4, col, 3, cx=x + CELL // 2)


def draw_status(screen, wins, solved):
    screen.fill_rect(160, 50, 146, 22, BG)
    if solved:
        screen.center_text("SOLVED!", 54, ACCENT, 2)
    else:
        screen.center_text("WINS %d" % wins, 54, MUTED, 2)


def draw_game(screen, puzzle, board, solution, selected, wins, solved):
    screen.clear(BG)
    screen.center_text("SUDOKU", 22, ACCENT, 3)
    if solved:
        screen.center_text("SOLVED!", 52, ACCENT, 2)
    else:
        screen.center_text("WINS %d" % wins, 52, MUTED, 2)

    for r in range(9):
        for c in range(9):
            x = GRID_X + c * CELL
            y = GRID_Y + r * CELL
            if puzzle[r][c] != 0:
                bg = GIVEN_BG
            else:
                bg = BG
            if selected is not None and selected[0] == r and selected[1] == c:
                bg = SEL_BG
            elif _cell_wrong(board, solution, r, c):
                bg = BAD_BG
            screen.fill_rect(x + 3, y + 3, CELL - 6, CELL - 6, bg)
    draw_grid_lines(screen)
    for r in range(9):
        for c in range(9):
            v = board[r][c]
            if v == 0:
                continue
            if _cell_wrong(board, solution, r, c):
                col = WARN
            elif puzzle[r][c] != 0:
                col = TEXT
            else:
                col = ACCENT
            screen.center_text(str(v), GRID_Y + r * CELL + 4, col, 3,
                               cx=GRID_X + c * CELL + CELL // 2)

    for i in range(9):
        rect = PAD_HITS[i]
        screen.rect(rect[0], rect[1], rect[2], rect[3], LINE, 2)
        screen.center_text(str(i + 1), rect[1] + 6, TEXT, 2,
                           cx=rect[0] + rect[2] // 2)

    screen.rect(BTN_ERASE[0], BTN_ERASE[1], BTN_ERASE[2], BTN_ERASE[3],
                LINE, 2)
    screen.center_text("ERASE", BTN_ERASE[1] + 9, TEXT, 2,
                       cx=BTN_ERASE[0] + BTN_ERASE[2] // 2)
    screen.rect(BTN_NEW[0], BTN_NEW[1], BTN_NEW[2], BTN_NEW[3], ACCENT, 2)
    screen.center_text("NEW", BTN_NEW[1] + 9, ACCENT, 2,
                       cx=BTN_NEW[0] + BTN_NEW[2] // 2)
    screen.show()


def main():
    screen = hw.Screen(auto_refresh=False)
    touch = hw.TouchPad()
    boot = hw.Button()
    settings = hw.load_settings(DEFAULTS)
    try:
        wins = max(0, int(settings.get("wins", 0)))
    except Exception:
        wins = 0
    puzzle, solution = make_puzzle()
    board = [row[:] for row in puzzle]
    selected = None
    solved = False
    solved_at = None
    dirty = True

    def save_wins():
        settings["wins"] = wins
        try:
            hw.save_settings(settings)
        except Exception as e:
            print("[sudoku] save failed:", e)

    def new_game():
        nonlocal puzzle, solution, board, selected, solved, solved_at
        puzzle, solution = make_puzzle()
        board = [row[:] for row in puzzle]
        selected = None
        solved = False
        solved_at = None
        print("[sudoku] new puzzle, givens:",
              sum(1 for row in puzzle for v in row if v != 0))

    def redraw_cells(cells):
        for (r, c) in cells:
            draw_cell(screen, puzzle, board, solution, r, c, selected)
        screen.show()

    def wrong_cells():
        return _wrong_set(board, solution)

    print("[sudoku] start, wins:", wins)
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
                if _in_rect(BTN_NEW, tx, ty):
                    new_game()
                    dirty = True
                elif _in_rect(BTN_ERASE, tx, ty):
                    if selected is not None and not solved:
                        r, c = selected
                        if puzzle[r][c] == 0 and board[r][c] != 0:
                            before = wrong_cells()
                            board[r][c] = 0
                            redraw_cells(sorted(before | wrong_cells()))
                elif (GRID_X <= tx < GRID_X + SIDE and
                      GRID_Y <= ty < GRID_Y + SIDE):
                    r = (ty - GRID_Y) // CELL
                    c = (tx - GRID_X) // CELL
                    if 0 <= r < 9 and 0 <= c < 9 and not solved:
                        old = selected
                        selected = (r, c)
                        cells = [(r, c)]
                        if old is not None and old != selected:
                            cells.append(old)
                        redraw_cells(cells)
                else:
                    picked = None
                    for i in range(9):
                        if _in_rect(PAD_HITS[i], tx, ty):
                            picked = i + 1
                            break
                    if picked is not None and selected is not None and not solved:
                        r, c = selected
                        if puzzle[r][c] == 0:
                            before = wrong_cells()
                            board[r][c] = picked
                            after = wrong_cells()
                            redraw_cells(sorted(before | after | {(r, c)}))
                            if is_solved(board, solution):
                                solved = True
                                solved_at = now
                                wins += 1
                                save_wins()
                                print("[sudoku] solved, wins:", wins)
                                draw_status(screen, wins, True)
                                screen.show()
            touching = False
            touch_down = None
            max_d2 = 0

        if boot.pressed():
            if boot_down is None:
                boot_down = now
            elif time.ticks_diff(now, boot_down) >= 1200:
                print("[sudoku] exiting")
                return
        else:
            if boot_down is not None:
                held = time.ticks_diff(now, boot_down)
                boot_down = None
                if held >= 40:
                    new_game()
                    dirty = True

        if solved and solved_at is not None:
            if time.ticks_diff(now, solved_at) >= SOLVED_MS:
                new_game()
                dirty = True

        if dirty:
            draw_game(screen, puzzle, board, solution, selected, wins, solved)
            dirty = False

        time.sleep_ms(20)


if __name__ == "__main__":
    main()
