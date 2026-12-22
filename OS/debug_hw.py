"""On-device debug helper for esp-OS (Waveshare 1.43C).

Run from REPL:
    import debug_hw
    debug_hw.run()

Or individual steps:
    debug_hw.step_display()
    debug_hw.step_text()
    debug_hw.step_icon()
    debug_hw.step_touch()
"""

import gc
import time

import settings as config
import display

try:
    import png
except Exception:
    png = None


def _pause(ms=800):
    time.sleep_ms(ms)


def step_display():
    print("== display ==")
    d = display.init()
    print("display:", d)
    print("rotation:", getattr(config, "DISPLAY_ROTATION", None),
          "mode:", getattr(config, "ROTATION_MODE", None),
          "effective:", getattr(config, "EFFECTIVE_ROTATION", None))
    for name, rgb in (("red", (255, 0, 0)), ("green", (0, 255, 0)), ("blue", (0, 0, 255)), ("white", (255, 255, 255))):
        display.fill(display.color(rgb))
        display.refresh()
        print("filled", name)
        _pause(400)
    return d


def step_text():
    print("== text ==")
    display.fill(display.color((20, 20, 30)))
    display.text("esp-OS debug", 120, 120, display.color((255, 255, 255)))
    display.text("text ok", 160, 160, display.color((0, 255, 180)))
    display.refresh()
    print("text drawn")


def step_icon(path="apps/example_app/icon.png"):
    print("== icon ==")
    print("show_icons config:", getattr(config, "SHOW_ICONS", None))
    print("theme show_icons:", config.THEME.get("show_icons"))
    print("icon path:", path)
    if png is None:
        print("png module missing")
        return
    gc.collect()
    try:
        raw = png.icon_buffer(path, 48, 48, (255, 253, 255))
    except Exception as e:
        print("icon decode error:", e)
        try:
            import sys
            sys.print_exception(e)
        except Exception:
            pass
        return
    print("decoded bytes:", None if raw is None else len(raw))
    if raw is None:
        return
    display.fill(display.color((231, 227, 248)))
    ok = display.blit_both_endian(209, 180, 48, 48, raw)
    print("blit ok:", ok)
    display.text("icon test", 180, 250, display.color((40, 30, 60)))
    display.refresh()


def step_touch(seconds=8):
    print("== touch ==")
    try:
        import touch
        t = touch.Touch()
    except Exception as e:
        print("touch init failed:", e)
        return
    print("touch ok:", getattr(t, "ok", None))
    end = time.ticks_ms() + seconds * 1000
    last = None
    while time.ticks_diff(end, time.ticks_ms()) > 0:
        p = t.read()
        if p != last and p is not None:
            print("touch:", p)
            last = p
        time.sleep_ms(50)
    print("touch done")


def run():
    step_display()
    step_text()
    step_icon()
    step_touch()
    print("== done ==")
if __name__=="__main__":
    step_icon()