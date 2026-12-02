"""
Soft, fluffy Persian cat + rat renderer (Pillow, real alpha).

Everything is drawn in "local units" facing right with the ground at y = 0
(negative y is up), at R pixels per unit.  The app mirrors / rotates / scales
the result and pushes it to a per-pixel-alpha desktop window.
"""
import math
import random

from PIL import Image, ImageChops, ImageDraw, ImageFilter

# --------------------------------------------------------------------------- colours


def rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def mix(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def lighten(c, t):
    return mix(c, (255, 255, 255), t)


def darken(c, t):
    return mix(c, (0, 0, 0), t)


def rgba(c, a):
    return (c[0], c[1], c[2], int(a))


VARIANTS = {
    "White Persian":          dict(fur="#f3efe9", under="#ffffff", eye="#4f9be0", nose="#f0a3ad"),
    "Odd-eyed White":         dict(fur="#f3efe9", under="#ffffff", eye="#4f9be0", eye2="#e08a2a", nose="#f0a3ad"),
    "Cream Persian":          dict(fur="#eed6ad", under="#f8ead2", eye="#d9822b", nose="#e89a8e"),
    "Red Persian":            dict(fur="#de8a45", under="#efb27a", pattern="tabby", pat=["#b8622a"], eye="#d97a1c", nose="#d9776b"),
    "Blue Persian":           dict(fur="#98a1ae", under="#b3bbc6", eye="#e08a2a", nose="#7a7280"),
    "Black Persian":          dict(fur="#2a292c", under="#3a383c", eye="#e48a24", nose="#3b3436", whisker="#d8d8d8"),
    "Smoke Persian":          dict(fur="#3e3e45", under="#d4d4da", pattern="smoke", eye="#e48a24", nose="#4a4448", whisker="#e0e0e0"),
    "Silver Chinchilla":      dict(fur="#eef0f2", under="#ffffff", pattern="tipped", pat=["#8f949c"], eye="#4fae67", nose="#e88d99", liner=True),
    "Golden Shaded":          dict(fur="#f0d49a", under="#fbebc8", pattern="tipped", pat=["#a87a3e"], eye="#4fae67", nose="#d9776b", liner=True),
    "Brown Tabby":            dict(fur="#b78a5d", under="#d8b48a", pattern="tabby", pat=["#4f3622"], eye="#d6a634", nose="#a7645a"),
    "Calico Persian":         dict(fur="#f6f2ea", under="#ffffff", pattern="calico", pat=["#df8a3e", "#35302d"], eye="#e08a2a", nose="#f0a3ad"),
    "Tortoiseshell":          dict(fur="#352a25", under="#4a3a32", pattern="tortie", pat=["#c97a3a", "#8b5630"], eye="#e08a2a", nose="#5a4440", whisker="#d8d8d8"),
    "Himalayan Seal Point":   dict(fur="#efe3cf", under="#faf3e6", points="#4a3428", eye="#4f9be0", nose="#4a3a36"),
    "Himalayan Flame Point":  dict(fur="#f6ecdc", under="#fff8ee", points="#d9894a", eye="#4f9be0", nose="#e8908a"),
    "Himalayan Blue Point":   dict(fur="#ecebec", under="#f8f8fa", points="#7d8696", eye="#4f9be0", nose="#7a7280"),
}

_VC = {}


def colours(name):
    if name in _VC:
        return _VC[name]
    v = VARIANTS.get(name) or VARIANTS["White Persian"]
    fur = rgb(v["fur"])
    c = dict(
        fur=fur,
        far=darken(fur, 0.13),
        under=rgb(v["under"]),
        eye=rgb(v["eye"]),
        eye2=rgb(v.get("eye2", v["eye"])),
        nose=rgb(v["nose"]),
        whisker=rgb(v.get("whisker", "#9a9a9a" if sum(fur) > 400 else "#e0e0e0")),
        pattern=v.get("pattern"),
        pat=[rgb(p) for p in v.get("pat", [])],
        points=rgb(v["points"]) if v.get("points") else None,
        liner=v.get("liner", False),
        inner_ear=(236, 165, 170),
        dark=sum(fur) < 300,
    )
    c["face"] = c["points"] or fur
    _VC[name] = c
    return c


# --------------------------------------------------------------------------- helpers

def clamp(v, a, b):
    return a if v < a else b if v > b else v


class Ctx:
    def __init__(self, R, ox, oy, sq=0.0):
        self.R, self.ox, self.oy = R, ox, oy
        self.sx = 1 + 0.45 * sq
        self.sy = 1 - sq

    def P(self, x, y):
        return (self.ox + x * self.R * self.sx, self.oy + y * self.R * self.sy)


_JIT = {}


def jit(seed, n):
    key = (seed, n)
    if key not in _JIT:
        r = random.Random(seed)
        _JIT[key] = [(r.uniform(-0.5, 0.5), r.uniform(0.75, 1.3), r.uniform(-0.5, 0.5)) for _ in range(n)]
    return _JIT[key]


def fluff(d, c, cx, cy, rx, ry, col, seed, n=14, tuft=0.24, puff=1.0, sweep=-0.4):
    n = int(n * 1.6)
    tuft *= 0.55
    """An ellipse with soft fur spikes around its edge."""
    X, Y = c.P(cx, cy)
    RX, RY = rx * c.R * c.sx, ry * c.R * c.sy
    d.ellipse((X - RX, Y - RY, X + RX, Y + RY), fill=col)
    base = min(RX, RY) * tuft * puff
    for i, (ja, js, jt) in enumerate(jit(seed, n)):
        a = (i + 0.5 + ja * 0.7) / n * 2 * math.pi
        ca, sa = math.cos(a), math.sin(a)
        px, py = X + ca * RX * 0.93, Y + sa * RY * 0.93
        tw = base * js
        tx = px + (ca + sweep) * tw * 1.25
        ty = py + (sa + jt * 0.35) * tw * 1.25
        d.polygon([(px - sa * tw, py + ca * tw), (tx, ty), (px + sa * tw, py - ca * tw)], fill=col)
        r = tw * 0.85
        d.ellipse((px - r, py - r, px + r, py + r), fill=col)


def blob(d, c, cx, cy, rx, ry, col):
    X, Y = c.P(cx, cy)
    RX, RY = rx * c.R * c.sx, ry * c.R * c.sy
    d.ellipse((X - RX, Y - RY, X + RX, Y + RY), fill=col)


def limb(d, c, pts, w, col, w2=None):
    P = [c.P(*p) for p in pts]
    if w2 is None:
        w2 = w
    n = len(P) - 1
    for i in range(n):
        ww = max(1.0, (w + (w2 - w) * (i / max(1, n - 1) if n > 1 else 0)) * c.R)
        d.line([P[i], P[i + 1]], fill=col, width=int(round(ww)))
        for X, Y in (P[i], P[i + 1]):
            r = ww / 2
            d.ellipse((X - r, Y - r, X + r, Y + r), fill=col)


def ik(hip, foot, l1, l2, bend):
    hx, hy = hip
    fx, fy = foot
    dx, dy = fx - hx, fy - hy
    dist = math.hypot(dx, dy)
    mx = l1 + l2 - 0.01
    if dist > mx:
        fx, fy = hx + dx / dist * mx, hy + dy / dist * mx
        dist = mx
    dist = max(dist, 1e-3)
    a = math.atan2(dy, dx)
    phi = math.acos(clamp((l1 * l1 + dist * dist - l2 * l2) / (2 * l1 * dist), -1, 1))
    k1 = (hx + l1 * math.cos(a + phi), hy + l1 * math.sin(a + phi))
    k2 = (hx + l1 * math.cos(a - phi), hy + l1 * math.sin(a - phi))
    knee = k1 if (k1[0] - k2[0]) * bend > 0 else k2
    return knee, (fx, fy)


def rot(x, y, a):
    ca, sa = math.cos(a), math.sin(a)
    return x * ca - y * sa, x * sa + y * ca


# --------------------------------------------------------------------------- gait

GAITS = {
    #         offsets (hind-near, front-near, hind-far, front-far), duty, stride, lift, cycle length
    "walk":   ((0.0, 0.25, 0.5, 0.75), 0.62, 15, 5, 30),
    "trot":   ((0.0, 0.5, 0.5, 0.0), 0.5, 22, 7, 44),
    "gallop": ((0.0, 0.5, 0.08, 0.58), 0.38, 32, 9, 70),
}


def gait_for(speed_units):
    if speed_units < 75:
        return "walk"
    if speed_units < 180:
        return "trot"
    return "gallop"


def foot(hipx, phase, off, gait, amp):
    offs, duty, stride, lift, _ = GAITS[gait]
    p = (phase + off) % 1.0
    s = stride * amp
    if p < duty:
        return hipx + s * (0.5 - p / duty), 0.0
    u = (p - duty) / (1 - duty)
    return hipx + s * (-0.5 + u), -lift * amp * math.sin(math.pi * u)


# --------------------------------------------------------------------------- textures

_TEX = {}
TEX_BOX = (-140, -150, 140, 50)       # local-unit box the texture covers


def fur_texture(name, R):
    key = (name, round(R, 2))
    if key in _TEX:
        return _TEX[key]
    c = colours(name)
    x0, y0, x1, y1 = TEX_BOX
    W, H = int((x1 - x0) * R), int((y1 - y0) * R)
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    rnd = random.Random(hash(name) & 0xFFFF)
    light = lighten(c["fur"], 0.35)
    dark = darken(c["fur"], 0.3 if not c["dark"] else 0.5)
    n = int((x1 - x0) * (y1 - y0) / 7)
    w = max(1, int(R * 0.55))
    for _ in range(n):
        x, y = rnd.uniform(0, W), rnd.uniform(0, H)
        ang = math.pi + rnd.gauss(0, 0.35) + 0.25
        ln = rnd.uniform(2.5, 5.5) * R
        col = rgba(light, rnd.randint(35, 80)) if rnd.random() < 0.5 else rgba(dark, rnd.randint(30, 70))
        d.line([(x, y), (x + math.cos(ang) * ln, y + math.sin(ang) * ln)], fill=col, width=w)
    _TEX[key] = img
    return img


def soft_blur(img, r):
    """Blur in premultiplied space so transparent pixels don't bleed black."""
    return img.convert("RGBa").filter(ImageFilter.GaussianBlur(r)).convert("RGBA")


def vgrad(h, oy, R, fn):
    """L-mode column (1 x h) where value = fn(local_y)."""
    col = Image.new("L", (1, h))
    col.putdata([int(clamp(fn((y - oy) / R), 0, 255)) for y in range(h)])
    return col


# --------------------------------------------------------------------------- cat

class Layers:
    def __init__(self, size, ctx, c, puff, name):
        self.fur = Image.new("RGBA", size, (0, 0, 0, 0))
        self.pat = Image.new("RGBA", size, (0, 0, 0, 0))
        self.fea = Image.new("RGBA", size, (0, 0, 0, 0))
        self.fd = ImageDraw.Draw(self.fur)
        self.pd = ImageDraw.Draw(self.pat)
        self.ed = ImageDraw.Draw(self.fea)
        self.c, self.ctx, self.puff, self.name = c, ctx, puff, name
        self.has_pat = False
        self.lids = []


def body_pattern(L, cx, cy, rx, ry, seed):
    c, d, ctx, pt = L.c, L.pd, L.ctx, L.c["pattern"]
    if pt == "tabby":
        L.has_pat = True
        for i in range(5):
            sx = cx - rx * 0.75 + i * rx * 0.37
            limb(d, ctx, [(sx + 2, cy - ry * 0.95), (sx - 1, cy - ry * 0.35), (sx - 4, cy + ry * 0.15)], 3.2, c["pat"][0], 2.0)
    elif pt == "calico":
        L.has_pat = True
        r = random.Random(seed)
        blob(d, ctx, cx - rx * 0.35, cy - ry * 0.4, rx * 0.45, ry * 0.55, c["pat"][0])
        blob(d, ctx, cx + rx * r.uniform(0.1, 0.4), cy - ry * 0.55, rx * 0.3, ry * 0.4, c["pat"][1])
    elif pt == "tortie":
        L.has_pat = True
        r = random.Random(seed)
        for i in range(9):
            blob(d, ctx, cx + r.uniform(-0.8, 0.8) * rx, cy + r.uniform(-0.8, 0.6) * ry,
                 r.uniform(0.12, 0.25) * rx, r.uniform(0.15, 0.3) * ry, c["pat"][i % 2])
    elif pt == "tipped":
        L.has_pat = True
        blob(d, ctx, cx, cy - ry * 0.75, rx * 0.85, ry * 0.4, c["pat"][0])


def _ear_pts(pts, hx, hy, bx, by, a, size):
    ca, sa = math.cos(a), math.sin(a)
    return [(hx + bx + p[0] * size * ca - p[1] * size * sa, hy + by + p[0] * size * sa + p[1] * size * ca)
            for p in pts]


EAR = [(-7.5, 0), (-5.5, -8), (-1.6, -14.2), (1.2, -14), (5.2, -7), (7.5, 0)]


def draw_ear(L, hx, hy, bx, by, ang, size, far, flat):
    """Triangular cat ear with a rounded tip, pink inside and white tufts."""
    c, ctx = L.c, L.ctx
    a = math.radians(ang)
    by = by + flat * 3.5
    outer = _ear_pts(EAR, hx, hy, bx, by, a, size)
    col = c["far"] if far else c["fur"]
    L.fd.polygon([ctx.P(*p) for p in outer], fill=col)
    tip = _ear_pts([(0, -13.6)], hx, hy, bx, by, a, size)[0]
    blob(L.fd, ctx, tip[0], tip[1], 1.6 * size, 1.6 * size, col)
    if c["points"]:
        L.has_pat = True
        L.pd.polygon([ctx.P(*p) for p in outer], fill=c["points"])
    inner = _ear_pts([(p[0] * 0.58, p[1] * 0.7 - 1.6) for p in EAR[1:-1]], hx, hy, bx, by, a, size)
    ie = darken(c["inner_ear"], 0.2) if far else c["inner_ear"]
    L.ed.polygon([ctx.P(*p) for p in inner], fill=rgba(ie, 225))
    # ear furnishings: wisps of light fur curling out of the ear
    fur_l = rgba(lighten(c["under"], 0.6), 115)
    w = max(1, int(ctx.R * 0.6))
    for dx, ln in ((-1.5, 6), (0.5, 7.5), (2.5, 5.5)):
        p0 = _ear_pts([(dx, -2)], hx, hy, bx, by, a, size)[0]
        p1 = _ear_pts([(dx * 1.4, -2 - ln)], hx, hy, bx, by, a, size)[0]
        L.ed.line([ctx.P(*p0), ctx.P(*p1)], fill=fur_l, width=w)


def draw_eye(L, cx, cy, rx, ry, iris, mode, look, pupil, inner_side):
    """Big round Persian eye. inner_side = +1 if the nose is to the right of this eye."""
    c, ctx, d = L.c, L.ctx, L.ed
    X, Y = ctx.P(cx, cy)
    R = ctx.R
    RX, RY = rx * R, ry * R
    ink = (34, 24, 20, 255)
    lw = max(1, int(R * 1.0))
    if mode == "happy":
        d.arc((X - RX, Y - RY * 0.3, X + RX, Y + RY * 1.5), 205, 335, fill=ink, width=lw)
        return
    if mode in ("closed", "sleep"):
        d.arc((X - RX, Y - RY * 1.2, X + RX, Y + RY * 0.6), 20, 160, fill=ink, width=lw)
        return
    rim = 1.0 + (0.16 if c["liner"] else 0.09)
    rb = (X - RX * rim, Y - RY * rim, X + RX * rim, Y + RY * rim)
    d.ellipse(rb, fill=(38, 26, 22, 255))
    d.ellipse((X - RX, Y - RY, X + RX, Y + RY), fill=rgba(darken(iris, 0.3), 255))
    d.ellipse((X - RX * 0.86, Y - RY * 0.7, X + RX * 0.86, Y + RY * 0.92), fill=rgba(iris, 255))
    d.ellipse((X - RX * 0.55, Y + RY * 0.0, X + RX * 0.6, Y + RY * 0.86), fill=rgba(lighten(iris, 0.35), 190))
    lx, ly = look[0] * RX * 0.22, look[1] * RY * 0.18
    pw = RX * clamp(pupil, 0.16, 0.82)
    ph = RY * 0.8
    d.ellipse((X + lx - pw, Y + ly - ph, X + lx + pw, Y + ly + ph), fill=(8, 6, 6, 255))
    hr = RX * 0.3
    d.ellipse((X - RX * 0.3 - hr, Y - RY * 0.42 - hr, X - RX * 0.3 + hr, Y - RY * 0.42 + hr), fill=(255, 255, 255, 240))
    hr2 = RX * 0.13
    d.ellipse((X + RX * 0.38 - hr2, Y + RY * 0.38 - hr2, X + RX * 0.38 + hr2, Y + RY * 0.38 + hr2), fill=(255, 255, 255, 170))
    # Persian tear-line running from the inner corner down toward the nose
    tx, ty = X + inner_side * RX * 0.75, Y + RY * 0.75
    d.line([(tx, ty), (tx + inner_side * RX * 0.35, ty + RY * 0.7)],
           fill=rgba(darken(c["face"], 0.35), 110), width=max(1, int(R * 0.7)))
    if mode == "half":
        L.lids.append((rb, 172, 368, X, Y + RY * 1.55))
    elif mode == "annoyed":
        # brow slants down toward the nose
        L.lids.append((rb, 205, 378, X, Y + RY * 1.55) if inner_side > 0 else (rb, 162, 335, X, Y + RY * 1.55))


def draw_lids(L, fur):
    """Eyelids take the colour of the fur right above the eye (works for patches and points)."""
    d = L.ed
    R = L.ctx.R
    ink = (34, 24, 20, 255)
    lw = max(1, int(R * 1.0))
    for rb, a0, a1, sx, sy in L.lids:
        try:
            col = fur.getpixel((int(sx), int(sy)))
            col = (col[0], col[1], col[2], 255) if col[3] > 100 else rgba(L.c["face"], 255)
        except Exception:
            col = rgba(L.c["face"], 255)
        d.chord(rb, a0, a1, fill=col)
        cx, cy = (rb[0] + rb[2]) / 2, (rb[1] + rb[3]) / 2
        rx, ry = (rb[2] - rb[0]) / 2, (rb[3] - rb[1]) / 2
        p0 = (cx + math.cos(math.radians(a0)) * rx, cy + math.sin(math.radians(a0)) * ry)
        p1 = (cx + math.cos(math.radians(a1)) * rx, cy + math.sin(math.radians(a1)) * ry)
        d.line([p0, p1], fill=ink, width=lw)


def draw_head(L, hx, hy, pose):
    """Round, flat Persian face seen in three-quarter view (turned toward +x)."""
    c, ctx, puff = L.c, L.ctx, L.puff
    flat = pose.get("ear_flat", 0.0)
    wig = pose.get("ear_wig", 0.0)
    fc = hx + 5.5                        # centre line of the face
    # mane framing the face (drawn first so it sits behind the head)
    fluff(L.fd, ctx, hx - 1, hy + 7, 25, 15, c["under"], 102, n=16, tuft=0.28, puff=puff, sweep=0)
    # ears: far one on the left, near one on the right; flatten sideways when annoyed
    draw_ear(L, hx, hy, -11.5, -12.5, -24 - flat * 60 + wig, 1.12, True, flat)
    draw_ear(L, hx, hy, 9.5, -14.5, 14 + flat * 60 + wig * 1.2, 1.2, False, flat)
    # head
    fluff(L.fd, ctx, hx, hy, 22, 19.5, c["fur"], 101, n=18, tuft=0.2, puff=puff, sweep=0)
    # round cheeks on both sides of the muzzle
    fluff(L.fd, ctx, fc - 10, hy + 7, 9, 7, c["fur"], 103, n=8, tuft=0.3, puff=puff, sweep=0)
    fluff(L.fd, ctx, fc + 10, hy + 7, 9, 7, c["fur"], 104, n=8, tuft=0.3, puff=puff, sweep=0)
    # whisker pads + chin, a bit lighter
    pad = lighten(c["under"], 0.15)
    blob(L.fd, ctx, fc - 3, hy + 8.2, 4.4, 3.3, pad)
    blob(L.fd, ctx, fc + 3.6, hy + 8.2, 4.4, 3.3, pad)
    blob(L.fd, ctx, fc + 0.3, hy + 11.2, 3.2, 2.2, pad)
    # markings
    if c["points"]:
        L.has_pat = True
        blob(L.pd, ctx, fc, hy + 3, 13.5, 11.5, c["points"])
    pt = c["pattern"]
    if pt == "tabby":
        L.has_pat = True
        for dx in (-5, 0, 5):
            limb(L.pd, ctx, [(fc + dx, hy - 17), (fc + dx * 0.8, hy - 9)], 2.0, c["pat"][0])
        for s in (-1, 1):
            limb(L.pd, ctx, [(fc + s * 11, hy + 1), (fc + s * 19, hy + 3)], 1.8, c["pat"][0])
    elif pt == "calico":
        L.has_pat = True
        blob(L.pd, ctx, hx - 10, hy - 8, 11, 10, c["pat"][0])
        blob(L.pd, ctx, hx + 12, hy - 14, 7, 5, c["pat"][1])
    elif pt == "tortie":
        L.has_pat = True
        blob(L.pd, ctx, hx - 8, hy - 6, 10, 9, c["pat"][0])
        blob(L.pd, ctx, hx + 12, hy - 12, 6, 5, c["pat"][1])
    elif pt == "tipped":
        L.has_pat = True
        blob(L.pd, ctx, hx, hy - 15, 16, 5, c["pat"][0])

    eyes = pose.get("eyes", "open")
    look = pose.get("look", (0.0, 0.0))
    pupil = pose.get("pupil", 0.42)
    draw_eye(L, fc - 8, hy - 1.5, 4.5, 5.0, c["eye2"], eyes, look, pupil, +1)
    draw_eye(L, fc + 7.5, hy - 1.5, 5.0, 5.3, c["eye"], eyes, look, pupil, -1)

    d, R = L.ed, ctx.R
    ink = (60, 38, 34, 255)
    # tiny flat nose set high between the eyes
    nx, ny = fc + 0.3, hy + 4.6
    d.polygon([ctx.P(nx - 2.4, ny - 1.2), ctx.P(nx + 2.4, ny - 1.2), ctx.P(nx, ny + 1.5)], fill=rgba(c["nose"], 255))
    d.ellipse([ctx.P(nx - 1.3, ny - 1.2), ctx.P(nx + 0.2, ny - 0.5)], fill=rgba(lighten(c["nose"], 0.45), 200))
    mouth = pose.get("mouth", "closed")
    lw = max(1, int(R * 0.7))
    if mouth == "open":
        d.ellipse([ctx.P(nx - 3.0, ny + 2.6), ctx.P(nx + 3.0, ny + 8.0)], fill=(110, 40, 52, 255))
        d.ellipse([ctx.P(nx - 2.0, ny + 5.3), ctx.P(nx + 2.0, ny + 7.8)], fill=(230, 130, 145, 255))
        for fx in (-1.9, 1.9):
            d.polygon([ctx.P(nx + fx - 0.6, ny + 2.9), ctx.P(nx + fx + 0.6, ny + 2.9), ctx.P(nx + fx, ny + 4.6)],
                      fill=(255, 255, 255, 255))
    else:
        d.line([ctx.P(nx, ny + 1.5), ctx.P(nx, ny + 3.0)], fill=ink, width=lw)
        d.arc([ctx.P(nx - 3.2, ny + 1.2), ctx.P(nx, ny + 4.3)], 20, 160, fill=ink, width=lw)
        d.arc([ctx.P(nx, ny + 1.2), ctx.P(nx + 3.2, ny + 4.3)], 20, 160, fill=ink, width=lw)
        if mouth == "blep":
            d.ellipse([ctx.P(nx - 1.2, ny + 3.3), ctx.P(nx + 1.2, ny + 5.8)], fill=(236, 128, 146, 255))
    # whiskers fanning out to both sides from the whisker pads
    wc = rgba(c["whisker"], 165)
    ww = max(1, int(R * 0.4))
    for side, sx in ((-1, fc - 4.5), (1, fc + 5.2)):
        for i, ang in enumerate((-12, -2, 9)):
            a = math.radians(ang)
            ln = 20 if side > 0 else 16
            sy = hy + 7.5 + i * 0.8
            d.line([ctx.P(sx, sy),
                    ctx.P(sx + side * ln * 0.5 * math.cos(a), sy + ln * 0.5 * math.sin(a) - 0.8),
                    ctx.P(sx + side * ln * math.cos(a), sy + ln * math.sin(a) + 1.2)],
                   fill=wc, width=ww, joint="curve")
    if pose.get("rat"):
        draw_mouth_rat(L, nx + 3, ny + 4, pose.get("t", 0.0))


def draw_mouth_rat(L, mx, my, t):
    ctx, d = L.ctx, L.ed
    wig = math.sin(t * 13) * 1.5
    body = (125, 116, 110, 255)
    # dangling tail
    d.line([ctx.P(mx + 5, my + 12), ctx.P(mx + 9 + wig, my + 20), ctx.P(mx + 7 - wig, my + 28)],
           fill=(214, 150, 155, 255), width=max(1, int(ctx.R * 1.0)), joint="curve")
    d.ellipse([ctx.P(mx - 1, my + 1 + wig * 0.3), ctx.P(mx + 11, my + 14)], fill=body)
    d.ellipse([ctx.P(mx + 1, my + 2), ctx.P(mx + 8, my + 10)], fill=(150, 141, 134, 255))
    d.ellipse([ctx.P(mx - 4, my - 1), ctx.P(mx + 3, my + 5)], fill=body)
    d.ellipse([ctx.P(mx - 5, my - 4), ctx.P(mx - 1, my)], fill=(226, 170, 172, 255))
    d.ellipse([ctx.P(mx - 2.6, my + 0.6), ctx.P(mx - 1.2, my + 2)], fill=(10, 10, 10, 255))
    for fx in (1, 8):
        d.line([ctx.P(mx + fx, my + 13), ctx.P(mx + fx + wig * 0.5, my + 16)], fill=(220, 160, 160, 255),
               width=max(1, int(ctx.R * 0.8)))


def draw_tail(L, pts, behind_col=None):
    """Bushy plume along the physics points."""
    c, ctx = L.c, L.ctx
    n = len(pts)
    col = behind_col or c["fur"]
    for i in range(n - 1, -1, -1):
        u = i / (n - 1)
        r = (6 + 7 * math.sin(math.pi * min(1.0, u * 1.15 + 0.1))) * L.puff ** 0.6
        x, y = pts[i]
        fluff(L.fd, ctx, x, y, r, r * 0.92, col, 300 + i, n=8, tuft=0.32, puff=L.puff, sweep=0)
    for i in range(n - 1):
        u = i / (n - 1)
        r = (5.5 + 6 * math.sin(math.pi * u)) * L.puff ** 0.6
        limb(L.fd, ctx, [pts[i], pts[i + 1]], r * 1.7, col)
    if c["points"]:
        L.has_pat = True
        for i in range(n):
            u = i / (n - 1)
            r = (6 + 7 * math.sin(math.pi * min(1.0, u * 1.15 + 0.1))) * 0.9
            blob(L.pd, ctx, pts[i][0], pts[i][1], r, r, c["points"])
    elif c["pattern"] == "tabby":
        L.has_pat = True
        for i in range(2, n, 2):
            blob(L.pd, ctx, pts[i][0], pts[i][1], 3.5, 6, rgba(c["pat"][0], 150))
    elif c["pattern"] in ("calico", "tortie", "tipped"):
        L.has_pat = True
        blob(L.pd, ctx, pts[-1][0], pts[-1][1], 9, 9, c["pat"][0])
        blob(L.pd, ctx, pts[n // 2][0], pts[n // 2][1], 7, 7, c["pat"][-1])


def draw_leg(L, hip, foot_pt, front, far, w=10.0):
    c, ctx = L.c, L.ctx
    l1, l2 = (11.5, 13) if front else (12.5, 13)
    knee, f = ik(hip, foot_pt, l1, l2, -1 if front else 1)
    col = c["far"] if far else c["fur"]
    ww = w * (0.9 if far else 1.0)
    limb(L.fd, ctx, [hip, knee, f], ww, col, ww * 0.82)
    paw = (f[0] + 2, f[1] - 2.6)
    blob(L.fd, ctx, paw[0], paw[1], 6.3, 4.0, col)
    if c["points"]:
        L.has_pat = True
        limb(L.pd, ctx, [knee, f], ww * 0.85, c["points"])
        blob(L.pd, ctx, paw[0], paw[1], 6.3, 4.0, c["points"])


def render_cat(name, pose, R):
    """Returns (RGBA image, (ox, oy) pixel position of local origin)."""
    c = colours(name)
    kind = pose["kind"]
    tail = pose.get("tail") or []
    sq = pose.get("squash", 0.0)
    puff = pose.get("puff", 1.0)

    # local bounding box
    if kind in ("sit",):
        x0, y0, x1, y1 = -58, -116, 58, 8
    elif kind == "loaf":
        x0, y0, x1, y1 = -60, -76, 64, 8
    elif kind == "sleep":
        x0, y0, x1, y1 = -60, -56, 58, 8
    else:
        x0, y0, x1, y1 = -60, -104, 76, 26
    for tx, ty in tail:
        x0, y0, x1, y1 = min(x0, tx - 16), min(y0, ty - 16), max(x1, tx + 16), max(y1, ty + 16)
    x0 *= 1 + 0.45 * sq
    x1 *= 1 + 0.45 * sq
    x0, y0, x1, y1 = x0 - 6, y0 - 8 * puff, x1 + 6, y1 + 4
    W, H = int((x1 - x0) * R), int((y1 - y0) * R)
    ox, oy = -x0 * R, -y0 * R
    ctx = Ctx(R, ox, oy, sq)
    L = Layers((W, H), ctx, c, puff, name)
    t = pose.get("t", 0.0)

    if kind in ("stand", "leap", "dangle", "fly"):
        draw_stand(L, pose, tail, t)
    elif kind == "sit":
        draw_sit(L, pose, tail, t)
    elif kind == "loaf":
        draw_loaf(L, pose, tail, t)
    else:
        draw_sleep(L, pose, tail, t)

    A = L.fur.getchannel("A")
    fur = L.fur
    if L.has_pat:
        pat = soft_blur(L.pat, 1.5 * R)
        pat.putalpha(ImageChops.multiply(pat.getchannel("A"), A))
        fur = Image.alpha_composite(fur, pat)
    # fur strands
    tex = fur_texture(name, R)
    tx0 = int((x0 - TEX_BOX[0]) * R)
    ty0 = int((y0 - TEX_BOX[1]) * R)
    tex = tex.crop((tx0, ty0, tx0 + W, ty0 + H))
    tex.putalpha(ImageChops.multiply(tex.getchannel("A"), A))
    fur = Image.alpha_composite(fur, tex)
    # light from above, shade underneath
    ground_dark = 95 if not c["dark"] else 60
    dark_fn = (lambda ly: (ly + 36) / 34 * ground_dark) if kind not in ("sleep", "loaf") else \
        (lambda ly: (ly + 14) / 14 * ground_dark)
    shade = vgrad(H, oy, R, dark_fn).resize((W, H))
    layer = Image.new("RGBA", (W, H), (25, 15, 10, 255))
    layer.putalpha(ImageChops.multiply(shade, A))
    fur = Image.alpha_composite(fur, layer)
    light_amt = 70 if c["dark"] else 45
    top = (-62 if kind not in ("sleep", "loaf") else -28)
    light = vgrad(H, oy, R, lambda ly: (top - ly) / 28 * light_amt).resize((W, H))
    layer = Image.new("RGBA", (W, H), (255, 252, 245, 255))
    layer.putalpha(ImageChops.multiply(light, A))
    fur = Image.alpha_composite(fur, layer)
    draw_lids(L, fur)
    fur = soft_blur(fur, 0.55 * R)
    out = Image.alpha_composite(fur, soft_blur(L.fea, 0.25 * R))
    return out, (ox, oy)


def draw_stand(L, pose, tail, t):
    c, ctx = L.c, L.ctx
    kind = pose["kind"]
    crouch = pose.get("crouch", 0.0)
    speed = pose.get("speed", 0.0)
    phase = pose.get("phase", 0.0)
    gait = gait_for(speed)
    amp = clamp(speed / 35, 0, 1)
    H = 26 - 9 * crouch
    bob, flex = 0.0, 0.0
    if amp > 0.05 and kind == "stand":
        if gait == "gallop":
            bob = 2.6 * math.sin(2 * math.pi * phase)
            flex = 3.5 * math.cos(2 * math.pi * phase)
        else:
            bob = 1.3 * math.sin(4 * math.pi * phase) * amp
    wig = math.sin(t * 22) * 1.6 * pose.get("wiggle", 0.0)
    stretch = 1.1 if kind in ("leap", "fly") else 1.0
    rear = (-16 * stretch + flex + wig, -(H + 7) + bob - crouch * 2)
    front = (14 * stretch - flex, -(H + 9) + bob)
    hips = {"hn": (-17 * stretch + flex + wig, -H + 6 + bob), "hf": (-22 * stretch + flex + wig, -H + 6 + bob),
            "fn": (23 * stretch - flex, -H + 6 + bob), "ff": (18 * stretch - flex, -H + 6 + bob)}
    offs = GAITS[gait][0]
    feet = {}
    for i, key in enumerate(("hn", "fn", "hf", "ff")):
        hx, hy = hips[key]
        if kind == "leap":
            feet[key] = (hx + (17 if key[0] == "f" else -19), hy + 9)
        elif kind == "fly":
            feet[key] = (hx + (13 if key[0] == "f" else -13), hy + 13)
        elif kind == "dangle":
            sw = math.sin(t * 3 + i) * 1.5
            feet[key] = (hx + (3 if key[0] == "f" else 6) + sw, hy + 21)
        else:
            fx, fy = foot(hx, phase, offs[i], gait, amp)
            feet[key] = (fx, fy)
    if kind == "stand" and pose.get("knead_stand"):
        pass
    # far side
    draw_leg(L, hips["hf"], feet["hf"], False, True)
    draw_leg(L, hips["ff"], feet["ff"], True, True)
    if tail:
        draw_tail(L, tail)
    fluff(L.fd, ctx, rear[0], rear[1], 27 * stretch, 19, c["fur"], 11, n=16, puff=L.puff)
    fluff(L.fd, ctx, front[0], front[1], 24 * stretch, 20, c["fur"], 12, n=16, puff=L.puff)
    fluff(L.fd, ctx, 0, -(H - 1) + bob, 25 * stretch, 8, c["under"], 13, n=14, tuft=0.4, puff=L.puff, sweep=0)
    body_pattern(L, 0, -(H + 8) + bob, 40 * stretch, 18, 21)
    fluff(L.fd, ctx, hips["hn"][0] - 2, hips["hn"][1] - 6, 13, 15, c["fur"], 14, n=12, puff=L.puff)
    draw_leg(L, hips["hn"], feet["hn"], False, False)
    draw_leg(L, hips["fn"], feet["fn"], True, False)
    fluff(L.fd, ctx, 27 * stretch - flex, -(H + 17) + bob, 15, 18, c["under"], 15, n=14, puff=L.puff, sweep=-0.1)
    hx = 37 * stretch - flex + pose.get("head_dx", 0.0)
    hy = -(H + 30) + bob * 0.6 + pose.get("head_dy", 0.0)
    if crouch > 0:
        hx += 3 * crouch
        hy += 9 * crouch
    if kind == "dangle":
        hy += 2
    draw_head(L, hx, hy, pose)
    pose["_head"] = (hx, hy)


def draw_sit(L, pose, tail, t):
    c, ctx = L.c, L.ctx
    knead = pose.get("knead", 0.0)
    kt = pose.get("knead_t", 0.0)
    fluff(L.fd, ctx, -10, -17, 25, 17, c["fur"], 31, n=16, puff=L.puff)
    fluff(L.fd, ctx, 2, -36, 20, 27, c["fur"], 32, n=16, puff=L.puff)
    body_pattern(L, 0, -30, 22, 26, 41)
    fluff(L.fd, ctx, 13, -35, 12, 20, c["under"], 33, n=12, puff=L.puff, sweep=-0.1)
    blob(L.fd, ctx, 4, -3.5, 9, 4.5, c["fur"])
    lifts = (max(0.0, math.sin(kt)) * 5 * knead, max(0.0, math.sin(kt + math.pi)) * 5 * knead)
    draw_leg(L, (13, -30), (13 + lifts[1] * 0.4, -lifts[1]), True, True, w=9)
    draw_leg(L, (20, -30), (21 + lifts[0] * 0.4, -lifts[0]), True, False, w=9.5)
    fluff(L.fd, ctx, 16, -52, 19, 16, c["under"], 34, n=14, puff=L.puff, sweep=-0.1)
    if tail:
        draw_tail(L, tail)
    hx = 19 + pose.get("head_dx", 0.0)
    hy = -71 + pose.get("head_dy", 0.0)
    draw_head(L, hx, hy, pose)
    pose["_head"] = (hx, hy)


def draw_loaf(L, pose, tail, t):
    c, ctx = L.c, L.ctx
    fluff(L.fd, ctx, -2, -17, 37, 17, c["fur"], 51, n=20, puff=L.puff)
    body_pattern(L, -2, -17, 37, 17, 52)
    fluff(L.fd, ctx, 22, -18, 16, 15, c["under"], 53, n=12, puff=L.puff, sweep=-0.1)
    blob(L.fd, ctx, 33, -3, 6, 3.5, c["points"] or c["fur"])
    fluff(L.fd, ctx, 25, -30, 16, 14, c["under"], 54, n=12, puff=L.puff, sweep=-0.1)
    if tail:
        draw_tail(L, tail)
    hx = 31 + pose.get("head_dx", 0.0)
    hy = -46 + pose.get("head_dy", 0.0)
    draw_head(L, hx, hy, pose)
    pose["_head"] = (hx, hy)


def draw_sleep(L, pose, tail, t):
    c, ctx = L.c, L.ctx
    breathe = math.sin(t * 1.6) * 0.8
    fluff(L.fd, ctx, -2, -15 - breathe * 0.5, 36, 15 + breathe, c["fur"], 61, n=20, puff=L.puff)
    body_pattern(L, -2, -15, 36, 15, 62)
    hx, hy = 25, -19 + breathe * 0.3
    p2 = dict(pose)
    p2["eyes"] = "sleep"
    draw_head(L, hx, hy, p2)
    if tail:
        draw_tail(L, tail)
    pose["_head"] = (hx, hy)


# --------------------------------------------------------------------------- rat

RAT_FUR = (128, 118, 110)


def render_rat(pose, R):
    """Rat facing right, ground at origin. pose: phase, speed, tail(list), t, rise(0..1)."""
    x0, y0, x1, y1 = -55, -26, 36, 8
    tail = pose.get("tail") or []
    for tx, ty in tail:
        x0, y0, x1, y1 = min(x0, tx - 4), min(y0, ty - 4), max(x1, tx + 4), max(y1, ty + 4)
    W, H = int((x1 - x0) * R), int((y1 - y0) * R)
    ox, oy = -x0 * R, -y0 * R
    ctx = Ctx(R, ox, oy)
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    fea = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    e = ImageDraw.Draw(fea)
    t = pose.get("t", 0.0)
    ph = pose.get("phase", 0.0)
    amp = clamp(pose.get("speed", 0.0) / 60, 0, 1)
    bob = 1.0 * math.sin(4 * math.pi * ph) * amp
    pink = (222, 160, 165)
    # tail
    if tail:
        pts = [(0 - 11, -5 + bob)] + list(tail)
        P = [ctx.P(*p) for p in pts]
        for i in range(len(P) - 1):
            w = max(1, int(R * (2.2 - 1.6 * i / len(P))))
            e.line([P[i], P[i + 1]], fill=rgba(pink, 255), width=w)
    fur = RAT_FUR
    far = darken(fur, 0.15)
    for key, hx, off in (("hf", -8, 0.5), ("ff", 7, 0.0)):
        p = (ph + off) % 1.0
        fx = hx + (4 * math.cos(2 * math.pi * p)) * amp
        fy = -max(0.0, math.sin(2 * math.pi * p)) * 2.5 * amp
        limb(d, ctx, [(hx, -5 + bob), (fx, fy)], 2.6, far)
    fluff(d, ctx, -4, -9 + bob, 14, 8.5, fur, 401, n=12, tuft=0.18)
    fluff(d, ctx, 8, -9 + bob, 9.5, 7, fur, 402, n=10, tuft=0.18)
    blob(d, ctx, 2, -4.5 + bob, 13, 3.5, lighten(fur, 0.25))
    # head: tapered snout
    hx, hy = 17, -9 + bob
    d.polygon([ctx.P(hx - 6, hy - 6), ctx.P(hx + 3, hy - 4.5), ctx.P(hx + 10, hy + 0.5),
               ctx.P(hx + 3, hy + 4), ctx.P(hx - 6, hy + 5)], fill=fur)
    blob(d, ctx, hx - 1, hy - 0.5, 7, 5.2, fur)
    for key, hx2, off in (("hn", -5, 0.0), ("fn", 10, 0.5)):
        p = (ph + off) % 1.0
        fx = hx2 + (4 * math.cos(2 * math.pi * p)) * amp
        fy = -max(0.0, math.sin(2 * math.pi * p)) * 2.5 * amp
        limb(d, ctx, [(hx2, -5 + bob), (fx, fy)], 2.6, fur)
        e.ellipse([ctx.P(fx - 1.2, fy - 1.4), ctx.P(fx + 2.4, fy + 0.3)], fill=rgba(pink, 255))
    A = img.getchannel("A")
    shade = vgrad(H, oy, R, lambda ly: (ly + 10) / 10 * 90).resize((W, H))
    layer = Image.new("RGBA", (W, H), (30, 20, 15, 255))
    layer.putalpha(ImageChops.multiply(shade, A))
    img = Image.alpha_composite(img, layer)
    light = vgrad(H, oy, R, lambda ly: (-12 - ly) / 6 * 60).resize((W, H))
    layer = Image.new("RGBA", (W, H), (255, 250, 240, 255))
    layer.putalpha(ImageChops.multiply(light, A))
    img = Image.alpha_composite(img, layer)
    img = soft_blur(img, 0.4 * R)
    # ear, eye, nose, whiskers
    e.ellipse([ctx.P(hx - 6, hy - 11), ctx.P(hx + 1, hy - 3.5)], fill=(205, 150, 150, 245))
    e.ellipse([ctx.P(hx - 4.8, hy - 9.6), ctx.P(hx - 0.3, hy - 5)], fill=(238, 180, 182, 230))
    e.ellipse([ctx.P(hx + 2.2, hy - 3.6), ctx.P(hx + 5, hy - 0.9)], fill=(12, 10, 10, 255))
    e.ellipse([ctx.P(hx + 2.9, hy - 3.2), ctx.P(hx + 3.8, hy - 2.3)], fill=(255, 255, 255, 220))
    e.ellipse([ctx.P(hx + 9, hy - 0.8), ctx.P(hx + 11.4, hy + 1.4)], fill=(232, 140, 150, 255))
    for ang in (-12, 4, 18):
        a = math.radians(ang)
        e.line([ctx.P(hx + 8, hy + 1), ctx.P(hx + 8 + 13 * math.cos(a), hy + 1 + 13 * math.sin(a))],
               fill=(70, 70, 70, 150), width=max(1, int(R * 0.35)))
    out = Image.alpha_composite(img, fea)
    rise = pose.get("rise", 1.0)
    if rise < 1.0:
        # popping out of / sinking into a hole: hide what is below ground level
        cut = int(oy + (1 - rise) * 30 * R)
        if cut < H:
            mask = Image.new("L", (W, H), 255)
            ImageDraw.Draw(mask).rectangle((0, cut, W, H), fill=0)
            out.putalpha(ImageChops.multiply(out.getchannel("A"), mask))
        out = out.transform(out.size, Image.AFFINE, (1, 0, 0, 0, 1, -(1 - rise) * 30 * R))
    return out, (ox, oy)


# --------------------------------------------------------------------------- hole + shadow

_SH = {}


def render_shadow(w, h, alpha):
    key = (int(w), int(h), int(alpha) // 8)
    if key in _SH:
        return _SH[key]
    pad = int(h * 1.2) + 4
    img = Image.new("RGBA", (int(w) + pad * 2, int(h) + pad * 2), (0, 0, 0, 0))
    ImageDraw.Draw(img).ellipse((pad, pad, pad + w, pad + h), fill=(0, 0, 0, int(alpha)))
    img = img.filter(ImageFilter.GaussianBlur(max(1, h * 0.35)))
    if len(_SH) > 300:
        _SH.clear()
    _SH[key] = img
    return img


_HOLE = {}


def render_hole(k, s):
    """Mouse hole seen from above-ish. s = 0..1 open amount."""
    key = (round(k, 2), round(s, 2))
    if key in _HOLE:
        return _HOLE[key]
    w, h = 46 * k * s + 2, 16 * k * s + 2
    pad = int(6 * k) + 2
    W, H = int(w + pad * 2), int(h + pad * 2)
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((pad - 3 * k * s, pad - 2 * k * s, pad + w + 3 * k * s, pad + h + 3 * k * s), fill=(70, 50, 35, 120))
    d.ellipse((pad, pad, pad + w, pad + h), fill=(18, 12, 9, 245))
    d.ellipse((pad + w * 0.15, pad + h * 0.35, pad + w * 0.85, pad + h), fill=(4, 3, 2, 255))
    img = img.filter(ImageFilter.GaussianBlur(max(0.6, k * 0.8)))
    if len(_HOLE) > 200:
        _HOLE.clear()
    _HOLE[key] = img
    return img


if __name__ == "__main__":
    import time
    tail = [(-38 - i * 6.5, -36 - i * 2.5) for i in range(9)]
    sheet = Image.new("RGBA", (1800, 1300), (90, 110, 130, 255))
    names = list(VARIANTS)
    t0 = time.perf_counter()
    for i, n in enumerate(names):
        kind = ["stand", "sit", "loaf", "sleep"][i % 4]
        if kind == "stand":
            tl = tail
        else:
            tl = [(-24 + i2 * 6.5, -2) for i2 in range(9)]
        pose = dict(kind=kind, tail=tl, speed=60, phase=0.3, t=1.0, eyes=["open", "half", "annoyed", "open"][i % 4],
                    ear_flat=1.0 if i % 4 == 2 else 0.0, knead=1.0, knead_t=1.0)
        img, _ = render_cat(n, pose, 2.4)
        sheet.alpha_composite(img, ((i % 5) * 350 + 10, (i // 5) * 420 + 20))
    rat, _ = render_rat(dict(tail=[(-14 - i * 5, -4 + i) for i in range(7)], speed=100, phase=0.2), 2.4)
    sheet.alpha_composite(rat, (20, 1250 - rat.height))
    dt = (time.perf_counter() - t0) / len(names)
    sheet.save("art_preview.png")
    t0 = time.perf_counter()
    for _ in range(20):
        render_cat("Calico Persian", dict(kind="stand", tail=tail, speed=120, phase=0.5, t=1), 2.4)
    print(f"avg first {dt*1000:.1f} ms; steady stand {((time.perf_counter()-t0)/20)*1000:.1f} ms")
