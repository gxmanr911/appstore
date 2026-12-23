"""Weather app for esp-OS.

Shows current weather and a 3-day forecast on the round AMOLED screen.
Data comes from the free Open-Meteo service. No API key is needed.

Controls:
  Tap screen  - refresh weather now
  BOOT button - switch between Celsius (C) and Fahrenheit (F)
  Hold BOOT   - exit back to the app list

Settings live in settings.json in this app folder:
  city, latitude, longitude, units ("C" or "F"), refresh_minutes
"""

import sys
import time

_here = __file__.replace("\\", "/")
_app_dir = _here[: _here.rfind("/")] if "/" in _here else "."

import hardware as hw  # noqa: E402

# Use this app's settings.json, not the example app's file.
hw.SETTINGS_PATH = (_app_dir + "/settings.json") if _app_dir else "settings.json"


DEFAULTS = {
    "city": "London",
    "latitude": 51.5074,
    "longitude": -0.1278,
    "units": "C",
    "refresh_minutes": 15,
}

_PAL = hw.palette()
BG = _PAL["bg"]
TEXT = _PAL["text"]
MUTED = _PAL["muted"]
ACCENT = _PAL["accent"]
LINE = _PAL["border"]
WARN = _PAL["danger"]
SUN = hw.mix(_PAL["accent"], _PAL["white"], 0.35)
MOON = _PAL["white"]
CLOUD = hw.mix(_PAL["muted"], _PAL["white"], 0.45)
RAIN = hw.mix(_PAL["accent"], _PAL["white"], 0.60)
SNOW = _PAL["white"]
BOLT = hw.mix(_PAL["accent"], _PAL["white"], 0.80)


def _num(value):
    if value is None:
        return "--"
    try:
        v = float(value)
    except Exception:
        return str(value)
    if v >= 0:
        return "%d" % int(v + 0.5)
    return "%d" % int(v - 0.5)


def _text_short(text, limit):
    text = str(text)
    if len(text) <= limit:
        return text
    if limit <= 2:
        return text[:limit]
    return text[:limit - 2] + ".."


def _condition(code):
    try:
        code = int(code)
    except Exception:
        code = 0
    if code == 0:
        return "Clear sky", "sun"
    if code == 1:
        return "Mainly clear", "sun"
    if code == 2:
        return "Partly cloudy", "partly"
    if code == 3:
        return "Overcast", "cloud"
    if code in (45, 48):
        return "Fog", "fog"
    if code in (51, 53, 55, 56, 57):
        return "Drizzle", "drizzle"
    if code in (61, 63, 65, 66, 67):
        return "Rain", "rain"
    if code in (80, 81, 82):
        return "Rain showers", "rain"
    if code in (71, 73, 75, 77):
        return "Snow", "snow"
    if code in (85, 86):
        return "Snow showers", "snow"
    if code in (95, 96, 99):
        return "Thunderstorm", "storm"
    return "Unknown", "cloud"


def _day_label(date_text, index):
    if index == 0:
        return "TODAY"
    if index == 1:
        return "TOMORROW"
    text = str(date_text)
    if len(text) >= 10:
        return text[5:7] + "/" + text[8:10]
    return "DAY %d" % (index + 1)


def _draw_cloud(screen, cx, cy, size, c):
    s = int(size)
    r = max(2, s * 2 // 5)
    screen.circle(cx - s // 3, cy, r, c, filled=True)
    screen.circle(cx, cy - r // 2, max(2, s // 2), c, filled=True)
    screen.circle(cx + s // 3, cy, r, c, filled=True)
    screen.rounded_rect(cx - s, cy, 2 * s, max(4, s // 2),
                        max(2, s // 8), c)


def _draw_icon(screen, kind, cx, cy, size, is_day=True):
    s = int(size)
    cx = int(cx)
    cy = int(cy)
    if kind == "sun":
        screen.circle(cx, cy, max(2, s * 2 // 5), SUN, filled=True)
        try:
            import math
        except Exception:
            return
        for i in range(8):
            a = i * 3.14159265 / 4.0
            x0 = cx + int(math.cos(a) * s * 0.65)
            y0 = cy + int(math.sin(a) * s * 0.65)
            x1 = cx + int(math.cos(a) * s)
            y1 = cy + int(math.sin(a) * s)
            screen.line(x0, y0, x1, y1, SUN, 2)
    elif kind == "moon":
        screen.circle(cx, cy, max(3, s * 3 // 5), MOON, filled=True)
        screen.circle(cx + max(2, s // 4), cy - max(1, s // 6),
                      max(3, s * 3 // 5), BG, filled=True)
    elif kind == "partly":
        screen.circle(cx + s // 3, cy - s // 3, max(2, s // 4),
                      SUN if is_day else MOON, filled=True)
        _draw_cloud(screen, cx, cy, s, CLOUD)
    elif kind == "fog":
        for i in range(3):
            yy = cy - s // 3 + i * max(2, s // 3)
            screen.line(cx - s, yy, cx + s, yy, CLOUD, 2)
    elif kind == "drizzle" or kind == "rain":
        _draw_cloud(screen, cx, cy - s // 4, s, CLOUD)
        count = 2 if kind == "drizzle" else 3
        for i in range(count):
            rx = cx - s // 2 + i * max(3, s // 2)
            ry = cy + s // 3
            screen.line(rx, ry, rx - s // 4, ry + max(3, s // 2),
                        RAIN, 2)
    elif kind == "snow":
        _draw_cloud(screen, cx, cy - s // 4, s, CLOUD)
        for i in range(3):
            rx = cx - s // 2 + i * max(3, s // 2)
            ry = cy + s // 3 + (i % 2) * max(2, s // 5)
            screen.circle(rx, ry, max(1, s // 8), SNOW, filled=True)
    elif kind == "storm":
        _draw_cloud(screen, cx, cy - s // 4, s, CLOUD)
        x0 = cx
        y0 = cy + s // 4
        screen.line(x0, y0, x0 - s // 4, y0 + s // 2, BOLT, 3)
        screen.line(x0 - s // 4, y0 + s // 2, x0 + s // 6, y0 + s // 2,
                    BOLT, 3)
        screen.line(x0 + s // 6, y0 + s // 2, x0 - s // 6, y0 + s,
                    BOLT, 3)
    else:
        _draw_cloud(screen, cx, cy, s, CLOUD)


def draw_loading(screen, message):
    screen.clear(BG)
    screen.center_text("WEATHER", 170, ACCENT, 4)
    screen.center_text(_text_short(message, 24), 240, MUTED, 2)
    screen.show()


def draw_error(screen, message):
    screen.clear(BG)
    screen.center_text("WEATHER", 110, ACCENT, 4)
    screen.center_text("NO DATA", 170, WARN, 3)
    screen.multiline(_text_short(message, 80), 80, 215, TEXT,
                     max_width=306, scale=2, align="center")
    screen.center_text("TAP TO RETRY", 300, MUTED, 2)
    screen.center_text("HOLD BOOT: EXIT", 390, MUTED, 2)
    screen.show()


def draw_weather(screen, data, settings, units, updated):
    cur = data.get("current") or {}
    daily = data.get("daily") or {}
    unit_char = "C" if units == "C" else "F"
    wind_unit = "km/h" if units == "C" else "mph"

    code = cur.get("weather_code", 0)
    cond, icon = _condition(code)
    is_day = cur.get("is_day", 1)
    if not is_day and icon == "sun":
        icon = "moon"

    city = _text_short(settings.get("city", "WEATHER"), 14)
    screen.clear(BG)
    screen.center_text(city, 42, ACCENT, 3)
    _draw_icon(screen, icon, 118, 114, 30, is_day)

    temp_text = _num(cur.get("temperature_2m")) + chr(176) + unit_char
    screen.center_text(temp_text, 86, TEXT, 8, cx=270)
    screen.center_text(_text_short(cond, 18), 152, ACCENT, 3)

    line1 = "FEELS %s%s%s  HUM %s%%" % (
        _num(cur.get("apparent_temperature")), chr(176), unit_char,
        _num(cur.get("relative_humidity_2m")))
    screen.center_text(line1, 184, MUTED, 2)

    highs = daily.get("temperature_2m_max") or []
    lows = daily.get("temperature_2m_min") or []
    hi = highs[0] if len(highs) > 0 else None
    lo = lows[0] if len(lows) > 0 else None
    line2 = "WIND %s %s  HI %s  LO %s" % (
        _num(cur.get("wind_speed_10m")), wind_unit, _num(hi), _num(lo))
    screen.center_text(line2, 204, MUTED, 2)

    screen.fill_rect(58, 232, 350, 2, LINE)

    times = daily.get("time") or []
    codes = daily.get("weather_code") or []
    for i in range(3):
        if i >= len(times):
            break
        ry = 240 + i * 36
        screen.rect(58, ry, 350, 32, LINE, 2)
        dcode = codes[i] if i < len(codes) else 0
        dcond, dicon = _condition(dcode)
        _draw_icon(screen, dicon, 88, ry + 15, 11, True)
        day = _day_label(times[i], i)
        screen.text(day, 106, ry + 9, MUTED, None, 2)
        screen.text(_text_short(dcond, 9), 206, ry + 9, TEXT, None, 2)
        dhi = highs[i] if i < len(highs) else None
        dlo = lows[i] if i < len(lows) else None
        screen.text_right("%s/%s" % (_num(dhi), _num(dlo)),
                          394, ry + 9, TEXT, None, 2)

    status = ("UPDATED " + updated) if updated else "OFFLINE DATA"
    screen.center_text(_text_short(status, 22), 354, MUTED, 2)
    screen.center_text("TAP: REFRESH   BOOT: C/F", 390, MUTED, 2)
    screen.center_text("HOLD BOOT: EXIT", 410, MUTED, 2)
    screen.show()


def _geocode(city):
    query = str(city).replace(" ", "+")
    url = ("http://geocoding-api.open-meteo.com/v1/search?name=" + query +
           "&count=1&language=en&format=json")
    data = hw.get_json(url, timeout=10)
    if not isinstance(data, dict):
        return None
    results = data.get("results") or []
    if not results:
        return None
    first = results[0]
    return (first.get("name", city), first.get("latitude"),
            first.get("longitude"))


def fetch_weather(settings, units):
    lat = settings.get("latitude")
    lon = settings.get("longitude")
    if lat is None or lon is None or lat == "" or lon == "":
        geo = _geocode(settings.get("city", ""))
        if geo is None:
            return None, "Cannot find city"
        settings["city"], lat, lon = geo
        settings["latitude"] = lat
        settings["longitude"] = lon
        hw.save_settings(settings)
    try:
        lat_text = "%.4f" % float(lat)
        lon_text = "%.4f" % float(lon)
    except Exception:
        return None, "Bad coordinates in settings.json"

    url = ("http://api.open-meteo.com/v1/forecast?latitude=" + lat_text +
           "&longitude=" + lon_text +
           "&current=temperature_2m,apparent_temperature," +
           "relative_humidity_2m,weather_code,wind_speed_10m,is_day" +
           "&daily=weather_code,temperature_2m_max,temperature_2m_min" +
           "&forecast_days=3&timezone=auto")
    if units == "F":
        url += "&temperature_unit=fahrenheit&wind_speed_unit=mph"
    else:
        url += "&temperature_unit=celsius&wind_speed_unit=kmh"

    data = hw.get_json(url, timeout=15)
    if not isinstance(data, dict) or "current" not in data:
        return None, "Weather request failed"
    return data, None


def _refresh(screen, wifi, clock, settings, units, show_loading):
    if show_loading:
        draw_loading(screen, "CONNECTING...")
    if not wifi.is_connected():
        wifi.connect()
    if not wifi.is_connected():
        return None, "No WiFi connection", ""
    if show_loading:
        draw_loading(screen, "UPDATING...")
    data, error = fetch_weather(settings, units)
    if data is None:
        return None, error or "Weather request failed", ""
    if not clock.is_synced():
        try:
            offset = float(data.get("utc_offset_seconds", 0)) / 3600.0
            clock.sync(tz_offset_hours=offset, timeout_s=4)
        except Exception:
            pass
    if clock.is_synced():
        updated = clock.format("%H:%M")
    else:
        raw_time = str((data.get("current") or {}).get("time", ""))
        updated = raw_time[11:16] if len(raw_time) >= 16 else ""
    print("[weather] updated:", settings.get("city"), units, updated)
    return data, None, updated


def main():
    settings = hw.load_settings(DEFAULTS)
    units = str(settings.get("units", "C")).upper()
    if units not in ("C", "F"):
        units = "C"
    try:
        refresh_minutes = max(1, int(settings.get("refresh_minutes", 15)))
    except Exception:
        refresh_minutes = 15

    screen = hw.Screen(auto_refresh=False)
    touch = hw.TouchPad()
    boot = hw.Button()
    wifi = hw.WiFi()
    clock = hw.Time(0)

    data = None
    error = None
    updated = ""
    dirty = True
    refresh_now = True
    last_fetch = None
    prev_touch = None
    touch_down = None
    touch_moved = False
    boot_down = None

    try:
        while True:
            now = time.ticks_ms()

            # Touch tap: down then up with little movement means refresh.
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
                    refresh_now = True
                prev_touch = None
                touch_down = None

            # BOOT: short press changes units; long press exits to the list.
            if boot.pressed():
                if boot_down is None:
                    boot_down = now
                elif time.ticks_diff(now, boot_down) >= 1200:
                    # Returning from main() lets the launcher show the app list.
                    print("[weather] exiting to app list")
                    return
            else:
                if boot_down is not None:
                    held = time.ticks_diff(now, boot_down)
                    boot_down = None
                    if held >= 40:
                        units = "F" if units == "C" else "C"
                        settings["units"] = units
                        hw.save_settings(settings)
                        data = None
                        error = None
                        refresh_now = True

            if last_fetch is not None:
                interval = 60000
                if data is not None:
                    interval = refresh_minutes * 60000
                if time.ticks_diff(now, last_fetch) >= interval:
                    refresh_now = True

            if refresh_now:
                refresh_now = False
                show_loading = data is None
                data, error, updated = _refresh(
                    screen, wifi, clock, settings, units, show_loading)
                last_fetch = time.ticks_ms()
                dirty = True

            if dirty:
                if data is not None:
                    draw_weather(screen, data, settings, units, updated)
                else:
                    draw_error(screen, error or "No weather data")
                dirty = False

            time.sleep_ms(40)
    except Exception as e:
        print("[weather] error:", e)
        try:
            sys.print_exception(e)
        except Exception:
            pass
        try:
            draw_error(screen, "Error: " + str(e))
        except Exception:
            pass
        # Let the user exit with a BOOT hold instead of freezing.
        try:
            hold_start = None
            while True:
                if boot.pressed():
                    if hold_start is None:
                        hold_start = time.ticks_ms()
                    elif time.ticks_diff(time.ticks_ms(), hold_start) >= 1200:
                        return
                else:
                    hold_start = None
                time.sleep_ms(30)
        except Exception:
            pass


if __name__ == "__main__":
    main()
