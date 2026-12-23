"""Meowdoku - cat logic puzzle for esp-OS.

Rules:
  Put one cat in each row, each column and each colored area.
  Cats cannot touch, even on a corner.
  Crosses (X) are safe marks for empty cells. They do not count as cats.

Each new puzzle is made on the board and has only one solution.

Sizes:
  The app starts on 4x4.
  5x5 unlocks after you beat 3 puzzles on 4x4.
  A new puzzle of the same size starts 3 seconds after you solve one.

Controls:
  Tap a cell      - empty -> X -> cat -> empty
  Tap 4x4/5x5     - change grid size and start a new puzzle
  Tap CLEAR       - remove all cats and crosses
  Tap NEW PUZZLE  - make a new puzzle of the same size
  BOOT short      - new puzzle
  Hold BOOT       - exit to the app list

Progress is saved in settings.json in this app folder:

  {"size": 4, "wins_4x4": 0}
"""

import random
import time

_here = __file__.replace("\\", "/")
_app_dir = _here[: _here.rfind("/")] if "/" in _here else "."

import hardware as hw  # noqa: E402

hw.SETTINGS_PATH = (_app_dir + "/settings.json") if _app_dir else "settings.json"

DEFAULTS = {"size": 4, "wins_4x4": 0}
SIZES = (4, 5)
UNLOCK_WINS = 3
SOLVED_MS = 3000

_PAL = hw.palette()
BG = _PAL["bg"]
TEXT = _PAL["text"]
MUTED = _PAL["muted"]
ACCENT = _PAL["accent"]
LINE = _PAL["border"]
WARN = _PAL["danger"]
CAT = hw.mix(_PAL["accent"], _PAL["white"], 0.25)
CAT_BAD = _PAL["danger"]
GRID_LINE = _PAL["border"]

# Dark area colors mixed from the CSS theme so cats stay bright.
REGION_COLORS = (
    hw.mix(_PAL["bg"], _PAL["accent"], 0.16),
    hw.mix(_PAL["bg"], _PAL["white"], 0.12),
    hw.mix(_PAL["bg"], _PAL["accent"], 0.32),
    hw.mix(_PAL["bg"], _PAL["danger"], 0.20),
    hw.mix(_PAL["bg"], _PAL["muted"], 0.45),
)

GRID_SIDE = 264
GRID_TOP = 84

BTN_SIZES = ((135, 32, 92, 28), (239, 32, 92, 28))
BTN_CLEAR = (84, 370, 140, 34)
BTN_NEW = (242, 370, 140, 34)

MARK_NONE = 0
MARK_CROSS = 1
MARK_CAT = 2


def _in_rect(rect, x, y):
    return (rect[0] <= x < rect[0] + rect[2] and
            rect[1] <= y < rect[1] + rect[3])


def _next_mark(cur):
    """Tap cycle: empty -> cross -> cat -> empty."""
    if cur == MARK_NONE:
        return MARK_CROSS
    if cur == MARK_CROSS:
        return MARK_CAT
    return MARK_NONE


def size_unlocked(size, wins):
    if size == 4:
        return True
    if size == 5:
        return int(wins) >= UNLOCK_WINS
    return False


def _shuffled(n):
    items = list(range(n))
    i = n - 1
    while i > 0:
        j = random.randrange(i + 1)
        items[i], items[j] = items[j], items[i]
        i -= 1
    return items


def _seed_solution(n):
    """Pick one cell per row and column, with no two cells touching."""
    cols = [-1] * n
    used = [False] * n

    def rec(row):
        if row == n:
            return True
        prev = cols[row - 1] if row > 0 else -10
        for col in _shuffled(n):
            if used[col]:
                continue
            if abs(col - prev) <= 1:
                continue
            used[col] = True
            cols[row] = col
            if rec(row + 1):
                return True
            cols[row] = -1
            used[col] = False
        return False

    if rec(0):
        return cols
    return None


def _neighbors(r, c, n):
    out = []
    if r > 0:
        out.append((r - 1, c))
    if r < n - 1:
        out.append((r + 1, c))
    if c > 0:
        out.append((r, c - 1))
    if c < n - 1:
        out.append((r, c + 1))
    return out


def _make_regions(n, sol_cols):
    """Grow n connected areas, each around one solution cell."""
    regions = [[-1] * n for _ in range(n)]
    frontier = []
    for r in range(n):
        c = sol_cols[r]
        regions[r][c] = r
    for r in range(n):
        c = sol_cols[r]
        for nr, nc in _neighbors(r, c, n):
            if regions[nr][nc] < 0 and (nr, nc) not in frontier:
                frontier.append((nr, nc))
    remaining = n * n - n
    guard = 0
    while remaining > 0 and frontier and guard < 5000:
        guard += 1
        pick = random.randrange(len(frontier))
        r, c = frontier[pick]
        adj = []
        for nr, nc in _neighbors(r, c, n):
            rid = regions[nr][nc]
            if rid >= 0 and rid not in adj:
                adj.append(rid)
        if not adj:
            frontier[pick] = frontier[-1]
            frontier.pop()
            continue
        rid = adj[random.randrange(len(adj))]
        regions[r][c] = rid
        remaining -= 1
        frontier[pick] = frontier[-1]
        frontier.pop()
        for nr, nc in _neighbors(r, c, n):
            if regions[nr][nc] < 0 and (nr, nc) not in frontier:
                frontier.append((nr, nc))
    if remaining > 0:
        return None
    return regions


def solve_count(regions, n, limit=2):
    """Count puzzle solutions up to limit."""
    used_col = [False] * n
    used_reg = [False] * n
    cols = [-1] * n
    found = [0]

    def rec(row):
        if found[0] >= limit:
            return
        if row == n:
            found[0] += 1
            return
        prev = cols[row - 1] if row > 0 else -10
        for col in range(n):
            if used_col[col] or used_reg[regions[row][col]]:
                continue
            if abs(col - prev) <= 1:
                continue
            used_col[col] = True
            used_reg[regions[row][col]] = True
            cols[row] = col
            rec(row + 1)
            cols[row] = -1
            used_col[col] = False
            used_reg[regions[row][col]] = False
            if found[0] >= limit:
                return

    rec(0)
    return found[0]


def generate_puzzle(n, attempts=300):
    """Make a puzzle with one solution. Returns (regions, solution_cols)."""
    last = None
    for _ in range(attempts):
        sol = _seed_solution(n)
        if sol is None:
            continue
        regions = _make_regions(n, sol)
        if regions is None:
            continue
        last = (regions, sol)
        if solve_count(regions, n, 2) == 1:
            return regions, sol
    if last is not None:
        return last
    # Very unlikely fallback: one area per row.
    sol = [0] * n
    regions = [[r for _c in range(n)] for r in range(n)]
    return regions, sol


def _conflicts(board, regions, n):
    """Return True for each cat cell that breaks a rule."""
    out = [[False] * n for _ in range(n)]
    for r in range(n):
        for c in range(n):
            if board[r][c] != MARK_CAT:
                continue
            bad = False
            for r2 in range(n):
                if bad:
                    break
                for c2 in range(n):
                    if r2 == r and c2 == c:
                        continue
                    if board[r2][c2] != MARK_CAT:
                        continue
                    if r2 == r or c2 == c or regions[r2][c2] == regions[r][c]:
                        bad = True
                        break
                    if abs(r2 - r) <= 1 and abs(c2 - c) <= 1:
                        bad = True
                        break
            out[r][c] = bad
    return out


def _count_cats(board, n):
    total = 0
    for r in range(n):
        for c in range(n):
            if board[r][c] == MARK_CAT:
                total += 1
    return total


def _grid_geom(n):
    cell = GRID_SIDE // n
    side = cell * n
    gx = (466 - side) // 2
    gy = GRID_TOP + (GRID_SIDE - side) // 2
    return gx, gy, cell, side


def _draw_cat(screen, cx, cy, radius, color):
    r = int(radius)
    # Ears
    screen.line(cx - r, cy - r // 2, cx - r + 2, cy - r - 5, color, 2)
    screen.line(cx - r + 1, cy - r // 2, cx - r + 3, cy - r - 4, color, 2)
    screen.line(cx + r, cy - r // 2, cx + r - 2, cy - r - 5, color, 2)
    screen.line(cx + r - 1, cy - r // 2, cx + r - 3, cy - r - 4, color, 2)
    # Head
    screen.circle(cx, cy, r, color, filled=True)
    # Eyes and nose
    ey = cy - max(1, r // 4)
    screen.fill_rect(cx - r // 2 - 1, ey, 2, 2, BG)
    screen.fill_rect(cx + r // 2 - 1, ey, 2, 2, BG)
    screen.fill_rect(cx - 1, cy + max(1, r // 3), 2, 2, BG)


def _draw_cross(screen, cx, cy, radius, color):
    r = int(radius)
    screen.line(cx - r, cy - r, cx + r, cy + r, color, 2)
    screen.line(cx - r, cy + r, cx + r, cy - r, color, 2)


def _draw_grid_cell(screen, regions, r, c, n, mark, bad):
    """Redraw one grid cell with its area color, lines and mark."""
    gx, gy, cell, side = _grid_geom(n)
    x = gx + c * cell
    y = gy + r * cell
    rid = regions[r][c] % len(REGION_COLORS)
    screen.fill_rect(x, y, cell, cell, REGION_COLORS[rid])
    screen.fill_rect(x, y, cell, 2, GRID_LINE)
    screen.fill_rect(x, y, 2, cell, GRID_LINE)
    if r == n - 1:
        screen.fill_rect(x, y + cell - 2, cell, 2, GRID_LINE)
    if c == n - 1:
        screen.fill_rect(x + cell - 2, y, 2, cell, GRID_LINE)
    cx = x + cell // 2
    cy = y + cell // 2
    if mark == MARK_CAT:
        color = CAT_BAD if bad else CAT
        _draw_cat(screen, cx, cy, max(8, cell // 3), color)
    elif mark == MARK_CROSS:
        _draw_cross(screen, cx, cy, max(6, cell // 5), MUTED)


def update_status_line(screen, status, warn, solved):
    screen.fill_rect(58, 60, 350, 22, BG)
    if status:
        screen.center_text(status, 64, ACCENT if solved else
                           (WARN if warn else MUTED), 2)


def draw_game(screen, regions, board, n, status, warn, solved, wins=0):
    screen.clear(BG)
    screen.center_text("MEOWDOKU", 10, ACCENT, 2)

    for i, size in enumerate(SIZES):
        rect = BTN_SIZES[i]
        active = (size == n)
        unlocked = size_unlocked(size, wins)
        border = ACCENT if active else LINE
        color = ACCENT if active else (TEXT if unlocked else MUTED)
        screen.rect(rect[0], rect[1], rect[2], rect[3], border, 2)
        screen.center_text("%dx%d" % (size, size), rect[1] + 7,
                           color, 2, cx=rect[0] + rect[2] // 2)

    if status:
        screen.center_text(status, 64, ACCENT if solved else
                           (WARN if warn else MUTED), 2)

    bad = _conflicts(board, regions, n)
    for r in range(n):
        for c in range(n):
            _draw_grid_cell(screen, regions, r, c, n,
                            board[r][c], bad[r][c])

    screen.rect(BTN_CLEAR[0], BTN_CLEAR[1], BTN_CLEAR[2], BTN_CLEAR[3],
                LINE, 2)
    screen.center_text("CLEAR", BTN_CLEAR[1] + 9, TEXT, 2,
                       cx=BTN_CLEAR[0] + BTN_CLEAR[2] // 2)
    screen.rect(BTN_NEW[0], BTN_NEW[1], BTN_NEW[2], BTN_NEW[3],
                ACCENT, 2)
    screen.center_text("NEW PUZZLE", BTN_NEW[1] + 9, ACCENT, 2,
                       cx=BTN_NEW[0] + BTN_NEW[2] // 2)
    screen.center_text("BOOT: NEW  HOLD: EXIT", 414, MUTED, 2)
    screen.show()


def main():
    screen = hw.Screen(auto_refresh=False)
    touch = hw.TouchPad()
    boot = hw.Button()
    settings = hw.load_settings(DEFAULTS)
    try:
        wins = max(0, int(settings.get("wins_4x4", 0)))
    except Exception:
        wins = 0
    # Always start on 4x4. 5x5 unlocks after enough 4x4 wins.
    n = 4
    regions, solution = generate_puzzle(n)
    board = [[MARK_NONE] * n for _ in range(n)]
    status = "CATS 0/%d" % n
    warn = False
    solved = False
    solved_at = None
    unlock_pending = False
    dirty = True

    def new_puzzle(size):
        nonlocal n, regions, solution, board, status, warn, solved, solved_at
        if size not in SIZES:
            size = 4
        if not size_unlocked(size, wins):
            size = 4
        n = size
        regions, solution = generate_puzzle(n)
        board = [[MARK_NONE] * n for _ in range(n)]
        status = "CATS 0/%d" % n
        warn = False
        solved = False
        solved_at = None
        settings["size"] = n
        settings["wins_4x4"] = wins
        try:
            hw.save_settings(settings)
        except Exception as e:
            print("[meowdoku] save failed:", e)
        print("[meowdoku] new puzzle:", n, "x", n)

    def update_status():
        nonlocal status, warn, solved
        total = _count_cats(board, n)
        bad = _conflicts(board, regions, n)
        any_bad = False
        for r in range(n):
            for c in range(n):
                if bad[r][c]:
                    any_bad = True
        solved = (total == n and not any_bad)
        if solved:
            status = "SOLVED!"
            warn = False
        elif total == n and any_bad:
            status = "CHECK RED CATS"
            warn = True
        elif any_bad:
            status = "CATS %d/%d" % (total, n)
            warn = True
        else:
            status = "CATS %d/%d" % (total, n)
            warn = False

    def save_progress():
        settings["size"] = n
        settings["wins_4x4"] = wins
        try:
            hw.save_settings(settings)
        except Exception as e:
            print("[meowdoku] save failed:", e)

    print("[meowdoku] start:", n, "x", n, "wins:", wins)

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
                picked = None
                for i, size in enumerate(SIZES):
                    if _in_rect(BTN_SIZES[i], tx, ty):
                        picked = size
                        break
                if picked is not None:
                    if not size_unlocked(picked, wins):
                        p_wins = wins if wins < UNLOCK_WINS else UNLOCK_WINS
                        status = "5x5 LOCKED %d/%d WINS" % (
                            p_wins, UNLOCK_WINS)
                        warn = True
                        update_status_line(screen, status, warn, solved)
                    elif picked != n:
                        new_puzzle(picked)
                        dirty = True
                elif _in_rect(BTN_CLEAR, tx, ty):
                    old_board = [row[:] for row in board]
                    old_bad = _conflicts(board, regions, n)
                    board = [[MARK_NONE] * n for _ in range(n)]
                    update_status()
                    solved_at = None
                    for rr in range(n):
                        for cc in range(n):
                            if (old_board[rr][cc] != MARK_NONE or
                                    old_bad[rr][cc]):
                                _draw_grid_cell(screen, regions, rr, cc,
                                                n, MARK_NONE, False)
                    update_status_line(screen, status, warn, solved)
                    screen.show()
                elif _in_rect(BTN_NEW, tx, ty):
                    new_puzzle(n)
                    dirty = True
                else:
                    gx, gy, cell, side = _grid_geom(n)
                    if (gx <= tx < gx + side and gy <= ty < gy + side):
                        c = (tx - gx) // cell
                        r = (ty - gy) // cell
                        if 0 <= r < n and 0 <= c < n:
                            old_bad = _conflicts(board, regions, n)
                            board[r][c] = _next_mark(board[r][c])
                            update_status()
                            if not solved:
                                solved_at = None
                            new_bad = _conflicts(board, regions, n)
                            _draw_grid_cell(screen, regions, r, c, n,
                                            board[r][c], new_bad[r][c])
                            for rr in range(n):
                                for cc in range(n):
                                    if rr == r and cc == c:
                                        continue
                                    if old_bad[rr][cc] != new_bad[rr][cc]:
                                        _draw_grid_cell(
                                            screen, regions, rr, cc, n,
                                            board[rr][cc], new_bad[rr][cc])
                            update_status_line(screen, status, warn, solved)
                            screen.show()
            touching = False
            touch_down = None
            max_d2 = 0

        if boot.pressed():
            if boot_down is None:
                boot_down = now
            elif time.ticks_diff(now, boot_down) >= 1200:
                print("[meowdoku] exiting")
                return
        else:
            if boot_down is not None:
                held = time.ticks_diff(now, boot_down)
                boot_down = None
                if held >= 40:
                    new_puzzle(n)
                    dirty = True

        # Count a solved 4x4 puzzle and unlock 5x5 after enough wins.
        if solved and solved_at is None:
            solved_at = now
            if n == 4:
                wins += 1
                save_progress()
                print("[meowdoku] 4x4 solved, wins:", wins)
                if wins == UNLOCK_WINS:
                    unlock_pending = True
                    print("[meowdoku] 5x5 unlocked")
        elif not solved and solved_at is not None:
            solved_at = None

        # After a win, show SOLVED! for a few seconds, then a new puzzle.
        if solved_at is not None and time.ticks_diff(now, solved_at) >= SOLVED_MS:
            new_puzzle(n)
            if unlock_pending:
                status = "5x5 UNLOCKED!"
                unlock_pending = False
            dirty = True

        if dirty:
            draw_game(screen, regions, board, n, status, warn, solved, wins)
            dirty = False

        time.sleep_ms(20)


if __name__ == "__main__":
    main()
