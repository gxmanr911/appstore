"""Watch app for esp-OS.

Shows time, date and current weather on one screen. It redraws only when the
minute changes or after a weather refresh.

The date and time come from an NTP server plus the local time offset from
Open-Meteo. This does not use the board RTC date, so the date stays correct.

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

_PAL = hw.palette()
BG = _PAL["bg"]
TEXT = _PAL["text"]
MUTED = _PAL["muted"]
ACCENT = _PAL["accent"]
WARN = _PAL["danger"]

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


def _days_from_civil(y, m, d):
    y -= 1 if m <= 2 else 0
    era = (y if y >= 0 else y - 399) // 400
    yoe = y - era * 400
    mp = m + (-3 if m > 2 else 9)
    doy = (153 * mp + 2) // 5 + d - 1
    doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    return era * 146097 + doe - 719468


def _civil_from_days(z):
    z += 719468
    era = (z if z >= 0 else z - 146096) // 146097
    doe = z - era * 146097
    yoe = (doe - doe // 1460 + doe // 36524 - doe // 146096) // 365
    y = yoe + era * 400
    doy = doe - (365 * yoe + yoe // 4 - yoe // 100)
    mp = (5 * doy + 2) // 153
    d = doy - (153 * mp + 2) // 5 + 1
    m = mp + (3 if mp < 10 else -9)
    y += 1 if m <= 2 else 0
    return y, m, d


def _parse_local_time(text):
    """Parse Open-Meteo local time 'YYYY-MM-DDTHH:MM' as local epoch seconds."""
    try:
        text = str(text)
        y = int(text[0:4])
        mo = int(text[5:7])
        d = int(text[8:10])
        hh = int(text[11:13])
        mm = int(text[14:16])
        return (_days_from_civil(y, mo, d) * 86400 +
                hh * 3600 + mm * 60)
    except Exception:
        return None


def _ntp_unix_seconds(timeout=4):
    """Read Unix time from an NTP server. Returns None on error."""
    sock = None
    try:
        import socket
        import struct
        addr = socket.getaddrinfo("pool.ntp.org", 123)[0][-1]
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(timeout)
        sock.sendto(b"\x1b" + b"\x00" * 47, addr)
        data, _addr = sock.recvfrom(48)
        if len(data) < 44:
            return None
        secs = struct.unpack(">I", data[40:44])[0]
        if secs < 2208988800:
            return None
        return secs - 2208988800
    except Exception as e:
        print("[watch] ntp failed:", e)
        return None
    finally:
        try:
            if sock is not None:
                sock.close()
        except Exception:
            pass


def _clock_parts(local_secs):
    secs = int(local_secs)
    days = secs // 86400
    rem = secs % 86400
    y, mo, d = _civil_from_days(days)
    weekday = (days + 3) % 7  # 1970-01-01 was Thursday (Mon = 0)
    hh = rem // 3600
    mm = (rem % 3600) // 60
    return y, mo, d, hh, mm, weekday


def _format_hm(local_secs):
    if local_secs is None:
        return "--:--"
    y, mo, d, hh, mm, weekday = _clock_parts(local_secs)
    return "%d:%02d" % (hh % 12 or 12, mm)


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


def _clock_texts(local_secs):
    if local_secs is None:
        return "--:--", "NO CLOCK"
    y, mo, d, hh, mm, weekday = _clock_parts(local_secs)
    time_text = _format_hm(local_secs)
    date_text = "%s %02d %s %d" % (
        DAYS[weekday], d, MONTHS[(mo - 1) % 12], y)
    return time_text, date_text


def update_clock(screen, local_secs):
    """Redraw only the big time and date when the minute changes."""
    time_text, date_text = _clock_texts(local_secs)
    screen.fill_rect(54, 76, 358, 132, BG)
    screen.center_text(time_text, 82, ACCENT, 8)
    screen.center_text(date_text, 178, TEXT, 3)
    screen.show()


def draw_watch(screen, temp_text, cond, updated, local_secs):
    time_text, date_text = _clock_texts(local_secs)
    screen.clear(BG)
    screen.center_text("WATCH", 24, MUTED, 2)
    screen.center_text(time_text, 82, ACCENT, 8)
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

    # Own wall clock: local Unix seconds plus elapsed board ticks.
    clock_base_secs = None
    clock_base_ticks = None
    clock_source = None
    last_ntp_ticks = None

    def now_local_secs():
        if clock_base_secs is None:
            return None
        try:
            dt = time.ticks_diff(time.ticks_ms(), clock_base_ticks)
        except Exception:
            dt = 0
        return clock_base_secs + max(0, dt // 1000)

    def sync_clock(offset_seconds, weather_data):
        nonlocal clock_base_secs, clock_base_ticks, clock_source, last_ntp_ticks
        now_tick = time.ticks_ms()
        need_ntp = (clock_source != "ntp" or last_ntp_ticks is None or
                    time.ticks_diff(now_tick, last_ntp_ticks) >= 6 * 3600 * 1000)
        if need_ntp:
            unix = _ntp_unix_seconds(4)
            if unix is not None:
                clock_base_secs = int(unix + offset_seconds)
                clock_base_ticks = now_tick
                clock_source = "ntp"
                last_ntp_ticks = now_tick
                print("[watch] ntp ok:", _format_hm(clock_base_secs))
                return True
        if clock_source is None and weather_data is not None:
            # Fallback to Open-Meteo local time if NTP is blocked.
            raw = str((weather_data.get("current") or {}).get("time", ""))
            parsed = _parse_local_time(raw)
            if parsed is not None:
                clock_base_secs = parsed
                clock_base_ticks = now_tick
                clock_source = "api"
                print("[watch] clock from weather api:", raw)
                return True
        return False

    while True:
        now = time.ticks_ms()
        local_secs = now_local_secs()
        if local_secs is not None:
            minute = local_secs // 60
        else:
            minute = -1
        clock_tick = False
        if minute != last_minute:
            last_minute = minute
            if clock_base_secs is not None:
                clock_tick = True
            else:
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
                try:
                    offset = float(data.get("utc_offset_seconds", 0))
                except Exception:
                    offset = 0
                sync_clock(offset, data)
                if clock_base_secs is not None:
                    updated = "UPDATED " + _format_hm(now_local_secs())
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
            draw_watch(screen, temp_text, cond, updated, now_local_secs())
            dirty = False
        elif clock_tick:
            update_clock(screen, now_local_secs())

        time.sleep_ms(100)


if __name__ == "__main__":
    main()
