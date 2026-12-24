"""Christmas - NORAD Santa tracker for esp-OS.

Shows where Santa is now on a small world map and shows the tracker data:
status, position, heading, journey progress, presents delivered, current,
next and last stop.

Data comes from a public Santa tracker endpoint (no API key):
  https://santa-tracker.n8n.io/api/info
Fallback (location only):
  https://santa-api.appspot.com/info?client=web&language=en

Controls:
  Tap screen          - next page (MAP / SANTA / ROUTE)
  BOOT (short)        - refresh data now
  BOOT (hold 1.2s)    - exit back to the app list

Data refreshes about every 45 seconds. When Santa is not flying, the app
shows a countdown to December 25.
"""

import time

import hardware as hw

API_URL = "https://santa-tracker.n8n.io/api/info"
FALLBACK_URL = ("https://santa-api.appspot.com/info"
                "?client=web&language=en&fingerprint=&routeOffset=0"
                "&streamOffset=0")

_PAL = hw.palette()
BG = _PAL["bg"]
TEXT = _PAL["text"]
MUTED = _PAL["muted"]
ACCENT = _PAL["accent"]
WARN = _PAL["danger"]
WHITE = _PAL["white"]
BORDER = _PAL["border"]

LAND = hw.mix(BG, ACCENT, 0.34)
BAR_BG = hw.mix(BG, TEXT, 0.14)
BAR_FILL = hw.mix(BG, ACCENT, 0.85)
MARK = hw.mix(WARN, WHITE, 0.35)

W = 466
H = 466

# Coarse world land bitmap (72 x 34), longitude -180..180 and
# latitude 80..-56, made from public country outlines.
MAP_ROWS = (
    ".............#..#..#############.......##...............................",
    "...........##....#.......#######...............#.....#####..............",
    "...####...#..###.#.###...######.........##.......###################....",
    "##.################..#.#.####..##......####.############################",
    "...##############...#.....##.........##.###############################.",
    "....#....########....###..............#..#######################........",
    ".........################.........##..#########################.#..#....",
    "..........#############.#...........#############################.......",
    "...........############.............######..##.#################........",
    "...........###########............###.#.##..##################..........",
    "...........##########.............##....######.#############.#..........",
    "............########...............###.....#################............",
    ".............#####.#..............##########################............",
    "..............###................#############.#############............",
    "...............#.................##########.####..#########.............",
    "...............###..#............##############....##..##...............",
    "..................#..............###########.#.....#....##..#...........",
    ".....................###.........#############.....#....................",
    ".....................####.........##.#########.............#............",
    "....................######............#######.............##............",
    "....................#######...........######............#.#...##........",
    "....................#########.........######....................#.......",
    "....................#########..........#####............................",
    ".....................#######..........######..................#.#.......",
    "......................######..........#####..#..............#####......#",
    "......................######...........####..#.............#######......",
    "......................####.............####................########.....",
    "......................####.............###.................########.....",
    "......................###..................................#....##......",
    ".....................###........................................##.....#",
    ".....................##..........................................#....#.",
    ".....................##..............................................#..",
    ".....................#..................................................",
    ".....................##.................................................",
)
MAP_W = 72
MAP_H = 34
MAP_CELL = 4
MAP_X = 89
MAP_Y = 78
MAP_LAT_TOP = 80.0
MAP_LAT_BOT = -56.0
MAP_PX_W = MAP_W * MAP_CELL
MAP_PX_H = MAP_H * MAP_CELL

STATUS_NAMES = {
    "en-route": "EN ROUTE",
    "enroute": "EN ROUTE",
    "connecting": "WAITING FOR SANTA",
    "waiting": "WAITING FOR SANTA",
    "before": "AT THE NORTH POLE",
    "santa": "AT THE NORTH POLE",
    "delivered": "DELIVERED",
    "finished": "DELIVERED",
    "done": "DELIVERED",
}


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def _clean(value, limit=30):
    text = str(value or "").upper()
    out = ""
    for ch in text:
        o = ord(ch)
        if 32 <= o <= 126:
            out += ch
        else:
            out += "?"
    if len(out) <= limit:
        return out
    if limit <= 2:
        return out[:limit]
    return out[:limit - 2] + ".."


def _comma(n):
    try:
        n = int(n)
    except Exception:
        return "--"
    neg = n < 0
    if neg:
        n = -n
    s = str(n)
    out = ""
    while len(s) > 3:
        out = "," + s[-3:] + out
        s = s[:-3]
    out = s + out
    return ("-" + out) if neg else out


def _num(value, digits=2):
    try:
        v = float(value)
    except Exception:
        return "--"
    return ("%." + str(int(digits)) + "f") % v


def _fit_line(screen, text, y, color, scale=2):
    """Draw centered text, cut down to fit inside the round screen."""
    mid = y + (7 * scale) // 2
    r2 = 225 * 225 - (mid - 233) * (mid - 233)
    half = int(r2 ** 0.5) - 10 if r2 > 0 else 40
    width = half * 2
    max_chars = max(4, int((width + scale) // (6 * scale)))
    text = _clean(text, max_chars)
    while len(text) > 4 and screen.text_width(text, scale) > width:
        text = text[:-3] + ".." if not text.endswith("..") else text[:-2]
    screen.center_text(text, y, color, scale)


def _iso_date(text):
    """Turn '2026-12-24T16:14:00.479Z' into '2026-12-24 16:14 UTC'."""
    s = str(text or "")
    if len(s) >= 16 and "T" in s:
        return s[0:10] + " " + s[11:16] + " UTC"
    return s


def _iso_time(text):
    s = str(text or "")
    if len(s) >= 16 and "T" in s:
        return s[11:16] + " UTC"
    return "--"


def _status_name(status):
    key = str(status or "").lower().strip()
    if key in STATUS_NAMES:
        return STATUS_NAMES[key]
    if not key:
        return "NO STATUS"
    return _clean(key, 22)


def _stop_text(section, limit=24):
    if not isinstance(section, dict):
        return "--"
    city = section.get("city") or section.get("region") or ""
    country = section.get("country") or ""
    if city and country and str(city).lower() != str(country).lower():
        return _clean(str(city) + ", " + str(country), limit)
    if city:
        return _clean(city, limit)
    if country:
        return _clean(country, limit)
    return "--"


def _countdown_text(year, month, day):
    if month == 12 and day == 25:
        return "MERRY CHRISTMAS!"
    if month == 12 and day > 25:
        return "SEE YOU NEXT YEAR"
    days = _days_until_christmas(year, month, day)
    if days == 1:
        return "1 DAY TO CHRISTMAS"
    return "%d DAYS TO CHRISTMAS" % days


def _days_until_christmas(year, month, day):
    if month == 12:
        return 25 - day
    month_len = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
    leap = (year % 4 == 0 and (year % 100 != 0 or year % 400 == 0))
    cur_len = month_len[month - 1]
    if month == 2 and leap:
        cur_len = 29
    total = cur_len - day
    for m in range(month + 1, 12):
        d = month_len[m - 1]
        if m == 2 and leap:
            d = 29
        total += d
    return total + 25


def current_countdown():
    try:
        t = time.localtime()
        return _countdown_text(t[0], t[1], t[2])
    except Exception as e:
        print("[christmas] time read failed:", e)
        return "SEASON'S GREETINGS"


# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------
def _to_float(value, default=None):
    try:
        return float(value)
    except Exception:
        return default


def parse_tracker(data):
    """Turn the tracker JSON into one simple info dict, or None."""
    if not isinstance(data, dict):
        return None
    status = _status_name(data.get("status"))
    loc = data.get("location")
    info = {
        "status": status,
        "timestamp": _iso_date(data.get("timestamp")),
        "lat": None,
        "lng": None,
        "heading": None,
        "progress": None,
        "duration_hours": None,
        "journey_start": "",
        "journey_end": "",
        "presents": None,
        "current": None,
        "next": None,
        "last": None,
        "route_stop": None,
        "total_stops": None,
        "cursor": None,
        "visited": [],
        "source": "NORAD",
    }
    if isinstance(loc, dict):
        info["lat"] = _to_float(loc.get("lat"))
        info["lng"] = _to_float(loc.get("lng"))
        info["heading"] = loc.get("heading")
    journey = data.get("journey")
    if isinstance(journey, dict):
        info["progress"] = _to_float(journey.get("progress"))
        info["duration_hours"] = _to_float(journey.get("durationHours"))
        info["journey_start"] = _iso_time(journey.get("start"))
        info["journey_end"] = _iso_time(journey.get("end"))
    if data.get("presentsDelivered") is not None:
        info["presents"] = data.get("presentsDelivered")
    for key in ("current", "next", "lastVisited"):
        sec = data.get(key)
        if not isinstance(sec, dict):
            continue
        item = {
            "route_index": sec.get("routeIndex"),
            "city": _clean(sec.get("city") or "", 20),
            "country": _clean(sec.get("country") or "", 20),
            "region": _clean(sec.get("region") or "", 20),
            "code": _clean(sec.get("countryCode") or "", 4),
            "arrival": _iso_time(sec.get("arrival")),
            "lat": None,
            "lng": None,
        }
        sloc = sec.get("location")
        if isinstance(sloc, dict):
            item["lat"] = _to_float(sloc.get("lat"))
            item["lng"] = _to_float(sloc.get("lng"))
        target = "current" if key == "current" else (
            "next" if key == "next" else "last")
        info[target] = item
    route = data.get("route")
    if isinstance(route, dict):
        info["route_stop"] = route.get("stop")
        info["total_stops"] = route.get("totalStops")
        info["cursor"] = route.get("cursor")
    visited = data.get("visitedSince")
    if isinstance(visited, list):
        for sec in visited:
            if isinstance(sec, dict):
                name = sec.get("city") or sec.get("country") or ""
                if name:
                    info["visited"].append(_clean(name, 16))
    # Fill a missing map position from the current stop.
    if (info["lat"] is None or info["lng"] is None) and \
            info["current"] is not None:
        if info["lat"] is None:
            info["lat"] = info["current"]["lat"]
        if info["lng"] is None:
            info["lng"] = info["current"]["lng"]
    if info["lat"] is None:
        return None
    if info["progress"] is None and info["current"] is not None:
        if info["total_stops"] and info["current"]["route_index"] is not None:
            try:
                info["progress"] = (float(info["current"]["route_index"]) /
                                    float(info["total_stops"]))
            except Exception:
                pass
    return info


def parse_fallback(data):
    """Parse the simple location-only reply into the same info dict."""
    if not isinstance(data, dict):
        return None
    if str(data.get("status") or "").upper() != "OK":
        return None
    loc = str(data.get("location") or "")
    parts = loc.split(",")
    if len(parts) < 2:
        return None
    lat = _to_float(parts[0])
    lng = _to_float(parts[1])
    if lat is None or lng is None:
        return None
    now = _to_float(data.get("now"))
    takeoff = _to_float(data.get("takeoff"))
    duration = _to_float(data.get("duration"))
    progress = None
    if now is not None and takeoff is not None and duration:
        progress = (now - takeoff) / duration
        if progress < 0:
            progress = 0.0
        if progress > 1:
            progress = 1.0
    return {
        "status": "EN ROUTE" if progress is not None and progress > 0 else
                  "AT THE NORTH POLE",
        "timestamp": "",
        "lat": lat,
        "lng": lng,
        "heading": None,
        "progress": progress,
        "duration_hours": None,
        "journey_start": "",
        "journey_end": "",
        "presents": None,
        "current": None,
        "next": None,
        "last": None,
        "route_stop": None,
        "total_stops": None,
        "cursor": None,
        "visited": [],
        "source": "SANTA API",
    }


def fetch_info(wifi):
    """Get the latest Santa data. Returns (info, error)."""
    if not wifi.is_connected():
        wifi.connect()
    if not wifi.is_connected():
        return None, "NO WIFI CONNECTION"
    data = hw.get_json(API_URL, timeout=12)
    info = parse_tracker(data)
    if info is not None:
        print("[christmas] tracker:", info["status"], info["lat"], info["lng"])
        return info, None
    # Fallback: simple location endpoint.
    data = hw.get_json(FALLBACK_URL, timeout=12)
    info = parse_fallback(data)
    if info is not None:
        print("[christmas] fallback:", info["lat"], info["lng"])
        return info, None
    return None, "NO SANTA DATA"


# ---------------------------------------------------------------------------
# Drawing
# ---------------------------------------------------------------------------
def _map_point(lat, lng):
    x = (float(lng) + 180.0) / 360.0 * MAP_PX_W
    y = (MAP_LAT_TOP - float(lat)) / (MAP_LAT_TOP - MAP_LAT_BOT) * MAP_PX_H
    if x < 2:
        x = 2
    if x > MAP_PX_W - 6:
        x = MAP_PX_W - 6
    if y < 0:
        y = 0
    if y > MAP_PX_H - 6:
        y = MAP_PX_H - 6
    return MAP_X + int(x), MAP_Y + int(y)


def draw_world_map(screen, info, highlight=True):
    """Draw the land bitmap and mark Santa's location."""
    screen.rect(MAP_X - 2, MAP_Y - 2, MAP_PX_W + 4, MAP_PX_H + 4, BORDER, 2)
    for r in range(MAP_H):
        row = MAP_ROWS[r]
        c = 0
        while c < MAP_W:
            if row[c] != "#":
                c += 1
                continue
            start = c
            while c < MAP_W and row[c] == "#":
                c += 1
            screen.fill_rect(MAP_X + start * MAP_CELL,
                             MAP_Y + r * MAP_CELL,
                             (c - start) * MAP_CELL, MAP_CELL, LAND)
    if info is None or info.get("lat") is None or info.get("lng") is None:
        return
    mx, my = _map_point(info["lat"], info["lng"])
    if highlight:
        screen.circle(mx + 2, my + 2, 8, WARN, filled=True)
        screen.fill_rect(mx - 2, my - 2, 8, 8, WHITE)
    else:
        screen.fill_rect(mx - 2, my - 2, 8, 8, MARK)


def _bar(screen, x, y, w, h, percent):
    if percent is None:
        percent = 0.0
    try:
        percent = float(percent)
    except Exception:
        percent = 0.0
    if percent < 0:
        percent = 0.0
    if percent > 1:
        percent = 1.0
    screen.rect(x, y, w, h, BORDER, 2)
    fill_w = int((w - 4) * percent)
    if fill_w >= 4:
        screen.fill_rect(x + 2, y + 2, fill_w - (fill_w % 2), h - 4, BAR_FILL)


def draw_map_page(screen, info):
    screen.clear(BG)
    screen.center_text("NORAD SANTA", 34, ACCENT, 3)
    if info is None:
        _fit_line(screen, "WAITING FOR DATA", 64, MUTED)
        draw_world_map(screen, None)
        _fit_line(screen, current_countdown(), 226, TEXT)
        _fit_line(screen, "TAP: RETRY", 344, MUTED)
        _fit_line(screen, "HOLD BOOT: EXIT", 370, MUTED)
        screen.show()
        return

    status = info["status"]
    stamp = info["timestamp"]
    clock = stamp[11:16] + " UTC" if len(stamp) >= 16 else ""
    head = status if not clock else (status + "  " + clock)
    _fit_line(screen, head, 62, MUTED)
    draw_world_map(screen, info)

    cur = info.get("current")
    nxt = info.get("next")
    if cur is not None:
        _fit_line(screen, "AT " + _stop_text(cur, 20), 222, TEXT)
    else:
        _fit_line(screen, "LAT %s  LNG %s" % (
            _num(info.get("lat")), _num(info.get("lng"))), 222, TEXT)
    if nxt is not None:
        _fit_line(screen, "NEXT " + _stop_text(nxt, 19), 246, MUTED)
    else:
        _fit_line(screen, info["source"], 246, MUTED)

    presents = info.get("presents")
    if presents is not None:
        _fit_line(screen, "PRESENTS " + _comma(presents), 272, ACCENT)
    prog = info.get("progress")
    pct = "%d%%" % int((prog or 0) * 100 + 0.5) if prog is not None else "--"
    stop = info.get("route_stop")
    total = info.get("total_stops")
    if stop is not None and total is not None:
        _fit_line(screen, "JOURNEY %s  STOP %s/%s" % (
            pct, stop, total), 296, MUTED)
    else:
        _fit_line(screen, "JOURNEY " + pct, 296, MUTED)
    _bar(screen, MAP_X, 320, MAP_PX_W, 14, prog)

    _fit_line(screen, "TAP: INFO   BOOT: REFRESH", 346, MUTED)
    _fit_line(screen, "HOLD BOOT: EXIT", 370, MUTED)
    screen.show()


def draw_santa_page(screen, info):
    screen.clear(BG)
    screen.center_text("SANTA INFO", 34, ACCENT, 3)
    y = 62
    step = 23
    if info is None:
        _fit_line(screen, "NO DATA YET", y, WARN)
        y += step
        _fit_line(screen, "TAP TO RETRY", y, MUTED)
        _fit_line(screen, "HOLD BOOT: EXIT", 376, MUTED)
        screen.show()
        return

    _fit_line(screen, "STATUS: " + info["status"], y, TEXT)
    y += step
    if info.get("timestamp"):
        _fit_line(screen, "TIME: " + info["timestamp"], y, MUTED)
        y += step
    lat = info.get("lat")
    lng = info.get("lng")
    line = "LAT %s  LNG %s" % (_num(lat), _num(lng))
    if lat is not None and lng is not None:
        ns = "N" if lat >= 0 else "S"
        ew = "E" if lng >= 0 else "W"
        line = "POS %s%s  %s%s" % (_num(abs(lat)), ns, _num(abs(lng)), ew)
    _fit_line(screen, line, y, TEXT)
    y += step
    heading = info.get("heading")
    prog = info.get("progress")
    pct = "%d%%" % int(prog * 100 + 0.5) if prog is not None else "--"
    if heading is not None:
        _fit_line(screen, "HEADING %s  PROGRESS %s" % (
            _clean(heading, 5), pct), y, MUTED)
    else:
        _fit_line(screen, "PROGRESS " + pct, y, MUTED)
    y += step
    hours = info.get("duration_hours")
    if hours is not None:
        _fit_line(screen, "JOURNEY %s  TIME %s" % (
            pct, _num(hours, 0) + "H"), y, MUTED)
        y += step
    if info.get("journey_start") or info.get("journey_end"):
        _fit_line(screen, "START %s  END %s" % (
            info.get("journey_start") or "--",
            info.get("journey_end") or "--"), y, MUTED)
        y += step
    presents = info.get("presents")
    _fit_line(screen, "PRESENTS: " + (
        _comma(presents) if presents is not None else "--"), y, ACCENT)
    y += step
    cur = info.get("current")
    if cur is not None:
        _fit_line(screen, "NOW: " + _stop_text(cur, 20), y, TEXT)
        y += step
        reg = cur.get("region") or cur.get("country") or ""
        code = cur.get("code") or ""
        _fit_line(screen, "REGION: %s (%s)" % (reg or "--", code or "--"),
                  y, MUTED)
        y += step
        _fit_line(screen, "ARRIVED %s" % cur.get("arrival", "--"), y, MUTED)
        y += step
        _fit_line(screen, "STOP #%s" % (
            cur.get("route_index") if cur.get("route_index") is not None
            else "--"), y, MUTED)
        y += step
    _fit_line(screen, "SOURCE: " + info["source"], y, MUTED)

    _fit_line(screen, "TAP: ROUTE  BOOT: REFRESH", 344, MUTED)
    _fit_line(screen, "HOLD BOOT: EXIT", 370, MUTED)
    screen.show()


def draw_route_page(screen, info):
    screen.clear(BG)
    screen.center_text("SANTA ROUTE", 34, ACCENT, 3)
    y = 62
    step = 23
    if info is None:
        _fit_line(screen, "NO DATA YET", y, WARN)
        _fit_line(screen, "HOLD BOOT: EXIT", 376, MUTED)
        screen.show()
        return

    cur = info.get("current")
    nxt = info.get("next")
    last = info.get("last")
    if cur is not None:
        _fit_line(screen, "CURRENT:", y, MUTED)
        y += step
        _fit_line(screen, _stop_text(cur, 22), y, TEXT)
        y += step
        if cur.get("lat") is not None and cur.get("lng") is not None:
            _fit_line(screen, "POS %s  %s" % (
                _num(cur["lat"]), _num(cur["lng"])), y, MUTED)
            y += step
        _fit_line(screen, "ARRIVE %s" % cur.get("arrival", "--"), y, MUTED)
        y += step
    if nxt is not None:
        _fit_line(screen, "NEXT: " + _stop_text(nxt, 20), y, ACCENT)
        y += step
        _fit_line(screen, "ARRIVE %s" % nxt.get("arrival", "--"), y, MUTED)
        y += step
        if nxt.get("lat") is not None and nxt.get("lng") is not None:
            _fit_line(screen, "POS %s  %s" % (
                _num(nxt["lat"]), _num(nxt["lng"])), y, MUTED)
            y += step
    if last is not None:
        _fit_line(screen, "LAST VISITED: " + _stop_text(last, 17), y, MUTED)
        y += step
    stop = info.get("route_stop")
    total = info.get("total_stops")
    cursor = info.get("cursor")
    _fit_line(screen, "ROUTE STOP %s/%s  CURSOR %s" % (
        stop if stop is not None else "--",
        total if total is not None else "--",
        cursor if cursor is not None else "--"), y, MUTED)
    y += step
    visited = info.get("visited") or []
    _fit_line(screen, "VISITED SINCE: %d" % len(visited), y, MUTED)
    y += step
    if visited:
        _fit_line(screen, " ".join(visited[:3]), y, TEXT)
        y += step
    presents = info.get("presents")
    if presents is not None:
        _fit_line(screen, "DELIVERED: " + _comma(presents), y, ACCENT)
    _fit_line(screen, "TAP: MAP  BOOT: REFRESH", 344, MUTED)
    _fit_line(screen, "HOLD BOOT: EXIT", 370, MUTED)
    screen.show()


def draw_screen(screen, info, page, error):
    if info is None:
        screen.clear(BG)
        screen.center_text("NORAD SANTA", 34, ACCENT, 3)
        _fit_line(screen, "NO SANTA DATA", 70, WARN)
        if error:
            _fit_line(screen, error, 96, TEXT)
        draw_world_map(screen, None)
        _fit_line(screen, current_countdown(), 226, ACCENT)
        _fit_line(screen, "TAP: RETRY", 344, MUTED)
        _fit_line(screen, "HOLD BOOT: EXIT", 370, MUTED)
        screen.show()
        return
    if page == 0:
        draw_map_page(screen, info)
    elif page == 1:
        draw_santa_page(screen, info)
    else:
        draw_route_page(screen, info)


# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------
def main():
    screen = hw.Screen(auto_refresh=False)
    touch = hw.TouchPad()
    boot = hw.Button()
    wifi = hw.WiFi()

    info = None
    error = ""
    page = 0
    dirty = True
    refresh_now = True
    last_fetch = None
    prev_touch = None
    touch_down = None
    touch_moved = False
    boot_down = None

    screen.clear(BG)
    screen.center_text("NORAD SANTA", 170, ACCENT, 3)
    screen.center_text("CONNECTING...", 230, MUTED, 2)
    screen.show()

    while True:
        now = time.ticks_ms()

        # Touch: down then up with little movement means a tap.
        p = touch.read()
        if p is not None:
            if prev_touch is None:
                touch_down = p
                touch_moved = False
            elif touch_down is not None:
                dx = p[0] - touch_down[0]
                dy = p[1] - touch_down[1]
                if dx * dx + dy * dy > 900:
                    touch_moved = True
            prev_touch = p
        elif prev_touch is not None:
            if touch_down is not None and not touch_moved:
                if info is None:
                    refresh_now = True
                else:
                    page = (page + 1) % 3
                    dirty = True
            prev_touch = None
            touch_down = None

        # BOOT: short press refreshes, long hold exits.
        if boot.pressed():
            if boot_down is None:
                boot_down = now
            elif time.ticks_diff(now, boot_down) >= 1200:
                print("[christmas] exiting to app list")
                return
        else:
            if boot_down is not None:
                held = time.ticks_diff(now, boot_down)
                boot_down = None
                if held >= 40:
                    refresh_now = True

        if last_fetch is not None:
            interval = 45000 if info is not None else 15000
            if time.ticks_diff(now, last_fetch) >= interval:
                refresh_now = True

        if refresh_now:
            refresh_now = False
            if info is not None:
                # Show old data while the new data loads.
                pass
            error = ""
            new_info, err = fetch_info(wifi)
            if new_info is not None:
                info = new_info
                error = ""
            else:
                error = err or "NO SANTA DATA"
                # Keep the last good data when a refresh fails.
            last_fetch = time.ticks_ms()
            dirty = True

        if dirty:
            draw_screen(screen, info, page, error)
            dirty = False

        time.sleep_ms(40)


if __name__ == "__main__":
    main()
