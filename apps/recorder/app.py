"""Voice recorder for esp-OS.

Record clips with the dual microphone, play them on the speaker and delete
them. Clips are saved in the app folder as raw 16-bit 16 kHz stereo PCM.

Controls:
  Tap RECORD - start recording (max 10 seconds) or stop early
  Tap PLAY   - play the selected clip (tap again or BOOT to stop)
  Tap DELETE - remove the selected clip
  Tap SLOT   - switch between 3 clip slots
  BOOT short - stop recording or playback
  Hold BOOT  - exit back to the app list
"""

import time

_here = __file__.replace("\\", "/")
_app_dir = _here[: _here.rfind("/")] if "/" in _here else "."

import hardware as hw  # noqa: E402

BG = (0, 0, 0)
TEXT = (51, 255, 102)
MUTED = (31, 170, 68)
ACCENT = (0, 255, 102)
LINE = (0, 70, 30)
WARN = (255, 80, 110)

RATE = 16000
MAX_MS = 10000
SLOTS = 3

BTN_SLOT = (133, 128, 200, 40)
BTN_RECORD = (64, 190, 162, 56)
BTN_PLAY = (240, 190, 162, 56)
BTN_DELETE = (153, 268, 160, 44)

def _slot_path(slot):
    return _app_dir + "/clip%d.pcm" % (int(slot) + 1)


def _in_rect(rect, x, y):
    return (rect[0] <= x < rect[0] + rect[2] and
            rect[1] <= y < rect[1] + rect[3])


def _clip_info(slot):
    try:
        size = len(open(_slot_path(slot), "rb").read())
        if size <= 0:
            return None
        return size / 64000.0
    except Exception:
        return None


def _fmt_secs(secs):
    if secs is None:
        return "--"
    return "%.1fs" % secs


def draw(screen, slot, mode, secs, level, message, warn=False):
    screen.clear(BG)
    screen.center_text("RECORDER", 42, ACCENT, 3)
    if mode == "rec":
        screen.center_text("RECORDING", 100, WARN, 2)
    elif mode == "play":
        screen.center_text("PLAYING", 100, ACCENT, 2)
    else:
        screen.center_text("CLIP: " + _fmt_secs(secs), 100, MUTED, 2)

    screen.rect(BTN_SLOT[0], BTN_SLOT[1],
                BTN_SLOT[2], BTN_SLOT[3], LINE, 2)
    screen.center_text("SLOT %d/%d" % (slot + 1, SLOTS),
                       BTN_SLOT[1] + 11, TEXT, 2, cx=233)

    rec_border = WARN if mode == "rec" else ACCENT
    rec_text = "STOP" if mode == "rec" else "RECORD"
    screen.rect(BTN_RECORD[0], BTN_RECORD[1],
                BTN_RECORD[2], BTN_RECORD[3], rec_border, 2)
    screen.center_text(rec_text, BTN_RECORD[1] + 19, rec_border, 2, cx=145)

    play_border = ACCENT if mode == "play" else LINE
    screen.rect(BTN_PLAY[0], BTN_PLAY[1],
                BTN_PLAY[2], BTN_PLAY[3], play_border, 2)
    screen.center_text("STOP" if mode == "play" else "PLAY",
                       BTN_PLAY[1] + 19,
                       ACCENT if mode == "play" else TEXT, 2, cx=321)

    screen.rect(BTN_DELETE[0], BTN_DELETE[1],
                BTN_DELETE[2], BTN_DELETE[3], LINE, 2)
    screen.center_text("DELETE", BTN_DELETE[1] + 13, TEXT, 2, cx=233)

    if mode == "rec":
        screen.center_text("%.1fs / %ds" % (secs, MAX_MS // 1000),
                           332, MUTED, 2)
        bar_x, bar_y, bar_w, bar_h = 113, 358, 240, 14
        screen.rect(bar_x, bar_y, bar_w, bar_h, LINE, 2)
        fill = int(bar_w * min(secs * 1000.0 / MAX_MS, 1.0))
        if fill > 4:
            screen.fill_rect(bar_x + 2, bar_y + 2, fill - 4, bar_h - 4,
                             WARN if level > 8000 else ACCENT)
    elif message:
        screen.center_text(message, 332, WARN if warn else MUTED, 2, cx=233)
    screen.center_text("BOOT: STOP  HOLD: EXIT", 400, MUTED, 2)
    screen.show()


def main():
    screen = hw.Screen(auto_refresh=False)
    touch = hw.TouchPad()
    boot = hw.Button()

    slot = 0
    mode = "idle"          # idle, rec, play
    message = ""
    warn = False
    dirty = True

    mic = None
    speaker = None
    file_obj = None
    rec_start = 0
    rec_size = 0
    play_start = 0
    play_size = 0
    last_level = 0
    last_draw = 0

    def close_mic():
        nonlocal mic
        if mic is not None:
            try:
                mic.close()
            except Exception:
                pass
            mic = None

    def close_speaker():
        nonlocal speaker
        if speaker is not None:
            try:
                speaker.close()
            except Exception:
                pass
            speaker = None

    def stop_recording(message_text="SAVED"):
        nonlocal mode, file_obj, message, warn
        if file_obj is not None:
            try:
                file_obj.close()
            except Exception:
                pass
            file_obj = None
        close_mic()
        mode = "idle"
        message = message_text
        warn = False
        print("[recorder] saved", _slot_path(slot), rec_size, "bytes")

    def stop_playback(message_text=""):
        nonlocal mode, file_obj, message, warn
        if file_obj is not None:
            try:
                file_obj.close()
            except Exception:
                pass
            file_obj = None
        close_speaker()
        mode = "idle"
        message = message_text
        warn = False

    def start_recording():
        nonlocal mode, file_obj, mic, rec_start, rec_size, message, warn
        close_speaker()
        try:
            mic = hw.Mic()
        except Exception as e:
            print("[recorder] mic failed:", e)
            mic = None
        if mic is None or not getattr(mic, "ready_flag", True):
            message = "NO MIC"
            warn = True
            return
        try:
            file_obj = open(_slot_path(slot), "wb")
        except Exception as e:
            print("[recorder] file failed:", e)
            close_mic()
            message = "WRITE FAILED"
            warn = True
            return
        mode = "rec"
        rec_start = time.ticks_ms()
        rec_size = 0
        message = ""
        warn = False
        print("[recorder] recording slot", slot + 1)

    def start_playback():
        nonlocal mode, file_obj, speaker, play_start, play_size, message, warn
        secs = _clip_info(slot)
        if secs is None:
            message = "NO CLIP"
            warn = True
            return
        close_mic()
        try:
            speaker = hw.Speaker(volume=85)
        except Exception as e:
            print("[recorder] speaker failed:", e)
            speaker = None
        if speaker is None or not getattr(speaker, "ready_flag", True):
            message = "NO SPEAKER"
            warn = True
            return
        try:
            file_obj = open(_slot_path(slot), "rb")
        except Exception as e:
            print("[recorder] open failed:", e)
            close_speaker()
            message = "OPEN FAILED"
            warn = True
            return
        mode = "play"
        play_start = time.ticks_ms()
        try:
            play_size = len(open(_slot_path(slot), "rb").read())
        except Exception:
            play_size = 0
        message = ""
        warn = False
        print("[recorder] playing slot", slot + 1)

    def delete_clip():
        nonlocal message, warn
        try:
            import os
            os.remove(_slot_path(slot))
        except Exception:
            pass
        message = "DELETED"
        warn = False

    def convert_chunk(stereo_bytes):
        """Take the left channel from stereo PCM and return mono PCM."""
        n = len(stereo_bytes)
        out = bytearray(n // 2)
        j = 0
        for i in range(0, n - 3, 4):
            out[j] = stereo_bytes[i]
            out[j + 1] = stereo_bytes[i + 1]
            j += 2
        return out[:j]

    touching = False
    touch_down = None
    last_seen = 0
    max_d2 = 0
    boot_down = None

    while True:
        now = time.ticks_ms()
        secs = 0.0
        level = 0
        busy = (mode != "idle")

        # Audio work first so the loop stays smooth while recording/playing.
        if mode == "rec":
            if file_obj is not None and mic is not None:
                data = mic.read(256)
                if data:
                    peak = 0
                    n = len(data) - (len(data) % 2)
                    for i in range(0, n, 8):
                        v = data[i] | (data[i + 1] << 8)
                        if v >= 32768:
                            v -= 65536
                        if v < 0:
                            v = -v
                        if v > peak:
                            peak = v
                    last_level = peak
                    level = peak
                    try:
                        file_obj.write(data)
                        rec_size += len(data)
                    except Exception as e:
                        print("[recorder] write failed:", e)
                        stop_recording("WRITE FAILED")
                        warn = True
            secs = time.ticks_diff(now, rec_start) / 1000.0
            if secs * 1000.0 >= MAX_MS:
                stop_recording("SAVED")
                secs = MAX_MS / 1000.0
        elif mode == "play":
            if file_obj is not None and speaker is not None:
                chunk = b""
                try:
                    chunk = file_obj.read(4096)
                except Exception as e:
                    print("[recorder] read failed:", e)
                    stop_playback("READ FAILED")
                    warn = True
                if mode == "play":
                    if not chunk:
                        stop_playback("DONE")
                    else:
                        mono = convert_chunk(chunk)
                        if mono:
                            speaker.write(mono)
            secs = time.ticks_diff(now, play_start) / 1000.0
            total = (play_size / 64000.0) if play_size else 0.0
            if total and secs >= total:
                stop_playback("DONE")

        # Touch.
        p = touch.read()
        if p is not None:
            last_seen = now
            if not touching:
                touching = True
                touch_down = p
                max_d2 = 0
            else:
                dx = p[0] - touch_down[0]
                dy = p[1] - touch_down[1]
                d2 = dx * dx + dy * dy
                if d2 > max_d2:
                    max_d2 = d2
        elif touching and time.ticks_diff(now, last_seen) >= 90:
            if max_d2 <= 20 * 20:
                tx = touch_down[0]
                ty = touch_down[1]
                if _in_rect(BTN_RECORD, tx, ty):
                    if mode == "rec":
                        stop_recording("SAVED")
                    elif mode == "idle":
                        start_recording()
                    else:
                        stop_playback("")
                        start_recording()
                    dirty = True
                elif _in_rect(BTN_PLAY, tx, ty):
                    if mode == "play":
                        stop_playback("STOPPED")
                    elif mode == "idle":
                        start_playback()
                    else:
                        stop_recording("SAVED")
                        start_playback()
                    dirty = True
                elif mode == "idle" and _in_rect(BTN_DELETE, tx, ty):
                    delete_clip()
                    dirty = True
                elif mode == "idle" and _in_rect(BTN_SLOT, tx, ty):
                    slot = (slot + 1) % SLOTS
                    message = ""
                    warn = False
                    dirty = True
            touching = False
            touch_down = None
            max_d2 = 0

        # BOOT: short stops audio work; hold exits to app list.
        if boot.pressed():
            if boot_down is None:
                boot_down = now
            elif time.ticks_diff(now, boot_down) >= 1200:
                print("[recorder] exiting")
                stop_recording("")
                stop_playback("")
                return
        else:
            if boot_down is not None:
                held = time.ticks_diff(now, boot_down)
                boot_down = None
                if held >= 40 and mode == "rec":
                    stop_recording("SAVED")
                    dirty = True
                elif held >= 40 and mode == "play":
                    stop_playback("STOPPED")
                    dirty = True

        if dirty or (busy and time.ticks_diff(now, last_draw) >= 150):
            last_draw = now
            if mode == "idle":
                secs = _clip_info(slot)
            draw(screen, slot, mode, secs, last_level, message, warn)
            dirty = False

        time.sleep_ms(20 if busy else 30)


if __name__ == "__main__":
    main()
