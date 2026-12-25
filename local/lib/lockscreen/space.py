# The lock screen's space animations (ui.py draws them; Settings → Idle & lock picks one):
#   Nebula     clouds of gas folding slowly, stars twinkling through them (web-lock's Nebula scene)
#   Warp       flying through the stars, each a streak from the middle outwards (web-lock's Starfield Warp)
#   BlackHole  a black hole and its glowing disk, the light bent around it as it really would be, the stars too
#   Planet     a ringed planet turning, its moon going round it, shooting stars
# A key typed: a wave of light, a push forwards, a flare in the disk, a shooting star. A wrong password: red for a moment.
#
# Each makes one picture of light, (h, w, RGB floats), and a list of stars; Space.done() turns that into characters
# (cells.py), or in a style without them (soft) into a picture on a finer grid of its own, SOFT px a cell: stars
# need sharp points. What doesn't move (the bent rays, the planet's sphere) is worked out once, in __init__.
import math

import numpy as np

from cells import ALPHA, cell_size, glyph_atlas, ramp_index

SOFT = 4            # px of a cell in soft
SHADE = .62         # soft: how much of the wallpaper the dark of space hides
RED = 2.0           # s a wrong password shows
STAR_GLYPHS = np.array((1, 2, 6, 7))    # . · + * : a star's character by its brightness
BLUE, VIOLET, CYAN, WHITE, ALERT = "#7aa2f7", "#bb9af7", "#7dcfff", "#c0caf5", "#f7768e"


class Noise:
    """Smooth noise from a table of random numbers, 0..1; fbm: five octaves of it (0..1, about .5)."""

    def __init__(self, rng, n=256):
        self.n, self.table = n, rng.random((n, n), np.float32).ravel()

    def __call__(self, x, y):
        n, table = self.n, self.table
        i, j = np.floor(x), np.floor(y)
        u, v = x - i, y - j
        i, j = i.astype(np.int32) % n, j.astype(np.int32) % n
        u, v = u * u * (3 - 2 * u), v * v * (3 - 2 * v)
        i1, j, j1 = (i + 1) % n, j * n, (j + 1) % n * n
        top = table[j + i] * (1 - u) + table[j + i1] * u
        low = table[j1 + i] * (1 - u) + table[j1 + i1] * u
        return top * (1 - v) + low * v

    def fbm(self, x, y, octaves=5):
        total, k = 0, .5
        for _ in range(octaves):
            total = total + k * self(x, y)
            x, y, k = x * 1.6 + y * 1.2 + 3.1, y * 1.6 - x * 1.2 + 7.7, k / 2     # turned: no grid shows
        return total


def level(v):
    """Rows blended with their neighbours: thin bands seen nearly from their edge don't show the grid's steps."""
    v = np.pad(v, [(1, 1)] + [(0, 0)] * (v.ndim - 1), mode="edge")
    return v[1:-1] * np.float32(.5) + (v[:-2] + v[2:]) * np.float32(.25)


def smooth(a, b, x):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


class Space:
    soft = False    # no characters (ui.py sets it on the class, before it's made)

    def __init__(self, width, height, font, rgb):
        """width x height px; rgb turns a Tokyo Night hex into the theme's (r, g, b) floats."""
        self.cw, self.ch = (SOFT, SOFT) if self.soft else cell_size(font)
        self.w, self.h = width // self.cw + 1, height // self.ch + 1
        self.px, self.py = self.w * self.cw, self.h * self.ch
        self.width, self.height = width, height
        self.atlas = None if self.soft else glyph_atlas(self.cw, self.ch, font)
        self.colour = lambda c: np.array(rgb(c), np.float32)
        self.blue, self.violet, self.cyan, self.white, self.alert = (
            self.colour(c) for c in (BLUE, VIOLET, CYAN, WHITE, ALERT))
        self.rng = np.random.default_rng()
        self.noise = Noise(self.rng)
        # each cell's middle, in px
        self.x = ((np.arange(self.w) + .5) * self.cw).astype(np.float32)[None, :]
        self.y = ((np.arange(self.h) + .5) * self.ch).astype(np.float32)[:, None]
        self.events = []    # (when, kind)
        self.last = None

    def ripple(self, kind, now):
        self.events.append((now, kind))

    def since(self, now):
        """(seconds since the last frame, how much the keys push 0.., how red it is 0..1)."""
        dt = 0 if self.last is None else min(now - self.last, .1)     # the screens were off: no jump
        self.last = now
        self.events = [(t0, k) for t0, k in self.events if now - t0 < 4]
        push = min(sum(math.exp(-(now - t0) / .7) for t0, _ in self.events), 3)
        red = max((max(1 - (now - t0) / RED, 0) ** 1.5 for t0, k in self.events if k == "fail"), default=0)
        return dt, push, red

    def some_stars(self, n):
        """n stars all over: (x px, y px, brightness, twinkle speed, phase), most of them faint."""
        r = self.rng
        return (r.uniform(0, self.width, n), r.uniform(0, self.height, n), r.uniform(.25, 1, n) ** 2,
                r.uniform(.5, 2, n), r.uniform(0, 2 * math.pi, n))

    def streaks(self, picture, x0, y0, x1, y1, light, colours, steps=24):
        """Add lines of light from (x0, y0), dark, to (x1, y1), as bright as `light`."""
        k = np.linspace(0, 1, steps, dtype=np.float32)[None, :]
        col = (x0[:, None] + (x1 - x0)[:, None] * k) / self.cw
        row = (y0[:, None] + (y1 - y0)[:, None] * k) / self.ch
        # what falls in one cell adds up to the line's light there, not to the number of steps
        spread = np.maximum(np.abs(x1 - x0) / self.cw, np.abs(y1 - y0) / self.ch)
        each = (light * np.clip(spread / steps, 1 / steps, 1))[:, None] * 2 * k
        ok = (col >= 1) & (col < self.w - 1) & (row >= 1) & (row < self.h - 1)
        col, row, each = col[ok], row[ok], each[ok, None] * np.broadcast_to(colours[:, None], (*ok.shape, 3))[ok]
        if self.soft:       # shared by the four cells round each point: no steps along a slanted line
            col, row = col - .5, row - .5
            c, r = col.astype(np.int32), row.astype(np.int32)
            fc, fr = col - c, row - r
            at = np.concatenate([r * self.w + c, r * self.w + c + 1, (r + 1) * self.w + c, (r + 1) * self.w + c + 1])
            part = np.concatenate([(1 - fr) * (1 - fc), (1 - fr) * fc, fr * (1 - fc), fr * fc])
        else:
            at, part = row.astype(np.int32) * self.w + col.astype(np.int32), 1
        for i in range(3):
            add = np.bincount(at, np.tile(each[:, i], len(at) // max(len(each), 1)) * part, self.w * self.h)
            picture[..., i] += add.reshape(self.h, self.w)

    def done(self, picture, stars, red):
        """What frame() returns, from the light and stars (x px, y px, brightness)."""
        x, y, bright = stars
        col, row = (x / self.cw).astype(np.int32), (y / self.ch).astype(np.int32)
        ok = (col >= 0) & (col < self.w) & (row >= 0) & (row < self.h) & (bright > .04)
        col, row, bright = col[ok], row[ok], bright[ok].astype(np.float32)
        picture = picture.astype(np.float32, copy=False)
        if red:
            glow = picture.max(axis=2, keepdims=True)
            picture = picture + (self.alert * glow - picture) * min(red * 1.2, 1)
        if self.soft:
            picture[row, col] += self.white * bright[:, None]
            light = np.maximum(np.maximum(picture[..., 0], picture[..., 1]), picture[..., 2])
            picture = picture * (255 / np.maximum(light, 1))[..., None]        # too bright: its hue stays
            out = np.empty((self.h, self.w, 4), np.uint8)
            out[..., :3] = picture
            out[..., 3] = np.clip(light, SHADE, 1) * 255
            return None, out.tobytes()
        light = picture.max(axis=2)
        glyph = ramp_index(np.clip(light, 0, 1))
        colours = picture / np.maximum(light, 1e-4)[..., None] * (.5 + .5 * np.clip(light, 0, 1))[..., None]
        over = bright > light[row, col]     # a star shows where the gas in front of it is thin
        row, col, bright = row[over], col[over], bright[over]
        glyph[row, col] = STAR_GLYPHS[np.minimum((bright * 4).astype(np.intp), 3)]
        colours[row, col] = self.white * (.5 + .5 * np.minimum(bright, 1))[:, None]
        out = np.empty((self.h, self.w, 4), np.uint8)
        out[..., :3] = np.clip(colours * 255, 0, 255)
        out[..., 3] = int(ALPHA * 255)
        return self.atlas[glyph].transpose(0, 2, 1, 3).reshape(self.py, self.px).tobytes(), out.tobytes()


class Nebula(Space):
    KEY = .5        # s between two pictures of the gas: it moves slowly, the frames between are blends of them
    WAVE = 900      # px/s a key's wave of light goes outwards

    def __init__(self, *a):
        super().__init__(*a)
        self.coarse = 2 if self.soft else 1     # the gas on every other cell: it has no edges
        k = self.coarse
        self.gx = ((self.x[:, ::k] - self.width / 2) / self.height * 2.2).repeat(len(self.y[::k]), 0)
        self.gy = ((self.height / 2 - self.y[::k]) / self.height * 2.2).repeat(self.gx.shape[1], 1)
        off = np.hypot(self.x / self.width - .5, self.y / self.height - .5)
        self.edge = (1 - .45 * off)[..., None].astype(np.float32)
        self.away = np.hypot(self.x - self.width / 2, self.y - self.height / 2)
        self.keys = {}      # number → the gas at that number x KEY seconds
        self.stars = self.some_stars(int(self.width * self.height / 3500))
        self.rose = self.violet * .45 + self.alert * .55

    def gas(self, n):
        if n not in self.keys:
            t, fbm, x, y = n * self.KEY * .6 + 40, self.noise.fbm, self.gx, self.gy
            qx, qy = fbm(x + t * .03, y + t * .03), fbm(x + 5.2 - t * .025, y + 1.3 - t * .025)
            wx = fbm(x + 3 * qx + 1.7 + t * .04, y + 3 * qy + 9.2 + t * .04, 4)
            wy = fbm(x + 3 * qx + 8.3 - t * .03, y + 3 * qy + 2.8 - t * .03, 4)
            f = fbm(x + 3.5 * wx, y + 3.5 * wy)
            mix = lambda a, b, k: a + (b - a) * k[..., None]    # noqa: E731
            c = mix(self.violet * .10, self.violet * .62, np.clip(f * f * 2.4, 0, 1))
            c = mix(c, self.blue * .70, smooth(.35, .95, np.hypot(qx, qy)) * .85)
            c = mix(c, self.rose * .75, smooth(.45, .75, wx) * .6)
            c = c * (smooth(.22, .9, f) * 1.25)[..., None]
            if self.coarse == 2:        # the cells between: halfway
                full = np.empty((2 * c.shape[0], 2 * c.shape[1], 3), np.float32)
                full[::2, ::2] = c
                full[::2, 1:-1:2], full[::2, -1] = (c[:, :-1] + c[:, 1:]) / 2, c[:, -1]
                full[1:-1:2], full[-1] = (full[:-2:2] + full[2::2]) / 2, full[-2]
                c = full[:self.h, :self.w]
            self.keys[n] = (c * self.edge).astype(np.float32)
        return self.keys[n]

    def frame(self, now):
        _dt, push, red = self.since(now)
        n = int(now / self.KEY)
        self.keys = {k: v for k, v in self.keys.items() if k in (n, n + 1)}
        a, b = self.gas(n), self.gas(n + 1)
        picture = a + (b - a) * np.float32(now / self.KEY - n)
        wave = 1 + .12 * push
        for t0, _kind in self.events:
            age = now - t0
            if age < 1.3:
                wave = wave + .9 * np.exp(-((self.away - self.WAVE * age) / 90) ** 2) * (1 - age / 1.3)
        picture = picture * (wave[..., None] if np.ndim(wave) else np.float32(wave))
        x, y, bright, speed, phase = self.stars
        return self.done(picture, (x, y, bright * (.6 + .4 * np.sin(now * speed + phase))), red)


class Warp(Space):
    DEPTH = 1000

    def __init__(self, *a):
        super().__init__(*a)
        r, n = self.rng, int(min(900, self.width * self.height / 1400))
        self.sx, self.sy = r.uniform(-1, 1, n) * self.width, r.uniform(-1, 1, n) * self.height
        self.z = r.uniform(1, self.DEPTH, n)
        k = r.random((n, 1))
        hue = np.where(k < .5, self.cyan + (self.blue - self.cyan) * 2 * k, self.blue + (self.violet - self.blue) * (2 * k - 1))
        self.hues = (hue * .7 + self.white * .3).astype(np.float32)
        d = np.hypot(self.x - self.width / 2, self.y - self.height / 2) / (max(self.width, self.height) * .6)
        self.glow = (self.blue * .16 * np.clip(1 - d, 0, 1)[..., None] ** 2).astype(np.float32)

    def frame(self, now):
        dt, push, red = self.since(now)
        speed = (160 + 60 * math.sin(now * .2)) * (1 + 1.1 * push)
        self.z -= speed * dt
        gone = np.nonzero(self.z < 12)[0]
        self.z[gone] = self.DEPTH * self.rng.uniform(.8, 1, len(gone))
        self.sx[gone] = self.rng.uniform(-1, 1, len(gone)) * self.width
        self.sy[gone] = self.rng.uniform(-1, 1, len(gone)) * self.height
        near = 1 - self.z / self.DEPTH
        head, tail = 160 / self.z, 160 / (self.z + speed * (.09 + .05 * push))    # its light trails behind it
        cx, cy = self.width / 2, self.height / 2
        picture = self.glow * (1 + .5 * push)
        most = 22 * self.cw / np.maximum(np.maximum(np.abs(self.sx), np.abs(self.sy)), 1)   # longer ones would be dots
        tail = np.maximum(tail, head - most)
        light = np.clip(near * 1.4, 0, 1) ** 1.3
        self.streaks(picture, cx + self.sx * tail, cy + self.sy * tail, cx + self.sx * head, cy + self.sy * head,
                     light, self.hues)
        return self.done(picture, (cx + self.sx * head, cy + self.sy * head, light * .8), red)


class BlackHole(Space):
    """In units of the hole's mass: its shadow is 5.2 wide, the disk reaches from 6 to DISK."""
    AT = (.80, .44)         # the hole, as parts of the screen: beside the card
    MASS = .0215            # its mass, as a part of the height
    DISK = 21
    SEEN = math.radians(81) # from nearly the disk's edge
    TILT = math.radians(-14)
    AGAIN = 24.0            # s: the swirls wind up, so each set of them fades out for a fresh one

    def __init__(self, *a):
        super().__init__(*a)
        m = self.height * self.MASS
        self.m, self.cx, self.cy = m, self.width * self.AT[0], self.height * self.AT[1]
        X, Y = (self.x - self.cx) / m, (self.cy - self.y) / m
        c, s = math.cos(self.TILT), math.sin(self.TILT)
        X, Y = X * c - Y * s, X * s + Y * c
        b, up = np.hypot(X, Y), Y / np.maximum(np.hypot(X, Y), 1e-6)
        side = X / np.maximum(b, 1e-6)
        rays, self.step = self.trace()
        # a ray meets the disk's plane at this angle round the hole, then again half a turn on (its underside)
        ci, si = math.cos(self.SEEN), math.sin(self.SEEN)
        first = np.arctan2(ci, -si * up)
        self.layers = []
        for turn in (0, 1):
            phi = first + turn * math.pi
            r = self.look(rays, b, phi)
            on = np.nonzero((r > 6) & (r < self.DISK))
            r, p = r[on], phi[on]
            across, along = np.sin(p) * side[on], np.sin(p) * up[on] * ci - np.cos(p) * si
            around = np.arctan2(along, across)
            # the side coming towards us is brighter and bluer; light climbing out of the hole loses some
            shift = np.sqrt(1 - 3 / r) / (1 + r ** -.5 * si * np.cos(around) * .8)
            light = smooth(6, 7.6, r) * smooth(self.DISK, 11, r) * (8 / r) ** 1.4 * shift ** 3 * 1.15
            hot = np.clip((shift - .55) * 1.1 + (9 - r) * .06, 0, 1)[:, None]
            tint = np.where(hot < .5, self.violet + (self.blue - self.violet) * 2 * hot,
                            self.blue + (self.white - self.blue) * (2 * hot - 1))
            # on a turning circle: no seam where the angle starts again
            self.layers.append((on, r, around, 1.9 * r ** -1.5 * 6, (light[:, None] * tint).astype(np.float32)))
        ring = np.exp(-((b - 5.3) / (.22 if self.soft else .45)) ** 2) * .5 + .10 * np.exp(-np.maximum(b - 5.2, 0) / 9) * (b > 5.2)
        self.halo = (ring[..., None] * (self.blue * .6 + self.white * .4)).astype(np.float32)
        far = max(self.width, self.height) * 1.1    # the sky turns about the hole, slowly
        n = int(far * far * 4 / 6000)
        r = self.rng
        self.star = (np.sqrt(r.random(n)) * far, r.uniform(0, 2 * math.pi, n), r.uniform(.25, 1, n) ** 2,
                     r.uniform(.5, 2, n), r.uniform(0, 2 * math.pi, n))

    @staticmethod
    def trace(n=420, steps=640):
        """A ray's distance from the hole at each angle round it: (rows of rays by how far off they aim, the angle's
        step). u = 1/r follows u'' = 3u² - u. Swallowed or gone: far away, so never on the disk."""
        aim = np.linspace(.05, 42, n)
        d = 3 * math.pi / steps
        u, v = np.zeros(n), 1 / aim
        table, live = np.full((n, steps), 1e6), np.ones(n, bool)
        for k in range(1, steps):
            v = v + (3 * u * u - u) * d
            u = u + v * d
            live &= (u > 0) & (u < .5)
            u = np.where(live, u, 0)
            v = np.where(live, v, 0)
            table[live, k] = 1 / u[live]
        return table, d

    def look(self, rays, b, phi):
        """The table between its rays (a line between two of them)."""
        at = np.clip((b - .05) / (42 - .05) * (len(rays) - 1), 0, len(rays) - 1.001)
        i, k = at.astype(np.intp), np.minimum(np.rint(phi / self.step).astype(np.intp), rays.shape[1] - 1)
        f = at - i
        return np.where(b < 42, rays[i, k] * (1 - f) + rays[i + 1, k] * f, 1e6)

    def frame(self, now):
        _dt, push, red = self.since(now)
        picture = self.halo * (1 + .5 * push)
        for on, r, around, speed, light in self.layers:
            gas = 0
            for half in (0, 1):
                age = now / self.AGAIN + half / 2
                turn = around + speed * (age % 1 - .5) * self.AGAIN
                n = 17 * (int(age) % 13) + 90 * half
                k = self.noise(r * 1.5 + n + 2 * np.cos(turn), 3.2 * np.sin(turn) + 40) * .65 + \
                    self.noise(r * 2.6 + 5 * np.cos(turn), 5 * np.sin(turn) + n + 60) * .35
                gas = gas + k * (1 - abs(2 * (age % 1) - 1))
            picture[on] += light * (.25 + 1.5 * smooth(.2, .8, gas) * (1 + .55 * push))[:, None]
        if self.soft:
            picture = level(picture)
        d, a, bright, speed, phase = self.star
        a = a + now * .004
        ring = self.m * 7.5        # bent round the hole: none is seen nearer than this
        d = (d + np.sqrt(d * d + 4 * ring * ring)) / 2
        stars = self.cx + d * np.cos(a), self.cy + d * np.sin(a), bright * (.65 + .35 * np.sin(now * speed + phase))
        return self.done(picture, stars, red)


class Planet(Space):
    AT = (.815, .40)        # beside the card
    SIZE = .20              # its radius, as a part of the height
    RINGS = (1.35, 2.25)    # from, to, in its radii
    LEAN = math.radians(-19)
    FLAT = .27              # how far the rings are seen open (0: from their edge)
    DAY, MONTH = 70.0, 95.0  # s it turns once; its moon goes round
    METEOR = 1.1            # s a shooting star lasts

    def __init__(self, *a):
        super().__init__(*a)
        R = self.R = self.height * self.SIZE
        self.cx, self.cy = self.width * self.AT[0], self.height * self.AT[1]
        X, Y = np.broadcast_arrays((self.x - self.cx) / R, (self.cy - self.y) / R)
        c, s = math.cos(self.LEAN), math.sin(self.LEAN)
        X, Y = X * c - Y * s, X * s + Y * c             # along the rings, across them
        self.sun = np.array((-.62, .50, .60)) / np.linalg.norm((-.62, .50, .60))
        d = np.hypot(X, Y)
        soft_edge = max(self.cw, self.ch) / R * (.5 if self.soft else .2)
        self.disc = smooth(1 + soft_edge, 1 - soft_edge, d)
        on = self.on = np.nonzero(d < 1 + soft_edge)
        x, y = X[on], Y[on]
        z = np.sqrt(np.maximum(1 - x * x - y * y, 0))
        tip = math.asin(self.FLAT)      # its pole leans to us as its rings do
        yy, zz = y * math.cos(tip) + z * math.sin(tip), z * math.cos(tip) - y * math.sin(tip)
        self.lat, self.lon = yy, np.arctan2(x, zz)
        day = smooth(-.12, .95, x * self.sun[0] + y * self.sun[1] + z * self.sun[2])
        self.day = day.astype(np.float32)
        rim = (1 - z) ** 3 * smooth(-.25, .6, x * self.sun[0] + y * self.sun[1])
        self.rim = (rim[:, None] * self.cyan * .8).astype(np.float32)
        self.air = (np.exp(-np.maximum(d - 1, 0) * 9) * (d >= 1) * .20
                    * smooth(-.6, 1, X * self.sun[0] + Y * self.sun[1]))[..., None] * self.cyan

        ry = Y / self.FLAT
        r = np.hypot(X, ry)
        lo, hi = self.RINGS
        band = self.noise(r * 26 + 3, np.zeros_like(r) + 7.5) * .6 + self.noise(r * 44, np.zeros_like(r) + 3.5) * .4
        gap = 1 - .9 * np.exp(-((r - 1.93) / .035) ** 2)    # the dark line in Saturn's
        ring = smooth(lo, lo + .05, r) * smooth(hi, hi - .06, r) * (.25 + .95 * smooth(.2, .8, band)) * gap
        front = Y < 0
        ring = ring * np.where(front, 1, 1 - self.disc)
        # its shadow on them: behind it, seen from the sun
        away = X * self.sun[0] + ry * .75
        across = np.abs(X * .75 - ry * self.sun[0])
        ring = ring * (1 - .85 * smooth(1.05, .9, across) * (away > 0) * ~front)
        self.ring_cover = np.clip(ring * 1.2, 0, .85)[..., None].astype(np.float32) * front[..., None]
        tint = self.white * .55 + self.violet * .30 + self.blue * .15
        self.ring = (ring[..., None] * tint * .62).astype(np.float32)
        if self.soft:
            self.ring, self.ring_cover = level(self.ring), level(self.ring_cover)
        self.ring_at = np.nonzero(ring > .02)
        self.ring_r, self.ring_a = r[self.ring_at], np.arctan2(ry, X)[self.ring_at]
        self.hide = np.maximum(self.disc, np.clip(ring * 1.5, 0, 1))
        self.stars = self.some_stars(int(self.width * self.height / 2600))
        self.next = 3.0         # when a shooting star comes by itself
        self.meteors = []       # (when, x, y, angle, length, red)

    def ripple(self, kind, now):
        super().ripple(kind, now)
        self.meteor(now, kind == "fail")

    def meteor(self, now, red=False):
        r = self.rng
        self.meteors = self.meteors[-11:] + [(now, r.uniform(-.1, .8) * self.width, r.uniform(-.05, .45) * self.height,
                                              math.radians(r.uniform(18, 34)), r.uniform(.3, .6) * self.width, red)]

    def ball(self, picture, x, y, size, day=.75):
        """The moon, lit like the planet."""
        box = (slice(max(int((y - size) / self.ch) - 1, 0), max(int((y + size) / self.ch) + 2, 0)),
               slice(max(int((x - size) / self.cw) - 1, 0), max(int((x + size) / self.cw) + 2, 0)))
        X, Y = (self.x[:, box[1]] - x) / size, (y - self.y[box[0]]) / size
        d = np.hypot(X, Y)
        z = np.sqrt(np.maximum(1 - d * d, 0))
        lit = smooth(-.1, 1, X * self.sun[0] + Y * self.sun[1] + z * self.sun[2]) * day
        edge = smooth(1.12, .88, d)[..., None]
        picture[box] = picture[box] * (1 - edge) + (.05 + lit)[..., None] * self.white * edge

    def frame(self, now):
        _dt, push, red = self.since(now)
        if now > self.next:
            self.meteor(now)
            self.next = now + self.rng.uniform(5, 12)
        self.meteors = [m for m in self.meteors if now - m[0] < self.METEOR]
        picture = self.air * np.float32(1 + .8 * push)
        x, y, bright, speed, phase = self.stars
        bright = bright * (.6 + .4 * np.sin(now * speed + phase))
        row, col = np.minimum((y / self.ch).astype(np.intp), self.h - 1), np.minimum((x / self.cw).astype(np.intp), self.w - 1)
        bright = bright * (1 - self.hide[row, col])

        a = 2 * math.pi * now / self.MONTH + 2.2
        mx, my = 2.75 * math.cos(a), 2.75 * self.FLAT * math.sin(a) * 1.4       # its moon, behind for half of the way
        c, s = math.cos(self.LEAN), math.sin(self.LEAN)
        moon = (self.cx + (mx * c + my * s) * self.R, self.cy - (my * c - mx * s) * self.R, self.R * .115)
        if math.sin(a) > 0:
            self.ball(picture, *moon)

        # bands of cloud round it, each drifting a little on its own
        lon, lat = self.lon + 2 * math.pi * now / self.DAY, self.lat
        cx, cy = np.cos(lon), np.sin(lon)
        curl = self.noise(cx * 2.2 + lat * 5 + 20, cy * 2.2 + 30)
        band = self.noise(lat * 7 + curl * 1.1 + 50, cx * .5 + 9)
        fine = self.noise(lat * 21 + curl * 2.2 + 80, cy * 1.6 + 40)
        k = smooth(.15, .85, band * .7 + fine * .3)[:, None]
        clouds = self.violet * .75 + (self.blue - self.violet * .75) * k
        clouds = clouds + (self.white - clouds) * (.55 * smooth(.62, .95, fine * .5 + band * .5))[:, None]
        body = clouds * (self.day * (.35 + .75 * k[:, 0]))[:, None] + self.rim
        disc = self.disc[self.on][:, None]
        picture[self.on] = picture[self.on] * (1 - disc) + body * disc

        # the rings' grains go round, the inner ones faster
        turn = self.ring_a - now * .5 * self.ring_r ** -1.5
        grain = .82 + .36 * self.noise(self.ring_r * 12, 60 + 9 * np.cos(turn)) * self.noise(self.ring_r * 9 + 4, 90 + 9 * np.sin(turn)) * 2
        ring = self.ring.copy()
        ring[self.ring_at] *= grain[:, None]
        picture = picture * (1 - self.ring_cover) + ring * np.float32(1 + .15 * push)
        if math.sin(a) <= 0:
            self.ball(picture, *moon)
        hidden = np.hypot(x - moon[0], y - moon[1]) < moon[2]

        if self.meteors:
            t0, sx, sy, way, far, bad = (np.array(v, np.float32) for v in zip(*self.meteors))
            k = (now - t0) / self.METEOR
            head, tail = far * k, far * np.maximum(k - .22, 0)
            hue = np.where(bad[:, None] > 0, self.alert, self.white * .7 + self.cyan * .3)
            self.streaks(picture, sx + tail * np.cos(way), sy + tail * np.sin(way), sx + head * np.cos(way),
                         sy + head * np.sin(way), 1.1 * np.maximum(np.sin(np.pi * k), 0) ** .6, hue, 60)
        return self.done(picture, (x, y, bright * ~hidden), red)
