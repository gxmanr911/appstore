"""BitChat wire protocol and Ed25519 signing for MicroPython.

Implements the public (unencrypted) BitChat packet format:
- v1/v2 packet encode/decode
- announcement TLV payload
- Ed25519 signing for announce and public message packets

Private encrypted messages need the Noise XX protocol and are not supported.
"""

try:
    import hashlib
except Exception:
    hashlib = None

_MASK64 = 0xFFFFFFFFFFFFFFFF
_SHA512_K = (
    0x428a2f98d728ae22, 0x7137449123ef65cd, 0xb5c0fbcfec4d3b2f, 0xe9b5dba58189dbbc,
    0x3956c25bf348b538, 0x59f111f1b605d019, 0x923f82a4af194f9b, 0xab1c5ed5da6d8118,
    0xd807aa98a3030242, 0x12835b0145706fbe, 0x243185be4ee4b28c, 0x550c7dc3d5ffb4e2,
    0x72be5d74f27b896f, 0x80deb1fe3b1696b1, 0x9bdc06a725c71235, 0xc19bf174cf692694,
    0xe49b69c19ef14ad2, 0xefbe4786384f25e3, 0x0fc19dc68b8cd5b5, 0x240ca1cc77ac9c65,
    0x2de92c6f592b0275, 0x4a7484aa6ea6e483, 0x5cb0a9dcbd41fbd4, 0x76f988da831153b5,
    0x983e5152ee66dfab, 0xa831c66d2db43210, 0xb00327c898fb213f, 0xbf597fc7beef0ee4,
    0xc6e00bf33da88fc2, 0xd5a79147930aa725, 0x06ca6351e003826f, 0x142929670a0e6e70,
    0x27b70a8546d22ffc, 0x2e1b21385c26c926, 0x4d2c6dfc5ac42aed, 0x53380d139d95b3df,
    0x650a73548baf63de, 0x766a0abb3c77b2a8, 0x81c2c92e47edaee6, 0x92722c851482353b,
    0xa2bfe8a14cf10364, 0xa81a664bbc423001, 0xc24b8b70d0f89791, 0xc76c51a30654be30,
    0xd192e819d6ef5218, 0xd69906245565a910, 0xf40e35855771202a, 0x106aa07032bbd1b8,
    0x19a4c116b8d2d0c8, 0x1e376c085141ab53, 0x2748774cdf8eeb99, 0x34b0bcb5e19b48a8,
    0x391c0cb3c5c95a63, 0x4ed8aa4ae3418acb, 0x5b9cca4f7763e373, 0x682e6ff3d6b2b8a3,
    0x748f82ee5defb2fc, 0x78a5636f43172f60, 0x84c87814a1f0ab72, 0x8cc702081a6439ec,
    0x90befffa23631e28, 0xa4506cebde82bde9, 0xbef9a3f7b2c67915, 0xc67178f2e372532b,
    0xca273eceea26619c, 0xd186b8c721c0c207, 0xeada7dd6cde0eb1e, 0xf57d4f7fee6ed178,
    0x06f067aa72176fba, 0x0a637dc5a2c898a6, 0x113f9804bef90dae, 0x1b710b35131c471b,
    0x28db77f523047d84, 0x32caab7b40c72493, 0x3c9ebe0a15c9bebc, 0x431d67c49c100d4c,
    0x4cc5d4becb3e42b6, 0x597f299cfc657e2a, 0x5fcb6fab3ad6faec, 0x6c44198c4a475817,
)
_SHA512_H = (
    0x6a09e667f3bcc908, 0xbb67ae8584caa73b, 0x3c6ef372fe94f82b, 0xa54ff53a5f1d36f1,
    0x510e527fade682d1, 0x9b05688c2b3e6c1f, 0x1f83d9abfb41bd6b, 0x5be0cd19137e2179,
)


def _rotr64(x, n):
    return ((x >> n) | (x << (64 - n))) & _MASK64


def _sha512_py(msg):
    msg = bytes(msg)
    h = list(_SHA512_H)
    bit_len = len(msg) * 8
    msg += b"\x80"
    while len(msg) % 128 != 112:
        msg += b"\x00"
    msg += bit_len.to_bytes(16, "big")
    k = _SHA512_K
    for off in range(0, len(msg), 128):
        w = []
        for i in range(16):
            p = off + i * 8
            w.append(int.from_bytes(msg[p:p + 8], "big"))
        for i in range(16, 80):
            x = w[i - 15]
            y = w[i - 2]
            s0 = _rotr64(x, 1) ^ _rotr64(x, 8) ^ (x >> 7)
            s1 = _rotr64(y, 19) ^ _rotr64(y, 61) ^ (y >> 6)
            w.append((w[i - 16] + s0 + w[i - 7] + s1) & _MASK64)
        a, b, c, d, e, f, g, hh = h
        for i in range(80):
            s1 = _rotr64(e, 14) ^ _rotr64(e, 18) ^ _rotr64(e, 41)
            ch = (e & f) ^ ((~e) & g)
            t1 = (hh + s1 + ch + k[i] + w[i]) & _MASK64
            s0 = _rotr64(a, 28) ^ _rotr64(a, 34) ^ _rotr64(a, 39)
            maj = (a & b) ^ (a & c) ^ (b & c)
            t2 = (s0 + maj) & _MASK64
            hh, g, f, e, d, c, b, a = (
                g, f, e, (d + t1) & _MASK64, c, b, a, (t1 + t2) & _MASK64)
        h = [(h[i] + v) & _MASK64 for i, v in enumerate((a, b, c, d, e, f, g, hh))]
    out = bytearray()
    for v in h:
        out += v.to_bytes(8, "big")
    return bytes(out)


def sha512(data):
    if hashlib is not None:
        try:
            return hashlib.sha512(data).digest()
        except Exception:
            pass
    return _sha512_py(data)


def sha256(data):
    if hashlib is not None:
        try:
            return hashlib.sha256(data).digest()
        except Exception:
            pass
    return _sha256_py(data)


def _sha256_py(data):
    data = bytes(data)
    h = [0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
         0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19]
    k = (
        0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
        0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
        0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
        0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
        0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
        0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
        0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
        0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
    )
    m = 0xFFFFFFFF
    msg = data + b"\x80"
    bit_len = len(data) * 8
    while len(msg) % 64 != 56:
        msg += b"\x00"
    msg += bit_len.to_bytes(8, "big")
    for off in range(0, len(msg), 64):
        w = [int.from_bytes(msg[off + i * 4:off + i * 4 + 4], "big") for i in range(16)]
        for i in range(16, 64):
            x = w[i - 15]
            y = w[i - 2]
            s0 = _rotr32(x, 7) ^ _rotr32(x, 18) ^ (x >> 3)
            s1 = _rotr32(y, 17) ^ _rotr32(y, 19) ^ (y >> 10)
            w.append((w[i - 16] + s0 + w[i - 7] + s1) & m)
        a, b, c, d, e, f, g, hh = h
        for i in range(64):
            s1 = _rotr32(e, 6) ^ _rotr32(e, 11) ^ _rotr32(e, 25)
            ch = (e & f) ^ ((~e) & g)
            t1 = (hh + s1 + ch + k[i] + w[i]) & m
            s0 = _rotr32(a, 2) ^ _rotr32(a, 13) ^ _rotr32(a, 22)
            maj = (a & b) ^ (a & c) ^ (b & c)
            t2 = (s0 + maj) & m
            hh, g, f, e, d, c, b, a = g, f, e, (d + t1) & m, c, b, a, (t1 + t2) & m
        h = [(h[i] + v) & m for i, v in enumerate((a, b, c, d, e, f, g, hh))]
    return b"".join(v.to_bytes(4, "big") for v in h)


def _rotr32(x, n):
    return ((x >> n) | (x << (32 - n))) & 0xFFFFFFFF


# Ed25519 (extended coordinates, RFC 8032)
_P = 2 ** 255 - 19
_L = 2 ** 252 + 27742317777372353535851937790883648493
_D = (-121665 * pow(121666, _P - 2, _P)) % _P
_I = pow(2, (_P - 1) // 4, _P)
_BY = (4 * pow(5, _P - 2, _P)) % _P


def _xrecover(y):
    xx = (y * y - 1) * pow(_D * y * y + 1, _P - 2, _P) % _P
    x = pow(xx, (_P + 3) // 8, _P)
    if (x * x - xx) % _P != 0:
        x = x * _I % _P
    if x % 2 != 0:
        x = _P - x
    return x


_BX = _xrecover(_BY)
_B = (_BX, _BY, 1, _BX * _BY % _P)
_ID = (0, 1, 1, 0)
_BTABLE = None


def _padd(P, Q):
    X1, Y1, Z1, T1 = P
    X2, Y2, Z2, T2 = Q
    A = (Y1 - X1) * (Y2 - X2) % _P
    Bb = (Y1 + X1) * (Y2 + X2) % _P
    C = T1 * 2 * _D * T2 % _P
    Dd = Z1 * 2 * Z2 % _P
    E = Bb - A
    F = Dd - C
    G = Dd + C
    Hh = Bb + A
    return (E * F % _P, G * Hh % _P, F * G % _P, E * Hh % _P)


def _pdbl(P):
    X1, Y1, Z1, _T1 = P
    A = X1 * X1 % _P
    Bb = Y1 * Y1 % _P
    C = 2 * Z1 * Z1 % _P
    Hh = (A + Bb) % _P
    E = (Hh - (X1 + Y1) * (X1 + Y1)) % _P
    G = (A - Bb) % _P
    F = (C + G) % _P
    return (E * F % _P, G * Hh % _P, F * G % _P, E * Hh % _P)


def _smult_base(e):
    global _BTABLE
    if _BTABLE is None:
        table = []
        P = _B
        for _i in range(256):
            table.append(P)
            P = _pdbl(P)
        _BTABLE = table
    Q = _ID
    i = 0
    while e:
        if e & 1:
            Q = _padd(Q, _BTABLE[i])
        e >>= 1
        i += 1
    return Q


def _encpoint(P):
    X, Y, Z, _T = P
    zi = pow(Z, _P - 2, _P)
    x = X * zi % _P
    y = Y * zi % _P
    return (y | ((x & 1) << 255)).to_bytes(32, "little")


def keypair(seed):
    """Return (expanded_key_dict, public_key_bytes)."""
    seed = bytes(seed)[:32]
    if len(seed) < 32:
        seed = seed + b"\x00" * (32 - len(seed))
    hh = sha512(seed)
    a = int.from_bytes(hh[:32], "little")
    a &= (1 << 254) - 8
    a |= 1 << 254
    pub = _encpoint(_smult_base(a))
    return {"a": a, "prefix": hh[32:], "pub": pub}, pub


def sign_packet(expanded, msg):
    """Return a 64-byte Ed25519 signature for msg."""
    a = expanded["a"]
    prefix = expanded["prefix"]
    A = expanded["pub"]
    r = int.from_bytes(sha512(prefix + bytes(msg)), "little") % _L
    R = _encpoint(_smult_base(r))
    k = int.from_bytes(sha512(R + A + bytes(msg)), "little") % _L
    S = (r + k * a) % _L
    return R + S.to_bytes(32, "little")


# Packet format constants
TYPE_ANNOUNCE = 0x01
TYPE_MESSAGE = 0x02
TYPE_FRAGMENT = 0x20
TYPE_NOISE_HANDSHAKE = 0x10
TYPE_NOISE_ENCRYPTED = 0x11
FLAG_RECIPIENT = 0x01
FLAG_SIGNATURE = 0x02
FLAG_COMPRESSED = 0x04
FLAG_ROUTE = 0x08
FLAG_RSR = 0x10
MESSAGE_TTL = 7


def _pad_bytes(data, target):
    if len(data) >= target:
        return data
    n = target - len(data)
    if n > 255:
        return data
    return bytes(data) + bytes([n]) * n


def wire_block_size(n):
    for block in (256, 512, 768, 1024, 1280, 1536, 1792, 2048):
        if n <= block:
            return block
    return n


def signing_block_size(n):
    for block in (256, 512, 1024, 2048):
        if n + 16 <= block:
            return block
    return n


def encode_packet(ptype, sender_id, timestamp_ms, payload, ttl=MESSAGE_TTL,
                  version=1, recipient=None, signature=None, padding=False):
    flags = 0
    if recipient is not None:
        flags |= FLAG_RECIPIENT
    if signature is not None:
        flags |= FLAG_SIGNATURE
    if version == 1:
        header = (bytes([1, ptype, ttl]) +
                  int(timestamp_ms).to_bytes(8, "big") +
                  bytes([flags]) +
                  len(payload).to_bytes(2, "big"))
    else:
        header = (bytes([2, ptype, ttl]) +
                  int(timestamp_ms).to_bytes(8, "big") +
                  bytes([flags]) +
                  len(payload).to_bytes(4, "big"))
    sid = bytes(sender_id)[:8]
    data = header + sid + b"\x00" * (8 - len(sid))
    if recipient is not None:
        rid = bytes(recipient)[:8]
        data += rid + b"\x00" * (8 - len(rid))
    data += bytes(payload)
    if signature is not None:
        sig = bytes(signature)[:64]
        data += sig + b"\x00" * (64 - len(sig))
    if padding:
        data = _pad_bytes(data, wire_block_size(len(data)))
    return data


def sign_and_encode(expanded, ptype, sender_id, timestamp_ms, payload,
                    ttl=MESSAGE_TTL, version=1, recipient=None):
    unsigned = encode_packet(ptype, sender_id, timestamp_ms, payload,
                             ttl=0, version=version, recipient=recipient,
                             signature=None, padding=False)
    target = signing_block_size(len(unsigned))
    preimage = _pad_bytes(unsigned, target)
    sig = sign_packet(expanded, preimage)
    return encode_packet(ptype, sender_id, timestamp_ms, payload,
                         ttl=ttl, version=version, recipient=recipient,
                         signature=sig, padding=False)


def expected_frame_size(data):
    """Return total unpadded wire frame size, or None if header is incomplete."""
    n = len(data)
    if n < 14:
        return None
    version = data[0]
    if version == 1:
        header_size = 14
        if n < 14:
            return None
        plen = int.from_bytes(data[12:14], "big")
    elif version == 2:
        header_size = 16
        if n < 16:
            return None
        plen = int.from_bytes(data[12:16], "big")
    else:
        return None
    flags = data[11]
    need = header_size + 8
    if flags & FLAG_RECIPIENT:
        need += 8
    if version >= 2 and (flags & FLAG_ROUTE):
        if n <= need:
            return None
        count = data[need]
        need += 1 + count * 8
    total = need + plen
    if flags & FLAG_SIGNATURE:
        total += 64
    ptype = data[1]
    if ptype in (TYPE_NOISE_HANDSHAKE, TYPE_NOISE_ENCRYPTED):
        return wire_block_size(total)
    return total


def decode_packet(data):
    data = bytes(data)
    if len(data) < 22:
        return None
    version = data[0]
    if version == 1:
        header_size = 14
        if len(data) < 14:
            return None
        plen = int.from_bytes(data[12:14], "big")
    elif version == 2:
        header_size = 16
        if len(data) < 16:
            return None
        plen = int.from_bytes(data[12:16], "big")
    else:
        return None
    ptype = data[1]
    ttl = data[2]
    timestamp = int.from_bytes(data[3:11], "big")
    flags = data[11]
    if flags & FLAG_COMPRESSED:
        return None
    off = header_size
    if len(data) < off + 8:
        return None
    sender = data[off:off + 8]
    off += 8
    recipient = None
    if flags & FLAG_RECIPIENT:
        if len(data) < off + 8:
            return None
        recipient = data[off:off + 8]
        off += 8
    if version >= 2 and (flags & FLAG_ROUTE):
        if len(data) <= off:
            return None
        count = data[off]
        off += 1 + count * 8
    if off + plen > len(data):
        return None
    payload = data[off:off + plen]
    off += plen
    signature = None
    if flags & FLAG_SIGNATURE:
        if len(data) < off + 64:
            return None
        signature = data[off:off + 64]
        off += 64
    return {
        "version": version,
        "type": ptype,
        "ttl": ttl,
        "timestamp": timestamp,
        "flags": flags,
        "sender": sender,
        "recipient": recipient,
        "payload": payload,
        "signature": signature,
    }


def announce_payload(nickname, noise_pub, signing_pub):
    nick = str(nickname).encode("utf-8")[:20]
    noise_pub = bytes(noise_pub)[:32]
    signing_pub = bytes(signing_pub)[:32]
    out = bytearray()
    out += bytes([0x01, len(nick)]) + nick
    out += bytes([0x02, len(noise_pub)]) + noise_pub
    out += bytes([0x03, len(signing_pub)]) + signing_pub
    return bytes(out)


def parse_announcement(payload):
    nick = ""
    noise = None
    signing = None
    data = bytes(payload)
    i = 0
    while i + 2 <= len(data):
        t = data[i]
        l = data[i + 1]
        i += 2
        if i + l > len(data):
            break
        value = data[i:i + l]
        i += l
        if t == 0x01:
            try:
                nick = value.decode("utf-8", "ignore")
            except Exception:
                nick = ""
        elif t == 0x02:
            noise = value
        elif t == 0x03:
            signing = value
    return nick, noise, signing
