"""Roshambo - rock, paper, scissors for esp-OS.

Rules:
  Rock beats scissors. Scissors beats paper. Paper beats rock.
  Same pick is a draw.

Controls:
  Tap ROCK, PAPER or SCISSORS - play a round
  BOOT short                  - clear result, ready for next pick
  Hold BOOT                   - exit to the app list

Score is saved in settings.json in this app folder:

  {"wins": 0, "losses": 0, "draws": 0}
"""

import random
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
SOFT = _PAL["accent_soft"]
CPU_COLOR = hw.mix(_PAL["accent"], _PAL["white"], 0.35)

ROCK = 0
PAPER = 1
SCISSORS = 2
PICK_NAMES = ("ROCK", "PAPER", "SCISSORS")
# (win against, lose against) for each pick.
BEATS = ((SCISSORS, PAPER), (ROCK, SCISSORS), (PAPER, ROCK))

BTN_CX = (103, 233, 363)
BTN_CY = 206
BTN_R = 52

RESULT_Y = 306
PICK_Y = 344


def _in_circle(cx, cy, r, x, y):
    dx = x - cx
    dy = y - cy
    return dx * dx + dy * dy <= r * r


def winner(you, cpu):
    """Return 1 if you win, -1 if cpu wins, 0 for a draw."""
    if you == cpu:
        return 0
    if BEATS[you][0] == cpu:
        return 1
    return -1


def _draw_icon(screen, pick, cx, cy, color):
    if pick == ROCK:
        screen.circle(cx, cy - 4, 24, color, filled=True)
        screen.circle(cx + 8, cy - 14, 8, color, filled=True)
    elif pick == PAPER:
        screen.fill_rect(cx - 22, cy - 26, 44, 50, color)
        screen.fill_rect(cx - 14, cy - 16, 28, 4, BG)
        screen.fill_rect(cx - 14, cy - 4, 28, 4, BG)
        screen.fill_rect(cx - 14, cy + 8, 20, 4, BG)
    else:
        screen.line(cx - 22, cy - 24, cx + 22, cy + 24, color, 5)
        screen.line(cx + 22, cy - 24, cx - 22, cy + 24, color, 5)
        screen.circle(cx - 24, cy - 22, 8, color, filled=True)
        screen.circle(cx + 24, cy - 22, 8, color, filled=True)


def _draw_button(screen, pick, active, dim):
    cx = BTN_CX[pick]
    cy = BTN_CY
    screen.fill_rect(cx - BTN_R - 6, cy - BTN_R - 6,
                     BTN_R * 2 + 12, BTN_R * 2 + 12 + 26, BG)
    border = ACCENT if active else LINE
    color = ACCENT if active else (MUTED if dim else TEXT)
    screen.circle(cx, cy, BTN_R, border, False, 4)
    _draw_icon(screen, pick, cx, cy, color)
    screen.center_text(PICK_NAMES[pick], cy + BTN_R + 8, color, 2, cx=cx)


def _draw_score(screen, wins, losses, draws):
    screen.fill_rect(63, 54, 340, 24, BG)
    screen.center_text("YOU %d  CPU %d  DRAW %d" % (wins, losses, draws),
                       58, MUTED, 2)


def _draw_result_line(screen, text, y, color):
    screen.fill_rect(57, y - 4, 352, 34, BG)
    screen.center_text(text, y, color, 2)


def draw_screen(screen, wins, losses, draws, you, cpu, active):
    screen.clear(BG)
    screen.center_text("ROSHAMBO", 20, ACCENT, 3)
    _draw_score(screen, wins, losses, draws)
    for pick in (ROCK, PAPER, SCISSORS):
        _draw_button(screen, pick, pick == active, active is not None)
    if you is None:
        screen.center_text("PICK ONE", RESULT_Y, MUTED, 2)
        screen.center_text("TAP A BUTTON", PICK_Y, MUTED, 2)
    else:
        res = winner(you, cpu)
        if res > 0:
            _draw_result_line(screen, "YOU WIN!", RESULT_Y, ACCENT)
        elif res < 0:
            _draw_result_line(screen, "YOU LOSE", RESULT_Y, WARN)
        else:
            _draw_result_line(screen, "DRAW", RESULT_Y, TEXT)
        _draw_result_line(
            screen, "%s vs %s" % (PICK_NAMES[you], PICK_NAMES[cpu]),
            PICK_Y, TEXT)
    screen.center_text("TAP: PLAY  HOLD: EXIT", 404, MUTED, 2)
    screen.show()


def _hit_pick(x, y):
    for pick in (ROCK, PAPER, SCISSORS):
        if _in_circle(BTN_CX[pick], BTN_CY, BTN_R + 8, x, y):
            return pick
    return None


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

    you = None
    cpu = None
    active = None

    def save():
        settings["wins"] = wins
        settings["losses"] = losses
        settings["draws"] = draws
        try:
            hw.save_settings(settings)
        except Exception as e:
            print("[roshambo] save failed:", e)

    print("[roshambo] start")
    dirty = True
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
                pick = _hit_pick(touch_down[0], touch_down[1])
                if pick is not None:
                    you = pick
                    cpu = random.randrange(3)
                    active = pick
                    res = winner(you, cpu)
                    if res > 0:
                        wins += 1
                    elif res < 0:
                        losses += 1
                    else:
                        draws += 1
                    save()
                    _draw_score(screen, wins, losses, draws)
                    for i in (ROCK, PAPER, SCISSORS):
                        _draw_button(screen, i, i == active, True)
                    if res > 0:
                        _draw_result_line(screen, "YOU WIN!", RESULT_Y, ACCENT)
                    elif res < 0:
                        _draw_result_line(screen, "YOU LOSE", RESULT_Y, WARN)
                    else:
                        _draw_result_line(screen, "DRAW", RESULT_Y, TEXT)
                    _draw_result_line(
                        screen,
                        "%s vs %s" % (PICK_NAMES[you], PICK_NAMES[cpu]),
                        PICK_Y, TEXT)
                    screen.show()
                    print("[roshambo] you:", PICK_NAMES[you],
                          "cpu:", PICK_NAMES[cpu], "res:", res)
            touching = False
            touch_down = None
            max_d2 = 0

        if boot.pressed():
            if boot_down is None:
                boot_down = now
            elif time.ticks_diff(now, boot_down) >= 1200:
                print("[roshambo] exiting")
                return
        else:
            if boot_down is not None:
                held = time.ticks_diff(now, boot_down)
                boot_down = None
                if held >= 40:
                    you = None
                    cpu = None
                    active = None
                    dirty = True

        if dirty:
            draw_screen(screen, wins, losses, draws, you, cpu, active)
            dirty = False

        time.sleep_ms(20)


if __name__ == "__main__":
    main()
