"""D&D Wiki app for esp-OS.

Fetches D&D 5e data from dnd5eapi.co on each load. It keeps no wiki data on
the board, only the current list and detail screen in RAM.

Controls:
  Tap a category / item - open it
  Tap detail screen     - next page of text
  PREV / NEXT buttons   - change list page (or swipe the list)
  BOOT short            - go back one screen
  Hold BOOT             - exit back to the app list
"""

import sys
import time

_here = __file__.replace("\\", "/")
_app_dir = _here[: _here.rfind("/")] if "/" in _here else "."

import hardware as hw  # noqa: E402

BASE = "https://www.dnd5eapi.co"
CATEGORIES = (
    ("SPELLS", "spells", "/api/spells"),
    ("MONSTERS", "monsters", "/api/monsters"),
    ("CLASSES", "classes", "/api/classes"),
    ("RACES", "races", "/api/races"),
)

_PAL = hw.palette()
BG = _PAL["bg"]
TEXT = _PAL["text"]
MUTED = _PAL["muted"]
ACCENT = _PAL["accent"]
LINE = _PAL["border"]
WARN = _PAL["danger"]

MENU_RECTS = (
    (90, 116, 286, 52),
    (90, 182, 286, 52),
    (90, 248, 286, 52),
    (90, 314, 286, 52),
)
ROW_Y = 72
ROW_H = 42
ROW_GAP = 6
ROWS_PER_PAGE = 5
BTN_PREV = (86, 318, 130, 40)
BTN_NEXT = (250, 318, 130, 40)
DETAIL_LINES = 11
DETAIL_LINE_H = 24


def _clip(screen, text, max_width, scale=2):
    text = str(text)
    if screen.text_width(text, scale) <= max_width:
        return text
    if max_width <= screen.text_width("..", scale):
        return ".."
    cut = len(text)
    while cut > 1:
        cut -= 1
        test = text[:cut] + ".."
        if screen.text_width(test, scale) <= max_width:
            return test
    return ".."


def _in_rect(rect, x, y):
    return (rect[0] <= x < rect[0] + rect[2] and
            rect[1] <= y < rect[1] + rect[3])


def _names(items):
    out = []
    if isinstance(items, list):
        for item in items:
            if isinstance(item, dict):
                name = item.get("name")
                if name:
                    out.append(str(name))
            elif item:
                out.append(str(item))
    return ", ".join(out)


def _ac_text(value):
    if isinstance(value, list) and value:
        value = value[0]
    if isinstance(value, dict):
        if "value" in value:
            return str(value.get("value"))
        if "ac" in value:
            return str(value.get("ac"))
    if value is None:
        return "--"
    return str(value)


def format_spell(d):
    out = [str(d.get("name", "Spell"))]
    lvl = d.get("level", 0)
    try:
        lvl = int(lvl)
    except Exception:
        lvl = 0
    head = "Cantrip" if lvl == 0 else "Level %d" % lvl
    school = (d.get("school") or {}).get("name")
    if school:
        head += " | " + str(school)
    out.append(head)
    meta = []
    for label, key in (("Cast", "casting_time"), ("Range", "range"),
                       ("Comp", "components"), ("Dur", "duration")):
        val = d.get(key)
        if val:
            meta.append("%s: %s" % (label, val))
    if meta:
        out.append(" | ".join(meta))
    for p in d.get("desc") or []:
        if p:
            out.append(str(p))
    high = d.get("higher_level")
    if isinstance(high, list):
        high = " ".join(str(x) for x in high)
    if high:
        out.append("At higher levels: " + str(high))
    return out


def format_monster(d):
    out = [str(d.get("name", "Monster"))]
    bits = []
    for key in ("size", "type", "alignment"):
        val = d.get(key)
        if val:
            bits.append(str(val))
    if bits:
        out.append(" | ".join(bits))
    out.append("AC %s | HP %s | CR %s" % (
        _ac_text(d.get("armor_class")), d.get("hit_points", "--"),
        d.get("challenge_rating", "--")))
    speed = d.get("speed")
    if isinstance(speed, dict) and speed:
        parts = []
        for key in speed:
            parts.append("%s %s" % (key, speed[key]))
        out.append("Speed: " + ", ".join(parts))
    for key, title in (("special_abilities", "Ability"),
                       ("actions", "Action")):
        for item in (d.get(key) or [])[:4]:
            if isinstance(item, dict):
                name = item.get("name") or title
                desc = item.get("desc") or ""
                out.append("%s: %s %s" % (title, name, desc))
    return out


def format_class(d):
    out = [str(d.get("name", "Class"))]
    if d.get("hit_die"):
        out.append("Hit die: d%s" % d.get("hit_die"))
    save = _names(d.get("saving_throws"))
    if save:
        out.append("Saving throws: " + save)
    prof = _names(d.get("proficiencies"))
    if prof:
        out.append("Proficiencies: " + prof)
    subs = _names(d.get("subclasses"))
    if subs:
        out.append("Subclasses: " + subs)
    return out


def format_race(d):
    out = [str(d.get("name", "Race"))]
    bits = []
    if d.get("size"):
        bits.append("Size: " + str(d.get("size")))
    if d.get("speed"):
        bits.append("Speed: " + str(d.get("speed")))
    if bits:
        out.append(" | ".join(bits))
    bonuses = d.get("ability_bonuses") or []
    parts = []
    for item in bonuses:
        if isinstance(item, dict):
            ab = (item.get("ability") or {}).get("name") or item.get("name")
            if ab:
                parts.append("%s +%s" % (ab, item.get("bonus", 0)))
    if parts:
        out.append("Bonuses: " + ", ".join(parts))
    lang = _names(d.get("languages"))
    if lang:
        out.append("Languages: " + lang)
    traits = _names(d.get("traits"))
    if traits:
        out.append("Traits: " + traits)
    subs = _names(d.get("subraces"))
    if subs:
        out.append("Subraces: " + subs)
    return out


def format_detail(kind, data):
    if not isinstance(data, dict):
        return ["NO DATA"]
    if kind == "spells":
        return format_spell(data)
    if kind == "monsters":
        return format_monster(data)
    if kind == "classes":
        return format_class(data)
    if kind == "races":
        return format_race(data)
    out = [str(data.get("name", "Entry"))]
    for key in data:
        val = data.get(key)
        if isinstance(val, str) and val:
            out.append("%s: %s" % (key, val))
    return out


def wrap_paragraphs(screen, paragraphs, max_width, scale=2):
    lines = []
    for para in paragraphs:
        words = str(para).split()
        if not words:
            continue
        cur = ""
        for word in words:
            test = word if not cur else cur + " " + word
            if screen.text_width(test, scale) <= max_width:
                cur = test
            else:
                if cur:
                    lines.append(cur)
                if screen.text_width(word, scale) > max_width:
                    cur = word
                else:
                    cur = word
        if cur:
            lines.append(cur)
    return [_clip(screen, line, max_width, scale) for line in lines]


def load_index(wifi, path):
    if wifi is not None:
        try:
            if not wifi.is_connected():
                wifi.connect()
        except Exception as e:
            print("[dnd] wifi error:", e)
    data = hw.get_json(BASE + path, timeout=15)
    if not isinstance(data, dict) or not isinstance(data.get("results"), list):
        return None
    return data["results"]


def load_detail(wifi, item):
    if wifi is not None:
        try:
            if not wifi.is_connected():
                wifi.connect()
        except Exception as e:
            print("[dnd] wifi error:", e)
    url = str(item.get("url", ""))
    if url.startswith("/"):
        url = BASE + url
    elif not url.startswith("http"):
        url = BASE + "/api/" + str(item.get("index", ""))
    data = hw.get_json(url, timeout=15)
    if not isinstance(data, dict):
        return None
    return data


def draw_loading(screen, text):
    screen.clear(BG)
    screen.center_text("D&D WIKI", 30, ACCENT, 3)
    screen.center_text("LOADING", 180, TEXT, 3)
    screen.center_text(_clip(screen, text, 320), 218, MUTED, 2)
    screen.show()


def draw_menu(screen):
    screen.clear(BG)
    screen.center_text("D&D WIKI", 24, ACCENT, 3)
    screen.center_text("LIVE FROM dnd5eapi.co", 58, MUTED, 2)
    for i, cat in enumerate(CATEGORIES):
        x, y, w, h = MENU_RECTS[i]
        screen.rect(x, y, w, h, LINE, 2)
        screen.center_text(cat[0], y + 15, TEXT, 3, cx=x + w // 2)
    screen.center_text("BOOT: EXIT  HOLD: EXIT", 398, MUTED, 2)
    screen.show()


def _row_rect(i):
    return (84, ROW_Y + i * (ROW_H + ROW_GAP), 298, ROW_H)


def draw_list(screen, title, items, page, pages, error, wifi_ok=True):
    screen.clear(BG)
    screen.center_text(title, 16, ACCENT, 3)
    if error:
        screen.center_text("ERROR", 140, WARN, 3)
        screen.center_text(_clip(screen, error, 300), 184, WARN, 2)
        screen.center_text("TAP TO RETRY", 230, TEXT, 2)
        screen.center_text("BOOT: BACK  HOLD: EXIT", 398, MUTED, 2)
        screen.show()
        return
    screen.center_text("PAGE %d/%d  %d ITEMS" % (page + 1, max(1, pages), len(items)),
                       48, MUTED, 2)
    start = page * ROWS_PER_PAGE
    for i in range(ROWS_PER_PAGE):
        idx = start + i
        if idx >= len(items):
            break
        x, y, w, h = _row_rect(i)
        screen.rect(x, y, w, h, LINE, 2)
        name = _clip(screen, items[idx].get("name", "?"), 270, 2)
        screen.text(name, x + 14, y + 13, TEXT, None, 2)
    # Page buttons
    for rect, label in ((BTN_PREV, "PREV"), (BTN_NEXT, "NEXT")):
        x, y, w, h = rect
        screen.rect(x, y, w, h, LINE if not error else LINE, 2)
        screen.center_text(label, y + 11, TEXT, 2, cx=x + w // 2)
    screen.center_text("SWIPE LIST  BOOT: BACK", 398, MUTED, 2)
    screen.show()


def draw_detail(screen, title, lines, page, pages, error):
    screen.clear(BG)
    screen.center_text(title, 16, ACCENT, 3)
    screen.fill_rect(78, 48, 310, 2, LINE)
    if error:
        screen.center_text("ERROR", 150, WARN, 3)
        screen.center_text(_clip(screen, error, 300), 194, WARN, 2)
        screen.center_text("TAP TO RETRY", 240, TEXT, 2)
    else:
        start = page * DETAIL_LINES
        for i in range(DETAIL_LINES):
            idx = start + i
            if idx >= len(lines):
                break
            screen.text(lines[idx], 68, 62 + i * DETAIL_LINE_H, TEXT, None, 2)
    if not error and pages > 1:
        screen.center_text("PAGE %d/%d  TAP: NEXT" % (page + 1, pages),
                           336, MUTED, 2)
    screen.center_text("BOOT: BACK  HOLD: EXIT", 398, MUTED, 2)
    screen.show()


def main():
    screen = hw.Screen(auto_refresh=False)
    touch = hw.TouchPad()
    boot = hw.Button()
    try:
        wifi = hw.WiFi()
    except Exception:
        wifi = None

    mode = "menu"  # menu, list, detail
    cat_name = ""
    cat_kind = ""
    cat_path = ""
    items = []
    list_page = 0
    error = ""
    current_item = None
    detail_lines = []
    detail_page = 0
    detail_pages = 1
    dirty = True

    touching = False
    touch_down = None
    last_seen = 0
    max_d2 = 0
    dy_total = 0
    boot_down = None

    def open_category(cat_index):
        nonlocal mode, cat_name, cat_kind, cat_path, items, list_page
        nonlocal error, dirty
        cat_name, cat_kind, cat_path = CATEGORIES[cat_index]
        mode = "list"
        items = []
        list_page = 0
        error = ""
        dirty = True
        draw_loading(screen, cat_name)
        found = load_index(wifi, cat_path)
        if found is None:
            error = "NO CONNECTION"
        else:
            items = found
        dirty = True

    def open_item(item):
        nonlocal mode, current_item, detail_lines, detail_page
        nonlocal detail_pages, error, dirty
        mode = "detail"
        current_item = item
        detail_lines = []
        detail_page = 0
        detail_pages = 1
        error = ""
        dirty = True
        draw_loading(screen, str(item.get("name", "ENTRY")))
        data = load_detail(wifi, item)
        if data is None:
            error = "NO CONNECTION"
            detail_lines = []
        else:
            paras = format_detail(cat_kind, data)
            detail_lines = wrap_paragraphs(screen, paras, 330, 2)
            if not detail_lines:
                detail_lines = ["NO TEXT"]
            detail_pages = max(1, (len(detail_lines) + DETAIL_LINES - 1) // DETAIL_LINES)
        dirty = True

    def set_list_page(pages, delta):
        nonlocal list_page, dirty
        if pages <= 0:
            return
        list_page = (list_page + delta) % pages
        dirty = True

    while True:
        now = time.ticks_ms()
        p = touch.read()
        if p is not None:
            last_seen = now
            if not touching:
                touching = True
                touch_down = p
                max_d2 = 0
                dy_total = 0
            else:
                dx = p[0] - touch_down[0]
                dy = p[1] - touch_down[1]
                d2 = dx * dx + dy * dy
                if d2 > max_d2:
                    max_d2 = d2
                dy_total = dy
        elif touching and time.ticks_diff(now, last_seen) >= 90:
            x, y = touch_down[0], touch_down[1]
            pages = max(1, (len(items) + ROWS_PER_PAGE - 1) // ROWS_PER_PAGE)
            if mode == "list" and max_d2 > 45 * 45 and abs(dy_total) > 30:
                # Swipe list up -> next page, down -> previous page
                set_list_page(pages, 1 if dy_total < 0 else -1)
            elif max_d2 <= 22 * 22:
                if mode == "menu":
                    for i in range(len(CATEGORIES)):
                        if _in_rect(MENU_RECTS[i], x, y):
                            open_category(i)
                            break
                elif mode == "list":
                    if error or not items:
                        if cat_kind:
                            open_category([c[1] for c in CATEGORIES].index(cat_kind))
                    elif _in_rect(BTN_PREV, x, y):
                        set_list_page(pages, -1)
                    elif _in_rect(BTN_NEXT, x, y):
                        set_list_page(pages, 1)
                    else:
                        start = list_page * ROWS_PER_PAGE
                        for i in range(ROWS_PER_PAGE):
                            idx = start + i
                            if idx < len(items) and _in_rect(_row_rect(i), x, y):
                                open_item(items[idx])
                                break
                elif mode == "detail":
                    if error and current_item is not None:
                        open_item(current_item)
                    elif detail_pages > 1:
                        detail_page = (detail_page + 1) % detail_pages
                        dirty = True
            touching = False
            touch_down = None
            max_d2 = 0
            dy_total = 0

        if boot.pressed():
            if boot_down is None:
                boot_down = now
            elif time.ticks_diff(now, boot_down) >= 1200:
                print("[dnd] exiting")
                return
        else:
            if boot_down is not None:
                held = time.ticks_diff(now, boot_down)
                boot_down = None
                if held >= 40:
                    if mode == "detail":
                        mode = "list"
                    elif mode == "list":
                        mode = "menu"
                    else:
                        return
                    dirty = True

        if dirty:
            if mode == "menu":
                draw_menu(screen)
            elif mode == "list":
                pages = max(1, (len(items) + ROWS_PER_PAGE - 1) // ROWS_PER_PAGE)
                draw_list(screen, cat_name, items, list_page, pages, error)
            else:
                title = str((current_item or {}).get("name", cat_name))
                draw_detail(screen, title, detail_lines, detail_page,
                            detail_pages, error)
            dirty = False

        time.sleep_ms(20)


if __name__ == "__main__":
    main()
