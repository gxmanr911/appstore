"""Display helpers for esp-OS (Waveshare ESP32-S3-Touch-AMOLED-1.43C).

Based on the working drivers in the Examples folder:
  - Examples/display.py  (defensive QSPI AMOLED init, 1.43C pinout)
  - Examples/ui_test.py  (fill/clip/text helper patterns)
  - Examples/show_png.py (RGB565 blit patterns)

Every drawing function is safe to call before init(); it simply does nothing
and prints to the console instead. That keeps the launcher usable when the
board firmware lacks the amoled driver (e.g. while developing on a PC).
"""

import time

from machine import Pin, SPI

import settings as config

_disp = None
_verbose = True
# Software rotation state (used when driver rotation is unavailable).
_rot = 0
_soft_rot = False


def _apply_rot(x, y, w=0, h=0):
    """Map logical rect (x, y, w, h) to physical rect for current rotation."""
    if not _soft_rot:
        return x, y, w, h
    if _rot == 180:
        return config.WIDTH - x - w, config.HEIGHT - y - h, w, h
    if _rot == 90:
        # Clockwise: logical top-left goes to the physical top-right.
        return config.HEIGHT - y - h, x, h, w
    if _rot == 270:
        # Counter-clockwise: logical top-left goes to the physical bottom-left.
        return y, config.WIDTH - x - w, h, w
    return x, y, w, h


def _apply_rot_point(x, y):
    if not _soft_rot:
        return x, y
    if _rot == 180:
        return config.WIDTH - 1 - x, config.HEIGHT - 1 - y
    if _rot == 90:
        return config.HEIGHT - 1 - y, x
    if _rot == 270:
        return y, config.WIDTH - 1 - x
    return x, y


def _rot_buf(buf, w, h, rot):
    """Return a new RGB565 buffer rotated by rot degrees. Returns (buf, w, h)."""
    if rot == 0:
        return buf, w, h
    mv = memoryview(buf)
    n = w * h
    out = bytearray(n * 2)
    if rot == 180:
        for i in range(n):
            si = (n - 1 - i) * 2
            di = i * 2
            out[di] = mv[si]
            out[di + 1] = mv[si + 1]
        return out, w, h
    if rot == 90:
        # Physical size is h x w. Physical (h-1-y, x) comes from logical (x, y).
        for y in range(h):
            row = y * w * 2
            for x in range(w):
                si = row + x * 2
                di = (x * h + (h - 1 - y)) * 2
                out[di] = mv[si]
                out[di + 1] = mv[si + 1]
        return out, h, w
    if rot == 270:
        # Physical size is h x w. Physical (y, w-1-x) comes from logical (x, y).
        for y in range(h):
            row = y * w * 2
            for x in range(w):
                si = row + x * 2
                di = ((w - 1 - x) * h + y) * 2
                out[di] = mv[si]
                out[di + 1] = mv[si + 1]
        return out, h, w
    return buf, w, h


def rgb565(r, g, b):
    return ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)


def color(rgb_tuple):
    return rgb565(rgb_tuple[0], rgb_tuple[1], rgb_tuple[2])


def _call(names, *args):
    if _disp is None:
        return False
    for name in names:
        fn = getattr(_disp, name, None)
        if fn is None:
            continue
        try:
            fn(*args)
            return True
        except TypeError:
            continue
        except Exception as e:
            if _verbose:
                print("[display] %s failed: %s" % (name, e))
            continue
    return False


def init():
    """Initialize the AMOLED panel. Returns the driver object or None."""
    global _disp
    if _disp is not None:
        return _disp

    try:
        import amoled
    except Exception as e:
        print("[display] amoled driver not available: %s" % e)
        print("[display] launcher will run in console-only mode")
        return None

    last_error = None
    for panel_type in config.PANEL_TYPES:
        try:
            spi = SPI(
                config.SPI_BUS,
                baudrate=config.SPI_BAUDRATE,
                polarity=0,
                phase=0,
                sck=Pin(config.LCD_SCK),
                mosi=None,
                miso=None,
            )
            panel = amoled.QSPIPanel(
                spi=spi,
                data=(Pin(config.LCD_D0), Pin(config.LCD_D1),
                      Pin(config.LCD_D2), Pin(config.LCD_D3)),
                dc=Pin(config.LCD_D1),
                cs=Pin(config.LCD_CS),
                pclk=config.SPI_BAUDRATE,
                width=config.WIDTH,
                height=config.HEIGHT,
            )
            disp = amoled.AMOLED(
                panel,
                type=panel_type,
                reset=Pin(config.LCD_RST),
                bpp=16,
                auto_refresh=True,
            )
            if hasattr(disp, "reset"):
                disp.reset()
            if hasattr(disp, "init"):
                disp.init()
            # Apply rotation (180° fixes upside-down mounting).
            rot = int(getattr(config, "DISPLAY_ROTATION", 0)) % 360
            mode = str(getattr(config, "ROTATION_MODE", "software")).lower()
            applied = False
            if mode == "driver" and rot:
                for name in ("rotation", "set_rotation", "rotate", "set_rotation_degrees"):
                    fn = getattr(disp, name, None)
                    if fn is None:
                        continue
                    try:
                        if rot in (0, 90, 180, 270):
                            try:
                                fn(rot)
                                applied = True
                            except Exception:
                                fn(rot // 90)
                                applied = True
                        else:
                            fn(rot)
                            applied = True
                        print("[display] rotation applied by driver:", rot, "via", name)
                        break
                    except Exception as e:
                        print("[display] rotation", name, "failed:", e)
            config.ROTATION_APPLIED = applied
            global _rot, _soft_rot
            if rot not in (0, 90, 180, 270):
                print("[display] unsupported rotation %s; use 0, 90, 180 or 270" % rot)
                rot = 0
            _rot = rot
            # Software rotation is reliable on this driver (no native rotation API).
            wanted = rot in (90, 180, 270)
            _soft_rot = (mode == "software" and wanted) or ((not applied) and wanted and mode != "none")
            config.EFFECTIVE_ROTATION = rot if (_soft_rot or applied) else 0
            if _soft_rot:
                print("[display] using software rotation %d" % rot)
            elif not applied and rot and mode == "driver":
                print("[display] driver rotation unavailable; set rotation_mode to software")
            _apply_brightness(disp)
            _disp = disp
            print("[display] initialized (panel type=%s)" % panel_type)
            return _disp
        except Exception as e:
            last_error = e
            print("[display] panel type %s failed: %s" % (panel_type, e))

    print("[display] init failed: %s" % last_error)
    return None


def brightness_percent():
    try:
        return max(0, min(100, int(getattr(config, "BRIGHTNESS", 100))))
    except Exception:
        return 100


def _apply_brightness(disp):
    """Apply the configured backlight brightness (0..100 percent)."""
    pct = brightness_percent()
    raw = (pct * 255 + 50) // 100
    for name in ("brightness", "set_brightness"):
        fn = getattr(disp, name, None)
        if fn is None:
            continue
        try:
            fn(raw)
            print("[display] brightness: %d%% (%d)" % (pct, raw))
            return True
        except Exception as e:
            print("[display] %s failed: %s" % (name, e))
    return False


def set_brightness(percent):
    """Change backlight brightness at runtime (0..100 percent)."""
    global _disp
    try:
        pct = max(0, min(100, int(percent)))
    except Exception:
        return False
    config.BRIGHTNESS = pct
    if _disp is None:
        return False
    return _apply_brightness(_disp)


def set_rotation(rot):
    """Change software rotation at runtime. Returns effective rotation."""
    global _rot, _soft_rot
    rot = int(rot) % 360
    if rot not in (0, 90, 180, 270):
        rot = 0
    mode = str(getattr(config, "ROTATION_MODE", "software")).lower()
    wanted = rot in (90, 180, 270)
    applied = bool(getattr(config, "ROTATION_APPLIED", False))
    _rot = rot
    _soft_rot = (mode == "software" and wanted) or (
        (not applied) and wanted and mode != "none")
    effective = rot if (_soft_rot or (mode == "driver" and applied)) else 0
    config.DISPLAY_ROTATION = rot
    config.EFFECTIVE_ROTATION = effective
    return effective


def ready():
    return _disp is not None


def refresh():
    _call(("show", "refresh", "flush"))


def fill(rgb):
    if not _call(("fill", "fill_screen"), rgb):
        _call(("fill_rect",), 0, 0, config.WIDTH, config.HEIGHT, rgb)


def fill_rect(x, y, w, h, rgb):
    if w <= 0 or h <= 0 or _disp is None:
        return
    # integerize and clip
    x = int(x); y = int(y); w = int(w); h = int(h)
    if x < 0:
        w += x
        x = 0
    if y < 0:
        h += y
        y = 0
    if x + w > config.WIDTH:
        w = config.WIDTH - x
    if y + h > config.HEIGHT:
        h = config.HEIGHT - y
    if w <= 0 or h <= 0:
        return

    # Full-screen fast path (rotation-invariant).
    if x == 0 and y == 0 and w >= config.WIDTH and h >= config.HEIGHT:
        if _call(("fill", "fill_screen"), rgb):
            return
        w, h = config.WIDTH, config.HEIGHT

    # This panel/driver can glitch on odd coords/sizes. Expand outward to even
    # bounds so we don't leave 1px gaps ("black lines").
    x2 = x - (x % 2)
    y2 = y - (y % 2)
    x_end = x + w
    y_end = y + h
    if x_end % 2:
        x_end += 1
    if y_end % 2:
        y_end += 1
    # clamp to screen (screen is even-sized: 466x466)
    if x2 < 0:
        x2 = 0
    if y2 < 0:
        y2 = 0
    max_w = config.WIDTH - (config.WIDTH % 2)
    max_h = config.HEIGHT - (config.HEIGHT % 2)
    if x_end > max_w:
        x_end = max_w
    if y_end > max_h:
        y_end = max_h
    w2 = x_end - x2
    h2 = y_end - y2
    if w2 <= 0 or h2 <= 0:
        return
    # ensure even size (should already be)
    if w2 % 2:
        if x2 > 0:
            x2 -= 1
            w2 += 1
        else:
            w2 -= 1
    if h2 % 2:
        if y2 > 0:
            y2 -= 1
            h2 += 1
        else:
            h2 -= 1
    if w2 <= 0 or h2 <= 0:
        return

    rx, ry, w2, h2 = _apply_rot(x2, y2, w2, h2)
    rx = int(rx); ry = int(ry); w2 = int(w2); h2 = int(h2)

    # Rotation should preserve evenness for even screen sizes, but be defensive.
    if rx % 2:
        if rx > 0:
            rx -= 1
            if rx + w2 < config.WIDTH:
                w2 += 1
        else:
            rx += 1
            w2 -= 1
    if ry % 2:
        if ry > 0:
            ry -= 1
            if ry + h2 < config.HEIGHT:
                h2 += 1
        else:
            ry += 1
            h2 -= 1
    if rx < 0:
        rx = 0
    if ry < 0:
        ry = 0
    if rx + w2 > config.WIDTH:
        w2 = config.WIDTH - rx
    if ry + h2 > config.HEIGHT:
        h2 = config.HEIGHT - ry
    if w2 % 2:
        w2 -= 1
    if h2 % 2:
        h2 -= 1
    if w2 <= 0 or h2 <= 0:
        return

    if _call(("fill_rect",), rx, ry, w2, h2, rgb):
        return
    px = getattr(_disp, "pixel", None)
    if px is not None:
        for yy in range(y2, y2 + h2):
            for xx in range(x2, x2 + w2):
                try:
                    pxx, pyy = _apply_rot_point(xx, yy)
                    px(int(pxx), int(pyy), rgb)
                except Exception:
                    return


def rounded_rect(x, y, w, h, r, rgb):
    """Filled rounded rectangle using only fill_rect (works on dobodu driver)."""
    if w <= 0 or h <= 0 or _disp is None:
        return
    if r < 1:
        fill_rect(x, y, w, h, rgb)
        return
    if r * 2 > w:
        r = w // 2
    if r * 2 > h:
        r = h // 2

    fill_rect(x + r, y, w - 2 * r, h, rgb)
    fill_rect(x, y + r, w, h - 2 * r, rgb)

    for dy in range(-r, r + 1):
        limit = r * r - dy * dy
        half = 0
        while (half + 1) * (half + 1) <= limit:
            half += 1
        span = half * 2 + 1
        fill_rect(x + r - half, y + r + dy, span, 1, rgb)
        fill_rect(x + w - r - half - 1, y + r + dy, span, 1, rgb)


def outline_round(x, y, w, h, r, rgb, thickness=2):
    """Rounded rectangle outline (four flat edges + four corner arcs)."""
    t = max(1, thickness)
    fill_rect(x + r, y, w - 2 * r, t, rgb)
    fill_rect(x + r, y + h - t, w - 2 * r, t, rgb)
    fill_rect(x, y + r, t, h - 2 * r, rgb)
    fill_rect(x + w - t, y + r, t, h - 2 * r, rgb)

    for dy in range(-r, r + 1):
        limit = r * r - dy * dy
        half = 0
        while (half + 1) * (half + 1) <= limit:
            half += 1
        inner = half - t + 1
        if inner < 0:
            inner = 0
        yy = y + r + dy
        fill_rect(x + r - half, yy, half - inner + 1, 1, rgb)
        fill_rect(x + w - r + inner - 1, yy, half - inner + 1, 1, rgb)



# Minimal 5x7 bitmap font (ASCII 32..126). Each char is 5 columns, LSB=top.
# Stored as a single bytes object: 95 chars * 5 bytes = 475 bytes.
_FONT_W = 5
_FONT_H = 7
_FONT = (
    b"\x00\x00\x00\x00\x00"  # space
    b"\x00\x00\x5f\x00\x00"  # !
    b"\x00\x07\x00\x07\x00"  # "
    b"\x14\x7f\x14\x7f\x14"  # #
    b"\x24\x2a\x7f\x2a\x12"  # $
    b"\x23\x13\x08\x64\x62"  # %
    b"\x36\x49\x55\x22\x50"  # &
    b"\x00\x05\x03\x00\x00"  # '
    b"\x00\x1c\x22\x41\x00"  # (
    b"\x00\x41\x22\x1c\x00"  # )
    b"\x14\x08\x3e\x08\x14"  # *
    b"\x08\x08\x3e\x08\x08"  # +
    b"\x00\x50\x30\x00\x00"  # ,
    b"\x08\x08\x08\x08\x08"  # -
    b"\x00\x60\x60\x00\x00"  # .
    b"\x20\x10\x08\x04\x02"  # /
    b"\x3e\x51\x49\x45\x3e"  # 0
    b"\x00\x42\x7f\x40\x00"  # 1
    b"\x42\x61\x51\x49\x46"  # 2
    b"\x21\x41\x45\x4b\x31"  # 3
    b"\x18\x14\x12\x7f\x10"  # 4
    b"\x27\x45\x45\x45\x39"  # 5
    b"\x3c\x4a\x49\x49\x30"  # 6
    b"\x01\x71\x09\x05\x03"  # 7
    b"\x36\x49\x49\x49\x36"  # 8
    b"\x06\x49\x49\x29\x1e"  # 9
    b"\x00\x36\x36\x00\x00"  # :
    b"\x00\x56\x36\x00\x00"  # ;
    b"\x08\x14\x22\x41\x00"  # <
    b"\x14\x14\x14\x14\x14"  # =
    b"\x00\x41\x22\x14\x08"  # >
    b"\x02\x01\x51\x09\x06"  # ?
    b"\x32\x49\x79\x41\x3e"  # @
    b"\x7e\x11\x11\x11\x7e"  # A
    b"\x7f\x49\x49\x49\x36"  # B
    b"\x3e\x41\x41\x41\x22"  # C
    b"\x7f\x41\x41\x22\x1c"  # D
    b"\x7f\x49\x49\x49\x41"  # E
    b"\x7f\x09\x09\x09\x01"  # F
    b"\x3e\x41\x49\x49\x7a"  # G
    b"\x7f\x08\x08\x08\x7f"  # H
    b"\x00\x41\x7f\x41\x00"  # I
    b"\x20\x40\x41\x3f\x01"  # J
    b"\x7f\x08\x14\x22\x41"  # K
    b"\x7f\x40\x40\x40\x40"  # L
    b"\x7f\x02\x0c\x02\x7f"  # M
    b"\x7f\x04\x08\x10\x7f"  # N
    b"\x3e\x41\x41\x41\x3e"  # O
    b"\x7f\x09\x09\x09\x06"  # P
    b"\x3e\x41\x51\x21\x5e"  # Q
    b"\x7f\x09\x19\x29\x46"  # R
    b"\x46\x49\x49\x49\x31"  # S
    b"\x01\x01\x7f\x01\x01"  # T
    b"\x3f\x40\x40\x40\x3f"  # U
    b"\x1f\x20\x40\x20\x1f"  # V
    b"\x3f\x40\x38\x40\x3f"  # W
    b"\x63\x14\x08\x14\x63"  # X
    b"\x07\x08\x70\x08\x07"  # Y
    b"\x61\x51\x49\x45\x43"  # Z
    b"\x00\x7f\x41\x41\x00"  # [
    b"\x02\x04\x08\x10\x20"  # backslash
    b"\x00\x41\x41\x7f\x00"  # ]
    b"\x04\x02\x01\x02\x04"  # ^
    b"\x40\x40\x40\x40\x40"  # _
    b"\x00\x01\x02\x04\x00"  # `
    b"\x20\x54\x54\x54\x78"  # a
    b"\x7f\x48\x44\x44\x38"  # b
    b"\x38\x44\x44\x44\x20"  # c
    b"\x38\x44\x44\x48\x7f"  # d
    b"\x38\x54\x54\x54\x18"  # e
    b"\x08\x7e\x09\x01\x02"  # f
    b"\x0c\x52\x52\x52\x3e"  # g
    b"\x7f\x08\x04\x04\x78"  # h
    b"\x00\x44\x7d\x40\x00"  # i
    b"\x20\x40\x44\x3d\x00"  # j
    b"\x7f\x10\x28\x44\x00"  # k
    b"\x00\x41\x7f\x40\x00"  # l
    b"\x7c\x04\x18\x04\x78"  # m
    b"\x7c\x08\x04\x04\x78"  # n
    b"\x38\x44\x44\x44\x38"  # o
    b"\x7c\x14\x14\x14\x08"  # p
    b"\x08\x14\x14\x18\x7c"  # q
    b"\x7c\x08\x04\x04\x08"  # r
    b"\x48\x54\x54\x54\x20"  # s
    b"\x04\x3f\x44\x40\x20"  # t
    b"\x3c\x40\x40\x20\x7c"  # u
    b"\x1c\x20\x40\x20\x1c"  # v
    b"\x3c\x40\x30\x40\x3c"  # w
    b"\x44\x28\x10\x28\x44"  # x
    b"\x0c\x50\x50\x50\x3c"  # y
    b"\x44\x64\x54\x4c\x44"  # z
    b"\x00\x08\x36\x41\x00"  # {
    b"\x00\x00\x7f\x00\x00"  # |
    b"\x00\x41\x36\x08\x00"  # }
    b"\x10\x08\x08\x10\x08"  # ~
)


def _glyph(ch):
    code = ord(ch)
    if code < 32 or code > 126:
        code = 63  # '?'
    idx = (code - 32) * _FONT_W
    return _FONT[idx:idx + _FONT_W]


def text(s, x, y, rgb, bg=None, scale=2):
    """Draw text using built-in 5x7 font. Uses fill_rect (known-safe on this driver)."""
    s = str(s)
    if _disp is None:
        print("[screen]", s)
        return False
    if not s:
        return True
    # Optional background box
    if bg is not None:
        fill_rect(x, y, text_width(s, scale), _FONT_H * scale, bg)
    cx = x
    for ch in s:
        glyph = _glyph(ch)
        for col in range(_FONT_W):
            bits = glyph[col]
            # draw vertical runs to reduce fill_rect calls
            row = 0
            while row < _FONT_H:
                if (bits >> row) & 1:
                    run_start = row
                    while row < _FONT_H and ((bits >> row) & 1):
                        row += 1
                    run_h = row - run_start
                    fill_rect(cx + col * scale, y + run_start * scale, scale, run_h * scale, rgb)
                else:
                    row += 1
        cx += (_FONT_W + 1) * scale
    return True


def text_width(s, scale=2):
    """Pixel width of a string in the built-in font."""
    n = len(str(s))
    if n <= 0:
        return 0
    return n * (_FONT_W + 1) * scale - scale


def blit(x, y, w, h, buf, big_endian=True):
    """Push a packed RGB565 buffer to the screen."""
    if _disp is None:
        return False
    # Only handle unclipped buffers (all our callers do this).
    if w <= 0 or h <= 0:
        return True
    if len(buf) != w * h * 2:
        # Unexpected size; avoid corruption.
        return False
    if x < 0 or y < 0 or x + w > config.WIDTH or y + h > config.HEIGHT:
        # Clip by falling back to pixels. Use original buffer + logical->physical mapping.
        mv = memoryview(buf)
        for yy in range(h):
            py = y + yy
            if py < 0 or py >= config.HEIGHT:
                continue
            row = yy * w * 2
            for xx in range(w):
                px = x + xx
                if px < 0 or px >= config.WIDTH:
                    continue
                i = row + xx * 2
                c = (mv[i] << 8) | mv[i + 1] if big_endian else (mv[i] | (mv[i + 1] << 8))
                prx, pry = _apply_rot_point(px, py)
                if not _call(("pixel",), prx, pry, c):
                    return False
        return True

    rx, ry, rw, rh = _apply_rot(x, y, w, h)
    if _soft_rot:
        b, rw, rh = _rot_buf(buf, w, h, _rot)
    else:
        b = buf
    if _call(("blit_buffer",), b, rx, ry, rw, rh):
        return True
    if _call(("bitmap",), rx, ry, rw, rh, b):
        return True
    # NOTE: do NOT try generic display()/write() here; on some drivers this can
    # be a full-frame call and corrupt memory/state when passed a small buffer.
    mv = memoryview(b)
    for yy in range(rh):
        row = yy * rw * 2
        for xx in range(rw):
            i = row + xx * 2
            c = (mv[i] << 8) | mv[i + 1] if big_endian else (mv[i] | (mv[i + 1] << 8))
            if not _call(("pixel",), int(rx) + xx, int(ry) + yy, c):
                return False
    return True


def blit_both_endian(x, y, w, h, buf):
    """Try configured byte order first, then the other one."""
    first = bool(getattr(config, "ICON_BIG_ENDIAN", True))
    if blit(x, y, w, h, buf, first):
        return True
    return blit(x, y, w, h, buf, not first)
