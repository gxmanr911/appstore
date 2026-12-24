"""Tamagotchi - a small virtual pet for esp-OS.

The pet starts as an egg. After 1 minute it hatches.
Then it grows: BABY (1 min), KID (5 min), ADULT (15 min).

Care bars (0 to 100):
  HUNGER - goes down with time. Tap FEED to fill it.
  HAPPY  - goes down with time. Tap PLAY to raise it.
           PLAY costs a little energy and food.
  ENERGY - goes down while awake. Tap SLEEP to sleep.
           Sleep fills ENERGY fast, but food still goes down.

The pet dies if HUNGER and HAPPY both reach 0.
Tap the screen (or BOOT short) to start a new egg when the pet dies.

Controls:
  Tap FEED      - give food
  Tap PLAY      - play with the pet
  Tap SLEEP     - sleep or wake up
  BOOT short    - also gives food (new egg when the pet is dead)
  Hold BOOT 1.2 s - exit to the app list

State is saved in settings.json in this app folder:

  {"hunger": 80, "happy": 80, "energy": 100,
   "age_sec": 0, "sleeping": false, "dead": false}
"""

import time

_here = __file__.replace("\\", "/")
_app_dir = _here[: _here.rfind("/")] if "/" in _here else "."

import hardware as hw  # noqa: E402

hw.SETTINGS_PATH = (_app_dir + "/settings.json") if _app_dir else "settings.json"

DEFAULTS = {
    "hunger": 80,
    "happy": 80,
    "energy": 100,
    "age_sec": 0,
    "sleeping": False,
    "dead": False,
}

_PAL = hw.palette()
BG = _PAL["bg"]
TEXT = _PAL["text"]
MUTED = _PAL["muted"]
ACCENT = _PAL["accent"]
LINE = _PAL["border"]
WARN = _PAL["danger"]
WHITE = _PAL["white"]

BODY = hw.mix(BG, ACCENT, 0.50)
BELLY = hw.mix(BG, ACCENT, 0.28)
EGG_C = hw.mix(BG, WHITE, 0.55)
EGG_SPOT = hw.mix(BG, ACCENT, 0.45)
DEAD_C = hw.mix(BG, MUTED, 0.45)
ENERGY_C = hw.mix(ACCENT, WHITE, 0.55)
BAR_BG = hw.mix(BG, LINE, 0.35)
BTN_BG = hw.mix(BG, ACCENT, 0.22)

STAGE_EGG = 0
STAGE_BABY = 1
STAGE_KID = 2
STAGE_ADULT = 3
STAGE_NAMES = ("EGG", "BABY", "KID", "ADULT")
BODY_R = (0, 40, 48, 56)
HATCH_SEC = 60
KID_SEC = 300
ADULT_SEC = 900

FOOD_RATE = 100.0 / 2400.0     # 40 min to empty
HAPPY_RATE = 100.0 / 3000.0    # 50 min to empty
ENERGY_RATE = 100.0 / 3600.0   # 60 min to empty
SLEEP_ENERGY = 100.0 / 900.0   # 15 min to full
SLEEP_FOOD = 100.0 / 4800.0
SLEEP_HAPPY = 100.0 / 6000.0

TITLE_Y = 24
AGE_Y = 52
PET_CX = 233
PET_CY = 176
ERASE_X = 158
ERASE_Y = 104
ERASE_W = 150
ERASE_H = 142
AGE_ERASE_X = 140
AGE_ERASE_Y = 50
AGE_ERASE_W = 186
AGE_ERASE_H = 18

BAR_X = 190
BAR_W = 150
BAR_ROWS = (262, 290, 318)

STATUS_Y = 338

BTN_CX = (136, 233, 330)
BTN_CY = 382
BTN_R = 26
BTN_LABEL_Y = 412
BTN_FEED = 0
BTN_PLAY = 1
BTN_SLEEP = 2
BTN_LABELS = ("FEED", "PLAY", "SLEEP")

SAVE_EVERY_MS = 10000


def _clamp(v):
    if v < 0.0:
        return 0.0
    if v > 100.0:
        return 100.0
    return v


def stage_of(age_sec):
    if age_sec < HATCH_SEC:
        return STAGE_EGG
    if age_sec < KID_SEC:
        return STAGE_BABY
    if age_sec < ADULT_SEC:
        return STAGE_KID
    return STAGE_ADULT


def mood_of(pet):
    """Return (mood word, color) for the status line."""
    if pet["dead"]:
        return "RIP", WARN
    stage = stage_of(pet["age_sec"])
    if stage == STAGE_EGG:
        return "EGG", MUTED
    if pet["sleeping"]:
        return "SLEEPING", MUTED
    hunger = pet["hunger"]
    happy = pet["happy"]
    energy = pet["energy"]
    if hunger < 20 and happy < 20:
        return "SICK", WARN
    if hunger < 20:
        return "HUNGRY", WARN
    if happy < 20:
        return "SAD", WARN
    if energy < 20:
        return "TIRED", MUTED
    if hunger >= 80 and happy >= 80:
        return "HAPPY", ACCENT
    return "OK", TEXT


def new_pet():
    return {
        "hunger": 80.0,
        "happy": 80.0,
        "energy": 100.0,
        "age_sec": 0.0,
        "sleeping": False,
        "dead": False,
    }


def step_pet(pet, dt):
    """Move the pet forward by dt seconds."""
    if dt <= 0.0:
        return
    if pet["dead"]:
        return
    pet["age_sec"] += dt
    if stage_of(pet["age_sec"]) == STAGE_EGG:
        return
    if pet["sleeping"]:
        pet["energy"] = _clamp(pet["energy"] + SLEEP_ENERGY * dt)
        pet["hunger"] = _clamp(pet["hunger"] - SLEEP_FOOD * dt)
        pet["happy"] = _clamp(pet["happy"] - SLEEP_HAPPY * dt)
    else:
        pet["hunger"] = _clamp(pet["hunger"] - FOOD_RATE * dt)
        rate = HAPPY_RATE
        if pet["hunger"] < 20.0:
            rate *= 2.0
        if pet["energy"] <= 0.0:
            rate *= 2.0
        pet["happy"] = _clamp(pet["happy"] - rate * dt)
        pet["energy"] = _clamp(pet["energy"] - ENERGY_RATE * dt)
    if pet["hunger"] <= 0.0 and pet["happy"] <= 0.0:
        pet["dead"] = True
        pet["sleeping"] = False


def feed(pet):
    """Give food. Returns True if the pet ate."""
    if pet["dead"] or pet["sleeping"]:
        return False
    if stage_of(pet["age_sec"]) == STAGE_EGG:
        return False
    pet["hunger"] = _clamp(pet["hunger"] + 25.0)
    pet["happy"] = _clamp(pet["happy"] + 3.0)
    return True


def play(pet):
    """Play with the pet. Returns True if the pet played."""
    if pet["dead"] or pet["sleeping"]:
        return False
    if stage_of(pet["age_sec"]) == STAGE_EGG:
        return False
    pet["happy"] = _clamp(pet["happy"] + 20.0)
    pet["energy"] = _clamp(pet["energy"] - 8.0)
    pet["hunger"] = _clamp(pet["hunger"] - 4.0)
    return True


def toggle_sleep(pet):
    """Sleep or wake up. Returns True if the state changed."""
    if pet["dead"]:
        return False
    if stage_of(pet["age_sec"]) == STAGE_EGG:
        return False
    pet["sleeping"] = not pet["sleeping"]
    return True


def _mouth_lines(screen, cx, cy, r, kind, color):
    my = cy + int(r * 0.20)
    w = int(r * 0.32)
    d = int(r * 0.22)
    thickness = 3
    if kind == "smile":
        screen.line(cx - w, my, cx, my + d, color, thickness)
        screen.line(cx, my + d, cx + w, my, color, thickness)
    elif kind == "frown":
        screen.line(cx - w, my + d, cx, my, color, thickness)
        screen.line(cx, my, cx + w, my + d, color, thickness)
    else:
        screen.line(cx - w, my, cx + w, my, color, thickness)


def draw_pet(screen, pet):
    """Redraw only the pet area."""
    screen.fill_rect(ERASE_X, ERASE_Y, ERASE_W, ERASE_H, BG)
    stage = stage_of(pet["age_sec"])
    cx = PET_CX
    cy = PET_CY
    if pet["dead"]:
        r = BODY_R[stage] if stage > 0 else 44
        screen.circle(cx, cy, r, DEAD_C, filled=True)
        ex = int(r * 0.36)
        ey = cy - int(r * 0.20)
        sz = max(4, r // 5)
        for sx in (-1, 1):
            x = cx + sx * ex
            screen.line(x - sz, ey - sz, x + sz, ey + sz, WARN, 3)
            screen.line(x + sz, ey - sz, x - sz, ey + sz, WARN, 3)
        _mouth_lines(screen, cx, cy, r, "frown", BG)
        return
    if stage == STAGE_EGG:
        screen.circle(cx, cy + 6, 50, EGG_C, filled=True)
        screen.circle(cx - 18, cy - 6, 9, EGG_SPOT, filled=True)
        screen.circle(cx + 14, cy + 10, 12, EGG_SPOT, filled=True)
        screen.circle(cx - 8, cy + 30, 7, EGG_SPOT, filled=True)
        screen.circle(cx + 22, cy - 22, 6, EGG_SPOT, filled=True)
        return
    r = BODY_R[stage]
    screen.circle(cx, cy, r, BODY, filled=True)
    screen.circle(cx, cy + int(r * 0.42), int(r * 0.52), BELLY, filled=True)
    ex = int(r * 0.36)
    ey = cy - int(r * 0.20)
    er = max(4, r // 5)
    pr = max(2, er // 2)
    mood, _mcol = mood_of(pet)
    if pet["sleeping"]:
        for sx in (-1, 1):
            x = cx + sx * ex
            screen.line(x - er, ey, x + er, ey, WHITE, 3)
        _mouth_lines(screen, cx, cy, r, "flat", BG)
        screen.center_text("ZZ", cx + 44, ERASE_Y + 4, MUTED, 2)
        return
    for sx in (-1, 1):
        x = cx + sx * ex
        screen.circle(x, ey, er, WHITE, filled=True)
        screen.circle(x + 1, ey, pr, BG, filled=True)
    if mood == "HAPPY":
        kind = "smile"
    elif mood in ("HUNGRY", "SAD", "SICK", "TIRED"):
        kind = "frown"
    else:
        kind = "flat"
    _mouth_lines(screen, cx, cy, r, kind, BG)


def _draw_age(screen, pet):
    stage = stage_of(pet["age_sec"])
    mins = int(pet["age_sec"]) // 60
    screen.fill_rect(AGE_ERASE_X, AGE_ERASE_Y, AGE_ERASE_W, AGE_ERASE_H, BG)
    screen.center_text("%s  AGE %dM" % (STAGE_NAMES[stage], mins),
                       AGE_Y, MUTED, 2)


def _draw_status(screen, mood, color):
    screen.fill_rect(150, STATUS_Y - 1, 166, 17, BG)
    screen.center_text(mood, STATUS_Y, color, 2)


def _draw_bars(screen, pet):
    rows = (
        (BAR_ROWS[0], "HUNGER", pet["hunger"], WARN),
        (BAR_ROWS[1], "HAPPY", pet["happy"], ACCENT),
        (BAR_ROWS[2], "ENERGY", pet["energy"], ENERGY_C),
    )
    for y, label, val, col in rows:
        screen.fill_rect(110, y, 252, 16, BG)
        screen.text(label, 112, y, MUTED, None, 2)
        screen.fill_rect(BAR_X, y + 2, BAR_W, 12, BAR_BG)
        w = int(BAR_W * val / 100.0)
        if w > 0:
            screen.fill_rect(BAR_X, y + 2, w, 12, col)


def _draw_buttons(screen):
    for i in (BTN_FEED, BTN_PLAY, BTN_SLEEP):
        cx = BTN_CX[i]
        screen.circle(cx, BTN_CY, BTN_R, BTN_BG, filled=True)
        screen.circle(cx, BTN_CY, BTN_R, LINE, False, 2)
        if i == BTN_FEED:
            screen.circle(cx, BTN_CY + 2, 10, ACCENT, filled=True)
            screen.line(cx, BTN_CY - 8, cx + 4, BTN_CY - 16, ACCENT, 3)
        elif i == BTN_PLAY:
            screen.circle(cx, BTN_CY, 11, ACCENT, False, 3)
            screen.circle(cx, BTN_CY, 4, ACCENT, filled=True)
        else:
            screen.center_text("Z", BTN_LABEL_Y - 27, ACCENT, 3, cx=cx)
        screen.center_text(BTN_LABELS[i], BTN_LABEL_Y, MUTED, 2, cx=cx)


def draw_full(screen, pet):
    mood, mcol = mood_of(pet)
    screen.clear(BG)
    screen.center_text("TAMAGOTCHI", TITLE_Y, ACCENT, 3)
    _draw_age(screen, pet)
    _draw_status(screen, mood, mcol)
    draw_pet(screen, pet)
    _draw_bars(screen, pet)
    _draw_buttons(screen)
    screen.show()


def _hit_button(x, y):
    for i in (BTN_FEED, BTN_PLAY, BTN_SLEEP):
        dx = x - BTN_CX[i]
        dy = y - BTN_CY
        if dx * dx + dy * dy <= (BTN_R + 8) * (BTN_R + 8):
            return i
    return None


def _load_pet(settings):
    pet = new_pet()
    try:
        pet["hunger"] = _clamp(float(settings.get("hunger", 80)))
        pet["happy"] = _clamp(float(settings.get("happy", 80)))
        pet["energy"] = _clamp(float(settings.get("energy", 100)))
        pet["age_sec"] = max(0.0, float(settings.get("age_sec", 0)))
        pet["sleeping"] = bool(settings.get("sleeping", False))
        pet["dead"] = bool(settings.get("dead", False))
    except Exception:
        pet = new_pet()
    if pet["dead"]:
        pet["sleeping"] = False
    return pet


def main():
    screen = hw.Screen(auto_refresh=False)
    touch = hw.TouchPad()
    boot = hw.Button()
    settings = hw.load_settings(DEFAULTS)
    pet = _load_pet(settings)

    def save_pet():
        settings["hunger"] = int(pet["hunger"] + 0.5)
        settings["happy"] = int(pet["happy"] + 0.5)
        settings["energy"] = int(pet["energy"] + 0.5)
        settings["age_sec"] = int(pet["age_sec"])
        settings["sleeping"] = bool(pet["sleeping"])
        settings["dead"] = bool(pet["dead"])
        try:
            hw.save_settings(settings)
        except Exception as e:
            print("[tamagotchi] save failed:", e)

    print("[tamagotchi] start, age:", int(pet["age_sec"]), "dead:", pet["dead"])
    draw_full(screen, pet)

    prev_age = int(pet["age_sec"])
    prev_stage = stage_of(pet["age_sec"])
    prev_mood = mood_of(pet)[0]
    prev_bars = (int(pet["hunger"]), int(pet["happy"]), int(pet["energy"]))
    last_tick = time.ticks_ms()
    last_save = last_tick
    touching = False
    touch_down = None
    last_seen = 0
    max_d2 = 0
    boot_down = None

    while True:
        now = time.ticks_ms()
        dt_ms = time.ticks_diff(now, last_tick)
        last_tick = now
        if dt_ms < 0:
            dt_ms = 0
        if dt_ms > 1000:
            dt_ms = 1000
        was_dead = pet["dead"]
        was_stage = stage_of(pet["age_sec"])
        step_pet(pet, dt_ms / 1000.0)
        acted = False

        if pet["dead"] and not was_dead:
            save_pet()
            last_save = now
            print("[tamagotchi] pet died at age", int(pet["age_sec"]), "s")
        if stage_of(pet["age_sec"]) != was_stage:
            save_pet()
            print("[tamagotchi] stage:",
                  STAGE_NAMES[stage_of(pet["age_sec"])])

        # Tap release: press a button, or start a new egg when dead.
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
                if pet["dead"]:
                    pet = new_pet()
                    acted = True
                    print("[tamagotchi] new egg")
                else:
                    btn = _hit_button(touch_down[0], touch_down[1])
                    if btn == BTN_FEED:
                        acted = feed(pet)
                    elif btn == BTN_PLAY:
                        acted = play(pet)
                    elif btn == BTN_SLEEP:
                        acted = toggle_sleep(pet)
            touching = False
            touch_down = None
            max_d2 = 0

        # BOOT short: feed (or new egg when dead). Hold: exit.
        if boot.pressed():
            if boot_down is None:
                boot_down = now
            elif time.ticks_diff(now, boot_down) >= 1200:
                save_pet()
                print("[tamagotchi] exiting")
                return
        else:
            if boot_down is not None:
                held = time.ticks_diff(now, boot_down)
                boot_down = None
                if held >= 40:
                    if pet["dead"]:
                        pet = new_pet()
                        acted = True
                    else:
                        acted = feed(pet)

        if acted:
            save_pet()
            last_save = now

        age_now = int(pet["age_sec"])
        stage_now = stage_of(pet["age_sec"])
        mood_now, mood_col = mood_of(pet)
        bars_now = (int(pet["hunger"]), int(pet["happy"]),
                    int(pet["energy"]))
        bars_changed = False
        for i in (0, 1, 2):
            if bars_now[i] != prev_bars[i]:
                bars_changed = True
                break
        changed = False
        age_changed = (stage_now != prev_stage or
                       age_now // 60 != prev_age // 60)
        mood_changed = mood_now != prev_mood
        if age_changed:
            _draw_age(screen, pet)
            prev_stage = stage_now
            prev_age = age_now
            changed = True
        if mood_changed:
            _draw_status(screen, mood_now, mood_col)
            prev_mood = mood_now
            changed = True
        if bars_changed:
            _draw_bars(screen, pet)
            prev_bars = bars_now
            changed = True
        if (acted or stage_now != was_stage or mood_changed or
                (pet["dead"] and not was_dead)):
            draw_pet(screen, pet)
            changed = True
        if changed:
            screen.show()

        if time.ticks_diff(now, last_save) >= SAVE_EVERY_MS:
            save_pet()
            last_save = now

        time.sleep_ms(80)


if __name__ == "__main__":
    main()
