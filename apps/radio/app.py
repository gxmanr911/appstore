"""Radio player for esp-OS.

Streams uncompressed WAV/PCM stations through the ES8311 speaker.

Edit settings.json in this folder to add stations:

  {
    "volume": 70,
    "stations": [
      {"name": "My Station", "url": "http://example.com/live.wav"}
    ]
  }

Supported streams: 8-bit or 16-bit PCM WAV, mono or stereo, any sample rate
(resampled to 16 kHz mono). Raw PCM streams need Content-Type audio/pcm or
audio/L16 and must be 16 kHz mono 16-bit.
MP3 streams work when the firmware has the native mp3dec module. AAC streams
work when the firmware has a compatible native aacdec module. OGG, Opus and
FLAC streams are not supported.

Controls:
  Tap a station row  - play or stop that station
  Drag list          - scroll
  Tap - / STOP / +   - volume down, stop, volume up
  Press BOOT         - stop and exit to the app list
"""

import json
import struct
import time

_here = __file__.replace("\\", "/")
_app_dir = _here[: _here.rfind("/")] if "/" in _here else "."

import hardware as hw  # noqa: E402

# Use this app's settings.json, not a cached hardware.py path from another app.
hw.SETTINGS_PATH = (_app_dir + "/settings.json") if _app_dir else "settings.json"

try:
    import socket
except Exception:
    socket = None

try:
    import ssl
except Exception:
    try:
        import ussl as ssl
    except Exception:
        ssl = None

try:
    from array import array
except Exception:
    array = None

try:
    import mp3dec as _mp3dec_mod
except Exception:
    _mp3dec_mod = None

try:
    import aacdec as _aacdec_mod
except Exception:
    _aacdec_mod = None

_PAL = hw.palette()
BG = _PAL["bg"]
TEXT = _PAL["text"]
MUTED = _PAL["muted"]
ACCENT = _PAL["accent"]
LINE = _PAL["border"]
WARN = _PAL["danger"]

ROW_TOP = 72
ROW_STEP = 42
ROW_H = 38
VISIBLE = 4
BTN_Y = 272
BTN_H = 42
BTN_VOL_DN = (74, BTN_Y, 90, BTN_H)
BTN_STOP = (188, BTN_Y, 90, BTN_H)
BTN_VOL_UP = (302, BTN_Y, 90, BTN_H)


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


def _in_rect(rect, x, y):
    return (rect[0] <= x < rect[0] + rect[2] and
            rect[1] <= y < rect[1] + rect[3])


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


def _resolve_location(current, loc):
    if loc.startswith("http://") or loc.startswith("https://"):
        return loc
    scheme, host, port, path = _parse_url(current)
    if loc.startswith("/"):
        return scheme + "://" + host + loc
    base = path[:path.rfind("/") + 1] if "/" in path else "/"
    return scheme + "://" + host + base + loc


def _close_sock(sock):
    if sock is not None:
        try:
            sock.close()
        except Exception:
            pass


class _ChunkedSock:
    def __init__(self, sock, raw=b""):
        self.sock = sock
        self.raw = bytes(raw)
        self.left = 0
        self.skip_crlf = False
        self.done = False

    def settimeout(self, timeout):
        self.sock.settimeout(timeout)

    def close(self):
        self.sock.close()

    def recv(self, n):
        out = bytearray()
        while len(out) < n and not self.done:
            if self.left > 0:
                if self.raw:
                    take = min(self.left, len(self.raw), n - len(out))
                    out.extend(self.raw[:take])
                    self.raw = self.raw[take:]
                    self.left -= take
                    if self.left == 0:
                        self.skip_crlf = True
                    continue
                if out:
                    break
                chunk = self.sock.recv(1024)
                if not chunk:
                    self.done = True
                    break
                self.raw = chunk
                continue
            if self.skip_crlf:
                if len(self.raw) < 2:
                    if out:
                        break
                    chunk = self.sock.recv(1024)
                    if not chunk:
                        self.done = True
                        break
                    self.raw += chunk
                    continue
                self.raw = self.raw[2:]
                self.skip_crlf = False
                continue
            idx = self.raw.find(b"\r\n")
            if idx < 0:
                if out:
                    break
                chunk = self.sock.recv(1024)
                if not chunk:
                    self.done = True
                    break
                self.raw += chunk
                continue
            line = self.raw[:idx].split(b";")[0].strip()
            self.raw = self.raw[idx + 2:]
            try:
                size = int(line, 16)
            except Exception:
                size = 0
            if size <= 0:
                self.done = True
                break
            self.left = size
        if not out and self.done:
            return b""
        return bytes(out)


def _looks_mp3(data):
    if data[:3] == b"ID3":
        return True
    return len(data) >= 2 and data[0] == 0xFF and (data[1] & 0xE0) == 0xE0


def _wrap_tls(sock, host):
    if hasattr(ssl, "wrap_socket"):
        try:
            return ssl.wrap_socket(sock, server_hostname=host)
        except TypeError:
            return ssl.wrap_socket(sock)
    try:
        ctx = ssl.create_default_context()
    except Exception:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    return ctx.wrap_socket(sock, server_hostname=host)


def _open_stream(url):
    if socket is None:
        return None, None, "NO SOCKET"
    current = str(url).strip()
    if not (current.startswith("http://") or current.startswith("https://")):
        return None, None, "BAD URL"
    for _ in range(5):
        scheme, host, port, path = _parse_url(current)
        try:
            addr = socket.getaddrinfo(host, port)[0][-1]
        except Exception as e:
            print("[radio] dns failed:", e)
            return None, None, "DNS FAILED"
        sock = None
        try:
            sock = socket.socket()
            sock.settimeout(10)
            sock.connect(addr)
            if scheme == "https":
                if ssl is None:
                    _close_sock(sock)
                    return None, None, "NO TLS"
                sock = _wrap_tls(sock, host)
            req = "GET " + path + " HTTP/1.1\r\n"
            req += "Host: " + host + "\r\n"
            req += "User-Agent: esp-os-radio\r\n"
            req += "Accept: */*\r\n"
            req += "Icy-MetaData: 0\r\n"
            req += "Connection: close\r\n\r\n"
            if hasattr(sock, "write"):
                sock.write(req.encode())
            else:
                sock.sendall(req.encode())
            data = b""
            while b"\r\n\r\n" not in data and len(data) < 8192:
                chunk = sock.recv(512)
                if not chunk:
                    break
                data += chunk
        except Exception as e:
            print("[radio] connect failed:", e)
            _close_sock(sock)
            return None, None, "CONNECT FAILED"
        sep = data.find(b"\r\n\r\n")
        if sep < 0:
            _close_sock(sock)
            return None, None, "NO HTTP REPLY"
        head = data[:sep]
        body = data[sep + 4:]
        status = 0
        lines = head.split(b"\r\n")
        if lines:
            parts = lines[0].split()
            if len(parts) >= 1 and parts[0].upper().startswith(b"ICY"):
                status = 200
            elif len(parts) >= 2:
                try:
                    status = int(parts[1])
                except Exception:
                    status = 0
        if status in (301, 302, 303, 307, 308):
            loc = _header_value(head, "location")
            _close_sock(sock)
            if not loc:
                return None, None, "BAD REDIRECT"
            current = _resolve_location(current, loc)
            continue
        if status != 200:
            _close_sock(sock)
            return None, None, "HTTP %d" % status
        ctype = (_header_value(head, "content-type") or "").lower()
        te = (_header_value(head, "transfer-encoding") or "").lower()
        chunked = "chunked" in te
        if chunked:
            sock = _ChunkedSock(sock, body)
            body = b""
        info = {
            "content_type": ctype,
            "body": body,
            "url": current,
            "chunked": chunked,
        }
        return sock, info, None
    return None, None, "TOO MANY REDIRECTS"


def _fill(sock, buf, need):
    while len(buf) < need:
        try:
            chunk = sock.recv(1024)
        except Exception as e:
            print("[radio] recv failed:", e)
            return False
        if not chunk:
            return False
        buf.extend(chunk)
    return True


def _read_wav_header(sock, initial):
    buf = bytearray(initial)
    if not _fill(sock, buf, 12):
        return None, "NO WAV DATA", b""
    if buf[0:4] != b"RIFF" or buf[8:12] != b"WAVE":
        return None, "NOT WAV/PCM", b""
    pos = 12
    fmt = None
    while True:
        if pos > 65536:
            return None, "BAD WAV HEADER", b""
        if not _fill(sock, buf, pos + 8):
            return None, "NO WAV DATA", b""
        cid = bytes(buf[pos:pos + 4])
        size = struct.unpack("<I", bytes(buf[pos + 4:pos + 8]))[0]
        if cid == b"data":
            if fmt is None:
                return None, "BAD WAV", b""
            if fmt["format"] != 1:
                return None, "NOT PCM WAV", b""
            if fmt["bits"] not in (8, 16):
                return None, "NEED 8/16 BIT WAV", b""
            if fmt["channels"] not in (1, 2):
                return None, "NEED MONO/STEREO", b""
            if fmt["rate"] < 8000 or fmt["rate"] > 96000:
                return None, "BAD SAMPLE RATE", b""
            return fmt, None, bytes(buf[pos + 8:])
        if cid == b"fmt ":
            if size < 16:
                return None, "BAD WAV FMT", b""
            if not _fill(sock, buf, pos + 8 + size):
                return None, "NO WAV DATA", b""
            vals = struct.unpack("<HHIIHH",
                                 bytes(buf[pos + 8:pos + 24]))
            fmt = {
                "format": vals[0],
                "channels": vals[1],
                "rate": vals[2],
                "byte_rate": vals[3],
                "block_align": vals[4],
                "bits": vals[5],
            }
            pos += 8 + size + (size & 1)
            continue
        skip = 8 + size + (size & 1)
        if pos + skip > 65536:
            return None, "BAD WAV HEADER", b""
        if not _fill(sock, buf, pos + skip):
            return None, "NO WAV DATA", b""
        pos += skip


def _new_audio_state(fmt):
    return {
        "carry": b"",
        "phase": 0.0,
        "channels": fmt["channels"],
        "rate": fmt["rate"],
        "bits": fmt["bits"],
    }


def _convert_chunk(data, state):
    if array is None:
        return None
    frame_size = state["channels"] * (2 if state["bits"] == 16 else 1)
    buf = state["carry"] + bytes(data)
    frames = len(buf) // frame_size
    if frames <= 0:
        state["carry"] = buf
        return None
    used = frames * frame_size
    state["carry"] = buf[used:]
    mono = array("h")
    if state["bits"] == 16:
        data = bytes(buf[:used])
        vals = array("h")
        if hasattr(vals, "frombytes"):
            vals.frombytes(data)
        else:
            try:
                vals = array("h", struct.unpack(
                    "<%dh" % (len(data) // 2), data))
            except Exception:
                vals = array("h")
                for i in range(0, len(data), 2):
                    v = data[i] | (data[i + 1] << 8)
                    if v & 0x8000:
                        v -= 0x10000
                    vals.append(v)
        if state["channels"] == 1:
            mono = vals
        else:
            for i in range(0, len(vals), 2):
                mono.append((vals[i] + vals[i + 1]) >> 1)
    else:
        if state["channels"] == 1:
            for i in range(used):
                mono.append((buf[i] - 128) << 8)
        else:
            for i in range(0, used, 2):
                sample = ((buf[i] - 128) + (buf[i + 1] - 128)) >> 1
                mono.append(sample << 8)
    rate = state["rate"]
    if rate == 16000:
        return mono
    step = float(rate) / 16000.0
    out = array("h")
    idx = state["phase"]
    total = len(mono)
    while idx < total:
        out.append(mono[int(idx)])
        idx += step
    state["phase"] = idx - total
    return out


def _make_decoder(kind):
    mod = _mp3dec_mod if kind == "mp3" else _aacdec_mod
    label = "MP3" if kind == "mp3" else "AAC"
    if mod is None or not hasattr(mod, "Decoder"):
        return None, None, "NO " + label + " DECODER"
    try:
        dec = mod.Decoder()
    except Exception as e:
        print("[radio] decoder create failed:", e)
        return None, None, label + " DECODER ERROR"
    if hasattr(dec, "decode_into"):
        return dec, "decode_into", None
    if hasattr(dec, "feed"):
        return dec, "feed", None
    try:
        dec.close()
    except Exception:
        pass
    return None, None, label + " DECODER ERROR"


def _decode_encoded(conn, data):
    dec = conn["decoder"]
    api = conn["api"]
    out = conn["outbuf"]
    pcm_parts = bytearray()
    if api == "decode_into":
        chunk = bytes(data)
        while True:
            try:
                n = dec.decode_into(chunk, out, 0)
            except Exception as e:
                print("[radio] decode failed:", e)
                return None, "DECODER ERROR"
            chunk = b""
            if not n:
                break
            pcm_parts.extend(out[:n])
            if conn["state"] is None:
                try:
                    info = dec.info()
                    rate = int(info[0])
                    channels = int(info[1])
                except Exception:
                    rate = 0
                    channels = 0
                if rate and channels:
                    conn["state"] = _new_audio_state(
                        {"channels": channels, "rate": rate, "bits": 16})
    else:
        buf = conn.get("pending_in", b"") + bytes(data)
        while True:
            try:
                res = dec.feed(buf, out, 0)
            except TypeError:
                try:
                    res = dec.feed(buf, out)
                except Exception as e:
                    print("[radio] decode failed:", e)
                    return None, "DECODER ERROR"
            except Exception as e:
                print("[radio] decode failed:", e)
                return None, "DECODER ERROR"
            try:
                consumed = int(res[0])
                pcm_len = int(res[1])
                rate = int(res[3])
            except Exception:
                return None, "DECODER ERROR"
            if consumed > 0:
                buf = buf[consumed:]
            if pcm_len > 0:
                pcm_parts.extend(out[:pcm_len])
                if conn["state"] is None and rate:
                    conn["state"] = _new_audio_state(
                        {"channels": 2, "rate": rate, "bits": 16})
            if consumed <= 0 and pcm_len <= 0:
                break
        conn["pending_in"] = buf
    if not pcm_parts or conn["state"] is None:
        return None, None
    return _convert_chunk(pcm_parts, conn["state"]), None


def _ensure_wifi():
    try:
        wifi = hw.WiFi()
        if not wifi.is_connected():
            wifi.connect()
        return wifi
    except Exception as e:
        print("[radio] wifi error:", e)
        return None


def open_playback(station, speaker):
    if not getattr(speaker, "ready_flag", False):
        return None, "SPEAKER ERROR"
    _ensure_wifi()
    sock, info, err = _open_stream(station.get("url", ""))
    if err is not None:
        return None, err
    ctype = info.get("content_type", "")
    url_path = _parse_url(info.get("url", station.get("url", "")))[3]
    low_path = url_path.lower().split("?")[0]
    body = info.get("body", b"")
    if (low_path.endswith(".m3u") or low_path.endswith(".m3u8") or
            low_path.endswith(".pls")):
        _close_sock(sock)
        return None, "USE DIRECT STREAM URL"
    for codec in ("ogg", "opus", "flac"):
        if codec in ctype or low_path.endswith("." + codec):
            _close_sock(sock)
            return None, codec.upper() + " NOT SUPPORTED"
    kind = None
    if "mpeg" in ctype or "mp3" in ctype or low_path.endswith(".mp3"):
        kind = "mp3"
    elif "aac" in ctype or low_path.endswith(".aac"):
        kind = "aac"
    elif ctype in ("", "application/octet-stream") and _looks_mp3(body):
        kind = "mp3"
    if kind is not None:
        dec, api, derr = _make_decoder(kind)
        if derr is not None:
            _close_sock(sock)
            return None, derr
        try:
            sock.settimeout(0.05)
        except Exception:
            pass
        return {
            "sock": sock,
            "kind": kind,
            "decoder": dec,
            "api": api,
            "outbuf": bytearray(16384),
            "pending_in": b"",
            "state": None,
            "pending": body,
            "last_data": time.ticks_ms(),
        }, None
    if ("wav" in ctype or low_path.endswith(".wav") or
            ctype in ("", "application/octet-stream")):
        fmt, werr, leftover = _read_wav_header(sock, body)
        if werr is not None:
            _close_sock(sock)
            return None, werr
    elif "pcm" in ctype or "l16" in ctype:
        fmt = {"format": 1, "channels": 1, "rate": 16000, "bits": 16}
        leftover = body
    else:
        _close_sock(sock)
        return None, "NOT WAV/PCM"
    try:
        sock.settimeout(0.05)
    except Exception:
        pass
    return {
        "sock": sock,
        "kind": "raw",
        "fmt": fmt,
        "state": _new_audio_state(fmt),
        "pending": leftover,
        "last_data": time.ticks_ms(),
    }, None


def _load_config():
    defaults = {"volume": 70, "stations": []}
    cfg = hw.load_settings(defaults)
    try:
        volume = int(cfg.get("volume", 70))
    except Exception:
        volume = 70
    volume = max(0, min(100, volume))
    raw = cfg.get("stations", [])
    if not isinstance(raw, list):
        raw = []
    stations = []
    for item in raw:
        if isinstance(item, str):
            name = item.rstrip("/").rsplit("/", 1)[-1] or "Station"
            stations.append({"name": name[:28], "url": item})
        elif isinstance(item, dict):
            url = item.get("url")
            if not url:
                continue
            name = str(item.get("name") or "Station")
            stations.append({"name": name[:28], "url": str(url)})
    return stations, volume, cfg


def _save_volume(cfg, volume):
    cfg["volume"] = volume
    try:
        hw.save_settings(cfg)
    except Exception as e:
        print("[radio] save settings failed:", e)


def draw_radio(screen, stations, scroll, playing, status, warn, volume):
    screen.clear(BG)
    screen.center_text("RADIO", 18, ACCENT, 3)
    if status:
        screen.center_text(_clip(screen, status, 340), 48,
                           WARN if warn else (ACCENT if playing is not None
                                              else MUTED), 2)

    if not stations:
        screen.center_text("NO STATIONS", 150, MUTED, 2)
        screen.center_text("ADD WAV STREAMS IN settings.json", 178, MUTED, 2)
    else:
        max_scroll = max(0, len(stations) - VISIBLE)
        if scroll > max_scroll:
            scroll = max_scroll
        if scroll < 0:
            scroll = 0
        for row in range(VISIBLE):
            idx = scroll + row
            if idx >= len(stations):
                break
            station = stations[idx]
            y = ROW_TOP + row * ROW_STEP
            color = ACCENT if idx == playing else LINE
            screen.rect(64, y, 338, ROW_H, color, 2)
            name = _clip(screen, station["name"], 205)
            screen.text(name, 78, y + 12,
                        TEXT if idx == playing else MUTED, None, 2)
            if idx == playing:
                screen.text_right("ON", 390, y + 12, ACCENT, None, 2)
            else:
                screen.text_right("TAP", 390, y + 12, MUTED, None, 2)

    screen.center_text("VOL %d%%" % volume, 250, TEXT, 2)
    screen.rect(BTN_VOL_DN[0], BTN_VOL_DN[1], BTN_VOL_DN[2],
                BTN_VOL_DN[3], LINE, 2)
    screen.center_text("-", BTN_Y + 14, TEXT, 2, cx=119)
    screen.rect(BTN_STOP[0], BTN_STOP[1], BTN_STOP[2],
                BTN_STOP[3], LINE, 2)
    screen.center_text("STOP", BTN_Y + 14, TEXT, 2, cx=233)
    screen.rect(BTN_VOL_UP[0], BTN_VOL_UP[1], BTN_VOL_UP[2],
                BTN_VOL_UP[3], LINE, 2)
    screen.center_text("+", BTN_Y + 14, TEXT, 2, cx=347)
    screen.center_text("TAP STATION: PLAY/STOP", 372, MUTED, 2)
    screen.center_text("BOOT: EXIT", 394, MUTED, 2)
    screen.show()


def update_radio_status(screen, playing, status, warn):
    """Redraw only the status line."""
    screen.fill_rect(55, 46, 356, 22, BG)
    if status:
        screen.center_text(_clip(screen, status, 340), 48,
                           WARN if warn else (ACCENT if playing is not None
                                              else MUTED), 2)
    screen.show()


def update_radio_volume(screen, volume):
    """Redraw only the volume text."""
    screen.fill_rect(140, 244, 186, 24, BG)
    screen.center_text("VOL %d%%" % volume, 250, TEXT, 2)
    screen.show()


def _draw_station_row(screen, idx, station, y, playing):
    screen.fill_rect(63, y - 1, 340, ROW_H + 2, BG)
    color = ACCENT if idx == playing else LINE
    screen.rect(64, y, 338, ROW_H, color, 2)
    name = _clip(screen, station["name"], 205)
    screen.text(name, 78, y + 12, TEXT if idx == playing else MUTED, None, 2)
    if idx == playing:
        screen.text_right("ON", 390, y + 12, ACCENT, None, 2)
    else:
        screen.text_right("TAP", 390, y + 12, MUTED, None, 2)


def update_radio_rows(screen, stations, scroll, old_playing, new_playing):
    """Redraw only the rows whose playing state changed."""
    redraw = []
    for idx in (old_playing, new_playing):
        if idx is None:
            continue
        if scroll <= idx < scroll + VISIBLE and idx not in redraw:
            redraw.append(idx)
    for idx in redraw:
        y = ROW_TOP + (idx - scroll) * ROW_STEP
        _draw_station_row(screen, idx, stations[idx], y, new_playing)
    screen.show()


def update_radio_list(screen, stations, scroll, playing):
    """Redraw only the station list area after a scroll."""
    screen.fill_rect(60, ROW_TOP - 2, 346, VISIBLE * ROW_STEP + 4, BG)
    for row in range(VISIBLE):
        idx = scroll + row
        if idx >= len(stations):
            break
        _draw_station_row(screen, idx, stations[idx],
                          ROW_TOP + row * ROW_STEP, playing)
    screen.show()


def _stop_stream(conn):
    if conn is not None:
        dec = conn.get("decoder")
        if dec is not None:
            try:
                dec.close()
            except Exception:
                pass
        _close_sock(conn.get("sock"))


def main():
    screen = hw.Screen(auto_refresh=False)
    touch = hw.TouchPad()
    boot = hw.Button()

    stations, volume, cfg = _load_config()
    speaker = hw.Speaker(volume=volume)
    if getattr(speaker, "ready_flag", False):
        speaker.volume(volume)

    scroll = 0
    playing = None
    conn = None
    status = "TAP A STATION TO PLAY" if stations else "NO STATIONS"
    warn = False
    dirty = True

    touching = False
    touch_down = None
    last_seen = 0
    start_scroll = 0
    max_d2 = 0
    moved = False

    while True:
        now = time.ticks_ms()

        if playing is not None and conn is not None:
            sock = conn["sock"]
            pending = conn.get("pending", b"")
            data = None
            got_none = False
            if pending:
                data = pending
                conn["pending"] = b""
            else:
                try:
                    data = sock.recv(1024)
                except OSError:
                    data = None
                    got_none = True
                except Exception as e:
                    print("[radio] stream error:", e)
                    data = b""
            if data == b"":
                old_playing = playing
                _stop_stream(conn)
                conn = None
                playing = None
                status = "STREAM ENDED"
                warn = False
                update_radio_rows(screen, stations, scroll, old_playing, None)
                update_radio_status(screen, None, status, warn)
            elif data:
                if conn.get("kind") == "raw":
                    pcm = _convert_chunk(data, conn["state"])
                    derr = None
                else:
                    pcm, derr = _decode_encoded(conn, data)
                if derr is not None:
                    old_playing = playing
                    _stop_stream(conn)
                    conn = None
                    playing = None
                    status = derr
                    warn = True
                    update_radio_rows(screen, stations, scroll,
                                      old_playing, None)
                    update_radio_status(screen, None, status, warn)
                else:
                    if pcm:
                        speaker.write(pcm)
                    conn["last_data"] = now
            elif got_none:
                if time.ticks_diff(now, conn["last_data"]) > 12000:
                    old_playing = playing
                    _stop_stream(conn)
                    conn = None
                    playing = None
                    status = "STREAM TIMEOUT"
                    warn = True
                    update_radio_rows(screen, stations, scroll,
                                      old_playing, None)
                    update_radio_status(screen, None, status, warn)

        p = touch.read()
        if p is not None:
            last_seen = now
            if not touching:
                touching = True
                touch_down = p
                start_scroll = scroll
                max_d2 = 0
                moved = False
            else:
                dx = p[0] - touch_down[0]
                dy = p[1] - touch_down[1]
                d2 = dx * dx + dy * dy
                if d2 > max_d2:
                    max_d2 = d2
                if not moved and abs(dy) > 16 and abs(dy) > abs(dx):
                    moved = True
                if moved:
                    delta = int(dy // ROW_STEP)
                    new_scroll = start_scroll - delta
                    max_scroll = max(0, len(stations) - VISIBLE)
                    if new_scroll < 0:
                        new_scroll = 0
                    if new_scroll > max_scroll:
                        new_scroll = max_scroll
                    if new_scroll != scroll:
                        scroll = new_scroll
                        update_radio_list(screen, stations, scroll, playing)
        elif touching and time.ticks_diff(now, last_seen) >= 90:
            if not moved and max_d2 <= 20 * 20:
                x = touch_down[0]
                y = touch_down[1]
                if _in_rect(BTN_STOP, x, y):
                    if playing is not None:
                        old_playing = playing
                        _stop_stream(conn)
                        conn = None
                        playing = None
                        status = "STOPPED"
                        warn = False
                        update_radio_rows(screen, stations, scroll,
                                          old_playing, None)
                        update_radio_status(screen, None, status, warn)
                elif _in_rect(BTN_VOL_DN, x, y) or _in_rect(BTN_VOL_UP, x, y):
                    if _in_rect(BTN_VOL_DN, x, y):
                        volume = max(0, volume - 5)
                    else:
                        volume = min(100, volume + 5)
                    speaker.volume(volume)
                    _save_volume(cfg, volume)
                    update_radio_volume(screen, volume)
                elif ROW_TOP <= y < ROW_TOP + VISIBLE * ROW_STEP:
                    row = (y - ROW_TOP) // ROW_STEP
                    idx = scroll + row
                    if 0 <= idx < len(stations):
                        if playing == idx:
                            old_playing = playing
                            _stop_stream(conn)
                            conn = None
                            playing = None
                            status = "STOPPED"
                            warn = False
                            update_radio_rows(screen, stations, scroll,
                                              old_playing, None)
                            update_radio_status(screen, None, status, warn)
                        else:
                            old_playing = playing
                            _stop_stream(conn)
                            conn = None
                            playing = None
                            status = "CONNECTING " + stations[idx]["name"]
                            warn = False
                            draw_radio(screen, stations, scroll, playing,
                                       status, False, volume)
                            conn, err = open_playback(stations[idx], speaker)
                            if err is not None:
                                status = err
                                warn = True
                                update_radio_rows(screen, stations, scroll,
                                                  old_playing, None)
                                update_radio_status(screen, None, status, warn)
                            else:
                                playing = idx
                                status = "PLAYING " + stations[idx]["name"]
                                warn = False
                                update_radio_rows(screen, stations, scroll,
                                                  None, idx)
                                update_radio_status(screen, idx, status, warn)
            touching = False
            touch_down = None
            max_d2 = 0
            moved = False

        if boot.was_pressed():
            _stop_stream(conn)
            conn = None
            try:
                speaker.close()
            except Exception:
                pass
            print("[radio] exiting")
            return

        if dirty:
            draw_radio(screen, stations, scroll, playing, status,
                       warn, volume)
            dirty = False

        time.sleep_ms(10)


if __name__ == "__main__":
    main()
