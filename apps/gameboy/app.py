"""Game Boy style handheld game for esp-OS.

This is a small built-in catch game, not a ROM emulator. Full Game Boy or
GBA emulation is too slow for MicroPython on this board.

Controls:
  On-screen LEFT / RIGHT / A / B buttons
  BLEManager LEFT / RIGHT / A buttons
  When BLE buttons are used, on-screen buttons hide.
  Tap the screen to show the on-screen buttons again.
  BOOT short - restart after game over / pause toggle is B
  Hold BOOT  - exit back to the app list

Game:
  Move the paddle with LEFT / RIGHT. Catch falling dots. Miss 3 and the
  game ends. Press A to restart. B pauses.
"""

import random
import sys
import time

_here = __file__.replace("\\", "/")
_app_dir = _here[: _here.rfind("/")] if "/" in _here else "."

import hardware as hw  # noqa: E402

_PAL = hw.palette()
BG = _PAL["bg"]
TEXT = _PAL["text"]
MUTED = _PAL["muted"]
ACCENT = _PAL["accent"]
LINE = _PAL["border"]
WARN = _PAL["danger"]
DOT = hw.mix(_PAL["accent"], _PAL["white"], 0.55)

FIELD_X = 84
FIELD_Y = 64
FIELD_W = 298
FIELD_H = 252
GROUND_Y = 292
PADDLE_W = 46
PADDLE_H = 16
MIN_PX = FIELD_X + 8
MAX_PX = FIELD_X + FIELD_W - PADDLE_W - 8

BTN_LEFT = (86, 340, 68, 62)
BTN_RIGHT = (162, 340, 68, 62)
BTN_A = (276, 340, 68, 62)
BTN_B = (352, 340, 68, 62)

TICK_MS = 70


def _in_rect(rect, x, y):
    return (rect[0] <= x < rect[0] + rect[2] and
            rect[1] <= y < rect[1] + rect[3])


def _clip(screen, text, max_width):
    text = str(text)
    if screen.text_width(text, 2) <= max_width:
        return text
    if max_width <= screen.text_width("..", 2):
        return ".."
    cut = len(text)
    while cut > 1:
        cut -= 1
        test = text[:cut] + ".."
        if screen.text_width(test, 2) <= max_width:
            return test
    return ".."


def new_game():
    return {
        "px": FIELD_X + (FIELD_W - PADDLE_W) // 2,
        "items": [],
        "score": 0,
        "lives": 3,
        "over": False,
        "paused": False,
        "spawn": 0,
        "speed": 0.075,
    }


def restart_game(g):
    fresh = new_game()
    for key in fresh:
        g[key] = fresh[key]
    return g


def move_paddle(g, direction, amount=16):
    if g.get("over") or g.get("paused"):
        return
    px = int(g["px"]) + int(direction) * int(amount)
    if px < MIN_PX:
        px = MIN_PX
    if px > MAX_PX:
        px = MAX_PX
    g["px"] = px


def step_game(g, dt_ms):
    """Advance the game by dt_ms. Returns True if a life changed."""
    if g.get("over") or g.get("paused"):
        return False
    dt = max(1, int(dt_ms))
    g["spawn"] = int(g.get("spawn", 0)) + dt
    spawn_every = max(320, 760 - int(g.get("score", 0)) * 25)
    if g["spawn"] >= spawn_every:
        g["spawn"] = 0
        x = random.randint(FIELD_X + 16, FIELD_X + FIELD_W - 24)
        g["items"].append([x, FIELD_Y + 12.0])
    changed = False
    alive = []
    for item in g["items"]:
        item[1] += float(g.get("speed", 0.075)) * dt
        x, y = item[0], item[1]
        if y >= GROUND_Y - 8 and y <= GROUND_Y + 20:
            px = int(g["px"])
            if px - 10 <= x <= px + PADDLE_W + 10:
                g["score"] = int(g["score"]) + 1
                g["speed"] = min(0.22, float(g.get("speed", 0.075)) + 0.004)
                continue
        if y > FIELD_Y + FIELD_H:
            g["lives"] = int(g["lives"]) - 1
            changed = True
            if g["lives"] <= 0:
                g["lives"] = 0
                g["over"] = True
            continue
        alive.append(item)
    g["items"] = alive
    return changed


def draw_game(screen, g, show_buttons, ble_on):
    screen.clear(BG)
    screen.center_text("GAME BOY", 14, ACCENT, 2)
    screen.center_text("SCORE %d  LIVES %d%s" % (
        int(g["score"]), int(g["lives"]),
        "  PAUSED" if g.get("paused") else ""),
        36, TEXT if not g.get("over") else WARN, 2)

    screen.rect(FIELD_X, FIELD_Y, FIELD_W, FIELD_H, LINE, 2)
    # ground line
    screen.fill_rect(FIELD_X + 2, GROUND_Y + PADDLE_H + 2,
                     FIELD_W - 4, 2, LINE)
    # falling dots
    for item in g["items"]:
        ix = int(item[0])
        iy = int(item[1])
        screen.circle(ix, iy, 8, DOT, filled=True)
    # paddle
    px = int(g["px"])
    screen.fill_rect(px, GROUND_Y, PADDLE_W, PADDLE_H,
                     ACCENT if not g.get("over") else WARN)
    screen.rect(px, GROUND_Y, PADDLE_W, PADDLE_H, TEXT, 2)

    if g.get("over"):
        screen.center_text("GAME OVER", 180, WARN, 3)
        screen.center_text("PRESS A TO RESTART", 220, TEXT, 2)

    if show_buttons:
        _draw_btn(screen, BTN_LEFT, "LEFT")
        _draw_btn(screen, BTN_RIGHT, "RIGHT")
        _draw_btn(screen, BTN_A, "A")
        _draw_btn(screen, BTN_B, "B")
        screen.center_text("HOLD BOOT: EXIT", 418, MUTED, 1)
    else:
        screen.center_text("BLE CONTROL" if ble_on else "TAP FOR BUTTONS",
                           370, MUTED, 2)
        screen.center_text("TAP SCREEN: SHOW BUTTONS", 394, MUTED, 2)
        screen.center_text("HOLD BOOT: EXIT", 418, MUTED, 1)
    screen.show()


def _draw_btn(screen, rect, label):
    x, y, w, h = rect
    screen.rect(x, y, w, h, ACCENT, 2)
    screen.center_text(label, y + 22, TEXT, 2, cx=x + w // 2)


def main():
    screen = hw.Screen(auto_refresh=False)
    touch = hw.TouchPad()
    boot = hw.Button()
    g = new_game()
    show_buttons = True

    bt = None
    try:
        bt_name = str(getattr(getattr(hw, "config", None),
                              "BLUETOOTH_NAME", "ESP-OS") or "ESP-OS")
        bt = hw.get_bluetooth(bt_name)
        if bt is not None and getattr(bt, "ble", None) is not None:
            bt.clear_app_controls()
            bt.add_control("left", "button", label="LEFT", value=0)
            bt.add_control("right", "button", label="RIGHT", value=0)
            bt.add_control("a", "button", label="A", value=0)
            bt.set_control("status", "SCORE %d" % int(g["score"]))
            bt.refresh_controls()
        else:
            bt = None
    except Exception as e:
        print("[gameboy] BLE setup failed:", e)
        bt = None

    last_tick = time.ticks_ms()
    touching = False
    touch_down = None
    current_touch = None
    last_seen = 0
    max_d2 = 0
    boot_down = None
    dirty = True

    while True:
        now = time.ticks_ms()

        # Game tick and held on-screen LEFT/RIGHT.
        if time.ticks_diff(now, last_tick) >= TICK_MS:
            dt = time.ticks_diff(now, last_tick)
            last_tick = now
            if show_buttons and current_touch is not None:
                if _in_rect(BTN_LEFT, current_touch[0], current_touch[1]):
                    move_paddle(g, -1, 22)
                elif _in_rect(BTN_RIGHT, current_touch[0], current_touch[1]):
                    move_paddle(g, 1, 22)
            before_lives = int(g["lives"])
            step_game(g, dt)
            dirty = True

        p = touch.read()
        if p is not None:
            last_seen = now
            current_touch = p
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
        elif touching and time.ticks_diff(now, last_seen) >= 80:
            current_touch = None
            if max_d2 <= 22 * 22:
                x, y = touch_down[0], touch_down[1]
                if not show_buttons:
                    show_buttons = True
                elif _in_rect(BTN_A, x, y):
                    if g.get("over"):
                        restart_game(g)
                    elif not g.get("paused"):
                        move_paddle(g, 1, 0)
                elif _in_rect(BTN_B, x, y):
                    if not g.get("over"):
                        g["paused"] = not g.get("paused", False)
                elif _in_rect(BTN_LEFT, x, y):
                    move_paddle(g, -1, 22)
                elif _in_rect(BTN_RIGHT, x, y):
                    move_paddle(g, 1, 22)
                dirty = True
            touching = False
            touch_down = None
            max_d2 = 0

        # BLEManager buttons: LEFT, RIGHT, A. Hide on-screen buttons.
        if bt is not None:
            try:
                while True:
                    ev = bt.poll_control()
                    if ev is None:
                        break
                    key, _value = ev
                    if key == "home":
                        print("[gameboy] BLE home")
                        return
                    if key == "open":
                        name = bt.get_control_text("app")
                        try:
                            import ble_bus
                            ble_bus.request_open(name)
                        except Exception:
                            pass
                        return
                    if key in ("left", "right", "a"):
                        show_buttons = False
                        if key == "left":
                            move_paddle(g, -1, 22)
                        elif key == "right":
                            move_paddle(g, 1, 22)
                        elif key == "a":
                            if g.get("over"):
                                restart_game(g)
                        dirty = True
            except Exception as e:
                print("[gameboy] BLE poll failed:", e)

        if boot.pressed():
            if boot_down is None:
                boot_down = now
            elif time.ticks_diff(now, boot_down) >= 1200:
                print("[gameboy] exiting")
                return
        else:
            if boot_down is not None:
                held = time.ticks_diff(now, boot_down)
                boot_down = None
                if held >= 40:
                    if g.get("over"):
                        restart_game(g)
                    else:
                        g["paused"] = not g.get("paused", False)
                    dirty = True

        if dirty:
            draw_game(screen, g, show_buttons, bt is not None)
            if bt is not None:
                try:
                    bt.set_control("status", "SCORE %d  LIVES %d" % (
                        int(g["score"]), int(g["lives"])))
                except Exception:
                    pass
            dirty = False

        time.sleep_ms(TICK_MS // 3)


if __name__ == "__main__":
    main()
