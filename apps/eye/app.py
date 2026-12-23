"""Boids & Ambient Eye Candy for esp-OS (466x466 AMOLED).

Modes:
  FLOCK  - flocking boids with glowing trails. Touch pulls the flock.
  ORBITS - rotating particle rings around a moving center.
  PULSE  - expanding ripple rings.

Controls:
  Touch            - attract the flock / move the center
  BOOT (short)     - next mode
  BOOT (hold 1.2s) - exit back to the app list
"""

import math
import random
import time

import hardware as hw

TAU = 6.283185307
BLACK = (0, 0, 0)
WHITE = (255, 255, 255)

_PAL = hw.palette()
ACCENT = _PAL["accent"]
MUTED = _PAL["muted"]

# ---------------------------------------------------------------------------
# Precomputed colors (RGB565 ints) so the draw loop does no mixing.
# ---------------------------------------------------------------------------
_BOID_COLORS = (
    (0, 255, 170),
    (0, 210, 255),
    (110, 150, 255),
    (190, 110, 255),
    (255, 90, 190),
    (255, 210, 70),
)
_RING_COLORS = (
    (0, 255, 180),
    (0, 190, 255),
    (90, 140, 255),
    (200, 90, 255),
    (255, 80, 180),
)

TRAIL = 8


def _fades(c, steps):
    """Fade colors from dark to bright c. Index 0 is dimmest."""
    out = []
    for i in range(steps):
        out.append(hw.color(hw.mix(BLACK, c, (i + 1) / float(steps))))
    return out


def _trail_fades(c):
    out = _fades(c, TRAIL + 1)[:TRAIL]
    out.append(hw.color(hw.mix(c, WHITE, 0.45)))
    return out


BOID_FADES = [_trail_fades(c) for c in _BOID_COLORS]
RING_FADES = []
for _c in _RING_COLORS:
    _head = hw.color(hw.mix(_c, WHITE, 0.25))
    _mid = hw.color(hw.mix(BLACK, _c, 0.55))
    _dim = hw.color(hw.mix(BLACK, _c, 0.22))
    RING_FADES.append((_head, _mid, _dim))

PULSE_GRAD = []
_P1 = (0, 255, 230)
_P2 = (190, 60, 255)
for _i in range(24):
    _k = _i / 23.0
    _soft = 0.35 + 0.65 * math.sin(_k * math.pi)
    _base = hw.mix(_P1, _P2, _k)
    PULSE_GRAD.append(hw.color(hw.mix(BLACK, _base, _soft)))

CORE = hw.color(WHITE)
ACCENT_INT = hw.color(ACCENT)

# ---------------------------------------------------------------------------
# Mode 1: Boids flock
# ---------------------------------------------------------------------------
N_BOIDS = 20
SEP2 = 62.0 * 62.0
NEI2 = 92.0 * 92.0


def init_boids(w, h):
    boids = []
    for i in range(N_BOIDS):
        a = random.random() * TAU
        sp = 1.6 + random.random() * 1.0
        boids.append([
            random.randint(40, w - 40),
            random.randint(40, h - 40),
            math.cos(a) * sp,
            math.sin(a) * sp,
            [],
            i % len(BOID_FADES),
        ])
    return boids


def update_boids(boids, w, h, attract):
    n = len(boids)
    for b in boids:
        tr = b[4]
        tr.append((b[0], b[1]))
        if len(tr) > TRAIL:
            tr.pop(0)

    for i in range(n):
        b = boids[i]
        x = b[0]
        y = b[1]
        vx = b[2]
        vy = b[3]
        ax = 0.0
        ay = 0.0
        cx = 0.0
        cy = 0.0
        avx = 0.0
        avy = 0.0
        cnt = 0
        for j in range(n):
            if j == i:
                continue
            o = boids[j]
            dx = o[0] - x
            dy = o[1] - y
            d2 = dx * dx + dy * dy
            if d2 < 1.0:
                continue
            if d2 < SEP2:
                wgt = 1.0 - d2 / SEP2
                ax -= dx * wgt * 0.55
                ay -= dy * wgt * 0.55
            if d2 < NEI2:
                cnt += 1
                cx += o[0]
                cy += o[1]
                avx += o[2]
                avy += o[3]
        if cnt:
            ax += (avx / cnt - vx) * 0.08
            ay += (avy / cnt - vy) * 0.08
            ax += (cx / cnt - x) * 0.0025
            ay += (cy / cnt - y) * 0.0025

        if attract is not None:
            dx = attract[0] - x
            dy = attract[1] - y
            d2 = dx * dx + dy * dy
            if d2 > 1.0:
                d = math.sqrt(d2)
                ax += dx / d * 0.55
                ay += dy / d * 0.55

        m = 46.0
        if x < m:
            ax += (m - x) * 0.05
        elif x > w - m:
            ax -= (x - (w - m)) * 0.05
        if y < m:
            ay += (m - y) * 0.05
        elif y > h - m:
            ay -= (y - (h - m)) * 0.05

        vx += ax
        vy += ay
        sp = math.sqrt(vx * vx + vy * vy)
        if sp > 3.4:
            s = 3.4 / sp
            vx *= s
            vy *= s
        elif sp < 1.2 and sp > 0.001:
            s = 1.2 / sp
            vx *= s
            vy *= s

        x += vx
        y += vy
        if x < 2:
            x = 2
            vx = abs(vx)
        elif x > w - 3:
            x = w - 3
            vx = -abs(vx)
        if y < 2:
            y = 2
            vy = abs(vy)
        elif y > h - 3:
            y = h - 3
            vy = -abs(vy)

        b[0] = x
        b[1] = y
        b[2] = vx
        b[3] = vy


def draw_boids(screen, boids):
    for b in boids:
        fades = BOID_FADES[b[5]]
        tr = b[4]
        offset = TRAIL - len(tr)
        for k in range(len(tr)):
            pt = tr[k]
            screen.fill_rect(int(pt[0]) - 1, int(pt[1]) - 1, 3, 3,
                             fades[k + offset])
    for b in boids:
        fades = BOID_FADES[b[5]]
        x = int(b[0])
        y = int(b[1])
        screen.fill_rect(x - 2, y - 2, 5, 5, fades[TRAIL])
        screen.fill_rect(x - 1, y - 1, 2, 2, CORE)


# ---------------------------------------------------------------------------
# Mode 2: Orbit rings
# ---------------------------------------------------------------------------
def init_orbits(w, h):
    radii = (55.0, 95.0, 135.0, 175.0, 205.0)
    counts = (4, 6, 8, 10, 12)
    speeds = (0.055, -0.043, 0.034, -0.027, 0.021)
    rings = []
    for i in range(5):
        rings.append([
            radii[i],
            speeds[i],
            counts[i],
            random.random() * TAU,
            RING_FADES[i],
        ])
    return rings


def draw_orbits(screen, rings, center, attract, w, h):
    tx = w * 0.5
    ty = h * 0.5
    if attract is not None:
        tx = attract[0]
        ty = attract[1]
    center[0] += (tx - center[0]) * 0.09
    center[1] += (ty - center[1]) * 0.09
    cx = center[0]
    cy = center[1]

    screen.fill_rect(int(cx) - 4, int(cy) - 4, 9, 9,
                     hw.color(hw.mix(BLACK, ACCENT, 0.55)))
    screen.fill_rect(int(cx) - 2, int(cy) - 2, 4, 4, CORE)

    for ring in rings:
        r = ring[0]
        speed = ring[1]
        count = ring[2]
        phase = ring[3] + speed
        if phase > TAU:
            phase -= TAU
        elif phase < 0.0:
            phase += TAU
        ring[3] = phase
        cols = ring[4]
        span = TAU / count
        wob = 10.0 * math.sin(phase * 3.0)
        for k in range(count):
            base = phase + k * span
            rr = r + wob * math.cos(k * 1.7 + phase)
            for t in range(3):
                a = base - speed * 2.4 * t
                x = cx + math.cos(a) * rr
                y = cy + math.sin(a) * rr
                size = 4 if t == 0 else 3
                half = size // 2
                screen.fill_rect(int(x) - half, int(y) - half, size, size,
                                 cols[t])


# ---------------------------------------------------------------------------
# Mode 3: Pulse ripples
# ---------------------------------------------------------------------------
PULSE_DOTS = 24


def init_pulse():
    return [i / 5.0 for i in range(5)]


def draw_pulse(screen, rings, center, attract, w, h, frame):
    tx = w * 0.5 + 16.0 * math.sin(frame * 0.021)
    ty = h * 0.5 + 16.0 * math.cos(frame * 0.017)
    if attract is not None:
        tx = attract[0]
        ty = attract[1]
    center[0] += (tx - center[0]) * 0.08
    center[1] += (ty - center[1]) * 0.08
    cx = center[0]
    cy = center[1]

    span = TAU / PULSE_DOTS
    for i in range(len(rings)):
        p = rings[i] + 0.010
        if p >= 1.0:
            p -= 1.0
        rings[i] = p
        r = p * 245.0
        idx = int(p * 23)
        col = PULSE_GRAD[idx]
        rot = p * 1.8
        size = 3 + idx // 8
        half = size // 2
        for k in range(PULSE_DOTS):
            a = k * span + rot
            rr = r * (1.0 + 0.05 * math.sin(k * 2.0 + p * 12.0))
            x = cx + math.cos(a) * rr
            y = cy + math.sin(a) * rr
            screen.fill_rect(int(x) - half, int(y) - half, size, size, col)

    screen.fill_rect(int(cx) - 5, int(cy) - 5, 11, 11,
                     hw.color(hw.mix(BLACK, ACCENT, 0.35)))
    screen.fill_rect(int(cx) - 2, int(cy) - 2, 5, 5, CORE)


# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------
MODE_NAMES = ("FLOCK", "ORBITS", "PULSE")


def main():
    screen = hw.Screen(auto_refresh=False)
    touch = hw.TouchPad()
    boot = hw.Button()

    w = screen.width
    h = screen.height

    boids = init_boids(w, h)
    orbits = init_orbits(w, h)
    pulse = init_pulse()
    orbit_center = [w * 0.5, h * 0.5]
    pulse_center = [w * 0.5, h * 0.5]

    mode = 0
    frame = 0
    boot_down = None
    hint_until = time.ticks_add(time.ticks_ms(), 2800)

    screen.clear(BLACK)

    while True:
        now = time.ticks_ms()
        p = touch.read()

        screen.clear(BLACK)

        if mode == 0:
            update_boids(boids, w, h, p)
            draw_boids(screen, boids)
        elif mode == 1:
            draw_orbits(screen, orbits, orbit_center, p, w, h)
        else:
            draw_pulse(screen, pulse, pulse_center, p, w, h, frame)

        if time.ticks_diff(hint_until, now) > 0:
            screen.center_text(MODE_NAMES[mode], 18, ACCENT, 3)
            screen.center_text("TAP: PLAY  BOOT: MODE", h - 30, MUTED, 2)

        screen.show()
        frame += 1

        # BOOT: short press changes mode, long hold exits.
        if boot.pressed():
            if boot_down is None:
                boot_down = now
            elif time.ticks_diff(now, boot_down) >= 1200:
                print("[eye] exiting to app list")
                return
        else:
            if boot_down is not None:
                held = time.ticks_diff(now, boot_down)
                boot_down = None
                if held >= 40:
                    mode = (mode + 1) % 3
                    if mode == 0:
                        boids = init_boids(w, h)
                    elif mode == 2:
                        pulse = init_pulse()
                    hint_until = time.ticks_add(now, 2800)

        time.sleep_ms(22)


if __name__ == "__main__":
    main()
