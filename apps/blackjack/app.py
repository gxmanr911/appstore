"""Blackjack game for esp-OS.

Controls:
  Tap HIT or STAND       - play your hand
  Tap NEW HAND           - start the next hand after a round
  Press BOOT (short)     - start a new hand
  Hold BOOT              - exit back to the app list

Chips start at 100. Each hand costs 10 chips. A win pays 10, a blackjack
pays 15, and a push returns your bet. Chips are saved in chips.json.
"""

import json
import random
import sys
import time

_here = __file__.replace("\\", "/")
_app_dir = _here[: _here.rfind("/")] if "/" in _here else "."

import hardware as hw  # noqa: E402

CHIPS_PATH = _app_dir + "/chips.json"
BET = 10
START_CHIPS = 100

_PAL = hw.palette()
BG = _PAL["bg"]
TEXT = _PAL["text"]
MUTED = _PAL["muted"]
ACCENT = _PAL["accent"]
LINE = _PAL["border"]
WARN = _PAL["danger"]

CARD_W = 46
CARD_H = 68
HIT_RECT = (55, 300, 174, 58)
STAND_RECT = (237, 300, 174, 58)
NEW_RECT = (93, 300, 280, 58)

RANKS = ("A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K")
SUITS = ("S", "H", "D", "C")


def load_chips():
    try:
        with open(CHIPS_PATH, "r") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return max(0, int(data.get("chips", START_CHIPS)))
    except Exception:
        pass
    return START_CHIPS


def save_chips(chips):
    try:
        with open(CHIPS_PATH, "w") as f:
            json.dump({"chips": max(0, int(chips))}, f)
    except Exception as e:
        print("[blackjack] save chips failed:", e)


def make_deck():
    deck = []
    for suit in SUITS:
        for rank in RANKS:
            deck.append((rank, suit))
    # Fisher-Yates shuffle (works on all MicroPython builds).
    for i in range(len(deck) - 1, 0, -1):
        j = random.randint(0, i)
        deck[i], deck[j] = deck[j], deck[i]
    return deck


def draw_one(deck):
    if not deck:
        deck.extend(make_deck())
    return deck.pop()


def hand_value(cards):
    total = 0
    aces = 0
    for card in cards:
        rank = card[0]
        if rank == "A":
            total += 11
            aces += 1
        elif rank in ("J", "Q", "K"):
            total += 10
        else:
            total += int(rank)
    while total > 21 and aces > 0:
        total -= 10
        aces -= 1
    return total


def is_blackjack(cards):
    return len(cards) == 2 and hand_value(cards) == 21


def start_hand(chips):
    chips = int(chips)
    if chips < BET:
        chips = START_CHIPS
    deck = make_deck()
    player = [draw_one(deck), draw_one(deck)]
    dealer = [draw_one(deck), draw_one(deck)]
    state = {
        "deck": deck,
        "player": player,
        "dealer": dealer,
        "chips": chips,
        "phase": "player",
        "message": "HIT OR STAND",
    }
    p_bj = is_blackjack(player)
    d_bj = is_blackjack(dealer)
    if p_bj or d_bj:
        state["phase"] = "done"
        if p_bj and d_bj:
            state["message"] = "PUSH"
        elif p_bj:
            state["chips"] = chips + 15
            state["message"] = "BLACKJACK! +15"
        else:
            state["chips"] = max(0, chips - BET)
            state["message"] = "DEALER BLACKJACK -10"
    return state


def hit(state):
    if state.get("phase") != "player":
        return state
    state["player"].append(draw_one(state["deck"]))
    value = hand_value(state["player"])
    if value > 21:
        state["phase"] = "done"
        state["chips"] = max(0, int(state["chips"]) - BET)
        state["message"] = "BUST -10"
    elif value == 21:
        return stand(state)
    return state


def stand(state):
    if state.get("phase") != "player":
        return state
    state["phase"] = "done"
    dealer = state["dealer"]
    while hand_value(dealer) < 17:
        dealer.append(draw_one(state["deck"]))
    pv = hand_value(state["player"])
    dv = hand_value(dealer)
    chips = int(state["chips"])
    if dv > 21:
        state["chips"] = chips + BET
        state["message"] = "YOU WIN +10"
    elif pv > dv:
        state["chips"] = chips + BET
        state["message"] = "YOU WIN +10"
    elif pv < dv:
        state["chips"] = max(0, chips - BET)
        state["message"] = "DEALER WINS -10"
    else:
        state["message"] = "PUSH"
    return state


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


def _in_rect(rect, x, y):
    return (rect[0] <= x < rect[0] + rect[2] and
            rect[1] <= y < rect[1] + rect[3])


def button_action(state, x, y):
    """Return the button under a touch point for the current phase."""
    if state.get("phase") == "player":
        if _in_rect(HIT_RECT, x, y):
            return "hit"
        if _in_rect(STAND_RECT, x, y):
            return "stand"
    elif _in_rect(NEW_RECT, x, y):
        return "new"
    return None


def _draw_card(screen, x, y, card, hidden=False):
    screen.fill_rect(x, y, CARD_W, CARD_H, _PAL["card"])
    if hidden:
        screen.rect(x, y, CARD_W, CARD_H, ACCENT, 2)
        screen.center_text("?", y + (CARD_H - 14) // 2, ACCENT, 2,
                           cx=x + CARD_W // 2)
        return
    rank, suit = card
    suit_color = WARN if suit in ("H", "D") else TEXT
    screen.rect(x, y, CARD_W, CARD_H, LINE, 2)
    screen.center_text(rank, y + 10, suit_color, 2, cx=x + CARD_W // 2)
    screen.center_text(suit, y + 38, suit_color, 2, cx=x + CARD_W // 2)


def _draw_hand(screen, cards, y, hidden_second=False):
    total = len(cards) + (1 if hidden_second else 0)
    if total <= 1:
        step = 52
    else:
        step = min(52, (360 - CARD_W) // (total - 1))
    width = CARD_W + step * max(0, total - 1)
    x0 = (466 - width) // 2
    for i in range(len(cards)):
        _draw_card(screen, x0 + i * step, y, cards[i], False)
    if hidden_second:
        _draw_card(screen, x0 + len(cards) * step, y, None, True)


def _draw_button(screen, rect, label, primary=False):
    x, y, w, h = rect
    if primary:
        fill = ACCENT
        fg = BG
        edge = ACCENT
    else:
        fill = _PAL["accent_soft"]
        fg = ACCENT
        edge = LINE
    screen.fill_rect(x, y, w, h, fill)
    screen.rect(x, y, w, h, edge, 2)
    screen.center_text(label, y + (h - 21) // 2, fg, 3, cx=x + w // 2)


def draw_game(screen, state):
    screen.clear(BG)
    screen.center_text("BLACKJACK", 16, ACCENT, 3)
    screen.center_text("CHIPS %d  BET %d" % (int(state["chips"]), BET),
                       44, MUTED, 2)

    player = state["player"]
    dealer = state["dealer"]
    playing = state["phase"] == "player"

    screen.text("DEALER", 78, 72, MUTED, None, 2)
    if playing:
        dtext = "?"
        _draw_hand(screen, [dealer[0]] if dealer else [], 92,
                   hidden_second=True)
    else:
        dtext = str(hand_value(dealer))
        _draw_hand(screen, dealer, 92)
    screen.text_right(dtext, 388, 72, TEXT, None, 2)

    pval = hand_value(player)
    screen.text("PLAYER", 78, 176, MUTED, None, 2)
    screen.text_right(str(pval), 388, 176, WARN if pval > 21 else TEXT, None, 2)
    _draw_hand(screen, player, 196)

    msg = state.get("message", "")
    if playing:
        mcolor = TEXT
    elif "WIN" in msg or "BLACKJACK" in msg:
        mcolor = ACCENT
    elif "BUST" in msg or "WINS" in msg:
        mcolor = WARN
    else:
        mcolor = MUTED
    screen.center_text(_clip(screen, msg, 330), 274, mcolor, 2)

    if playing:
        _draw_button(screen, HIT_RECT, "HIT", primary=True)
        _draw_button(screen, STAND_RECT, "STAND")
    else:
        _draw_button(screen, NEW_RECT, "NEW HAND", primary=True)

    screen.center_text("BOOT: DEAL  HOLD: EXIT", 370, MUTED, 2)
    screen.show()


def main():
    screen = hw.Screen(auto_refresh=False)
    touch = hw.TouchPad()
    boot = hw.Button()

    chips = load_chips()
    state = start_hand(chips)
    if state["chips"] != chips:
        save_chips(state["chips"])

    bt = None
    try:
        bt_name = str(getattr(getattr(hw, "config", None), "BLUETOOTH_NAME", "ESP-OS") or "ESP-OS")
        bt = hw.get_bluetooth(bt_name)
        if bt is not None and getattr(bt, "ble", None) is not None:
            bt.clear_app_controls()
            bt.add_control("hit", "button", label="HIT", value=0)
            bt.add_control("stand", "button", label="STAND", value=0)
            bt.add_control("new", "button", label="NEW HAND", value=0)
            bt.set_control("status", "CHIPS %d" % int(state["chips"]))
            bt.refresh_controls()
        else:
            bt = None
    except Exception as e:
        print("[blackjack] BLE setup failed:", e)
        bt = None

    dirty = True
    touching = False
    touch_down = None
    last_seen = 0
    max_d2 = 0
    acted_touch = False
    boot_down = None
    tap_slop2 = 60 * 60
    release_gap = 100

    while True:
        now = time.ticks_ms()

        # Act on touch-down. Wait for a real release before the next touch.
        # A short I2C dropout does not count as a release.
        p = touch.read()
        if p is not None:
            last_seen = now
            if not touching:
                touching = True
                touch_down = p
                max_d2 = 0
                acted_touch = False
            else:
                dx = p[0] - touch_down[0]
                dy = p[1] - touch_down[1]
                d2 = dx * dx + dy * dy
                if d2 > max_d2:
                    max_d2 = d2

            if not acted_touch and max_d2 <= tap_slop2:
                action = button_action(state, p[0], p[1])
                if action is None:
                    action = button_action(state, touch_down[0], touch_down[1])
                if action is not None:
                    acted_touch = True
                    before = int(state["chips"])
                    if action == "hit":
                        state = hit(state)
                    elif action == "stand":
                        state = stand(state)
                    elif action == "new":
                        state = start_hand(state["chips"])
                    if int(state["chips"]) != before:
                        save_chips(state["chips"])
                    dirty = True
        elif touching and time.ticks_diff(now, last_seen) >= release_gap:
            touching = False
            touch_down = None
            max_d2 = 0
            acted_touch = False

        # BLEManager buttons: HIT, STAND, NEW HAND, Home, Open App.
        if bt is not None:
            try:
                while True:
                    ev = bt.poll_control()
                    if ev is None:
                        break
                    key, _value = ev
                    if key == "home":
                        print("[blackjack] BLE home")
                        return
                    if key == "open":
                        name = bt.get_control_text("app")
                        try:
                            import ble_bus
                            ble_bus.request_open(name)
                        except Exception:
                            pass
                        return
                    acted = False
                    before = int(state["chips"])
                    if key == "hit" and state["phase"] == "player":
                        state = hit(state)
                        acted = True
                    elif key == "stand" and state["phase"] == "player":
                        state = stand(state)
                        acted = True
                    elif key == "new":
                        state = start_hand(state["chips"])
                        acted = True
                    if acted:
                        if int(state["chips"]) != before:
                            save_chips(state["chips"])
                        dirty = True
            except Exception as e:
                print("[blackjack] BLE poll failed:", e)

        # BOOT: short press deals a new hand; hold exits to the app list.
        if boot.pressed():
            if boot_down is None:
                boot_down = now
            elif time.ticks_diff(now, boot_down) >= 1200:
                print("[blackjack] exiting to app list")
                return
        else:
            if boot_down is not None:
                held = time.ticks_diff(now, boot_down)
                boot_down = None
                if held >= 40:
                    before = int(state["chips"])
                    state = start_hand(before)
                    if int(state["chips"]) != before:
                        save_chips(state["chips"])
                    dirty = True

        if dirty:
            draw_game(screen, state)
            if bt is not None:
                try:
                    bt.set_control("status", "CHIPS %d  %s" % (
                        int(state["chips"]), state.get("message", "")))
                except Exception:
                    pass
            dirty = False

        time.sleep_ms(12)


if __name__ == "__main__":
    main()
