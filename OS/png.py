"""Small PNG decoder used only for app icons.

Adapted from Examples/show_png.py. Icons are decoded straight into a small
RGB565 buffer at the size we need, so a 400x400 icon.png costs about 15 KB
instead of a full-screen frame buffer.

Memory safety matters on MicroPython: we stream decompressed scanlines row by
row instead of allocating the full decompressed image at once.
"""

import gc
import struct

import settings as config
import display


def _read_exact(stream, n):
    """Read exactly n bytes (DeflateIO may return short reads)."""
    data = bytearray(n)
    mv = memoryview(data)
    got = 0
    while got < n:
        chunk = stream.read(n - got)
        if not chunk:
            break
        mv[got:got + len(chunk)] = chunk
        got += len(chunk)
    return data if got == n else None


def _decompress_stream(data):
    """Return an object with read(n) that yields zlib-deflated PNG bytes."""
    # Prefer streaming APIs so we never hold the full decompressed image.
    for mod_name in ("deflate", "zlib", "uzlib"):
        try:
            mod = __import__(mod_name)
        except Exception:
            continue
        if hasattr(mod, "DeflateIO"):
            import io
            for fmt_name, wbits in (("ZLIB", 15), ("RAW", -15)):
                fmt = getattr(mod, fmt_name, None)
                if fmt is None:
                    # Some builds take the numeric wbits/form only.
                    try:
                        return mod.DeflateIO(io.BytesIO(data), wbits)
                    except Exception:
                        continue
                try:
                    return mod.DeflateIO(io.BytesIO(data), fmt, wbits)
                except TypeError:
                    try:
                        return mod.DeflateIO(io.BytesIO(data), fmt)
                    except Exception:
                        pass
                except Exception:
                    pass
        if hasattr(mod, "decompress"):
            # Fallback: decompress whole stream (uses more RAM).
            raw = None
            for wbits in (15, -15, 0):
                try:
                    raw = mod.decompress(data, wbits)
                    break
                except TypeError:
                    try:
                        raw = mod.decompress(data)
                        break
                    except Exception:
                        pass
                except Exception:
                    pass
            if raw is not None:
                import io
                return io.BytesIO(raw)
    raise RuntimeError("no deflate module available")


def _paeth(a, b, c):
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def _recon(filt, cur, prev, bpp):
    if filt == 0:
        return cur
    out = bytearray(len(cur))
    for i in range(len(cur)):
        left = out[i - bpp] if i >= bpp else 0
        up = prev[i] if prev else 0
        ul = prev[i - bpp] if (prev and i >= bpp) else 0
        if filt == 1:
            out[i] = (cur[i] + left) & 0xFF
        elif filt == 2:
            out[i] = (cur[i] + up) & 0xFF
        elif filt == 3:
            out[i] = (cur[i] + ((left + up) >> 1)) & 0xFF
        elif filt == 4:
            out[i] = (cur[i] + _paeth(left, up, ul)) & 0xFF
        else:
            raise ValueError("bad PNG filter %s" % filt)
    return out


def _chunks(path):
    with open(path, "rb") as f:
        if f.read(8) != b"\x89PNG\r\n\x1a\n":
            raise ValueError("not a PNG")
        while True:
            hdr = f.read(8)
            if len(hdr) < 8:
                break
            length, ctype = struct.unpack(">I4s", hdr)
            cdata = f.read(length)
            f.read(4)  # CRC (not verified; saves code/ram)
            if len(cdata) != length:
                raise ValueError("truncated PNG")
            yield ctype, cdata
            if ctype == b"IEND":
                break


def icon_buffer(path, w, h, bg_rgb):
    """Return a packed RGB565 bytearray (w*h*2) for `path`, or None."""
    gc.collect()
    ihdr = None
    plte = None
    idat = bytearray()
    for ctype, cdata in _chunks(path):
        if ctype == b"IHDR":
            ihdr = struct.unpack(">IIBBBBB", cdata)
        elif ctype == b"PLTE":
            plte = cdata
        elif ctype == b"IDAT":
            idat.extend(cdata)
        elif ctype == b"IEND":
            break
    if ihdr is None:
        return None

    # IHDR = width, height, bit depth, colour type, compression, filter, interlace
    src_w, src_h, depth, ctype, _, _, interlace = ihdr
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(ctype)
    if depth != 8 or interlace != 0 or channels is None:
        return None
    if ctype == 3 and plte is None:
        return None

    row_bytes = src_w * channels
    stream = _decompress_stream(bytes(idat))
    # Free compressed data before allocating output.
    idat = None
    gc.collect()

    step_x = max(1, src_w // w)
    step_y = max(1, src_h // h)
    buf = bytearray(w * h * 2)
    prev = bytearray(row_bytes)
    dest_y = 0
    # Store as big-endian RGB565 (MSB first). display.blit() can swap if needed.
    big = True

    for src_y in range(src_h):
        fb = stream.read(1)
        if not fb:
            break
        filt = fb[0] if isinstance(fb, (bytes, bytearray)) else int(fb)
        cur = _read_exact(stream, row_bytes)
        if cur is None:
            break
        row = _recon(filt, cur, prev, channels)
        prev = row

        if (src_y % step_y) != 0 or dest_y >= h:
            continue

        base = dest_y * w * 2
        for dest_x in range(w):
            sx = dest_x * step_x
            if sx >= src_w:
                sx = src_w - 1
            si = sx * channels
            a = 255
            if ctype == 0:
                r = g = b = row[si]
            elif ctype == 2:
                r, g, b = row[si], row[si + 1], row[si + 2]
            elif ctype == 3:
                pi = row[si] * 3
                r, g, b = plte[pi], plte[pi + 1], plte[pi + 2]
            elif ctype == 4:
                r = g = b = row[si]
                a = row[si + 1]
            else:  # RGBA
                r, g, b = row[si], row[si + 1], row[si + 2]
                a = row[si + 3]

            if a < 255:
                r = (r * a + bg_rgb[0] * (255 - a)) // 255
                g = (g * a + bg_rgb[1] * (255 - a)) // 255
                b = (b * a + bg_rgb[2] * (255 - a)) // 255

            c = display.rgb565(r, g, b)
            di = base + dest_x * 2
            if big:
                buf[di] = (c >> 8) & 0xFF
                buf[di + 1] = c & 0xFF
            else:
                buf[di] = c & 0xFF
                buf[di + 1] = (c >> 8) & 0xFF
        dest_y += 1
        if dest_y >= h:
            # Drain remaining rows cheaply? not needed; we can stop.
            break

    if dest_y < h:
        return None
    return buf
