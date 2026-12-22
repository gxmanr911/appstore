"""esp-OS entry point.

Works both ways:
  * files copied to the board root (main.py, launcher.py, apps/, ...)
  * the whole esp-OS folder copied to the board (/esp-OS/main.py)

On boot (or after pressing F5 in Thonny) the app list appears; tap a row
to run that app folder's app.py main() function.
"""

import sys


def _add_self_to_path():
    """Make imports work when this file lives in /esp-OS/."""
    here = __file__.replace("\\", "/")
    pos = here.rfind("/")
    directory = here[:pos] if pos >= 0 else ""
    if directory and directory not in sys.path:
        sys.path.insert(0, directory)
    return directory


_add_self_to_path()

import launcher  # noqa: E402  (path must be fixed first)


if __name__ == "__main__":
    try:
        launcher.main()
    except Exception as exc:
        # Never fail silently: print exactly where boot stopped.
        print("[os] FATAL at startup: %s" % exc)
        try:
            import sys as _sys
            _sys.print_exception(exc)
        except Exception:
            pass
        # Keep the error visible on serial instead of reboot-looping into a
        # blank/white screen if the board auto-resets.
        try:
            import time as _time
            while True:
                _time.sleep(5)
        except Exception:
            pass
