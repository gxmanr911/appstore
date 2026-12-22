"""Watch app for esp-OS.

Shows time, date and current weather on one screen. It redraws only when the
minute changes or after a weather refresh.

Controls:
  Tap screen  - refresh weather now
  Hold BOOT   - exit back to the app list

Settings live in settings.json in this app folder:
  city, latitude, longitude, units ("C" or "F"), refresh_minutes
"""

import sys
import time

_here = __file__.replace("\\", "/")
_app_dir = _here[: _here.rfind("/")] if "/" in _here else "."

import hardware as hw  # noqa: E402

hw.SETTINGS_PATH = (_app_dir + "/settings.json") if _app_dir else "settings.json"

DEFAULTS = {
    "city": "New Iberia",
    "latitude": 30.0035,
    "longitude": -91.8187,
    "units": "F",
    "refresh_minutes": 15,
}

BG = (0, 0, 0)
TEXT = (51, 255, 102)
MUTED = (31, 170, 68)
ACCENT = (0, 255, 102)
WARN = (255, 80, 110)

DAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN",
          "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")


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


def _condition(code):
    try:
        code = int(code)
    except Exception:
        code = 0
    if code == 0:
        return "CLEAR"
    if code == 1:
        return "MOSTLY CLEAR"
    if code == 2:
        return "PARTLY CLOUDY"
    if code == 3:
        return "OVERCAST"
    if code in (45, 48):
        return "FOG"
    if code in (51, 53, 55, 56, 57):
        return "DRIZZLE"
    if code in (61, 63, 65, 66, 67, 80, 81, 82):
        return "RAIN"
    if code in (71, 73, 75, 77, 85, 86):
        return "SNOW"
    if code in (95, 96, 99):
        return "STORM"
    return "WEATHER"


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
            return None
        settings["city"], lat, lon = geo
        settings["latitude"] = lat
        settings["longitude"] = lon
        hw.save_settings(settings)
    try:
        lat_text = "%.4f" % float(lat)
        lon_text = "%.4f" % float(lon)
    except Exception:
        return None
    url = ("http://api.open-meteo.com/v1/forecast?latitude=" + lat_text +
           "&longitude=" + lon_text +
           "&current=temperature_2m,weather_code,is_day" +
           "&timezone=auto")
    if units == "F":
        url += "&temperature_unit=fahrenheit"
    else:
        url += "&temperature_unit=celsius"
    data = hw.get_json(url, timeout=15)
    if not isinstance(data, dict) or "current" not in data:
        return None
    return data


def _weather_text(data, units):
    if not data:
        return None, "NO WEATHER"
    cur = data.get("current") or {}
    try:
        temp = float(cur.get("temperature_2m"))
        temp_text = "%d%s%s" % (int(temp + 0.5) if temp >= 0 else int(temp - 0.5),
                                chr(176), units)
    except Exception:
        temp_text = "--" + chr(176) + units
    cond = _condition(cur.get("weather_code", 0))
    return temp_text, cond


def draw_watch(screen, temp_text, cond, updated):
    t = time.localtime()
    date_text = "%s %02d %s %d" % (
        DAYS[(t[6] if len(t) > 6 else 0) % 7],
        t[2], MONTHS[(t[1] - 1) % 12], t[0])
    screen.clear(BG)
    screen.center_text("WATCH", 24, MUTED, 2)
    screen.center_text("%02d:%02d" % (t[3], t[4]), 82, ACCENT, 8)
    screen.center_text(date_text, 178, TEXT, 3)
    if temp_text:
        screen.center_text(temp_text, 236, ACCENT, 5)
        screen.center_text(_clip(screen, cond, 300), 284, TEXT, 2)
    else:
        screen.center_text("NO WEATHER", 248, MUTED, 3)
    if updated:
        screen.center_text(_clip(screen, updated, 280), 324, MUTED, 2)
    screen.center_text("TAP: REFRESH  HOLD: EXIT", 396, MUTED, 2)
    screen.show()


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
    try:
        wifi = hw.WiFi()
    except Exception:
        wifi = None
    clock = hw.Time(0)

    data = None
    updated = ""
    refresh_now = True
    last_fetch = None
    last_minute = -1
    dirty = True
    prev_touch = None
    touch_down = None
    touch_moved = False
    boot_down = None

    while True:
        now = time.ticks_ms()
        t = time.localtime()
        minute = t[3] * 60 + t[4]
        if minute != last_minute:
            last_minute = minute
            dirty = True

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

        if boot.pressed():
            if boot_down is None:
                boot_down = now
            elif time.ticks_diff(now, boot_down) >= 1200:
                print("[watch] exiting")
                return
        else:
            boot_down = None

        if last_fetch is not None:
            if time.ticks_diff(now, last_fetch) >= refresh_minutes * 60000:
                refresh_now = True

        if refresh_now:
            refresh_now = False
            if wifi is not None:
                try:
                    if not wifi.is_connected():
                        wifi.connect()
                except Exception as e:
                    print("[watch] wifi error:", e)
            data = fetch_weather(settings, units)
            if data is not None:
                if not clock.is_synced():
                    try:
                        offset = float(data.get("utc_offset_seconds", 0)) / 3600.0
                        clock.sync(tz_offset_hours=offset, timeout_s=4)
                    except Exception:
                        pass
                if clock.is_synced():
                    updated = "UPDATED " + clock.format("%H:%M")
                else:
                    raw_time = str((data.get("current") or {}).get("time", ""))
                    updated = ("UPDATED " + raw_time[11:16]
                               if len(raw_time) >= 16 else "UPDATED")
            else:
                updated = "NO WIFI / NO DATA"
            last_fetch = time.ticks_ms()
            dirty = True

        if dirty:
            temp_text, cond = _weather_text(data, units)
            draw_watch(screen, temp_text, cond, updated)
            dirty = False

        time.sleep_ms(100)


if __name__ == "__main__":
    main()
