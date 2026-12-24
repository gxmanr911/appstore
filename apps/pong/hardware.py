"""Simple hardware helpers for apps on the Waveshare 1.43C board.

This one file gives an app easy access to:

  Screen   - AMOLED display (shapes, text, images, brightness)
  TouchPad - CST820 touch screen, taps and drags
  Speaker  - ES8311 codec + speaker amplifier (16 kHz, 16-bit mono)
  Mic      - ES7210 dual microphone ADC (16 kHz, 16-bit stereo)
  Button   - BOOT button on GPIO0
  Battery  - battery voltage, percent and charging status
  led()    - the small board LED on GPIO5
  WiFi     - connect, scan, IP address, signal strength, or host your own
             network (access point) with start_ap() / stop_ap()
  Bluetooth - BLE UART peripheral: advertise, send, receive, scan
  http_get() / get_json() - simple internet requests
  Time     - internet clock sync, timezone, date/time format
  load_settings() / save_settings() - settings.json in the app folder
  Power    - deep sleep, light sleep, reset
  DeviceInfo / storage() / memory() - firmware, chip ID, flash and RAM use

Quick start inside an app.py:

    import hardware as hw

    screen = hw.Screen()
    touch = hw.TouchPad()
    boot = hw.Button()

    screen.clear()
    screen.text("HELLO", 120, 200, (0, 255, 0))
    if boot.pressed():
        screen.text("BOOT PRESSED", 100, 240, (255, 255, 0))

    speaker = hw.Speaker()
    speaker.tone(440, 300)
    speaker.close()

    mic = hw.Mic()
    data = mic.record(1000)     # 1 second of stereo 16-bit PCM
    print("peak level:", mic.level())
    mic.close()

Colors can be (r, g, b) tuples, "#rrggbb" strings, or raw RGB565 ints.

Note: the speaker and the mic share the same I2S pins. Close one before
you open the other. They cannot run at the same time with this helper.
"""

import json
import sys
import time

try:
    from machine import Pin, I2C, I2S, ADC
except Exception:  # Some firmwares or a PC test stub may miss a class.
    Pin = None
    I2C = None
    I2S = None
    ADC = None


# ---------------------------------------------------------------------------
# Import the esp-OS modules (display, settings, touch) from the OS folder.
# ---------------------------------------------------------------------------
_here = __file__.replace("\\", "/")
_folder = _here[: _here.rfind("/")] if "/" in _here else ""
_dir = _folder
for _ in range(4):
    if _dir and _dir not in sys.path:
        sys.path.append(_dir)
    if "/" in _dir:
        _dir = _dir[: _dir.rfind("/")]
    elif _dir:
        _dir = "/"
    else:
        break

try:
    import settings as config
except Exception:
    config = None

try:
    import display
except Exception:
    display = None


# ---------------------------------------------------------------------------
# Board pins (Waveshare ESP32-S3-Touch-AMOLED-1.43C)
# ---------------------------------------------------------------------------
LCD_TE = 8
CODEC_LDO = 18          # high = power on ES8311 and ES7210
AMP_EN = 46             # high = speaker amplifier on
I2S_MCLK = 38
I2S_BCLK = 39
I2S_WS = 40
I2S_DOUT = 41           # ESP32 -> ES8311 speaker data
I2S_DIN = 42            # ES7210 -> ESP32 microphone data
I2C_SDA = 47
I2C_SCL = 48
ES8311_ADDR = 0x18
ES7210_ADDR = 0x40
BOOT_BUTTON = 0
BATTERY_ADC = 4
CHARGE_STATUS = 7       # low while charging
BOARD_LED = 5           # low = LED on
PWR_KEY = "PWR key is hardware only and cannot be read in software."

WIDTH = getattr(config, "WIDTH", 466) if config is not None else 466
HEIGHT = getattr(config, "HEIGHT", 466) if config is not None else 466


# ---------------------------------------------------------------------------
# Color helpers
# ---------------------------------------------------------------------------
def color(value):
    """Turn (r,g,b), '#rrggbb', or an RGB565 int into an RGB565 int."""
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("#"):
            text = text[1:]
        if len(text) == 6:
            try:
                r = int(text[0:2], 16)
                g = int(text[2:4], 16)
                b = int(text[4:6], 16)
                return ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)
            except Exception:
                return 0
    if isinstance(value, (tuple, list)) and len(value) == 3:
        r, g, b = int(value[0]), int(value[1]), int(value[2])
        return ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)
    return 0


def rgb_tuple(value, default=(0, 0, 0)):
    """Turn a color into an (r, g, b) tuple for PNG blending."""
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("#"):
            text = text[1:]
        if len(text) == 6:
            try:
                return (int(text[0:2], 16), int(text[2:4], 16),
                        int(text[4:6], 16))
            except Exception:
                return default
    if isinstance(value, (tuple, list)) and len(value) == 3:
        return (int(value[0]), int(value[1]), int(value[2]))
    return default


_THEME_DEFAULTS = {
    "bg": (0, 0, 0),
    "card": (4, 8, 4),
    "card_pressed": (10, 26, 10),
    "border": (31, 122, 51),
    "text": (51, 255, 102),
    "muted": (31, 170, 68),
    "accent": (0, 255, 102),
    "accent_soft": (11, 61, 26),
    "danger": (255, 51, 85),
    "shadow": (0, 0, 0),
    "white": (217, 255, 230),
    "black": (0, 0, 0),
}


def palette():
    """Return UI colors from config.json and home.css as (r, g, b) tuples.

    Keys match home.css: bg, card, card_pressed, border, text, muted,
    accent, accent_soft, danger, shadow, white, black.
    """
    theme = getattr(config, "THEME", None)
    if not isinstance(theme, dict):
        theme = {}
    out = {}
    for key in _THEME_DEFAULTS:
        out[key] = rgb_tuple(theme.get(key), _THEME_DEFAULTS[key])
    return out


def mix(c1, c2, amount):
    """Blend two (r, g, b) colors. amount 0 = c1, 1 = c2."""
    try:
        amount = float(amount)
    except Exception:
        amount = 0.5
    if amount < 0.0:
        amount = 0.0
    if amount > 1.0:
        amount = 1.0
    return (
        int(c1[0] + (c2[0] - c1[0]) * amount + 0.5),
        int(c1[1] + (c2[1] - c1[1]) * amount + 0.5),
        int(c1[2] + (c2[2] - c1[2]) * amount + 0.5),
    )


# Named RGB tuples for quick use.
BLACK = (0, 0, 0)
WHITE = (255, 255, 255)
RED = (255, 0, 0)
GREEN = (0, 255, 0)
BLUE = (0, 0, 255)
YELLOW = (255, 255, 0)
CYAN = (0, 255, 255)
MAGENTA = (255, 0, 255)
ORANGE = (255, 128, 0)


# ---------------------------------------------------------------------------
# Screen
# ---------------------------------------------------------------------------
class Screen:
    """Easy drawing on the AMOLED screen. Auto-refreshes after each call."""

    def __init__(self, auto_refresh=True):
        if display is None:
            raise RuntimeError("display module not found")
        self.raw = display
        self.width = WIDTH
        self.height = HEIGHT
        self.auto_refresh = auto_refresh
        self.driver = display.init()

    def ready(self):
        return display.ready()

    def show(self):
        display.refresh()

    def _show(self):
        if self.auto_refresh:
            display.refresh()

    def fill(self, c=BLACK):
        display.fill(color(c))
        self._show()

    def clear(self, c=BLACK):
        self.fill(c)

    def fill_rect(self, x, y, w, h, c):
        display.fill_rect(int(x), int(y), int(w), int(h), color(c))
        self._show()

    def rect(self, x, y, w, h, c, thickness=2):
        """Rectangle outline."""
        x = int(x); y = int(y); w = int(w); h = int(h)
        t = max(1, int(thickness))
        rgb = color(c)
        display.fill_rect(x, y, w, t, rgb)
        display.fill_rect(x, y + h - t, w, t, rgb)
        display.fill_rect(x, y, t, h, rgb)
        display.fill_rect(x + w - t, y, t, h, rgb)
        self._show()

    def rounded_rect(self, x, y, w, h, r, c):
        display.rounded_rect(int(x), int(y), int(w), int(h), int(r), color(c))
        self._show()

    def outline_round(self, x, y, w, h, r, c, thickness=2):
        display.outline_round(int(x), int(y), int(w), int(h), int(r),
                              color(c), int(thickness))
        self._show()

    def pixel(self, x, y, c):
        display.fill_rect(int(x), int(y), 1, 1, color(c))
        self._show()

    def _draw_degree(self, x, y, rgb, bg_color, scale):
        """Draw a small ring glyph for the degree symbol."""
        s = scale
        if bg_color is not None:
            display.fill_rect(x, y, 5 * s, 7 * s, bg_color)
        # 3x3 ring at the top of the character cell.
        display.fill_rect(x + s, y, 3 * s, s, rgb)
        display.fill_rect(x + s, y + 2 * s, 3 * s, s, rgb)
        display.fill_rect(x + s, y, s, 3 * s, rgb)
        display.fill_rect(x + 3 * s, y, s, 3 * s, rgb)

    def _draw_line(self, s, x, y, rgb, bg_color, scale):
        """Draw one line. Supports the degree symbol."""
        s = str(s)
        parts = []
        cur = ""
        degree = chr(176)
        for ch in s:
            if ch == degree:
                if cur:
                    parts.append(cur)
                    cur = ""
                parts.append(None)
            elif ord(ch) < 32 or ord(ch) > 126:
                cur += "?"
            else:
                cur += ch
        if cur:
            parts.append(cur)
        cx = int(x)
        for part in parts:
            if part is None:
                self._draw_degree(cx, int(y), rgb, bg_color, int(scale))
                cx += 6 * int(scale)
            else:
                display.text(part, cx, int(y), rgb, bg_color, int(scale))
                cx += len(part) * 6 * int(scale)

    def text(self, s, x, y, c=WHITE, bg=None, scale=2, align="left"):
        """Draw text. Use \n for more lines and the degree sign in strings."""
        s = str(s)
        scale = int(scale)
        if align == "center":
            return self.center_text(s, y, c, scale, int(x))
        if align == "right":
            return self.text_right(s, x, y, c, bg, scale)
        if "\n" in s:
            return self.multiline(s, x, y, c, bg=bg, scale=scale)
        bg_color = None if bg is None else color(bg)
        self._draw_line(s, int(x), int(y), color(c), bg_color, scale)
        self._show()
        return int(y) + 7 * scale

    def text_width(self, s, scale=2):
        scale = int(scale)
        best = 0
        for line in str(s).split("\n"):
            w = display.text_width(line, scale)
            if w > best:
                best = w
        return best

    def center_text(self, s, y, c=WHITE, scale=2, cx=None):
        scale = int(scale)
        if cx is None:
            cx = self.width // 2
        rgb = color(c)
        line_h = 7 * scale + 4 * scale
        yy = int(y)
        for line in str(s).split("\n"):
            x = int(cx) - display.text_width(line, scale) // 2
            self._draw_line(line, max(0, x), yy, rgb, None, scale)
            yy += line_h
        self._show()
        return yy

    def text_right(self, s, right_x, y, c=WHITE, bg=None, scale=2):
        """Draw text so its right edge is at right_x."""
        scale = int(scale)
        x = int(right_x) - self.text_width(s, scale)
        bg_color = None if bg is None else color(bg)
        yy = int(y)
        for line in str(s).split("\n"):
            self._draw_line(line, x, yy, color(c), bg_color, scale)
            yy += 7 * scale + 4 * scale
        self._show()
        return yy

    def wrap_text(self, s, max_width, scale=2):
        """Split text into lines that fit in max_width pixels."""
        scale = int(scale)
        lines = []
        for para in str(s).split("\n"):
            words = para.split(" ")
            cur = ""
            for word in words:
                test = word if not cur else cur + " " + word
                if display.text_width(test, scale) <= max_width:
                    cur = test
                    continue
                if cur:
                    lines.append(cur)
                while len(word) > 1 and display.text_width(word, scale) > max_width:
                    cut = len(word) - 1
                    while cut > 1 and display.text_width(word[:cut], scale) > max_width:
                        cut -= 1
                    lines.append(word[:cut])
                    word = word[cut:]
                cur = word
            lines.append(cur)
        return lines

    def multiline(self, s, x, y, c=WHITE, max_width=None, scale=2,
                  line_gap=None, align="left", bg=None):
        """Draw several lines. max_width wraps words to fit."""
        scale = int(scale)
        x = int(x); y = int(y)
        if max_width is None:
            lines = str(s).split("\n")
            span = self.width - x
        else:
            lines = self.wrap_text(s, int(max_width), scale)
            span = int(max_width)
        gap = 4 * scale if line_gap is None else int(line_gap)
        line_h = 7 * scale + gap
        rgb = color(c)
        bg_color = None if bg is None else color(bg)
        yy = y
        for line in lines:
            w = display.text_width(line, scale)
            if align == "center":
                lx = x + (span - w) // 2
            elif align == "right":
                lx = x + span - w
            else:
                lx = x
            self._draw_line(line, lx, yy, rgb, bg_color, scale)
            yy += line_h
        self._show()
        return yy

    def blit(self, x, y, w, h, buf, big_endian=True):
        ok = display.blit(int(x), int(y), int(w), int(h), buf, big_endian)
        self._show()
        return ok

    def image(self, path, x, y, width, height, bg=BLACK):
        """Draw a PNG image at x, y with the given width and height."""
        try:
            import png
        except Exception as e:
            print("[hw] png module unavailable:", e)
            return False
        try:
            buf = png.icon_buffer(path, int(width), int(height), rgb_tuple(bg))
        except Exception as e:
            print("[hw] image load failed:", e)
            return False
        if buf is None:
            return False
        return self.blit(x, y, width, height, buf, True)

    def draw_image(self, path, x, y, width, height, bg=BLACK):
        return self.image(path, x, y, width, height, bg)

    def line(self, x0, y0, x1, y1, c, thickness=1):
        """Draw a line between two points."""
        x0 = int(x0); y0 = int(y0); x1 = int(x1); y1 = int(y1)
        t = max(1, int(thickness))
        rgb = color(c)
        dx = abs(x1 - x0)
        dy = -abs(y1 - y0)
        sx = 1 if x0 < x1 else -1
        sy = 1 if y0 < y1 else -1
        err = dx + dy
        while True:
            display.fill_rect(x0, y0, t, t, rgb)
            if x0 == x1 and y0 == y1:
                break
            e2 = 2 * err
            if e2 >= dy:
                err += dy
                x0 += sx
            if e2 <= dx:
                err += dx
                y0 += sy
        self._show()

    def circle(self, cx, cy, r, c, filled=False, thickness=2):
        """Draw a circle. Set filled=True for a solid circle."""
        cx = int(cx); cy = int(cy); r = int(r)
        if r < 0:
            return
        rgb = color(c)
        if filled:
            try:
                import math
            except Exception:
                return
            for dy in range(-r, r + 1):
                v = r * r - dy * dy
                if v < 0:
                    v = 0
                dx = int(math.sqrt(v))
                display.fill_rect(cx - dx, cy + dy, 2 * dx + 1, 1, rgb)
        else:
            t = max(1, int(thickness))
            x = r
            y = 0
            err = 0
            while x >= y:
                for pt in ((x, y), (y, x), (-y, x), (-x, y),
                           (-x, -y), (-y, -x), (y, -x), (x, -y)):
                    display.fill_rect(cx + pt[0], cy + pt[1], t, t, rgb)
                y += 1
                if err <= 0:
                    err += 2 * y + 1
                if err > 0:
                    x -= 1
                    err -= 2 * x + 1
        self._show()

    def dot(self, cx, cy, r, c):
        """Draw a filled circle (shortcut for circle(..., filled=True))."""
        self.circle(cx, cy, r, c, filled=True)

    def brightness(self, percent):
        """Set screen brightness from 0 to 100."""
        return display.set_brightness(percent)


# ---------------------------------------------------------------------------
# Touch screen
# ---------------------------------------------------------------------------
class TouchPad:
    """Read the touch screen. read() returns (x, y) or None."""

    def __init__(self):
        self.raw = None
        # Reuse the launcher's touch object when the app runs inside esp-OS.
        try:
            import launcher
            self.raw = getattr(launcher, "_input", None)
        except Exception:
            self.raw = None
        if self.raw is None:
            try:
                import touch as touch_module
                self.raw = touch_module.Touch()
            except Exception as e:
                print("[hw] touch unavailable:", e)

    def read(self):
        if self.raw is None:
            return None
        return self.raw.read()

    def point(self):
        return self.read()

    def wait(self, timeout_ms=None):
        """Block until a finger touches the screen. Returns (x, y) or None."""
        start = time.ticks_ms()
        while True:
            p = self.read()
            if p is not None:
                return p
            if timeout_ms is not None:
                if time.ticks_diff(time.ticks_ms(), start) >= timeout_ms:
                    return None
            time.sleep_ms(20)

    def wait_release(self, timeout_ms=None):
        """Block until the finger lifts. Returns True, or False on timeout."""
        start = time.ticks_ms()
        while True:
            if self.read() is None:
                # Two empty reads confirm a real release.
                time.sleep_ms(20)
                if self.read() is None:
                    return True
            if timeout_ms is not None:
                if time.ticks_diff(time.ticks_ms(), start) >= timeout_ms:
                    return False
            time.sleep_ms(20)

    def is_down(self):
        """True while a finger is on the screen."""
        return self.read() is not None

    def tap(self, timeout_ms=None, slop=24, hold_ms=1500):
        """Wait for one tap. Returns the touch point, or None if dragged or timeout."""
        start = time.ticks_ms()
        p = self.wait(timeout_ms)
        if p is None:
            return None
        down = p
        last = p
        while True:
            cur = self.read()
            if cur is None:
                time.sleep_ms(10)
                if self.read() is None:
                    dx = last[0] - down[0]
                    dy = last[1] - down[1]
                    if dx * dx + dy * dy <= slop * slop:
                        return down
                    return None
            else:
                last = cur
                if hold_ms is not None and time.ticks_diff(time.ticks_ms(), start) >= hold_ms:
                    return None
            if timeout_ms is not None:
                if time.ticks_diff(time.ticks_ms(), start) >= timeout_ms:
                    return None
            time.sleep_ms(15)

    def tap_in(self, x, y, w, h, timeout_ms=None, slop=24):
        """Wait for one tap inside a rectangle. Returns True if it was a tap."""
        p = self.tap(timeout_ms, slop)
        if p is None:
            return False
        return x <= p[0] < x + w and y <= p[1] < y + h


def is_touched():
    """One-shot check with the shared touch device, or None if not ready."""
    try:
        import launcher
        dev = getattr(launcher, "_input", None)
        if dev is not None:
            return dev.read()
    except Exception:
        pass
    return None


# ---------------------------------------------------------------------------
# BOOT button
# ---------------------------------------------------------------------------
class Button:
    """Push button helper. BOOT is GPIO0 and is active low."""

    def __init__(self, pin=BOOT_BUTTON, active_low=True, pull_up=True):
        if Pin is None:
            raise RuntimeError("machine.Pin not available")
        if pull_up:
            self.pin = Pin(int(pin), Pin.IN, Pin.PULL_UP)
        else:
            self.pin = Pin(int(pin), Pin.IN)
        self.active_low = active_low
        self._was_pressed = False

    def pressed(self):
        value = bool(self.pin.value())
        return (not value) if self.active_low else value

    def was_pressed(self):
        """True once on each new press (for use in a loop)."""
        now = self.pressed()
        changed = now and not self._was_pressed
        self._was_pressed = now
        return changed

    def wait_press(self, timeout_ms=None, debounce_ms=25):
        """Block until pressed. Returns True, or False on timeout."""
        start = time.ticks_ms()
        while True:
            if self.pressed():
                if debounce_ms:
                    time.sleep_ms(debounce_ms)
                if self.pressed():
                    return True
            if timeout_ms is not None:
                if time.ticks_diff(time.ticks_ms(), start) >= timeout_ms:
                    return False
            time.sleep_ms(10)

    def wait_release(self, timeout_ms=None, debounce_ms=25):
        """Block until released. Returns True, or False on timeout."""
        start = time.ticks_ms()
        while True:
            if not self.pressed():
                if debounce_ms:
                    time.sleep_ms(debounce_ms)
                if not self.pressed():
                    return True
            if timeout_ms is not None:
                if time.ticks_diff(time.ticks_ms(), start) >= timeout_ms:
                    return False
            time.sleep_ms(10)


# ---------------------------------------------------------------------------
# Board LED
# ---------------------------------------------------------------------------
_led_pin = None


def led(on=True):
    """Turn the small board LED on or off."""
    global _led_pin
    if Pin is None:
        return False
    if _led_pin is None:
        _led_pin = Pin(BOARD_LED, Pin.OUT)
    _led_pin.value(0 if on else 1)
    return True


# ---------------------------------------------------------------------------
# Battery
# ---------------------------------------------------------------------------
class Battery:
    """Read battery voltage, percent, and charging status."""

    def __init__(self):
        self.adc = None
        self.status = None
        if ADC is not None and Pin is not None:
            try:
                self.adc = ADC(Pin(BATTERY_ADC))
                try:
                    self.adc.atten(ADC.ATTN_11DB)
                except Exception:
                    pass
            except Exception as e:
                print("[hw] battery ADC unavailable:", e)
        if Pin is not None:
            try:
                self.status = Pin(CHARGE_STATUS, Pin.IN, Pin.PULL_UP)
            except Exception:
                self.status = None

    def voltage(self):
        """Battery voltage in volts (approx 3.0 to 4.2)."""
        if self.adc is None:
            return 0.0
        try:
            if hasattr(self.adc, "read_uv"):
                uv = self.adc.read_uv()
            elif hasattr(self.adc, "read_u16"):
                uv = self.adc.read_u16() * 3300000 // 65535
            else:
                uv = self.adc.read() * 3300000 // 4095
        except Exception:
            try:
                uv = self.adc.read() * 3300000 // 4095
            except Exception:
                return 0.0
        return (uv * 2.0) / 1000000.0

    def percent(self):
        """Battery percent from 3.0 V (0%) to 4.2 V (100%)."""
        v = self.voltage()
        if v <= 0:
            return 0
        pct = int((v - 3.0) * 100.0 / 1.2)
        if pct < 0:
            pct = 0
        if pct > 100:
            pct = 100
        return pct

    def charging(self):
        """True while the charger is active (GPIO7 is low)."""
        if self.status is None:
            return False
        return self.status.value() == 0


# ---------------------------------------------------------------------------
# WiFi
# ---------------------------------------------------------------------------
class WiFi:
    """Connect and read status for the 2.4 GHz WiFi radio."""

    def __init__(self):
        self.sta = None
        self.ap = None
        self.network = None
        try:
            import network
            self.network = network
            self.sta = network.WLAN(network.STA_IF)
            self.sta.active(True)
        except Exception as e:
            print("[hw] wifi unavailable:", e)
        try:
            if self.network is not None:
                self.ap = self.network.WLAN(self.network.AP_IF)
        except Exception as e:
            print("[hw] wifi AP unavailable:", e)
            self.ap = None

    def connect(self, ssid=None, password=None, timeout_ms=None):
        """Connect to WiFi. Uses options.json values when not given."""
        if self.sta is None:
            return False
        if ssid is None:
            ssid = getattr(config, "WIFI_SSID", "") if config is not None else ""
        if password is None:
            password = getattr(config, "WIFI_PASSWORD", "") if config is not None else ""
        if timeout_ms is None:
            timeout_ms = getattr(config, "WIFI_TIMEOUT_MS", 10000) if config is not None else 10000
        if not ssid:
            print("[hw] wifi SSID is empty")
            return False
        try:
            self.sta.active(True)
            hostname = getattr(config, "WIFI_HOSTNAME", "") if config is not None else ""
            if hostname:
                try:
                    self.sta.config(hostname=hostname)
                except Exception:
                    pass
            if self.sta.isconnected():
                return True
            self.sta.connect(ssid, password)
            start = time.ticks_ms()
            while not self.sta.isconnected():
                if time.ticks_diff(time.ticks_ms(), start) >= int(timeout_ms):
                    print("[hw] wifi connect timeout")
                    return False
                time.sleep_ms(200)
            print("[hw] wifi connected:", self.sta.ifconfig()[0])
            return True
        except Exception as e:
            print("[hw] wifi connect failed:", e)
            return False

    def disconnect(self):
        try:
            self.sta.disconnect()
            return True
        except Exception:
            return False

    def is_connected(self):
        try:
            return bool(self.sta is not None and self.sta.isconnected())
        except Exception:
            return False

    def ip(self):
        """Return the current IP address as a string."""
        try:
            return self.sta.ifconfig()[0] if self.sta is not None else ""
        except Exception:
            return ""

    def rssi(self):
        """Return the WiFi signal strength in dBm (near 0 is strong)."""
        if self.sta is None:
            return 0
        try:
            return int(self.sta.status("rssi"))
        except Exception:
            try:
                return int(self.sta.config("rssi"))
            except Exception:
                return 0

    def scan(self):
        """Return visible WiFi networks as a list."""
        try:
            return self.sta.scan() if self.sta is not None else []
        except Exception:
            return []

    # --- Host your own network (WiFi access point) ---
    def start_ap(self, ssid=None, password=None):
        """Start a hotspot. Returns True when the access point is active."""
        if self.ap is None:
            print("[hw] wifi AP unavailable")
            return False
        if ssid is None:
            ssid = getattr(config, "WIFI_AP_SSID", "") if config is not None else ""
        ssid = str(ssid or "").strip()
        if not ssid:
            ssid = "ESP-OS-AP"
        if password is None:
            password = getattr(config, "WIFI_AP_PASSWORD", "") if config is not None else ""
        password = str(password or "")
        try:
            self.ap.active(True)
            authmode = 0
            if password:
                if len(password) < 8:
                    print("[hw] wifi AP password needs 8+ chars")
                    return False
                authmode = getattr(self.network, "AUTH_WPA_WPA2_PSK", 4)
            try:
                self.ap.config(essid=ssid, password=password,
                               authmode=authmode)
            except Exception:
                self.ap.config(essid=ssid, password=password)
            try:
                self.ap.ifconfig(("192.168.4.1", "255.255.255.0",
                                  "192.168.4.1", "8.8.8.8"))
            except Exception:
                pass
            print("[hw] wifi hotspot on:", ssid, self.ap_ip())
            return True
        except Exception as e:
            print("[hw] wifi hotspot failed:", e)
            return False

    def stop_ap(self):
        """Stop the hotspot."""
        if self.ap is None:
            return False
        try:
            self.ap.active(False)
            return True
        except Exception:
            return False

    def is_ap_active(self):
        try:
            return bool(self.ap is not None and self.ap.active())
        except Exception:
            return False

    def ap_ip(self):
        """Return the hotspot IP address as a string."""
        try:
            return self.ap.ifconfig()[0] if self.ap is not None else ""
        except Exception:
            return ""

    def ap_ssid(self):
        try:
            return str(self.ap.config("essid")) if self.ap is not None else ""
        except Exception:
            return ""

    def ap_clients(self):
        """Return a list of (mac, rssi) for devices on the hotspot."""
        try:
            if self.ap is None:
                return []
            return list(self.ap.status("stations") or [])
        except Exception:
            return []


# ---------------------------------------------------------------------------
# Bluetooth (BLE)
# ---------------------------------------------------------------------------
class Bluetooth:
    """BLE helper for the ESP32-S3. This chip supports Bluetooth Low Energy only.

    It advertises the Nordic UART Service (NUS). A phone or computer can
    connect, send bytes, and receive notifications. Example:

        bt = hw.Bluetooth("ESP-OS")
        bt.on_receive(lambda data: print("got:", data))
        bt.send("hello")
    """

    _IRQ_CENTRAL_CONNECT = 1
    _IRQ_CENTRAL_DISCONNECT = 2
    _IRQ_GATTS_WRITE = 3
    _IRQ_SCAN_RESULT = 5
    _IRQ_SCAN_DONE = 6
    _FLAG_READ = 0x0002
    _FLAG_WRITE = 0x0008
    _FLAG_WRITE_NO_RESPONSE = 0x0004
    _FLAG_NOTIFY = 0x0010

    # BLEManager shows controls that have a descriptor matching its mask
    # "####face-####-####-####-############".
    _DESC_UUID = "2000face-74ee-43ce-86b2-0dde20dcefd6"
    # Extra app control slots: fixed widget types so the phone UI stays valid.
    # Slots 0-3 are global (App, Open App, Home, Status). Slots 4-7 are for apps.
    _SLOT_TYPES = ("text", "button", "button", "status",
                   "button", "button", "button", "text",
                   "text", "text", "button", "status",
                   "button", "text", "text", "status")

    def __init__(self, name="ESP-OS", advertise=True, rxbuf=256):
        self.ble = None
        self.bluetooth = None
        self.name_value = str(name)
        self._connections = set()
        self._advertising = False
        self._received = []
        self._callback = None
        self._tx_handle = None
        self._rx_handle = None
        self._bitchat_handle = None
        self._bitchat_rx = []
        self._bitchat_service_uuid = None
        self._svc_name_handle = None
        self._bright_handle = None
        self._rot_handle = None
        self._wifi_handle = None
        self._bt_handle = None
        self._status_handle = None
        self._control_map = {}
        self._slot_handles = []
        self._slot_desc_handles = []
        self._slot_handle_to_index = {}
        self._slot_key_for_index = {}
        self._slot_index_for_key = {}
        self._payload = None
        self._resp_payload = None
        self._legacy_payload = None
        self._scan_results = []
        self._scan_done = False
        try:
            import bluetooth
            self.bluetooth = bluetooth
        except Exception as e:
            print("[hw] bluetooth unavailable:", e)
            return
        try:
            self.ble = bluetooth.BLE()
            self.ble.active(True)
            # Allow pairing and bonding (Just Works, no PIN) when the phone
            # asks for it in a BLE app. Ignore old firmware without these.
            for key, value in (("bond", True), ("mitm", False),
                               ("io", 3), ("le_secure", True)):
                try:
                    self.ble.config(**{key: value})
                except Exception:
                    pass
            try:
                self.ble.config(gap_name=self.name_value)
            except Exception:
                try:
                    self.ble.config("gap_name", self.name_value)
                except Exception:
                    pass
            try:
                self.ble.config(rxbuf=rxbuf)
            except Exception:
                pass
            self._uart_uuid = bluetooth.UUID(
                "6E400001-B5A3-F393-E0A9-E50E24DCCA9E")
            tx_uuid = bluetooth.UUID("6E400003-B5A3-F393-E0A9-E50E24DCCA9E")
            rx_uuid = bluetooth.UUID("6E400002-B5A3-F393-E0A9-E50E24DCCA9E")
            uart_service = (self._uart_uuid, (
                (tx_uuid, self._FLAG_NOTIFY),
                (rx_uuid, self._FLAG_WRITE | self._FLAG_WRITE_NO_RESPONSE),
            ))
            # BitChat public mesh service (release/mainnet UUID).
            self._bitchat_service_uuid = bluetooth.UUID(
                "F47B5E2D-4A9E-4C5A-9B3F-8E1D2C3A4B5C")
            bitchat_service = (self._bitchat_service_uuid, (
                (bluetooth.UUID("A1B2C3D4-E5F6-4A5B-8C9D-0E1F2A3B4C5D"),
                 self._FLAG_READ | self._FLAG_WRITE |
                 self._FLAG_WRITE_NO_RESPONSE | self._FLAG_NOTIFY),
            ))

            # Control service for BLEManager: real sliders and switches.
            control_uuid = bluetooth.UUID(
                "6E400010-B5A3-F393-E0A9-E50E24DCCA9E")
            svc_name_uuid = bluetooth.UUID(
                "6E400011-B5A3-F393-E0A9-E50E24DCCA9E")
            bright_uuid = bluetooth.UUID(
                "6E400012-B5A3-F393-E0A9-E50E24DCCA9E")
            rot_uuid = bluetooth.UUID(
                "6E400013-B5A3-F393-E0A9-E50E24DCCA9E")
            wifi_uuid = bluetooth.UUID(
                "6E400014-B5A3-F393-E0A9-E50E24DCCA9E")
            bt_uuid = bluetooth.UUID(
                "6E400015-B5A3-F393-E0A9-E50E24DCCA9E")
            status_uuid = bluetooth.UUID(
                "6E400016-B5A3-F393-E0A9-E50E24DCCA9E")
            desc_uuid = bluetooth.UUID(self._DESC_UUID)
            rw = self._FLAG_READ | self._FLAG_WRITE
            rd = self._FLAG_READ
            d = ((desc_uuid, rw),)
            control_chars = [
                (svc_name_uuid, rd, d),
                (bright_uuid, rw, d),
                (rot_uuid, rw, d),
                (wifi_uuid, rw, d),
                (bt_uuid, rw, d),
                (status_uuid, rd, d),
            ]
            for i in range(len(self._SLOT_TYPES)):
                slot_uuid = bluetooth.UUID(
                    "6E4000%02X-B5A3-F393-E0A9-E50E24DCCA9E" % (0x20 + i))
                if self._SLOT_TYPES[i] == "status":
                    control_chars.append((slot_uuid, rd, d))
                else:
                    control_chars.append((slot_uuid, rw, d))
            control_service = (control_uuid, tuple(control_chars))
            try:
                handles = self.ble.gatts_register_services(
                    (uart_service, control_service, bitchat_service))
                (self._tx_handle, self._rx_handle) = handles[0]
                self._bitchat_handle = handles[2][0]
                (self._svc_name_handle, _sn_d,
                 self._bright_handle, _br_d,
                 self._rot_handle, _ro_d,
                 self._wifi_handle, _wi_d,
                 self._bt_handle, _bt_d,
                 self._status_handle, _st_d) = handles[1][:12]
                self._desc_handles = {
                    self._svc_name_handle: _sn_d,
                    self._bright_handle: _br_d,
                    self._rot_handle: _ro_d,
                    self._wifi_handle: _wi_d,
                    self._bt_handle: _bt_d,
                    self._status_handle: _st_d,
                }
                self._control_map = {
                    self._bright_handle: "bright",
                    self._rot_handle: "rot",
                    self._wifi_handle: "wifi",
                    self._bt_handle: "bt",
                }
                rest = handles[1][12:]
                self._slot_handles = []
                self._slot_desc_handles = []
                self._slot_handle_to_index = {}
                for i in range(len(self._SLOT_TYPES)):
                    h = rest[i * 2]
                    dh = rest[i * 2 + 1]
                    self._slot_handles.append(h)
                    self._slot_desc_handles.append(dh)
                    self._slot_handle_to_index[h] = i
                    self._slot_key_for_index[i] = None
                self._slot_index_for_key = {}
                self._init_controls()
                print("[hw] bluetooth controls ready")
            except Exception as e:
                # Old firmware without descriptor support: keep UART working.
                print("[hw] bluetooth controls unavailable:", e)
                self._svc_name_handle = None
                self._bright_handle = None
                self._rot_handle = None
                self._wifi_handle = None
                self._bt_handle = None
                self._status_handle = None
                self._desc_handles = {}
                self._control_map = {}
                self._slot_handles = []
                self._slot_desc_handles = []
                self._slot_handle_to_index = {}
                self._slot_key_for_index = {}
                self._slot_index_for_key = {}
                try:
                    handles = self.ble.gatts_register_services(
                        (uart_service, bitchat_service))
                    (self._tx_handle, self._rx_handle) = handles[0]
                    self._bitchat_handle = handles[1][0]
                except Exception:
                    handles = self.ble.gatts_register_services((uart_service,))
                    (self._tx_handle, self._rx_handle) = handles[0]
                    self._bitchat_handle = None
            try:
                self.ble.gatts_set_buffer(self._rx_handle, rxbuf, True)
            except Exception:
                pass
            if self._bitchat_handle is not None:
                try:
                    self.ble.gatts_set_buffer(self._bitchat_handle, 1024, True)
                except Exception:
                    pass
            self.ble.irq(self._irq)
            self._build_payload()
            if advertise:
                self.advertise()
            print("[hw] bluetooth ready:", self.name_value)
        except Exception as e:
            print("[hw] bluetooth init failed:", e)
            self.ble = None

    def _init_controls(self):
        """Write BLEManager descriptors and start values."""
        try:
            brightness = int(getattr(config, "BRIGHTNESS", 100))
        except Exception:
            brightness = 100
        brightness = max(0, min(100, brightness))
        try:
            rotation = int(getattr(config, "DISPLAY_ROTATION", 0))
        except Exception:
            rotation = 0
        if rotation not in (0, 90, 180, 270):
            rotation = 0
        try:
            wifi_on = bool(getattr(config, "WIFI_ENABLED", False))
        except Exception:
            wifi_on = False
        if self._bright_handle is None:
            return
        try:
            self.ble.gatts_write(self._svc_name_handle, self.name_value.encode()[:20])
            self.ble.gatts_write(self._bright_handle, bytes([brightness]))
            self.ble.gatts_write(self._rot_handle,
                                 bytes([rotation & 0xFF, (rotation >> 8) & 0xFF]))
            self.ble.gatts_write(self._wifi_handle, bytes([1 if wifi_on else 0]))
            self.ble.gatts_write(self._bt_handle, b"\x01")
            self.ble.gatts_write(self._status_handle, b"Ready")
            # JSON descriptors for BLEManager by Petr Satka.
            self.ble.gatts_write(self._desc_handles[self._svc_name_handle],
                b'{"type":"serviceName","order":1}')
            self.ble.gatts_write(self._desc_handles[self._bright_handle],
                b'{"type":"uint8slider","order":2,"label":"Bright","minInt":0,"maxInt":100,"stepInt":10}')
            self.ble.gatts_write(self._desc_handles[self._rot_handle],
                b'{"type":"uint16slider","order":3,"label":"Rotate","minInt":0,"maxInt":270,"stepInt":90}')
            self.ble.gatts_write(self._desc_handles[self._wifi_handle],
                b'{"type":"switch","order":4,"label":"WiFi"}')
            self.ble.gatts_write(self._desc_handles[self._bt_handle],
                b'{"type":"switch","order":5,"label":"Bluetooth"}')
            self.ble.gatts_write(self._desc_handles[self._status_handle],
                b'{"type":"textView","order":6,"disabled":false}')
            self._init_slot_controls()
        except Exception as e:
            print("[hw] bluetooth control setup failed:", e)

    def _init_slot_controls(self):
        for i in range(len(self._slot_handles)):
            self._slot_key_for_index[i] = None
            # Empty JSON hides unused slots in BLEManager.
            self.ble.gatts_write(self._slot_desc_handles[i], b"{}")
            self.ble.gatts_write(self._slot_handles[i], b"")
        self._slot_index_for_key = {}

    def refresh_controls(self, disconnect=False):
        """Push changed control labels. Keep live phone links by default."""
        if self.ble is None:
            return
        for conn in list(self._connections):
            if not disconnect:
                continue
            try:
                self.ble.gap_disconnect(conn)
            except Exception:
                # Link is already gone. Drop the stale handle.
                self._connections.discard(conn)
        if not self._connections and not self._advertising:
            self.advertise()

    def _write_slot_descriptor(self, index, kind, label, max_bytes=32):
        order = 20 + index
        label = str(label)
        label = label.replace("\\", "").replace('"', "'")
        label = label.replace("\n", " ").replace("\r", " ")[:32]
        if kind == "text":
            text = ('{"type":"text","order":%d,"disabled":false,'
                    '"label":"%s","maxBytes":%d}' %
                    (order, label, max(1, int(max_bytes))))
        elif kind == "button":
            text = ('{"type":"button","order":%d,"disabled":false,'
                    '"label":"%s"}' % (order, label))
        else:
            text = ('{"type":"textView","order":%d,"disabled":false}'
                    % order)
        self.ble.gatts_write(self._slot_desc_handles[index], text.encode())

    @staticmethod
    def _normalize_kind(kind):
        k = str(kind).lower()
        if k == "text":
            return "text"
        if k == "button":
            return "button"
        if k in ("status", "textview", "text_view", "view"):
            return "status"
        return None

    def _slot_index(self, key):
        return self._slot_index_for_key.get(str(key))

    def add_control(self, key, kind, label="", value=None, max_bytes=32):
        """Add a BLEManager control to the next free app slot.

        Supported kinds: "text", "button", "status" (read-only text).
        Global keys are app, open, home, status.
        """
        if self.ble is None or not self._slot_handles:
            return False
        key = str(key)
        kind = self._normalize_kind(kind)
        if kind is None:
            print("[hw] unsupported BLE control kind:", kind)
            return False
        fixed = {"app": 0, "open": 1, "home": 2, "status": 3}
        if key in fixed:
            index = fixed[key]
        else:
            index = self._slot_index_for_key.get(key)
            if index is not None and (index < 4 or
                                      self._SLOT_TYPES[index] != kind):
                self._slot_index_for_key.pop(key, None)
                self._slot_key_for_index[index] = None
                index = None
            if index is None:
                for i in range(4, len(self._SLOT_TYPES)):
                    if (self._slot_key_for_index.get(i) is None and
                            self._SLOT_TYPES[i] == kind):
                        index = i
                        break
        if index is None or self._SLOT_TYPES[index] != kind:
            return False
        old = self._slot_key_for_index.get(index)
        if old is not None and old != key:
            self._slot_index_for_key.pop(old, None)
        self._slot_key_for_index[index] = key
        self._slot_index_for_key[key] = index
        self._write_slot_descriptor(index, kind, label, max_bytes)
        try:
            self.ble.gatts_set_buffer(
                self._slot_handles[index], max(1, int(max_bytes)), True)
        except Exception:
            pass
        if value is None:
            raw = b"\x00" if kind == "button" else b""
        elif kind in ("text", "status"):
            raw = value if isinstance(value, (bytes, bytearray)) else str(value).encode()
        else:
            try:
                raw = bytes([int(value) & 0xFF])
            except Exception:
                raw = b"\x00"
        try:
            self.ble.gatts_write(self._slot_handles[index], raw)
        except Exception:
            pass
        return True

    def clear_app_controls(self):
        """Clear app slots (4 and up). Global App/Open/Home/Status stay."""
        if self.ble is None or not self._slot_handles:
            return
        for i in range(4, len(self._slot_handles)):
            old = self._slot_key_for_index.get(i)
            if old is not None:
                self._slot_index_for_key.pop(old, None)
            self._slot_key_for_index[i] = None
            try:
                self.ble.gatts_write(self._slot_desc_handles[i], b"{}")
                self.ble.gatts_write(self._slot_handles[i], b"")
            except Exception:
                pass

    def set_control(self, key, value):
        if self.ble is None:
            return False
        index = self._slot_index(key)
        if index is None:
            return False
        kind = self._SLOT_TYPES[index]
        if kind in ("text", "status"):
            raw = value if isinstance(value, (bytes, bytearray)) else str(value).encode()
        else:
            try:
                raw = bytes([int(value) & 0xFF])
            except Exception:
                raw = b"\x00"
        try:
            self.ble.gatts_write(self._slot_handles[index], raw)
            return True
        except Exception as e:
            print("[hw] bluetooth set control failed:", e)
            return False

    def get_control(self, key):
        if self.ble is None:
            return b""
        index = self._slot_index(key)
        if index is None:
            return b""
        try:
            return bytes(self.ble.gatts_read(self._slot_handles[index]))
        except Exception:
            return b""

    def get_control_text(self, key):
        raw = self.get_control(key)
        try:
            return raw.replace(b"\x00", b"").decode().strip()
        except Exception:
            return ""

    def set_control_label(self, key, label):
        if self.ble is None:
            return False
        index = self._slot_index(key)
        if index is None:
            return False
        try:
            self._write_slot_descriptor(index, self._SLOT_TYPES[index], label, 32)
            return True
        except Exception:
            return False

    def poll_control(self):
        """Return (key, bytes) from a BLEManager control, or None."""
        try:
            import ble_bus
            return ble_bus.poll_event()
        except Exception:
            return None

    def _queue_slot(self, index, value):
        key = self._slot_key_for_index.get(index)
        if key is None:
            return
        value = bytes(value)
        try:
            import ble_bus
            ble_bus.queue_event(key, value)
        except Exception as e:
            print("[hw] bluetooth event failed:", e)
        callback = self._callback
        if callback is not None:
            try:
                callback(value)
            except Exception as e:
                print("[hw] bluetooth callback error:", e)

    def update_controls(self, brightness=None, rotation=None, wifi_on=None,
                        bt_on=None, status=None):
        """Push the current values to the BLEManager controls."""
        if self.ble is None or self._bright_handle is None:
            return False
        try:
            if brightness is not None:
                value = max(0, min(100, int(brightness)))
                self.ble.gatts_write(self._bright_handle, bytes([value]))
            if rotation is not None:
                value = int(rotation) & 0xFFFF
                self.ble.gatts_write(self._rot_handle,
                                     bytes([value & 0xFF, (value >> 8) & 0xFF]))
            if wifi_on is not None:
                self.ble.gatts_write(self._wifi_handle,
                                     bytes([1 if wifi_on else 0]))
            if bt_on is not None:
                self.ble.gatts_write(self._bt_handle,
                                     bytes([1 if bt_on else 0]))
            if status is not None:
                self.ble.gatts_write(self._status_handle,
                                     str(status).encode()[:80])
            return True
        except Exception as e:
            print("[hw] bluetooth control update failed:", e)
            return False

    def _queue_control(self, attr_handle, value):
        kind = self._control_map.get(attr_handle)
        if kind is None:
            return
        value = bytes(value)
        if kind == "bright":
            number = value[0] if value else 0
            cmd = b"bright %d" % max(0, min(100, number))
        elif kind == "rot":
            if len(value) >= 2:
                number = value[0] | (value[1] << 8)
            else:
                number = value[0] if value else 0
            cmd = b"rot %d" % number
        else:
            on = bool(value and value[0])
            cmd = (kind + (" on" if on else " off")).encode()
        self._received.append(cmd)
        if len(self._received) > 16:
            self._received.pop(0)
        callback = self._callback
        if callback is not None:
            try:
                callback(cmd)
            except Exception as e:
                print("[hw] bluetooth callback error:", e)

    def _build_payload(self):
        # Main packet: flags plus the BitChat service UUID so BitChat apps
        # on phones and tablets can find this board.
        try:
            nb = self.name_value.encode()
        except Exception:
            nb = b"ESP-OS"
        if len(nb) > 23:
            nb = nb[:23]
        payload = bytearray(b"\x02\x01\x06")       # flags
        try:
            bb = bytes(self._bitchat_service_uuid)
            if len(bb) + 2 <= 31:
                payload += bytes([len(bb) + 1, 0x07]) + bb
        except Exception:
            pass
        name_in_main = False
        if nb and len(payload) + len(nb) + 2 <= 31:
            payload += bytes([len(nb) + 1, 0x09]) + nb
            name_in_main = True
        self._payload = payload

        # Scan response: NUS service UUID for BLEManager, and the name when
        # it did not fit in the main packet.
        resp = bytearray()
        try:
            b = bytes(self._uart_uuid)
            if len(b) + 2 <= 31:
                resp += bytes([len(b) + 1, 0x07]) + b
        except Exception:
            pass
        if nb and not name_in_main and len(resp) + len(nb) + 2 <= 31:
            resp += bytes([len(nb) + 1, 0x09]) + nb
        self._resp_payload = resp

        # Fallback for firmware without scan-response support.
        self._legacy_payload = payload

    def _irq(self, event, data):
        if event == self._IRQ_CENTRAL_CONNECT:
            try:
                conn_handle = data[0]
            except Exception:
                return
            self._connections.add(conn_handle)
            self._advertising = False
            print("[hw] bluetooth connected:", conn_handle)
        elif event == self._IRQ_CENTRAL_DISCONNECT:
            try:
                conn_handle = data[0]
            except Exception:
                conn_handle = None
            if conn_handle is not None:
                self._connections.discard(conn_handle)
            print("[hw] bluetooth disconnected:", conn_handle)
            if self.ble is not None:
                self._advertising = False
                self.advertise()
        elif event == self._IRQ_GATTS_WRITE:
            conn_handle, attr_handle = data
            if attr_handle == self._bitchat_handle:
                try:
                    value = self.ble.gatts_read(self._bitchat_handle)
                except Exception:
                    value = b""
                if value:
                    self._bitchat_rx.append(bytes(value))
                    if len(self._bitchat_rx) > 32:
                        self._bitchat_rx.pop(0)
            elif attr_handle == self._rx_handle:
                try:
                    value = self.ble.gatts_read(self._rx_handle)
                except Exception:
                    value = b""
                if value:
                    value = bytes(value)
                    self._received.append(value)
                    if len(self._received) > 16:
                        self._received.pop(0)
                    callback = self._callback
                    if callback is not None:
                        try:
                            callback(value)
                        except Exception as e:
                            print("[hw] bluetooth callback error:", e)
            elif attr_handle in self._control_map:
                try:
                    value = self.ble.gatts_read(attr_handle)
                except Exception:
                    value = b""
                self._queue_control(attr_handle, value)
            elif attr_handle in self._slot_handle_to_index:
                try:
                    value = self.ble.gatts_read(attr_handle)
                except Exception:
                    value = b""
                self._queue_slot(self._slot_handle_to_index[attr_handle], value)

    def on_receive(self, callback):
        """Set a function to call with bytes when data arrives."""
        self._callback = callback

    def wait_receive(self, timeout_ms=None):
        """Return the next received bytes, or None on timeout."""
        start = time.ticks_ms()
        while True:
            if self._received:
                return self._received.pop(0)
            if timeout_ms is not None:
                if time.ticks_diff(time.ticks_ms(), start) >= timeout_ms:
                    return None
            time.sleep_ms(20)

    def send(self, data):
        """Send bytes or text to all connected devices. Returns count."""
        if self.ble is None or self._tx_handle is None:
            return 0
        if isinstance(data, str):
            data = data.encode()
        elif isinstance(data, int):
            data = bytes([data & 0xFF])
        sent = 0
        for conn in list(self._connections):
            try:
                self.ble.gatts_notify(conn, self._tx_handle, data)
                sent += 1
            except Exception:
                pass
        return sent

    def bitchat_ready(self):
        return self.ble is not None and self._bitchat_handle is not None

    def bitchat_send(self, data):
        """Send a BitChat frame to connected devices. Uses 20-byte chunks."""
        if self.ble is None or self._bitchat_handle is None:
            return 0
        if isinstance(data, str):
            data = data.encode()
        data = bytes(data)
        sent = 0
        for conn in list(self._connections):
            try:
                for i in range(0, len(data), 20):
                    self.ble.gatts_notify(
                        conn, self._bitchat_handle, data[i:i + 20])
                sent += 1
            except Exception as e:
                print("[hw] bitchat notify failed:", e)
        return sent

    def bitchat_receive(self):
        """Return the next raw BitChat write chunk, or None."""
        if self._bitchat_rx:
            return self._bitchat_rx.pop(0)
        return None

    def bitchat_connected(self):
        return len(self._connections) > 0

    def is_connected(self):
        return len(self._connections) > 0

    def connections(self):
        """Number of connected BLE devices."""
        return len(self._connections)

    def address(self):
        """Return the BLE device address as AA:BB:CC:DD:EE:FF, or ""."""
        if self.ble is None:
            return ""
        try:
            mac = self.ble.config("mac")
        except Exception:
            try:
                mac = self.ble.config(b"mac")
            except Exception:
                return ""
        if isinstance(mac, (tuple, list)):
            if not mac:
                return ""
            mac = mac[-1]
        try:
            if len(mac) != 6:
                return ""
            return ":".join("%02X" % int(b) for b in mac)
        except Exception:
            return ""

    def advertise(self, interval_us=20000):
        """Start advertising. Set advertise=False at creation to skip."""
        if self.ble is None or self._payload is None:
            return False
        try:
            try:
                self.ble.gap_advertise(
                    int(interval_us), adv_data=self._payload,
                    resp_data=self._resp_payload, connectable=True)
            except TypeError:
                try:
                    self.ble.gap_advertise(
                        int(interval_us), adv_data=self._payload,
                        resp_data=self._resp_payload)
                except TypeError:
                    self.ble.gap_advertise(
                        int(interval_us), adv_data=self._legacy_payload)
            self._advertising = True
            return True
        except Exception as e:
            print("[hw] bluetooth advertise failed:", e)
            return False

    def stop(self):
        """Stop advertising."""
        if self.ble is None:
            return False
        try:
            self.ble.gap_advertise(None)
            self._advertising = False
            return True
        except Exception:
            return False

    def ensure_advertise(self):
        """Restart advertising when no phone is connected."""
        if self.ble is None or self._payload is None:
            return False
        if self._connections or self._advertising:
            return False
        return self.advertise()

    def address(self):
        """Return the BLE MAC address as a hex string."""
        if self.ble is None:
            return ""
        try:
            mac = self.ble.config("mac")[1]
        except Exception:
            return ""
        try:
            import ubinascii
            return ubinascii.hexlify(mac).decode()
        except Exception:
            out = ""
            for b in mac:
                out += "%02x" % b
            return out

    def set_name(self, name):
        """Change the BLE device name and advertising data."""
        self.name_value = str(name)
        if self.ble is None:
            return False
        try:
            try:
                self.ble.config(gap_name=self.name_value)
            except Exception:
                self.ble.config("gap_name", self.name_value)
            self._build_payload()
            try:
                if self._svc_name_handle is not None:
                    self.ble.gatts_write(self._svc_name_handle,
                                         self.name_value.encode()[:20])
            except Exception:
                pass
            if self._connections:
                return True
            return self.advertise()
        except Exception as e:
            print("[hw] bluetooth set name failed:", e)
            return False

    @staticmethod
    def _adv_name(data):
        i = 0
        n = len(data)
        while i + 1 < n:
            length = data[i]
            if length == 0 or i + 1 + length > n:
                break
            kind = data[i + 1]
            if kind == 0x09 or kind == 0x08:
                raw = bytes(data[i + 2:i + 1 + length])
                try:
                    return raw.decode("utf-8")
                except Exception:
                    return ""
            i += 1 + length
        return ""

    def _scan_irq(self, event, data):
        if event in (self._IRQ_CENTRAL_CONNECT,
                     self._IRQ_CENTRAL_DISCONNECT,
                     self._IRQ_GATTS_WRITE):
            self._irq(event, data)
        elif event == self._IRQ_SCAN_RESULT:
            addr_type, addr, adv_type, rssi, adv_data = data
            mac = ""
            for b in bytes(addr):
                mac += "%02x" % b
            self._scan_results.append({
                "addr": mac,
                "addr_type": addr_type,
                "adv_type": adv_type,
                "rssi": rssi,
                "name": self._adv_name(adv_data),
                "adv": bytes(adv_data),
            })
        elif event == self._IRQ_SCAN_DONE:
            self._scan_done = True

    def scan(self, duration_ms=2000, active=True):
        """Scan for nearby BLE devices. Returns a list of dicts."""
        if self.ble is None:
            return []
        self._scan_results = []
        self._scan_done = False
        try:
            self.ble.irq(self._scan_irq)
            self.ble.gap_scan(int(duration_ms), 30000, 30000, active)
            start = time.ticks_ms()
            limit = int(duration_ms) + 1000
            while not self._scan_done:
                if time.ticks_diff(time.ticks_ms(), start) >= limit:
                    break
                time.sleep_ms(50)
            try:
                self.ble.gap_scan(None)
            except Exception:
                pass
        except Exception as e:
            print("[hw] bluetooth scan failed:", e)
        try:
            self.ble.irq(self._irq)
        except Exception:
            pass
        return self._scan_results

    def close(self):
        """Stop advertising, disconnect devices, and turn BLE off."""
        self.stop()
        if self.ble is not None:
            for conn in list(self._connections):
                try:
                    self.ble.gap_disconnect(conn)
                except Exception:
                    pass
            self._connections = set()
            try:
                self.ble.active(False)
            except Exception:
                pass
        self.ble = None


def get_bluetooth(name="ESP-OS"):
    """Return the shared BLE helper, or start it if it is not running."""
    try:
        import ble_bus
        bt = ble_bus.get_bt()
        if bt is not None and getattr(bt, "ble", None) is not None:
            return bt
    except Exception:
        pass
    try:
        if config is not None and not bool(getattr(config, "BLUETOOTH_ENABLED", False)):
            return None
    except Exception:
        pass
    bt = Bluetooth(name)
    try:
        import ble_bus
        if getattr(bt, "ble", None) is not None:
            ble_bus.set_bt(bt)
        else:
            ble_bus.clear_bt()
    except Exception:
        pass
    return bt


# ---------------------------------------------------------------------------
# Internet requests
# ---------------------------------------------------------------------------
def _parse_url(url):
    scheme = "http"
    rest = str(url)
    pos = rest.find("://")
    if pos > 0:
        scheme = rest[:pos].lower()
        rest = rest[pos + 3:]
    pos = rest.find("/")
    if pos < 0:
        hostport = rest
        path = "/"
    else:
        hostport = rest[:pos]
        path = rest[pos:]
    port = 443 if scheme == "https" else 80
    host = hostport
    if ":" in hostport:
        parts = hostport.split(":", 1)
        host = parts[0]
        try:
            port = int(parts[1])
        except Exception:
            pass
    return scheme, host, port, path


def _header_value(head, name):
    lines = head.split(b"\r\n")
    key = (name.lower() + ":").encode()
    for i in range(1, len(lines)):
        low = lines[i].lower()
        if low.startswith(key):
            return lines[i][len(key):].strip().decode()
    return None


def _dechunk(data):
    out = bytearray()
    i = 0
    n = len(data)
    while i < n:
        j = data.find(b"\r\n", i)
        if j < 0:
            break
        line = data[i:j].split(b";")[0].strip()
        try:
            size = int(line, 16)
        except Exception:
            break
        if size == 0:
            break
        start = j + 2
        end = start + size
        if end > n:
            out.extend(data[start:n])
            break
        out.extend(data[start:end])
        i = end + 2
    return bytes(out)


def _http_get_once(url, timeout, headers):
    try:
        import socket
    except Exception as e:
        print("[hw] socket unavailable:", e)
        return None
    scheme, host, port, path = _parse_url(url)
    try:
        addr = socket.getaddrinfo(host, port)[0][-1]
    except Exception as e:
        print("[hw] dns failed:", e)
        return None
    sock = None
    try:
        sock = socket.socket()
        sock.settimeout(timeout)
        sock.connect(addr)
        if scheme == "https":
            try:
                import ssl
            except Exception:
                import ussl as ssl
            try:
                sock = ssl.wrap_socket(sock, server_hostname=host)
            except TypeError:
                sock = ssl.wrap_socket(sock)
        req = "GET " + path + " HTTP/1.1\r\n"
        req += "Host: " + host + "\r\n"
        req += "User-Agent: esp-os\r\n"
        req += "Accept: */*\r\n"
        req += "Connection: close\r\n"
        if headers:
            for key in headers:
                req += str(key) + ": " + str(headers[key]) + "\r\n"
        req += "\r\n"
        if hasattr(sock, "write"):
            sock.write(req.encode())
        else:
            sock.sendall(req.encode())
        chunks = []
        while True:
            try:
                if hasattr(sock, "read"):
                    data = sock.read(512)
                else:
                    data = sock.recv(512)
            except Exception:
                break
            if not data:
                break
            chunks.append(data)
        raw = b"".join(chunks)
    except Exception as e:
        print("[hw] http get failed:", e)
        try:
            sock.close()
        except Exception:
            pass
        return None
    try:
        sock.close()
    except Exception:
        pass
    sep = raw.find(b"\r\n\r\n")
    if sep < 0:
        return None
    head = raw[:sep]
    body = raw[sep + 4:]
    lines = head.split(b"\r\n")
    status = 0
    if lines:
        parts = lines[0].split()
        if len(parts) >= 2:
            try:
                status = int(parts[1])
            except Exception:
                status = 0
    return status, head, body


# ---------------------------------------------------------------------------
# Phone internet bridge (board -> phone over BLE UART -> phone WiFi/data)
# ---------------------------------------------------------------------------
_net_req_id = 0
_net_rx_buf = None


def _bridge_bt():
    """Return the shared BLE helper when a phone is connected."""
    try:
        import ble_bus
        bt = ble_bus.get_bt()
    except Exception:
        return None
    if bt is None or getattr(bt, "ble", None) is None:
        return None
    try:
        if not bt.is_connected():
            return None
    except Exception:
        pass
    return bt


def _bridge_send(bt, text):
    data = str(text).encode() + b"\n"
    i = 0
    while i < len(data):
        try:
            if not bt.send(data[i:i + 20]):
                return False
        except Exception:
            return False
        i += 20
        time.sleep_ms(2)
    return True


def _bridge_build(chunks, total):
    out = bytearray()
    pos = 0
    while True:
        if total >= 0 and pos >= total:
            return bytes(out[:total])
        piece = chunks.get(pos)
        if piece is None:
            return None
        if len(piece) == 0:
            return bytes(out[:total]) if total >= 0 else None
        out.extend(piece)
        pos += len(piece)


def _bridge_get(url, wait_s=8, total_s=180):
    """Fetch a URL through the phone app. Returns bytes or None.

    The board sends "NET <id> <url>" over BLE UART. The phone fetches the
    URL with its own WiFi or mobile data and sends back NETB chunks.
    """
    global _net_req_id, _net_rx_buf
    bt = _bridge_bt()
    if bt is None:
        return None
    if _net_rx_buf is None:
        _net_rx_buf = bytearray()
    _net_req_id += 1
    rid = str(_net_req_id)
    if not _bridge_send(bt, "NET " + rid + " " + str(url)):
        return None
    print("[hw] net via phone:", str(url)[:70])
    start = time.ticks_ms()
    first_ms = int(wait_s * 1000)
    max_ms = int(total_s * 1000)
    chunks = {}
    total = -1
    got_first = False
    rx = getattr(bt, "_received", None)
    while True:
        if rx:
            while rx:
                try:
                    piece = bytes(rx.pop(0))
                except Exception:
                    break
                _net_rx_buf.extend(piece)
            while True:
                pos = _net_rx_buf.find(b"\n")
                if pos < 0:
                    break
                line = bytes(_net_rx_buf[:pos]).decode().strip()
                del _net_rx_buf[:pos + 1]
                if not line:
                    continue
                parts = line.split(" ", 4)
                if parts[0] == "NETB" and len(parts) >= 4 and parts[1] == rid:
                    try:
                        off = int(parts[2])
                        tot = int(parts[3])
                        b64 = parts[4] if len(parts) >= 5 else ""
                        try:
                            import ubinascii as _b64
                        except Exception:
                            import binascii as _b64
                        raw = _b64.a2b_base64(b64.encode()) if b64 else b""
                    except Exception:
                        continue
                    total = tot
                    got_first = True
                    if total == 0:
                        return b""
                    chunks[off] = raw
                    built = _bridge_build(chunks, total)
                    if built is not None:
                        return built
                elif parts[0] == "NETE" and len(parts) >= 2 and parts[1] == rid:
                    print("[hw] net bridge error:", line[:80])
                    return None
        elapsed = time.ticks_diff(time.ticks_ms(), start)
        if not got_first and elapsed >= first_ms:
            print("[hw] net bridge timeout (no phone reply)")
            return None
        if elapsed >= max_ms:
            print("[hw] net bridge timeout")
            return None
        time.sleep_ms(10)


def _http_get_direct(url, timeout=10, headers=None):
    """Fetch a URL with the board WiFi. Returns text or None."""
    current = str(url)
    for _ in range(4):
        res = _http_get_once(current, timeout, headers)
        if res is None:
            return None
        status, head, body = res
        if status in (301, 302, 303, 307, 308):
            loc = _header_value(head, "location")
            if loc:
                if loc.startswith("http"):
                    current = loc
                else:
                    scheme, host, port, path = _parse_url(current)
                    if loc.startswith("/"):
                        current = scheme + "://" + host + loc
                    else:
                        base = path[:path.rfind("/") + 1] if "/" in path else "/"
                        current = scheme + "://" + host + base + loc
                continue
        if status != 200:
            print("[hw] HTTP error:", status)
            return None
        low = head.lower()
        if b"transfer-encoding" in low and b"chunked" in low:
            body = _dechunk(body)
        try:
            return body.decode("utf-8")
        except Exception:
            try:
                return body.decode()
            except Exception:
                return None
    print("[hw] too many redirects")
    return None


def http_get(url, timeout=10, headers=None):
    """Fetch a URL and return the body as text, or None on error.

    Uses board WiFi first. If that fails, asks the phone app to fetch it
    over Bluetooth (phone WiFi or mobile data).
    """
    text = _http_get_direct(url, timeout, headers)
    if text is not None:
        return text
    data = _bridge_get(url)
    if data is None:
        return None
    try:
        return data.decode("utf-8")
    except Exception:
        try:
            return data.decode()
        except Exception:
            return None


def _http_get_bytes_direct(url, timeout=10, headers=None):
    """Fetch a URL with the board WiFi. Returns bytes or None."""
    current = str(url)
    for _ in range(4):
        res = _http_get_once(current, timeout, headers)
        if res is None:
            return None
        status, head, body = res
        if status in (301, 302, 303, 307, 308):
            loc = _header_value(head, "location")
            if loc:
                if loc.startswith("http"):
                    current = loc
                else:
                    scheme, host, port, path = _parse_url(current)
                    if loc.startswith("/"):
                        current = scheme + "://" + host + loc
                    else:
                        base = path[:path.rfind("/") + 1] if "/" in path else "/"
                        current = scheme + "://" + host + base + loc
                continue
        if status != 200:
            print("[hw] HTTP error:", status)
            return None
        low = head.lower()
        if b"transfer-encoding" in low and b"chunked" in low:
            body = _dechunk(body)
        return bytes(body)
    print("[hw] too many redirects")
    return None


def http_get_bytes(url, timeout=10, headers=None):
    """Fetch a URL and return the raw body bytes, or None on error.

    Uses board WiFi first. If that fails, asks the phone app to fetch it.
    """
    data = _http_get_bytes_direct(url, timeout, headers)
    if data is not None:
        return data
    return _bridge_get(url)


def get_json(url, timeout=10, headers=None):
    """Fetch a URL and parse the JSON reply. Returns None on error."""
    text = http_get(url, timeout, headers)
    if text is None:
        return None
    try:
        return json.loads(text)
    except Exception as e:
        print("[hw] JSON parse failed:", e)
        return None


# ---------------------------------------------------------------------------
# Time (NTP)
# ---------------------------------------------------------------------------
class Time:
    """Clock helper with NTP sync and timezone offset."""

    def __init__(self, tz_offset_hours=0):
        self.tz_offset_hours = tz_offset_hours
        self.synced = False

    def _set_rtc(self, epoch):
        try:
            import machine
            tm = time.gmtime(epoch)
            weekday = tm[6] + 1
            try:
                machine.RTC().datetime(
                    (tm[0], tm[1], tm[2], weekday, tm[3], tm[4], tm[5], 0))
            except Exception:
                machine.RTC().datetime(
                    (tm[0], tm[1], tm[2], tm[6], tm[3], tm[4], tm[5], 0))
            return True
        except Exception as e:
            print("[hw] RTC set failed:", e)
            return False

    def sync(self, host="pool.ntp.org", tz_offset_hours=None, timeout_s=5):
        """Get time from an NTP server and set the board clock."""
        if tz_offset_hours is not None:
            self.tz_offset_hours = tz_offset_hours
        try:
            import socket
            import struct
        except Exception as e:
            print("[hw] NTP modules unavailable:", e)
            return False
        sock = None
        try:
            addr = socket.getaddrinfo(host, 123)[0][-1]
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.settimeout(timeout_s)
            packet = b"\x1b" + b"\x00" * 47
            sock.sendto(packet, addr)
            data, _addr = sock.recvfrom(48)
            if len(data) < 44:
                print("[hw] NTP reply too short")
                return False
            secs = struct.unpack(">I", data[40:44])[0] - 2208988800
            epoch = secs + int(self.tz_offset_hours * 3600)
            ok = self._set_rtc(epoch)
            self.synced = ok
            if ok:
                print("[hw] time synced:", self.format())
            return ok
        except Exception as e:
            print("[hw] time sync failed:", e)
            return False
        finally:
            try:
                if sock is not None:
                    sock.close()
            except Exception:
                pass

    def now(self):
        """Return the current local time tuple."""
        return time.localtime()

    def epoch(self):
        try:
            return int(time.time())
        except Exception:
            return 0

    def is_synced(self):
        return self.synced

    def format(self, fmt="%Y-%m-%d %H:%M:%S"):
        """Format the current local time. Supports Y m d H M S."""
        t = time.localtime()
        out = str(fmt)
        out = out.replace("%Y", "%04d" % t[0])
        out = out.replace("%m", "%02d" % t[1])
        out = out.replace("%d", "%02d" % t[2])
        out = out.replace("%H", "%02d" % t[3])
        out = out.replace("%M", "%02d" % t[4])
        out = out.replace("%S", "%02d" % t[5])
        return out


# ---------------------------------------------------------------------------
# Saved app settings (settings.json in the app folder)
# ---------------------------------------------------------------------------
SETTINGS_PATH = (_folder.rstrip("/") + "/settings.json") if _folder else "settings.json"


def load_settings(defaults=None):
    """Load settings.json and apply it over defaults."""
    data = {}
    if isinstance(defaults, dict):
        for key in defaults:
            data[key] = defaults[key]
    try:
        with open(SETTINGS_PATH, "r") as f:
            saved = json.load(f)
        if isinstance(saved, dict):
            for key in saved:
                data[key] = saved[key]
    except Exception:
        pass
    return data


def save_settings(values):
    """Save app settings to settings.json in the app folder."""
    if not isinstance(values, dict):
        print("[hw] settings must be a dict")
        return False
    try:
        import os
        tmp = SETTINGS_PATH + ".tmp"
        with open(tmp, "w") as f:
            json.dump(values, f)
        try:
            os.rename(tmp, SETTINGS_PATH)
        except Exception:
            with open(SETTINGS_PATH, "w") as f:
                json.dump(values, f)
            try:
                os.remove(tmp)
            except Exception:
                pass
        return True
    except Exception as e:
        print("[hw] cannot save settings:", e)
        return False


# ---------------------------------------------------------------------------
# Power
# ---------------------------------------------------------------------------
class Power:
    """Sleep, wake and reset helpers."""

    def deep_sleep(self, seconds=None, wake_on_boot=True):
        """Sleep until reset, timer seconds, or BOOT button press."""
        try:
            import machine
            if wake_on_boot and Pin is not None:
                try:
                    import esp32
                    esp32.wake_on_ext0(Pin(BOOT_BUTTON), 0)
                except Exception:
                    pass
            if seconds is None:
                machine.deepsleep()
            else:
                ms = max(1, int(float(seconds) * 1000))
                machine.deepsleep(ms)
            return True
        except Exception as e:
            print("[hw] deep sleep failed:", e)
            return False

    def light_sleep(self, seconds):
        """Light sleep for the given number of seconds."""
        try:
            import machine
            machine.lightsleep(max(0, int(float(seconds) * 1000)))
            return True
        except Exception as e:
            print("[hw] light sleep failed:", e)
            return False

    def reset(self):
        """Hard reset the board."""
        try:
            import machine
            machine.reset()
            return True
        except Exception as e:
            print("[hw] reset failed:", e)
            return False

    def soft_reset(self):
        """Restart MicroPython without a full reset."""
        try:
            import machine
            machine.soft_reset()
            return True
        except Exception as e:
            print("[hw] soft reset failed:", e)
            return False

    def wake_reason(self):
        """Return the machine reset cause value."""
        try:
            import machine
            return machine.reset_cause()
        except Exception:
            return -1


# ---------------------------------------------------------------------------
# Device information
# ---------------------------------------------------------------------------
def storage(path="/"):
    """Return flash storage use in bytes: total, free, used, percent."""
    result = {"path": path, "total": 0, "free": 0, "used": 0, "percent": 0}
    try:
        import os
        if hasattr(os, "statvfs"):
            stat = os.statvfs(path)
        else:
            import uos
            stat = uos.statvfs(path)
        block = stat[1] if len(stat) > 1 and stat[1] else stat[0]
        total = stat[2] * block
        free = stat[3] * block
        used = total - free
        if used < 0:
            used = 0
        result["total"] = total
        result["free"] = free
        result["used"] = used
        result["percent"] = (used * 100 // total) if total else 0
    except Exception as e:
        print("[hw] storage read failed:", e)
    return result


def memory():
    """Return RAM use in bytes: total, free, used, percent."""
    result = {"total": 0, "free": 0, "used": 0, "percent": 0}
    try:
        import gc
        free = gc.mem_free()
        used = gc.mem_alloc()
        total = free + used
        result["total"] = total
        result["free"] = free
        result["used"] = used
        result["percent"] = (used * 100 // total) if total else 0
    except Exception as e:
        print("[hw] memory read failed:", e)
    return result


def format_bytes(value):
    """Turn a byte count into a short text like '1.2 MB'."""
    try:
        value = float(value)
    except Exception:
        return "--"
    if value < 1024:
        return "%d B" % int(value)
    if value < 1024 * 1024:
        return "%.1f KB" % (value / 1024.0)
    return "%.1f MB" % (value / (1024.0 * 1024.0))


class DeviceInfo:
    """Read board, firmware, chip ID, flash storage, and RAM information."""

    def __init__(self):
        self.board = getattr(config, "BOARD", "ESP32-S3") if config is not None else "ESP32-S3"

    def firmware(self):
        """Return the MicroPython system, version, and build text."""
        try:
            import os
            info = os.uname()
            parts = []
            for item in info:
                parts.append(str(item))
            return " ".join(parts)
        except Exception:
            try:
                return "%s %s" % (sys.implementation.name, sys.implementation.version)
            except Exception:
                return "unknown"

    def unique_id(self):
        """Return the chip unique ID as a hex string."""
        try:
            import machine
            raw = machine.unique_id()
            out = ""
            for b in raw:
                out += "%02x" % b
            return out
        except Exception:
            return ""

    def frequency(self):
        """Return the CPU clock in Hz, or 0 if unknown."""
        try:
            import machine
            return int(machine.freq())
        except Exception:
            return 0

    def uptime_ms(self):
        """Milliseconds since the board started (may wrap after long uptime)."""
        try:
            return int(time.ticks_ms())
        except Exception:
            return 0

    def storage(self, path="/"):
        return storage(path)

    def memory(self):
        return memory()

    def info(self):
        """Return one dict with all device information."""
        return {
            "board": self.board,
            "firmware": self.firmware(),
            "unique_id": self.unique_id(),
            "frequency": self.frequency(),
            "storage": self.storage(),
            "memory": self.memory(),
            "uptime_ms": self.uptime_ms(),
        }


# ---------------------------------------------------------------------------
# Shared I2C bus for the audio codecs
# ---------------------------------------------------------------------------
def _i2c_bus():
    """Reuse the touch I2C bus when it exists, else make one."""
    try:
        import launcher
        dev = getattr(launcher, "_input", None)
        if dev is not None and getattr(dev, "i2c", None) is not None:
            return dev.i2c
    except Exception:
        pass
    if I2C is None or Pin is None:
        raise RuntimeError("I2C not available")
    return I2C(0, sda=Pin(I2C_SDA), scl=Pin(I2C_SCL), freq=400000)


def _codec_power_on():
    """Turn on the active-high LDO that feeds ES8311 and ES7210."""
    if Pin is None:
        raise RuntimeError("machine.Pin not available")
    ldo = Pin(CODEC_LDO, Pin.OUT)
    ldo.value(1)
    time.sleep_ms(30)
    return ldo


# ---------------------------------------------------------------------------
# Speaker (ES8311)
# ---------------------------------------------------------------------------
class Speaker:
    """Tone and PCM playback through the ES8311 codec (16 kHz, 16-bit mono).

    Pass volume 0..100 at creation. Use tone() for a beep, or write()/play()
    for your own 16-bit mono PCM data.
    """

    SAMPLE_RATE = 16000

    def __init__(self, volume=80, rate=SAMPLE_RATE):
        if int(rate) != self.SAMPLE_RATE:
            raise ValueError("Speaker supports 16000 Hz only")
        self.rate = self.SAMPLE_RATE
        self.i2c = None
        self.i2s = None
        self.amp = None
        self.ldo = None
        self.ready_flag = False
        try:
            self.amp = Pin(AMP_EN, Pin.OUT)
            self.amp.value(0)
            self.ldo = _codec_power_on()
            self.i2c = _i2c_bus()
            self._init_es8311(int(volume))
            self._open_i2s()
            self.ready_flag = True
            print("[hw] speaker ready")
        except Exception as e:
            print("[hw] speaker init failed:", e)
            self.close()

    def _w(self, reg, value):
        self.i2c.writeto_mem(ES8311_ADDR, reg, bytes([value & 0xFF]))

    def _r(self, reg):
        return self.i2c.readfrom_mem(ES8311_ADDR, reg, 1)[0]

    def _init_es8311(self, volume):
        w = self._w
        # Reset and choose external clocks (slave mode, MCLK from ESP32).
        w(0x00, 0x1F)
        time.sleep_ms(20)
        w(0x00, 0x00)
        w(0x00, 0x80)
        # 4.096 MHz MCLK -> 16 kHz, 16-bit, I2S.
        w(0x44, 0x08)
        w(0x01, 0x30)
        w(0x02, 0x00)
        w(0x03, 0x10)
        w(0x16, 0x24)
        w(0x04, 0x10)
        w(0x05, 0x00)
        w(0x0B, 0x00)
        w(0x0C, 0x00)
        w(0x10, 0x1F)
        w(0x11, 0x7F)
        w(0x00, 0x80)
        w(0x01, 0x3F)
        w(0x13, 0x10)
        w(0x1B, 0x0A)
        w(0x1C, 0x6A)
        w(0x02, 0x00)
        w(0x05, 0x00)
        w(0x03, 0x10)
        w(0x04, 0x10)
        w(0x07, 0x00)
        w(0x08, 0xFF)
        w(0x06, 0x03)
        w(0x09, 0x0C)
        w(0x0A, 0x0C)
        w(0x17, 0xBF)
        w(0x0E, 0x02)
        w(0x12, 0x00)
        w(0x14, 0x1A)
        w(0x0D, 0x01)
        w(0x15, 0x40)
        w(0x37, 0x08)
        w(0x45, 0x00)
        self.volume(volume)
        self.mute(False)
        time.sleep_ms(20)
        if self.amp is not None:
            self.amp.value(1)
        time.sleep_ms(20)

    def _open_i2s(self):
        if I2S is None:
            raise RuntimeError("machine.I2S not available")
        sck = Pin(I2S_BCLK)
        ws = Pin(I2S_WS)
        sd = Pin(I2S_DOUT)
        mck = Pin(I2S_MCLK)
        try:
            self.i2s = I2S(
                0,
                sck=sck, ws=ws, sd=sd, mck=mck,
                mode=I2S.TX,
                bits=16,
                format=I2S.MONO,
                rate=self.rate,
                ibuf=8192,
            )
        except TypeError:
            print("[hw] I2S mck pin not supported; audio may not work")
            self.i2s = I2S(
                0,
                sck=sck, ws=ws, sd=sd,
                mode=I2S.TX,
                bits=16,
                format=I2S.MONO,
                rate=self.rate,
                ibuf=8192,
            )

    def volume(self, percent):
        """Set speaker volume from 0 to 100."""
        if self.i2c is None:
            return False
        pct = max(0, min(100, int(percent)))
        value = 0 if pct == 0 else (pct * 256 // 100) - 1
        try:
            self._w(0x32, value)
            return True
        except Exception:
            return False

    def mute(self, on=True):
        """Mute or unmute the speaker."""
        if self.i2c is None:
            return False
        try:
            value = self._r(0x31) & 0x9F
            if on:
                value |= 0x60
            self._w(0x31, value)
            return True
        except Exception:
            return False

    def write(self, data):
        """Write raw 16-bit mono PCM bytes to the speaker."""
        if not self.ready_flag or self.i2s is None:
            return 0
        return self.i2s.write(data)

    def play(self, data):
        """Play raw 16-bit mono PCM data (same as write)."""
        return self.write(data)

    def tone(self, freq=440, ms=200, volume=None):
        """Play a sine tone. Example: speaker.tone(880, 300)."""
        if not self.ready_flag or self.i2s is None:
            return False
        if volume is not None:
            self.volume(volume)
        try:
            import math
            import array
        except Exception:
            return False
        freq = float(freq)
        if freq <= 0:
            freq = 1.0
        total = int(self.rate * int(ms) // 1000)
        if total <= 0:
            return True
        step = 2.0 * 3.141592653589793 * freq / self.rate
        phase = 0.0
        chunk = 256
        left = total
        done = 0
        fade = 80
        while left > 0:
            n = chunk if left > chunk else left
            buf = array.array("h", [0] * n)
            for i in range(n):
                amp = 12000.0
                if done + i < fade:
                    amp = amp * (done + i) / fade
                remain = total - (done + i)
                if remain < fade:
                    amp = amp * remain / fade
                buf[i] = int(amp * math.sin(phase))
                phase += step
            self.i2s.write(buf)
            done += n
            left -= n
        return True

    def close(self):
        """Stop playback and release the I2S bus."""
        if self.amp is not None:
            try:
                self.amp.value(0)
            except Exception:
                pass
        if self.i2s is not None:
            try:
                self.i2s.deinit()
            except Exception:
                pass
            self.i2s = None
        self.ready_flag = False


# ---------------------------------------------------------------------------
# Microphones (ES7210)
# ---------------------------------------------------------------------------
class Mic:
    """Record from the on-board microphones (16 kHz, 16-bit stereo).

    Mic 1 is the left channel and Mic 2 is the right channel.
    Use read() for a small block, record(ms) for a timed clip, and level()
    for a simple sound level (0..32767).
    """

    SAMPLE_RATE = 16000

    def __init__(self, gain_db=30, rate=SAMPLE_RATE):
        if int(rate) != self.SAMPLE_RATE:
            raise ValueError("Mic supports 16000 Hz only")
        self.rate = self.SAMPLE_RATE
        self.i2c = None
        self.i2s = None
        self.ldo = None
        self.ready_flag = False
        try:
            self.ldo = _codec_power_on()
            self.i2c = _i2c_bus()
            self._init_es7210(int(gain_db))
            self._open_i2s()
            self.ready_flag = True
            print("[hw] mic ready")
        except Exception as e:
            print("[hw] mic init failed:", e)
            self.close()

    def _w(self, reg, value):
        self.i2c.writeto_mem(ES7210_ADDR, reg, bytes([value & 0xFF]))

    def _r(self, reg):
        return self.i2c.readfrom_mem(ES7210_ADDR, reg, 1)[0]

    def _update(self, reg, mask, value):
        old = self._r(reg)
        self._w(reg, (old & ~mask) | (value & mask))

    @staticmethod
    def _gain_value(db):
        if db < 0:
            db = 0
        if db > 37:
            db = 37
        if db <= 33:
            return int((db + 0.5) / 3)
        if db < 34.5:
            return 12
        if db < 36.5:
            return 13
        return 14

    def _init_es7210(self, gain_db):
        w = self._w
        # Reset.
        w(0x00, 0xFF)
        time.sleep_ms(5)
        w(0x00, 0x32)
        w(0x01, 0x3F)
        w(0x09, 0x30)
        w(0x0A, 0x30)
        # High-pass filters for all ADCs.
        w(0x23, 0x2A)
        w(0x22, 0x0A)
        w(0x20, 0x0A)
        w(0x21, 0x2A)
        # Slave mode (ESP32 supplies MCLK, BCLK and WS).
        self._update(0x08, 0x01, 0x00)
        # Analog power and microphone bias.
        w(0x40, 0xC3)
        w(0x41, 0x70)
        w(0x42, 0x70)
        # 16-bit I2S, MIC1/MIC2 on SDOUT1 (non-TDM stereo).
        w(0x11, 0x60)
        w(0x12, 0x00)
        # 4.096 MHz MCLK -> 16 kHz.
        w(0x02, 0xC1)
        w(0x07, 0x20)
        w(0x04, 0x01)
        w(0x05, 0x00)
        # Clear gain power bits, then select MIC1 and MIC2.
        for reg in (0x43, 0x44, 0x45, 0x46):
            self._update(reg, 0x10, 0x00)
        w(0x4B, 0xFF)
        w(0x4C, 0xFF)
        self._update(0x01, 0x0B, 0x00)   # MIC1
        w(0x4B, 0x00)
        self._update(0x43, 0x10, 0x10)
        self._update(0x01, 0x0B, 0x00)   # MIC2
        w(0x4B, 0x00)
        self._update(0x44, 0x10, 0x10)
        gv = self._gain_value(gain_db)
        self._update(0x43, 0x0F, gv)
        self._update(0x44, 0x0F, gv)
        # Power on.
        w(0x47, 0x08)
        w(0x48, 0x08)
        w(0x49, 0x08)
        w(0x4A, 0x08)
        w(0x06, 0x04)
        w(0x4B, 0x0F)
        w(0x4C, 0x0F)
        w(0x00, 0x71)
        w(0x00, 0x41)
        time.sleep_ms(20)

    def _open_i2s(self):
        if I2S is None:
            raise RuntimeError("machine.I2S not available")
        sck = Pin(I2S_BCLK)
        ws = Pin(I2S_WS)
        sd = Pin(I2S_DIN)
        mck = Pin(I2S_MCLK)
        try:
            self.i2s = I2S(
                1,
                sck=sck, ws=ws, sd=sd, mck=mck,
                mode=I2S.RX,
                bits=16,
                format=I2S.STEREO,
                rate=self.rate,
                ibuf=8192,
            )
        except TypeError:
            print("[hw] I2S mck pin not supported; audio may not work")
            self.i2s = I2S(
                1,
                sck=sck, ws=ws, sd=sd,
                mode=I2S.RX,
                bits=16,
                format=I2S.STEREO,
                rate=self.rate,
                ibuf=8192,
            )

    def gain(self, db):
        """Set microphone gain in dB (0 to 37)."""
        if self.i2c is None:
            return False
        gv = self._gain_value(int(db))
        try:
            self._update(0x43, 0x0F, gv)
            self._update(0x44, 0x0F, gv)
            return True
        except Exception:
            return False

    def read(self, frames=256):
        """Read stereo 16-bit PCM. Returns bytes (4 bytes per frame)."""
        if not self.ready_flag or self.i2s is None:
            return b""
        buf = bytearray(int(frames) * 4)
        try:
            self.i2s.readinto(buf)
            return buf
        except Exception:
            return b""

    def record(self, ms=1000):
        """Record a clip. Returns stereo 16-bit PCM bytes."""
        if not self.ready_flag or self.i2s is None:
            return b""
        frames = int(self.rate * int(ms) // 1000)
        if frames <= 0:
            return b""
        buf = bytearray(frames * 4)
        try:
            self.i2s.readinto(buf)
            return buf
        except Exception:
            return b""

    def level(self):
        """Return the peak sound level from 0 to 32767."""
        data = self.read(128)
        peak = 0
        n = len(data) - (len(data) % 2)
        for i in range(0, n, 2):
            value = data[i] | (data[i + 1] << 8)
            if value >= 32768:
                value -= 65536
            if value < 0:
                value = -value
            if value > peak:
                peak = value
        return peak

    def close(self):
        """Stop recording and release the I2S bus."""
        if self.i2s is not None:
            try:
                self.i2s.deinit()
            except Exception:
                pass
            self.i2s = None
        self.ready_flag = False
