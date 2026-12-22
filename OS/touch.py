"""CST820 touch reader for the 1.43C board (from Examples/ui_test.py).

`read()` returns (x, y) while a finger is down, otherwise None.
If touch hardware is missing, read() always returns None and the launcher
still works from the serial console (see README).
"""

import time

from machine import I2C, Pin

import settings as config


class Touch:
    def __init__(self):
        self.i2c = None
        self.ok = False
        try:
            self.rst = Pin(config.TOUCH_RST, Pin.OUT)
            self.rst.value(1)
            time.sleep_ms(50)
            self.rst.value(0)
            time.sleep_ms(50)
            self.rst.value(1)
            time.sleep_ms(100)

            self.int = Pin(config.TOUCH_INT, Pin.IN, Pin.PULL_UP)
            self.i2c = I2C(
                config.TOUCH_I2C_BUS,
                sda=Pin(config.TOUCH_SDA),
                scl=Pin(config.TOUCH_SCL),
                freq=config.TOUCH_I2C_FREQ,
            )
            found = [int(a, 16) for a in self._scan()]
            self.ok = config.TOUCH_ADDR in found
            print("[touch] I2C scan: %s" % found)
            if not self.ok:
                print("[touch] CST820 (%s) not found" % hex(config.TOUCH_ADDR))
        except Exception as e:
            print("[touch] init failed: %s" % e)
            self.i2c = None
            self.ok = False

    def _scan(self):
        result = []
        try:
            for addr in self.i2c.scan():
                result.append(hex(addr))
        except Exception as e:
            print("[touch] I2C scan failed: %s" % e)
        return result

    def read(self):
        if self.i2c is None:
            return None
        try:
            data = self.i2c.readfrom_mem(config.TOUCH_ADDR, 0x02, 5)
        except Exception:
            return None

        x = y = None
        if len(data) >= 5 and (data[0] & 0x0F) == 1:
            # Waveshare 1.43C layout: 12-bit X/Y at 0x03..0x06.
            x = ((data[1] & 0x0F) << 8) | data[2]
            y = ((data[3] & 0x0F) << 8) | data[4]
        elif len(data) >= 7:
            # Alternate CST820 report layout.
            try:
                d = self.i2c.readfrom_mem(config.TOUCH_ADDR, 0x00, 7)
                if len(d) >= 7 and (d[2] & 0x0F) == 1:
                    x = ((d[3] & 0x0F) << 8) | d[4]
                    y = ((d[5] & 0x0F) << 8) | d[6]
            except Exception:
                pass

        if x is None or y is None:
            return None

        # 1) Normalize raw panel coordinates (board-specific).
        # Examples/ui_test.py uses TOUCH_INVERT_X/Y=True for native orientation.
        if config.TOUCH_INVERT_X:
            x = config.WIDTH - 1 - x
        if config.TOUCH_INVERT_Y:
            y = config.HEIGHT - 1 - y

        # 2) Convert to logical UI coordinates for the rotation we actually drew.
        rot = int(getattr(config, "EFFECTIVE_ROTATION", 0)) % 360
        try:
            # Follow the display's live software rotation state when present.
            import display as _display
            if getattr(_display, "_soft_rot", False):
                rot = int(getattr(_display, "_rot", rot)) % 360
            elif getattr(config, "ROTATION_APPLIED", False):
                rot = int(getattr(config, "DISPLAY_ROTATION", rot)) % 360
        except Exception:
            pass
        if rot == 180:
            x = config.WIDTH - 1 - x
            y = config.HEIGHT - 1 - y
        elif rot == 90:
            # logical (x,y) from physical (x,y)
            ox, oy = x, y
            x = oy
            y = config.HEIGHT - 1 - ox
        elif rot == 270:
            ox, oy = x, y
            x = config.WIDTH - 1 - oy
            y = ox
        if not (0 <= x < config.WIDTH and 0 <= y < config.HEIGHT):
            return None
        return (x, y)
