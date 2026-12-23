"""Meowdoku - cat logic puzzle for esp-OS.

Rules:
  Put one cat in each row, each column and each colored area.
  Cats cannot touch, even on a corner.

Each new puzzle is made on the board and has only one solution.

Controls:
  Tap a cell      - put a cat or remove the cat
  Tap 4x4/5x5/6x6 - change grid size and start a new puzzle
  Tap CLEAR       - remove all cats
  Tap NEW PUZZLE  - make a new puzzle of the same size
  BOOT short      - new puzzle
  Hold BOOT       - exit to the app list

Size setting is saved in settings.json in this app folder:

  {"size": 5}

Use 4, 5 or 6. The in-app size buttons also change and save it.
"""

import random
import time

_here = __file__.replace("\\", "/")
_app_dir = _here[: _here.rfind("/")] if "/" in _here else "."

import hardware as hw  # noqa: E402

hw.SETTINGS_PATH = (_app_dir + "/settings.json") if _app_dir else "settings.json"

DEFAULTS = {"size": 5}
SIZES = (4, 5, 6)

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
    hw.mix(_PAL["bg"], _PAL["danger"], 0.36),
)

GRID_SIDE = 264
GRID_TOP = 84

BTN_SIZES = ((127, 32, 68, 28), (198, 32, 68, 28), (269, 32, 68, 28))
BTN_CLEAR = (84, 370, 140, 34)
BTN_NEW = (242, 370, 140, 34)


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


def _conflicts(cats, regions, n):
    """Return True if a cat at (r, c) breaks a rule."""
    out = [[False] * n for _ in range(n)]
    for r in range(n):
        for c in range(n):
            if not cats[r][c]:
                continue
            bad = False
            for r2 in range(n):
                if bad:
                    break
                for c2 in range(n):
                    if r2 == r and c2 == c:
                        continue
                    if not cats[r2][c2]:
                        continue
                    if r2 == r or c2 == c or regions[r2][c2] == regions[r][c]:
                        bad = True
                        break
                    if abs(r2 - r) <= 1 and abs(c2 - c) <= 1:
                        bad = True
                        break
            out[r][c] = bad
    return out


def _count_cats(cats, n):
    total = 0
    for r in range(n):
        for c in range(n):
            if cats[r][c]:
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


def draw_game(screen, regions, cats, n, status, warn, solved):
    screen.clear(BG)
    screen.center_text("MEOWDOKU", 10, ACCENT, 2)

    for i, size in enumerate(SIZES):
        rect = BTN_SIZES[i]
        active = (size == n)
        screen.rect(rect[0], rect[1], rect[2], rect[3],
                    ACCENT if active else LINE, 2)
        screen.center_text("%dx%d" % (size, size), rect[1] + 7,
                           ACCENT if active else MUTED, 2,
                           cx=rect[0] + rect[2] // 2)

    if status:
        screen.center_text(status, 64, ACCENT if solved else
                           (WARN if warn else MUTED), 2)

    gx, gy, cell, side = _grid_geom(n)
    for r in range(n):
        for c in range(n):
            x = gx + c * cell
            y = gy + r * cell
            rid = regions[r][c] % len(REGION_COLORS)
            screen.fill_rect(x, y, cell, cell, REGION_COLORS[rid])

    for i in range(n + 1):
        screen.fill_rect(gx + i * cell, gy, 2, side, GRID_LINE)
        screen.fill_rect(gx, gy + i * cell, side, 2, GRID_LINE)

    bad = _conflicts(cats, regions, n)
    for r in range(n):
        for c in range(n):
            if not cats[r][c]:
                continue
            cx = gx + c * cell + cell // 2
            cy = gy + r * cell + cell // 2
            color = CAT_BAD if bad[r][c] else CAT
            _draw_cat(screen, cx, cy, max(8, cell // 3), color)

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
        n = int(settings.get("size", 5))
    except Exception:
        n = 5
    if n not in SIZES:
        n = 5

    regions, solution = generate_puzzle(n)
    cats = [[False] * n for _ in range(n)]
    status = "CATS 0/%d" % n
    warn = False
    solved = False
    dirty = True

    def new_puzzle(size):
        nonlocal n, regions, solution, cats, status, warn, solved
        if size not in SIZES:
            size = 5
        n = size
        regions, solution = generate_puzzle(n)
        cats = [[False] * n for _ in range(n)]
        status = "CATS 0/%d" % n
        warn = False
        solved = False
        settings["size"] = n
        try:
            hw.save_settings(settings)
        except Exception as e:
            print("[meowdoku] save failed:", e)
        print("[meowdoku] new puzzle:", n, "x", n)

    def update_status():
        nonlocal status, warn, solved
        total = _count_cats(cats, n)
        bad = _conflicts(cats, regions, n)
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

    print("[meowdoku] start:", n, "x", n)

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
                    if picked != n:
                        new_puzzle(picked)
                    dirty = True
                elif _in_rect(BTN_CLEAR, tx, ty):
                    cats = [[False] * n for _ in range(n)]
                    update_status()
                    dirty = True
                elif _in_rect(BTN_NEW, tx, ty):
                    new_puzzle(n)
                    dirty = True
                else:
                    gx, gy, cell, side = _grid_geom(n)
                    if (gx <= tx < gx + side and gy <= ty < gy + side):
                        c = (tx - gx) // cell
                        r = (ty - gy) // cell
                        if 0 <= r < n and 0 <= c < n:
                            cats[r][c] = not cats[r][c]
                            update_status()
                            dirty = True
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

        if dirty:
            draw_game(screen, regions, cats, n, status, warn, solved)
            dirty = False

        time.sleep_ms(20)


if __name__ == "__main__":
    main()
