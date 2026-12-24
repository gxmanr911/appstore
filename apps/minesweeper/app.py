"""Minesweeper - classic mine puzzle for esp-OS.

Rules:
  Tap a closed cell to open it.
  Hold a finger on a cell (0.4 s) to put or remove a flag.
  A number shows how many mines touch that cell.
  Open every safe cell to win.
  Open a mine and the game ends.
  Your fastest win time is saved.

Controls:
  Tap              - open a cell
  Hold 0.4 s       - flag or unflag a cell
  Tap / BOOT short - new game
  Hold BOOT 1.2 s  - exit to the app list

Best time is saved in settings.json in this app folder:

  {"best_time": 0}
"""

import random
import time

_here = __file__.replace("\\", "/")
_app_dir = _here[: _here.rfind("/")] if "/" in _here else "."

import hardware as hw  # noqa: E402

hw.SETTINGS_PATH = (_app_dir + "/settings.json") if _app_dir else "settings.json"

DEFAULTS = {"best_time": 0}

COLS = 9
ROWS = 9
MINES = 10
CELL = 30
GRID_X = (466 - COLS * CELL) // 2
GRID_Y = 98
N = COLS * ROWS

STATE_PLAY = "play"
STATE_WON = "won"
STATE_LOST = "lost"

_PAL = hw.palette()
BG = _PAL["bg"]
TEXT = _PAL["text"]
MUTED = _PAL["muted"]
ACCENT = _PAL["accent"]
LINE = _PAL["border"]
WARN = _PAL["danger"]
WHITE = _PAL["white"]

C_CLOSED = hw.mix(BG, ACCENT, 0.22)
C_CLOSED_TOP = hw.mix(BG, ACCENT, 0.5)
C_OPEN = hw.mix(BG, LINE, 0.18)
NUM_COLORS = (
    None,
    ACCENT,
    WHITE,
    WARN,
    hw.mix(ACCENT, WHITE, 0.5),
    hw.mix(WARN, WHITE, 0.5),
    hw.mix(ACCENT, WARN, 0.5),
    TEXT,
    MUTED,
)

INFO_Y = 62
HINT1_Y = 384
HINT2_Y = 408
TITLE_Y = 26


def _make_nb():
    nb = []
    for r in range(ROWS):
        for c in range(COLS):
            lst = []
            for dr in (-1, 0, 1):
                for dc in (-1, 0, 1):
                    if dr == 0 and dc == 0:
                        continue
                    rr = r + dr
                    cc = c + dc
                    if 0 <= rr < ROWS and 0 <= cc < COLS:
                        lst.append(rr * COLS + cc)
            nb.append(lst)
    return nb


NB = _make_nb()


def _place_mines(mines, safe):
    forbidden = {safe: True}
    for j in NB[safe]:
        forbidden[j] = True
    placed = 0
    while placed < MINES:
        i = random.randrange(N)
        if mines[i] or i in forbidden:
            continue
        mines[i] = True
        placed += 1


def _make_adj(mines):
    adj = [0] * N
    for i in range(N):
        if mines[i]:
            continue
        count = 0
        for j in NB[i]:
            if mines[j]:
                count += 1
        adj[i] = count
    return adj


def _cell_xy(i):
    return GRID_X + (i % COLS) * CELL, GRID_Y + (i // COLS) * CELL


def _draw_cell(screen, i, mines, opened, flags, show_mines, adj):
    x, y = _cell_xy(i)
    cx = x + CELL // 2
    if flags[i] and not (show_mines and not mines[i]):
        screen.fill_rect(x + 1, y + 1, CELL - 2, CELL - 2, C_CLOSED)
        screen.fill_rect(x + 1, y + 1, CELL - 2, 3, C_CLOSED_TOP)
        screen.center_text("F", y + 8, WARN, 2, cx=cx)
        return
    if not opened[i]:
        screen.fill_rect(x + 1, y + 1, CELL - 2, CELL - 2, C_CLOSED)
        screen.fill_rect(x + 1, y + 1, CELL - 2, 3, C_CLOSED_TOP)
        if show_mines and mines[i]:
            screen.circle(cx, y + CELL // 2, 6, WARN, True)
        return
    screen.fill_rect(x + 1, y + 1, CELL - 2, CELL - 2, C_OPEN)
    if mines[i]:
        screen.circle(cx, y + CELL // 2, 6, WARN, True)
        return
    n = adj[i]
    if n:
        screen.center_text(str(n), y + 8, NUM_COLORS[n], 2, cx=cx)


def _draw_board(screen, mines, opened, flags, show_mines, adj):
    for i in range(N):
        _draw_cell(screen, i, mines, opened, flags, show_mines, adj)


def _draw_info(screen, flagged, sec):
    left = MINES - flagged
    if left < 0:
        left = 0
    screen.fill_rect(100, INFO_Y - 2, 266, 18, BG)
    screen.center_text("MINES %d  TIME %d" % (left, sec), INFO_Y,
                       TEXT, 2)


def _draw_hints(screen, line1, line2, color1=MUTED):
    screen.fill_rect(102, HINT1_Y - 2, 262, 40, BG)
    screen.center_text(line1, HINT1_Y, color1, 2)
    screen.center_text(line2, HINT2_Y, MUTED, 2)


def _reveal_cell(screen, i, mines, opened, flags, adj, show_all):
    stack = [i]
    hit = False
    while stack:
        k = stack.pop()
        if opened[k] or flags[k]:
            continue
        opened[k] = True
        _draw_cell(screen, k, mines, opened, flags, show_all, adj)
        if mines[k]:
            hit = True
            continue
        if adj[k] == 0:
            for j in NB[k]:
                if not opened[j] and not flags[j]:
                    stack.append(j)
    return hit


def main():
    screen = hw.Screen(auto_refresh=False)
    touch = hw.TouchPad()
    boot = hw.Button()
    settings = hw.load_settings(DEFAULTS)
    try:
        best = max(0, int(settings.get("best_time", 0)))
    except Exception:
        best = 0

    mines = [False] * N
    opened = [False] * N
    flags = [False] * N
    adj = [0] * N
    placed = False
    state = STATE_PLAY
    started_at = None
    shown_sec = 0

    def new_game():
        nonlocal mines, opened, flags, adj, placed, state
        nonlocal started_at, shown_sec
        mines = [False] * N
        opened = [False] * N
        flags = [False] * N
        adj = [0] * N
        placed = False
        state = STATE_PLAY
        started_at = None
        shown_sec = 0
        screen.clear(BG)
        screen.center_text("MINESWEEPER", TITLE_Y, ACCENT, 3)
        _draw_info(screen, 0, 0)
        _draw_board(screen, mines, opened, flags, False, adj)
        _draw_hints(screen, "TAP: OPEN  HOLD: FLAG", "BOOT: NEW GAME")
        screen.show()

    def save_best():
        settings["best_time"] = best
        try:
            hw.save_settings(settings)
        except Exception as e:
            print("[minesweeper] save failed:", e)

    def flag_cell(i):
        if opened[i]:
            return
        flags[i] = not flags[i]
        _draw_cell(screen, i, mines, opened, flags, False, adj)
        _draw_info(screen, sum(flags), shown_sec)
        screen.show()

    def open_cell(i, now):
        nonlocal placed, started_at, state, adj, best, shown_sec
        if opened[i] or flags[i]:
            return
        if not placed:
            _place_mines(mines, i)
            adj = _make_adj(mines)
            placed = True
            started_at = now
        hit = _reveal_cell(screen, i, mines, opened, flags, adj, False)
        if hit:
            shown_sec = time.ticks_diff(now, started_at) // 1000
            state = STATE_LOST
            for k in range(N):
                if mines[k] or flags[k]:
                    _draw_cell(screen, k, mines, opened, flags, True, adj)
            _draw_hints(screen, "BOOM!  TIME %d" % shown_sec,
                        "TAP: NEW GAME", WARN)
            screen.show()
            print("[minesweeper] lost at", shown_sec, "s")
            return
        done = True
        for k in range(N):
            if not mines[k] and not opened[k]:
                done = False
                break
        if done:
            sec = time.ticks_diff(now, started_at) // 1000
            shown_sec = sec
            state = STATE_WON
            _draw_info(screen, sum(flags), sec)
            if best == 0 or sec < best:
                best = sec
                save_best()
            _draw_hints(screen, "YOU WIN!  BEST %d S" % best,
                        "TAP: NEW GAME", ACCENT)
            screen.show()
            print("[minesweeper] won in", sec, "s")
            return
        screen.show()

    print("[minesweeper] start, best:", best)
    new_game()

    touching = False
    touch_down = None
    down_ms = 0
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
                down_ms = now
                max_d2 = 0
            else:
                dx = p[0] - touch_down[0]
                dy = p[1] - touch_down[1]
                d2 = dx * dx + dy * dy
                if d2 > max_d2:
                    max_d2 = d2
        elif touching and time.ticks_diff(now, last_seen) >= 90:
            held = time.ticks_diff(last_seen, down_ms)
            if max_d2 <= 20 * 20:
                if state == STATE_PLAY:
                    gx = (touch_down[0] - GRID_X) // CELL
                    gy = (touch_down[1] - GRID_Y) // CELL
                    if 0 <= gx < COLS and 0 <= gy < ROWS:
                        i = gy * COLS + gx
                        if held >= 400:
                            flag_cell(i)
                        else:
                            open_cell(i, now)
                else:
                    new_game()
            touching = False
            touch_down = None
            max_d2 = 0

        if boot.pressed():
            if boot_down is None:
                boot_down = now
            elif time.ticks_diff(now, boot_down) >= 1200:
                print("[minesweeper] exiting")
                return
        else:
            if boot_down is not None:
                held = time.ticks_diff(now, boot_down)
                boot_down = None
                if held >= 40:
                    print("[minesweeper] new game by boot")
                    new_game()

        if state == STATE_PLAY and started_at is not None:
            sec = time.ticks_diff(now, started_at) // 1000
            if sec != shown_sec:
                shown_sec = sec
                _draw_info(screen, sum(flags), sec)
                screen.show()

        time.sleep_ms(15)


if __name__ == "__main__":
    main()
