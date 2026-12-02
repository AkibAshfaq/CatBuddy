"""
CatBuddy - a fluffy Persian cat that lives on your desktop.

  * Wiggle the mouse over the cat to pet it (purring, hearts).
  * Drag the cat by the scruff - it swings - and throw it: it flies, rights
    itself in the air and lands on its feet.
  * Ctrl+Alt+R (or right-click > Call a rat) makes a rat sneak in from the
    side of the screen: it peeks and sniffs first, then dashes in. The cat stalks it, chases it all over the screen,
    pounces, and brings it to you as a gift. Rats also visit on their own.
  * Ctrl+Alt+C calls the cat to your mouse.
  * It listens to what your PC plays: LOUD music makes it grumpy (flat ears,
    lashing tail, hissing); soothing music makes it purr, slow-blink and knead.
  * Right-click the cat for the menu (coat variant, size, music, quit).

Run with:  pythonw CatBuddy.pyw      (no console window)
"""
import ctypes
import json
import math
import os
import queue
import random
import sys
import threading
import time
import traceback
import tkinter as tk
from collections import deque
from ctypes import wintypes

from PIL import Image, ImageOps

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import catbuddy_art as art  # noqa: E402
from catbuddy_audio import SENSITIVITY, MusicListener  # noqa: E402

SETTINGS_FILE = os.path.join(HERE, "catbuddy_settings.json")
LOG_FILE = os.path.join(HERE, "catbuddy.log")

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32
kernel32 = ctypes.windll.kernel32

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass

# --------------------------------------------------------------------------- win32 plumbing


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD)]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
                ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte)]


user32.GetParent.restype = wintypes.HWND
user32.GetParent.argtypes = [wintypes.HWND]
user32.GetDC.restype = wintypes.HDC
user32.GetDC.argtypes = [wintypes.HWND]
user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
user32.UpdateLayeredWindow.argtypes = [wintypes.HWND, wintypes.HDC, ctypes.POINTER(wintypes.POINT),
                                       ctypes.POINTER(wintypes.SIZE), wintypes.HDC,
                                       ctypes.POINTER(wintypes.POINT), wintypes.DWORD,
                                       ctypes.POINTER(BLENDFUNCTION), wintypes.DWORD]
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, ctypes.c_uint]
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateDIBSection.restype = wintypes.HBITMAP
gdi32.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.POINTER(BITMAPINFO), wintypes.UINT,
                                   ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wintypes.HDC]

GWL_EXSTYLE = -20
WS_EX_LAYERED, WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE, WS_EX_APPWINDOW = 0x80000, 0x80, 0x08000000, 0x40000
HWND_TOPMOST = wintypes.HWND(-1)
SWP_FLAGS = 0x0001 | 0x0002 | 0x0010        # NOSIZE | NOMOVE | NOACTIVATE
SCREEN_DC = user32.GetDC(None)


def log_error():
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + traceback.format_exc() + "\n")
    except Exception:
        pass


def work_area(default):
    class RECT(ctypes.Structure):
        _fields_ = [("l", ctypes.c_long), ("t", ctypes.c_long), ("r", ctypes.c_long), ("b", ctypes.c_long)]
    r = RECT()
    if user32.SystemParametersInfoW(0x30, 0, ctypes.byref(r), 0):
        return r.l, r.t, r.r, r.b
    return default


def no_activate(hwnd, layered=False):
    ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    ex = (ex | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | (WS_EX_LAYERED if layered else 0)) & ~WS_EX_APPWINDOW
    user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex)


class Sprite:
    """A borderless always-on-top window showing an RGBA image with real per-pixel alpha.
    Fully transparent pixels let the mouse click through."""

    def __init__(self, app, max_w, max_h, press=None, release=None, menu=None):
        self.app = app
        top = self.top = tk.Toplevel(app.root)
        top.overrideredirect(True)
        top.configure(bg="black")
        top.geometry(f"{int(max_w)}x{int(max_h)}+-4000+-4000")
        top.update_idletasks()
        self.hwnd = user32.GetParent(top.winfo_id())
        no_activate(self.hwnd, layered=True)
        user32.SetWindowPos(self.hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_FLAGS)
        self.memdc = gdi32.CreateCompatibleDC(SCREEN_DC)
        self.bmp = None
        self.old = None
        self.bits = ctypes.c_void_p()
        self.size = (0, 0)
        self.img = None
        self.pos = (-4000, -4000)
        self.blend = BLENDFUNCTION(0, 0, 255, 1)
        if press:
            top.bind("<ButtonPress-1>", press)
        if release:
            top.bind("<ButtonRelease-1>", release)
        if menu:
            top.bind("<ButtonPress-3>", menu)

    def _dib(self, w, h):
        bi = BITMAPINFO()
        bi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bi.bmiHeader.biWidth = w
        bi.bmiHeader.biHeight = -h
        bi.bmiHeader.biPlanes = 1
        bi.bmiHeader.biBitCount = 32
        bits = ctypes.c_void_p()
        bmp = gdi32.CreateDIBSection(SCREEN_DC, ctypes.byref(bi), 0, ctypes.byref(bits), None, 0)
        old = gdi32.SelectObject(self.memdc, bmp)
        if self.bmp:
            gdi32.DeleteObject(self.bmp)
        if self.old is None:
            self.old = old
        self.bmp, self.bits, self.size = bmp, bits, (w, h)

    def show(self, img, x, y):
        w, h = img.size
        if w < 1 or h < 1:
            return
        if (w, h) != self.size:
            self._dib(w, h)
        data = img.convert("RGBa").tobytes("raw", "BGRa")
        ctypes.memmove(self.bits, data, len(data))
        self.img, self.pos = img, (int(x), int(y))
        user32.UpdateLayeredWindow(self.hwnd, SCREEN_DC, ctypes.byref(wintypes.POINT(int(x), int(y))),
                                   ctypes.byref(wintypes.SIZE(w, h)), self.memdc,
                                   ctypes.byref(wintypes.POINT(0, 0)), 0, ctypes.byref(self.blend), 2)

    def hide(self):
        self.show(Image.new("RGBA", (1, 1), (0, 0, 0, 0)), -4000, -4000)

    def hit(self, px, py):
        if self.img is None:
            return False
        x, y = px - self.pos[0], py - self.pos[1]
        if 0 <= x < self.img.width and 0 <= y < self.img.height:
            return self.img.getpixel((int(x), int(y)))[3] > 40
        return False

    def raise_top(self):
        user32.SetWindowPos(self.hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_FLAGS)

    def destroy(self):
        try:
            if self.old:
                gdi32.SelectObject(self.memdc, self.old)
            if self.bmp:
                gdi32.DeleteObject(self.bmp)
            gdi32.DeleteDC(self.memdc)
            self.top.destroy()
        except Exception:
            pass


# --------------------------------------------------------------------------- helpers

def clamp(v, a, b):
    return a if v < a else b if v > b else v


def lerp_angle(a, b, t):
    d = (b - a + math.pi) % (2 * math.pi) - math.pi
    return a + d * t


SIZES = {"Small": 0.8, "Medium": 1.05, "Large": 1.4, "Huge": 1.9}
MEOWS = ["meow", "mrrp?", "mew!", "*stretch*", "prrr...", "meow?", "nya~", "*blinks slowly*"]
CATCH_LINES = ["Gotcha!", "Mine!", "Nyah!", "Hehe~", "Caught!"]
MISS_LINES = ["?!", "Hey!", "Mrrr!", "So close!", "Come back!"]
LOUD_LINES = ["Hssss!", "TOO LOUD!", "MROWR!", "my ears!!", "turn it down!", "*grumble*"]
CALM_LINES = ["purrrr~", "♪ prrr ♪", "*slow blink*", "so nice...", "mmm~", "*kneads*"]

IDLE_CALM = ("sit", "walk", "happy", "tired", "sleep")
PETTABLE = ("sit", "walk", "sleep", "happy", "petted", "tired", "vibing", "annoyed")
TAIL_N, TAIL_SEG = 9, 6.5


# --------------------------------------------------------------------------- cat

class Cat:
    def __init__(self, app):
        self.app = app
        k = app.k
        self.x, self.y, self.z = app.R - 320 * k, app.floor, 0.0
        self.vx = self.vy = self.vz = 0.0
        self.pvx = self.pvy = 0.0
        self.f, self.d = -1.0, -1
        self.state, self.t, self.timer = "sit", 0.0, 3.0
        self.phase = 0.0
        self.squash = self.squash_v = 0.0
        self.theta = 0.0
        self.lean = 0.0
        self.pivot = (0.0, -30.0)
        self.ear_flat = 0.0
        self.ear_w = self.ear_wv = 0.0
        self.puff = 1.0
        self.energy = 0.8
        self.tail = []
        self.target = (self.x, self.y)
        self.then = "sit"
        self.vmax = 120.0
        self.then_timer = None
        self.bubble, self.bubble_until = None, 0.0
        self.blink, self.next_blink = 0.0, 2.0
        self.pet, self.last_pet = 0.0, -9.0
        self.lpx, self.lpy = 0, 0
        self.heart_t = self.z_t = self.note_t = 0.0
        self.prey = None
        self.carry = None
        self.chase_t = 0.0
        self.cool = 0.0
        self.mouth_until = 0.0
        self.hist = deque()
        self.swing = self.swing_v = 0.0
        self.pvx_ptr = 0.0
        self.spin_v = 0.0
        self.calm_t = 0.0
        self.next_hiss = 0.0
        self.vibe_kind = "sit"
        self.knead_t = 0.0
        self.head_local = None
        self.sprite = Sprite(app, 700, 700, press=self.on_press, release=self.on_release, menu=app.on_menu)
        self.shadow = Sprite(app, 400, 120)

    # ---------------------------------------------------------------- basics
    @property
    def sg(self):
        return 1 if self.f >= 0 else -1

    def l2w(self, lx, ly):
        k, sg = self.app.k, self.sg
        pvx, pvy = sg * self.pivot[0], self.pivot[1]
        rx, ry = sg * lx - pvx, ly - pvy
        c, s = math.cos(self.theta), math.sin(self.theta)
        return (self.x + (rx * c - ry * s + pvx) * k, self.y - self.z + (rx * s + ry * c + pvy) * k)

    def w2l(self, wx, wy):
        k, sg = self.app.k, self.sg
        pvx, pvy = sg * self.pivot[0], self.pivot[1]
        ux, uy = (wx - self.x) / k - pvx, (wy - self.y + self.z) / k - pvy
        c, s = math.cos(self.theta), math.sin(self.theta)
        rx, ry = ux * c + uy * s, -ux * s + uy * c
        return ((rx + pvx) * sg, ry + pvy)

    def set_state(self, name, timer=0.0):
        self.state, self.t, self.timer = name, 0.0, timer

    def say(self, text, dur=2.2):
        self.bubble, self.bubble_until = text, self.app.now + dur

    def meow(self, text, dur=2.0, mouth=0.6):
        self.say(text, dur)
        self.mouth_until = self.app.now + mouth

    def loose_rats(self):
        return [r for r in self.app.rats if r.state == "run"]

    def pick_prey(self):
        loose = self.loose_rats()
        if self.prey in loose:
            return self.prey
        self.prey = min(loose, key=lambda r: math.hypot(r.x - self.x, r.y - self.y)) if loose else None
        return self.prey

    def hit(self, px, py):
        return self.sprite.hit(px, py)

    def walk_to(self, tx, ty, then="sit", vmax=None, timer=None):
        app, k = self.app, self.app.k
        self.target = (clamp(tx, app.L + 60 * k, app.R - 60 * k), clamp(ty, app.T + 120 * k, app.floor))
        self.then = then
        self.then_timer = timer
        self.vmax = (vmax or random.uniform(70, 110)) * k
        self.set_state("walk")

    def kind(self):
        st = self.state
        if st in ("walk", "chase", "carry", "storm", "land", "alert"):
            return "stand"
        if st == "pounce":
            return "leap" if self.z > 1 else "stand"
        if st == "drag":
            return "dangle"
        if st == "fly":
            return "fly"
        if st == "sleep":
            return "sleep"
        if st == "annoyed":
            return "loaf"
        if st == "vibing":
            return self.vibe_kind
        return "sit"

    # ---------------------------------------------------------------- input
    def on_press(self, e):
        if self.state == "drag":
            return
        if self.carry:
            self.release_rat(scared=True)
        self.z = 0.0
        self.hist.clear()
        self.swing, self.swing_v, self.pvx_ptr = 0.0, 0.0, 0.0
        self.pivot = (22.0, -58.0)
        self.set_state("drag")
        self.meow(random.choice(["mrrow?!", "hey!", "wheee", "put me down!", "*dangles*"]), 1.6)

    def on_release(self, e):
        if self.state != "drag":
            return
        k = self.app.k
        now = self.app.now
        pts = [p for p in self.hist if now - p[0] < 0.09]
        vx = vy = 0.0
        if len(pts) >= 2 and pts[-1][0] > pts[0][0]:
            dtp = pts[-1][0] - pts[0][0]
            vx = (pts[-1][1] - pts[0][1]) / dtp
            vy = (pts[-1][2] - pts[0][2]) / dtp
        sp = math.hypot(vx, vy)
        lim = 3200 * k
        if sp > lim:
            vx, vy = vx / sp * lim, vy / sp * lim
        # switch rotation pivot to the body without the picture jumping
        wx, wy = self.l2w(0, -30)
        self.pivot = (0.0, -30.0)
        self.x, self.y, self.z = wx, wy + 30 * k, 0.0
        self.vx, self.vy = vx, vy
        self.spin_v = self.swing_v
        self.set_state("fly")
        if sp > 1400 * k:
            self.meow("WAAAH!", 1.4)

    # ---------------------------------------------------------------- behaviour choice
    def choose_next(self):
        app, k = self.app, self.app.k
        if self.y < app.floor - 3:
            self.walk_to(self.x + random.uniform(-80, 80) * k, app.floor)
            return
        px, py = app.ptr
        if random.random() < 0.05 + (1 - self.energy) * 0.35:
            self.set_state("sleep", random.uniform(18, 45))
            return
        r = random.random()
        if r < 0.45:
            self.walk_to(random.uniform(app.L + 100 * k, app.R - 100 * k), app.floor)
        elif r < 0.6 and abs(py - app.floor) < 300 * k:
            self.walk_to(px + random.choice((-80, 80)) * k, app.floor)
        elif r < 0.72:
            self.meow(random.choice(MEOWS))
            self.set_state("sit", random.uniform(2, 5))
        else:
            self.set_state("sit", random.uniform(3, 8))

    def come_here(self):
        app, k = self.app, self.app.k
        if self.state in ("drag", "fly", "pounce", "chase", "carry", "alert"):
            return
        px, py = app.ptr
        self.meow(random.choice(["mrrp!", "coming~", "meow?"]), 1.4)
        self.walk_to(px - 60 * k * (1 if px > self.x else -1), py + 40 * k, vmax=260)

    def nap(self):
        if self.state in IDLE_CALM + ("vibing", "petted"):
            self.vx = self.vy = 0
            self.set_state("sleep", random.uniform(25, 50))

    # ---------------------------------------------------------------- update
    def update(self, dt):
        app, k, now = self.app, self.app.k, self.app.now
        self.t += dt
        self.cool -= dt
        self.next_blink -= dt
        if self.next_blink < 0:
            self.blink, self.next_blink = 0.14, random.uniform(2, 6)
        self.blink = max(0.0, self.blink - dt)
        self.pvx, self.pvy = self.vx, self.vy

        self.update_petting(dt, now)
        self.update_music(dt, now)

        st = self.state
        if st in IDLE_CALM + ("petted", "vibing", "annoyed", "proud") and self.state != "walk" \
                and self.loose_rats() and st != "tired":
            if st != "sleep" or random.random() < dt * 0.8:
                if self.carry is None:
                    self.prey = None
                    self.pick_prey()
                    self.meow("!", 1.0, 0.2)
                    self.set_state("alert")
        elif st == "walk" and self.loose_rats() and self.carry is None:
            self.pick_prey()
            self.set_state("alert")

        getattr(self, "st_" + self.state)(dt)

        # facing
        if self.state in ("walk", "chase", "carry", "storm"):
            if abs(self.vx) > 25 * k:
                self.d = 1 if self.vx > 0 else -1
        if self.state not in ("drag", "fly"):
            self.f += clamp(self.d - self.f, -7 * dt, 7 * dt)
        # lean from acceleration
        ax = (self.vx - self.pvx) / max(dt, 1e-3)
        if self.state in ("walk", "chase", "carry", "storm", "land"):
            target = clamp(ax * self.sg / (k * 140), -6, 6)
        else:
            target = 0.0
        self.lean += (target - self.lean) * min(1.0, dt * 8)
        if self.state not in ("drag", "fly", "pounce"):
            self.pivot = (0.0, -30.0)
            self.theta = math.radians(self.lean) * self.sg
        # springs
        self.squash_v += (-190 * self.squash - 13 * self.squash_v) * dt
        self.squash = clamp(self.squash + self.squash_v * dt, -0.3, 0.35)
        self.ear_wv += (-160 * self.ear_w - 8 * self.ear_wv - ax * self.sg / (k * 30)) * dt
        self.ear_w = clamp(self.ear_w + self.ear_wv * dt, -14, 14)
        ear_t = 1.0 if self.state == "annoyed" else (0.55 if self.state in ("drag", "fly") else 0.0)
        self.ear_flat += (ear_t - self.ear_flat) * min(1.0, dt * 6)
        puff_t = 1.35 if self.state == "annoyed" else (1.25 if self.state in ("fly",) else 1.0)
        self.puff += (puff_t - self.puff) * min(1.0, dt * 4)
        self.sim_tail(dt)

    def move(self, dt):
        app, k = self.app, self.app.k
        self.x += self.vx * dt
        self.y += self.vy * dt
        if self.x < app.L + 50 * k or self.x > app.R - 50 * k:
            self.x = clamp(self.x, app.L + 50 * k, app.R - 50 * k)
            self.vx = 0
        if self.y < app.T + 120 * k or self.y > app.floor:
            self.y = clamp(self.y, app.T + 120 * k, app.floor)
            self.vy = 0
        sp = math.hypot(self.vx, self.vy) / k
        gait = art.gait_for(sp)
        self.phase = (self.phase + sp * dt / art.GAITS[gait][4]) % 1.0

    def steer(self, tx, ty, vmax, accel, dt):
        k = self.app.k
        dx, dy = tx - self.x, ty - self.y
        dist = math.hypot(dx, dy)
        if dist < 1.5:
            dvx, dvy = 0.0, 0.0
        else:
            sp = vmax * min(1.0, dist / (60 * k))
            dvx, dvy = dx / dist * sp, dy / dist * sp
        ax, ay = dvx - self.vx, dvy - self.vy
        am = math.hypot(ax, ay)
        lim = accel * dt
        if am > lim:
            ax, ay = ax / am * lim, ay / am * lim
        self.vx += ax
        self.vy += ay
        self.move(dt)
        return dist

    def brake(self, dt, decel=1500):
        k = self.app.k
        sp = math.hypot(self.vx, self.vy)
        if sp > 0:
            ns = max(0.0, sp - decel * k * dt)
            self.vx, self.vy = self.vx / sp * ns, self.vy / sp * ns
        self.move(dt)

    def face_point(self, px):
        if abs(px - self.x) > 10:
            self.d = 1 if px > self.x else -1

    # ---------------------------------------------------------------- petting & music
    def update_petting(self, dt, now):
        px, py = self.app.ptr
        moved = math.hypot(px - self.lpx, py - self.lpy)
        self.lpx, self.lpy = px, py
        if self.state in PETTABLE and moved > 1.5 and self.hit(px, py):
            self.pet = min(400.0, self.pet + moved)
            self.last_pet = now
        self.pet = max(0.0, self.pet - 70 * dt)
        if self.state in PETTABLE and self.state != "petted" and self.pet > 90:
            if self.state == "sleep":
                self.meow("mrr...?", 1.4, 0.3)
            elif self.state == "annoyed":
                self.say("...fine. pet me.", 1.8)
            else:
                self.say(random.choice(["purr~", "prrrrr", "♥", "more pls"]), 1.8)
            self.vx = self.vy = 0
            self.set_state("petted")

    def update_music(self, dt, now):
        m = self.app.music
        mood = m.mood if m.enabled else "quiet"
        st = self.state
        if mood == "loud" and (st in IDLE_CALM or st == "vibing"):
            if st == "sleep":
                self.meow("!!", 1.0, 0.4)
            else:
                self.meow(random.choice(LOUD_LINES), 1.8, 0.7)
            self.squash_v -= 4
            self.vx = self.vy = 0
            self.calm_t = 0.0
            self.next_hiss = now + random.uniform(3, 6)
            self.set_state("annoyed")
        elif mood == "soothing" and st in ("sit", "happy", "walk") and self.t > 1.5:
            self.vx = self.vy = 0
            self.vibe_kind = random.choice(["sit", "sit", "loaf"])
            self.calm_t = 0.0
            self.say(random.choice(CALM_LINES), 2.0)
            self.set_state("vibing")

    # ---------------------------------------------------------------- states
    def st_sit(self, dt):
        self.brake(dt)
        px, py = self.app.ptr
        if math.hypot(px - self.x, py - self.y) < 420 * self.app.k:
            self.face_point(px)
        m = self.app.music
        if m.enabled and m.mood == "normal":
            self.note_t -= dt
            if self.note_t <= 0:
                self.note_t = random.uniform(1.5, 3)
                self.note()
        if self.t > self.timer:
            self.choose_next()

    def st_walk(self, dt):
        self.energy = max(0.0, self.energy - dt * 0.004)
        dist = self.steer(self.target[0], self.target[1], self.vmax, 700 * self.app.k, dt)
        if dist < 4 * self.app.k and math.hypot(self.vx, self.vy) < 30 * self.app.k:
            if self.then == "annoyed":
                self.set_state("annoyed")
            else:
                self.set_state(self.then, self.then_timer or random.uniform(2, 6))

    def st_sleep(self, dt):
        self.brake(dt)
        self.energy = min(1.0, self.energy + dt * 0.03)
        self.z_t -= dt
        if self.z_t <= 0:
            self.z_t = 1.4
            hx, hy = self.l2w(25, -40)
            self.app.particle(hx, hy, "z", "#8fb3ff", 13, vx=14 * self.sg, vy=-28, life=2.2, font="Comic Sans MS")
        if self.t > self.timer:
            self.set_state("sit", random.uniform(2, 4))
            self.meow("*yawn*", 1.6, 1.1)

    def st_happy(self, dt):
        self.brake(dt)
        if self.t > self.timer:
            self.set_state("sit", random.uniform(2, 5))

    def st_tired(self, dt):
        self.brake(dt)
        if self.t > self.timer:
            self.walk_to(self.x, self.app.floor)

    def st_petted(self, dt):
        self.brake(dt)
        now, k = self.app.now, self.app.k
        self.energy = min(1.0, self.energy + dt * 0.01)
        self.heart_t -= dt
        if self.heart_t <= 0:
            self.heart_t = random.uniform(0.2, 0.4)
            hx, hy = self.l2w(10, -95)
            self.app.particle(hx + random.uniform(-25, 25) * k, hy, "♥",
                              random.choice(["#ff5c8a", "#ff7aa2", "#ff3b6b"]), 15,
                              vx=random.uniform(-15, 15), vy=-60, life=1.3)
        if random.random() < dt * 0.5:
            self.say(random.choice(["purr~", "prrrr", "♥", "mrrrr~"]), 1.4)
        if now - self.last_pet > 1.3:
            m = self.app.music
            if m.enabled and m.mood == "loud":
                self.set_state("annoyed")
            else:
                self.set_state("happy", 1.6)

    def st_annoyed(self, dt):
        self.brake(dt)
        now, k = self.app.now, self.app.k
        m = self.app.music
        if not m.enabled or m.mood != "loud":
            self.calm_t += dt
            if self.calm_t > 3:
                self.say(random.choice(["*sigh*", "...finally.", "much better."]), 2.0)
                self.set_state("sit", random.uniform(3, 6))
                return
        else:
            self.calm_t = 0.0
        if now > self.next_hiss:
            self.next_hiss = now + random.uniform(4, 9)
            self.meow(random.choice(LOUD_LINES), 1.6, 0.8)
            self.squash_v -= 2.5
        if self.t > 14 and random.random() < dt * 0.08:
            self.say("I'm leaving.", 1.5)
            app = self.app
            self.target = (clamp(self.x + random.choice((-1, 1)) * random.uniform(300, 700) * k,
                                 app.L + 80 * k, app.R - 80 * k), app.floor)
            self.set_state("storm")

    def st_storm(self, dt):
        dist = self.steer(self.target[0], self.target[1], 230 * self.app.k, 1200 * self.app.k, dt)
        if dist < 5 * self.app.k:
            self.set_state("annoyed")

    def st_vibing(self, dt):
        self.brake(dt)
        now = self.app.now
        m = self.app.music
        self.knead_t += dt * 5
        if not m.enabled or m.mood != "soothing":
            self.calm_t += dt
            if self.calm_t > 3:
                self.say(random.choice(["that was nice~", "mrrp.", "*stretch*"]), 1.8)
                self.set_state("sit", random.uniform(3, 6))
                return
        else:
            self.calm_t = 0.0
        self.note_t -= dt
        if self.note_t <= 0:
            self.note_t = random.uniform(0.9, 1.8)
            self.note()
        if random.random() < dt * 0.12:
            self.say(random.choice(CALM_LINES), 2.0)
        if self.t > 50 and random.random() < dt * 0.02:
            self.say("zzz~", 1.5)
            self.set_state("sleep", random.uniform(25, 60))

    def note(self):
        k = self.app.k
        hx, hy = self.l2w(12, -100)
        self.app.particle(hx + random.uniform(-20, 20) * k, hy, random.choice(["♪", "♫", "♪"]),
                          random.choice(["#7ec8ff", "#b48cff", "#7fe0b0", "#ffb36b"]), 15,
                          vx=random.uniform(-20, 20), vy=-45, life=1.8)

    def st_alert(self, dt):
        self.brake(dt, 2500)
        prey = self.pick_prey()
        if prey is None:
            self.set_state("sit", 2)
            return
        self.face_point(prey.x)
        if self.t > 0.9:
            self.chase_t = 0.0
            self.set_state("chase")

    def st_chase(self, dt):
        app, k = self.app, self.app.k
        prey = self.pick_prey()
        if prey is None:
            self.walk_to(self.x, app.floor)
            return
        self.chase_t += dt
        self.energy = max(0.0, self.energy - dt * 0.008)
        lead = 0.3
        tx = clamp(prey.x + prey.vx * lead, app.L + 60 * k, app.R - 60 * k)
        ty = clamp(prey.y + prey.vy * lead, app.T + 120 * k, app.floor)
        vmax = min(560, 300 + self.chase_t * 6) * k
        self.steer(tx, ty, vmax, 2400 * k, dt)
        dist = math.hypot(prey.x - self.x, prey.y - self.y)
        if dist < 150 * k and self.cool <= 0 and self.t > 0.3:
            T = 0.42
            G = app.G
            ptx = clamp(prey.x + prey.vx * T * 0.8, app.L + 60 * k, app.R - 60 * k)
            pty = clamp(prey.y + prey.vy * T * 0.8, app.T + 120 * k, app.floor)
            self.vx = clamp((ptx - self.x) / T, -1100 * k, 1100 * k)
            self.vy = clamp((pty - self.y) / T, -1100 * k, 1100 * k)
            self.vz = G * T / 2
            self.face_point(ptx)
            self.f = float(self.d)
            self.squash_v -= 3.5
            self.set_state("pounce")
        elif self.chase_t > 55:
            self.meow("huff... huff...", 2.5, 1.0)
            for r in self.loose_rats():
                r.go_home()
            self.set_state("tired", 3.0)

    def st_pounce(self, dt):
        app, k = self.app, self.app.k
        self.vz -= app.G * dt
        self.z += self.vz * dt
        self.move(dt)
        hs = math.hypot(self.vx, self.vy) + 1
        self.pivot = (0.0, -30.0)
        self.theta = -self.sg * clamp(math.atan2(self.vz, hs) * 0.6, -0.6, 0.6)
        if self.z > 0:
            return
        self.z, self.vz, self.theta = 0.0, 0.0, 0.0
        self.squash_v += 4.5
        self.vx *= 0.25
        self.vy *= 0.25
        prey = self.prey
        if prey and prey.state == "run":
            dist = math.hypot(prey.x - self.x, prey.y - self.y)
            chance = 0.45 + (1 - prey.stamina) * 0.7 + min(0.25, self.chase_t * 0.005)
            if dist < 55 * k and random.random() < chance:
                prey.state = "caught"
                prey.sprite.hide()
                self.carry = prey
                self.meow(random.choice(CATCH_LINES), 1.8, 0.4)
                px, py = app.ptr
                self.target = (clamp(px, app.L + 80 * k, app.R - 80 * k),
                               clamp(py + 60 * k, app.T + 140 * k, app.floor))
                self.set_state("carry")
                return
            if dist < 120 * k:
                prey.dodge()
            self.say(random.choice(MISS_LINES), 1.2)
        self.cool = random.uniform(0.5, 1.2)
        self.set_state("chase")

    def st_carry(self, dt):
        k = self.app.k
        dist = self.steer(self.target[0], self.target[1], 210 * k, 900 * k, dt)
        if self.carry:
            self.carry.x, self.carry.y = self.x, self.y
        if dist < 6 * k:
            px = self.app.ptr[0]
            self.face_point(px)
            self.say(random.choice(["for you!", "a gift~", "look what I got!", "*proud*"]), 2.4)
            self.set_state("proud", 2.6)

    def st_proud(self, dt):
        self.brake(dt)
        self.heart_t -= dt
        if self.heart_t <= 0:
            self.heart_t = 0.5
            hx, hy = self.l2w(10, -100)
            self.app.particle(hx, hy, "♥", "#ff5c8a", 13, vy=-50, life=1.2)
        if self.t > self.timer:
            self.release_rat()
            self.energy = max(0.0, self.energy - 0.08)
            self.set_state("happy", 2.0)

    def release_rat(self, scared=False):
        r = self.carry
        self.carry = None
        self.prey = None
        if r is None or r not in self.app.rats:
            return
        k = self.app.k
        mx, my = self.l2w(30, -40)
        r.x, r.y = mx, min(self.app.floor, self.y + 2)
        r.vx = r.vy = 0
        r.free(scared)

    def st_land(self, dt):
        self.brake(dt, 2500)
        if self.t > self.timer:
            if self.loose_rats():
                self.set_state("alert")
            else:
                self.set_state("sit", random.uniform(2, 4))

    def st_drag(self, dt):
        app, k, now = self.app, self.app.k, self.app.now
        px, py = app.ptr
        self.hist.append((now, px, py))
        while self.hist and now - self.hist[0][0] > 0.25:
            self.hist.popleft()
        vxp = 0.0
        if len(self.hist) >= 2:
            a, b = self.hist[-2], self.hist[-1]
            if b[0] > a[0]:
                vxp = (b[1] - a[1]) / (b[0] - a[0])
        vxp = self.pvx_ptr + (vxp - self.pvx_ptr) * 0.5
        axp = (vxp - self.pvx_ptr) / max(dt, 1e-3)
        self.pvx_ptr = vxp
        Lp, g = 42 * k, app.G
        acc = -(g / Lp) * math.sin(self.swing) + (axp / Lp) * math.cos(self.swing) - 2.0 * self.swing_v
        self.swing_v = clamp(self.swing_v + acc * dt, -14, 14)
        self.swing = clamp(self.swing + self.swing_v * dt, -1.4, 1.4)
        self.pivot = (22.0, -58.0)
        self.theta = -self.sg * 0.785 + self.swing
        self.z = 0.0
        self.x = px - self.sg * self.pivot[0] * k
        self.y = py - self.pivot[1] * k
        self.vx = self.vy = 0.0
        self.squash = 0.0
        if random.random() < dt * 0.15:
            self.say(random.choice(["...", "*dangles*", "mrrp?", "this is undignified."]), 1.5)

    def st_fly(self, dt):
        app, k = self.app, self.app.k
        self.vy += app.G * dt
        self.vx *= (1 - 0.15 * dt)
        self.x += self.vx * dt
        self.y += self.vy * dt
        if self.x < app.L + 50 * k:
            self.x, self.vx = app.L + 50 * k, abs(self.vx) * 0.45
            self.spin_v += 3
        elif self.x > app.R - 50 * k:
            self.x, self.vx = app.R - 50 * k, -abs(self.vx) * 0.45
            self.spin_v -= 3
        if self.y < app.T + 110 * k:
            self.y, self.vy = app.T + 110 * k, abs(self.vy) * 0.3
        # righting reflex: rotate to land on the feet
        err = (self.theta + math.pi) % (2 * math.pi) - math.pi
        self.spin_v += (-16 * err - 4.5 * self.spin_v) * dt
        self.theta += self.spin_v * dt
        if self.vx:
            self.d = 1 if self.vx > 0 else -1
        if self.y >= app.floor:
            impact = self.vy
            self.y, self.vy = app.floor, 0.0
            self.theta = 0.0
            self.vx *= 0.3
            self.squash_v += clamp(impact / (k * 260), 1.5, 9)
            if impact > 1400 * k:
                self.meow(random.choice(["MROW!", "*lands perfectly*", "ow.", "10/10 landing"]), 1.6, 0.5)
            self.set_state("land", 0.45)

    # ---------------------------------------------------------------- tail physics
    def tail_shape(self):
        kind = self.kind()
        t = self.app.now
        st = self.state
        if kind == "sit":
            base, angs, stiff = (-24, -8), [150, 108, 62, 28, 8, -4, -10, -16], 7
        elif kind == "loaf":
            base, angs, stiff = (-36, -8), [150, 102, 48, 16, 0, -6, -12, -18], 7
        elif kind == "sleep":
            base, angs, stiff = (-35, -8), [122, 72, 32, 8, -8, -18, -28, -36], 8
        elif kind in ("dangle", "fly"):
            base, angs, stiff = (-38, -32), [196, 200, 204, 208, 212, 216, 220, 224], 1.2
        else:
            crouch = 1.0 if st == "alert" else 0.0
            base = (-38, -(26 - 9 * crouch) - 10)
            if st == "alert":
                angs, stiff = [176, 178, 180, 182, 184, 186, 190, 194], 10
            elif st in ("chase", "pounce", "storm"):
                angs, stiff = [186, 189, 192, 195, 198, 201, 204, 207], 9
            elif st in ("carry", "land"):
                angs, stiff = [225, 245, 258, 268, 276, 284, 292, 300], 8
            else:
                angs, stiff = [198, 208, 218, 225, 231, 236, 240, 244], 7
        angs = list(angs)
        for i in range(len(angs)):
            if st == "annoyed":
                angs[i] += 38 * math.sin(t * 7.5 - i * 0.55) * (0.3 + i / 8)
            elif st == "vibing":
                angs[i] += 9 * math.sin(t * 1.4 - i * 0.4)
            elif st == "alert":
                angs[i] += (14 * math.sin(t * 16) if i > 5 else 0)
            else:
                angs[i] += 5 * math.sin(t * 1.2 - i * 0.5)
        return base, angs, stiff

    def sim_tail(self, dt):
        k = self.app.k
        base, angs, stiff = self.tail_shape()
        lx, ly = base
        rest = [self.l2w(lx, ly)]
        for a in angs:
            ar = math.radians(a)
            lx += math.cos(ar) * TAIL_SEG
            ly += math.sin(ar) * TAIL_SEG
            rest.append(self.l2w(lx, ly))
        if len(self.tail) != len(rest) or math.hypot(self.tail[0][0] - rest[0][0], self.tail[0][1] - rest[0][1]) > 200 * k:
            self.tail = [[x, y, x, y] for x, y in rest]
        p = self.tail
        p[0][0], p[0][1] = rest[0]
        p[0][2], p[0][3] = rest[0]
        g = 700 * k
        n = len(p)
        for i in range(1, n):
            x, y, px, py = p[i]
            vx, vy = (x - px) * 0.9, (y - py) * 0.9
            p[i][2], p[i][3] = x, y
            x += vx
            y += vy + g * dt * dt
            w = min(1.0, stiff * (1 - 0.45 * i / n) * dt)
            x += (rest[i][0] - x) * w
            y += (rest[i][1] - y) * w
            p[i][0], p[i][1] = x, y
        seg = TAIL_SEG * k
        ground = self.y - 1.5 * k if self.state not in ("drag", "fly") and self.z < 2 else None
        for _ in range(3):
            for i in range(1, n):
                dx, dy = p[i][0] - p[i - 1][0], p[i][1] - p[i - 1][1]
                dd = math.hypot(dx, dy) or 1e-6
                p[i][0] = p[i - 1][0] + dx / dd * seg
                p[i][1] = p[i - 1][1] + dy / dd * seg
                if ground is not None and p[i][1] > ground:
                    p[i][1] = ground

    # ---------------------------------------------------------------- render
    def make_pose(self):
        app, k, now = self.app, self.app.k, self.app.now
        st = self.state
        kind = self.kind()
        m = app.music
        pose = dict(kind=kind, t=now, squash=self.squash, puff=self.puff, ear_flat=self.ear_flat,
                    ear_wig=self.ear_w)
        pose["tail"] = [self.w2l(x, y) for x, y, _, _ in self.tail]
        if kind == "stand":
            pose["speed"] = math.hypot(self.vx, self.vy) / k
            pose["phase"] = self.phase
            if st == "alert":
                pose["crouch"] = 1.0
                pose["wiggle"] = 1.0 if self.t > 0.4 else 0.0
        # eyes
        if st == "sleep":
            eyes = "sleep"
        elif st in ("petted", "happy", "proud"):
            eyes = "happy"
        elif st == "annoyed" or st == "storm":
            eyes = "annoyed"
        elif st == "vibing":
            eyes = "closed" if (now % 5.0) > 4.1 else "half"
        elif st == "tired":
            eyes = "half"
        elif self.blink > 0:
            eyes = "closed"
        else:
            eyes = "open"
        pose["eyes"] = eyes
        pose["pupil"] = 0.8 if st in ("alert", "chase", "pounce", "fly", "drag") else \
            (0.6 if st in ("vibing", "petted") else 0.38)
        px, py = app.ptr
        hx, hy = self.l2w(30, -60)
        lx = clamp((px - hx) / (250 * k), -1, 1) * self.sg
        ly = clamp((py - hy) / (250 * k), -1, 1)
        if st in ("chase", "alert", "pounce") and self.prey:
            lx = clamp((self.prey.x - hx) / (150 * k), -1, 1) * self.sg
            ly = clamp((self.prey.y - hy) / (150 * k), -1, 1)
        pose["look"] = (lx, ly)
        mouth = "open" if now < self.mouth_until else "closed"
        if st == "vibing" and mouth == "closed" and (now % 7) > 5.5:
            mouth = "blep"
        pose["mouth"] = mouth
        if st == "vibing" and kind == "sit":
            pose["knead"] = 1.0
            pose["knead_t"] = self.knead_t
            pose["head_dx"] = math.sin(now * 1.6) * 2.0
            pose["head_dy"] = math.sin(now * 3.2) * 0.8
        elif st == "petted":
            pose["head_dx"] = clamp((px - hx) / (60 * k), -1, 1) * 2.5 * self.sg
            pose["head_dy"] = 1.5 + math.sin(now * 2) * 1.0
        elif st == "sit" and m.enabled and m.mood == "normal":
            pose["head_dy"] = m.beat * 2.8
        if self.carry:
            pose["rat"] = True
        return pose

    def render(self):
        app, k = self.app, self.app.k
        pose = self.make_pose()
        R = app.render_R
        img, (ox, oy) = art.render_cat(app.variant, pose, R)
        self.head_local = pose.get("_head")
        sq = pose["squash"]
        sx, sy = 1 + 0.45 * sq, 1 - sq
        pvx, pvy = self.pivot
        ppx, ppy = ox + pvx * R * sx, oy + pvy * R * sy
        if self.sg < 0:
            img = ImageOps.mirror(img)
            ppx = img.width - ppx
        af = abs(self.f)
        if af < 0.96 and self.state not in ("drag", "fly"):
            nw = max(2, int(img.width * max(0.22, af)))
            ppx *= nw / img.width
            img = img.resize((nw, img.height), Image.BILINEAR)
        if abs(self.theta) > 0.004:
            w0, h0 = img.size
            img = img.rotate(-math.degrees(self.theta), resample=Image.BICUBIC, expand=True)
            w1, h1 = img.size
            dx, dy = ppx - w0 / 2, ppy - h0 / 2
            c, s = math.cos(self.theta), math.sin(self.theta)
            ppx, ppy = w1 / 2 + dx * c - dy * s, h1 / 2 + dx * s + dy * c
        sc = k / R
        img = img.resize((max(1, round(img.width * sc)), max(1, round(img.height * sc))), Image.LANCZOS)
        ppx, ppy = ppx * sc, ppy * sc
        wx = self.x + self.sg * pvx * sx * k * (af if self.state not in ("drag", "fly") else 1)
        wy = self.y - self.z + pvy * sy * k
        self.sprite.show(img, round(wx - ppx), round(wy - ppy))
        self.render_shadow()

    def render_shadow(self):
        app, k = self.app, self.app.k
        kind = self.kind()
        if self.state in ("drag", "fly"):
            gy = app.floor
            h = max(0.0, gy - self.y)
            fade = clamp(1 - h / (500 * k), 0, 1)
        else:
            gy = self.y
            fade = clamp(1 - self.z / (120 * k), 0.2, 1)
        if fade <= 0.02:
            self.shadow.hide()
            return
        w = {"sit": 70, "loaf": 84, "sleep": 84}.get(kind, 90) * k * (0.6 + 0.4 * fade)
        h = 12 * k * (0.6 + 0.4 * fade)
        img = art.render_shadow(w, h, 95 * fade)
        cx = self.x + self.sg * (-3 if kind != "sit" else -4) * k
        self.shadow.show(img, round(cx - img.width / 2), round(gy - img.height / 2 + 1 * k))

    def draw_bubble(self, cv):
        if not self.bubble or self.app.now > self.bubble_until:
            self.bubble = None
            return
        k = self.app.k
        if self.head_local:
            hx, hy = self.head_local
            bx, by = self.l2w(hx, hy - 34)
        else:
            bx, by = self.l2w(20, -110)
        by = max(by, self.app.T + 30 * k)
        tid = cv.create_text(bx, by, text=self.bubble, fill="#2b2b2b",
                             font=("Segoe UI", max(7, int(9 * k)), "bold"))
        x1, y1, x2, y2 = cv.bbox(tid)
        pad = 6 * k
        cv.create_polygon(bx - 5 * k, y2 + pad - 1, bx + 5 * k, y2 + pad - 1, bx, y2 + pad + 8 * k,
                          fill="#ffffff", outline="#2b2118", width=max(1, 1.5 * k))
        cv.create_rectangle(x1 - pad, y1 - pad * 0.6, x2 + pad, y2 + pad, fill="#ffffff", outline="#2b2118",
                            width=max(1, 1.5 * k))
        cv.create_line(bx - 4 * k, y2 + pad, bx + 4 * k, y2 + pad, fill="#ffffff", width=max(1, 2 * k))
        cv.tag_raise(tid)


# --------------------------------------------------------------------------- rats

class Rat:
    """Sneaks in from the left or right edge of the screen: peeks, sniffs, ducks back
    if the cat is close, then dashes in. Leaves by running off the nearest side."""

    def __init__(self, app, side=None):
        self.app = app
        k = app.k
        self.side = side or random.choice((-1, 1))          # -1 = left edge, +1 = right edge
        self.d = -self.side                                  # face into the screen
        self.y = random.uniform(app.T + 180 * k, app.floor - 8 * k)
        self.hidden_x = self.edge_x(-8)
        self.peek_x = self.edge_x(17)
        self.x = self.hidden_x
        self.vx = self.vy = 0.0
        self.a = 0.0 if self.side < 0 else math.pi
        self.speed = 0.0
        self.stamina = 1.0
        self.boost = self.pause = 0.0
        self.state, self.t = "peek", 0.0
        self.peeks = random.randint(1, 2)
        self.rise = 1.0
        self.phase = 0.0
        self.tail = []
        self.exit_side = self.side
        self.sprite = Sprite(app, 300, 120, press=self.on_press)

    def edge_x(self, units_out):
        """x for the rat when its nose sticks `units_out` units into the screen (negative = hidden)."""
        app, k = self.app, self.app.k
        if self.side < 0:
            return app.L + (units_out - 28) * k
        return app.R - (units_out - 28) * k

    def on_press(self, e):
        self.scare()

    def scare(self):
        if self.state == "run":
            self.dodge()
            self.app.particle(self.x, self.y - 30 * self.app.k, "squeak!", "#e05a7a", 10, life=0.9)
        elif self.state == "peek":
            self.app.particle(self.x - self.side * 30 * self.app.k, self.y - 30 * self.app.k, "eek!", "#e05a7a", 10, life=0.9)
            self.t = 0.0
            self.state = "hide"

    def dodge(self):
        self.a += random.choice((-1, 1)) * random.uniform(1.2, 2.2)
        self.boost = 0.8
        self.speed = 520 * self.app.k
        self.pause = 0

    def free(self, scared=False):
        self.state, self.t = "stunned", 0.0
        self.app.particle(self.x, self.y - 30 * self.app.k, "?!" if not scared else "squeak!", "#e05a7a", 11, life=0.9)

    def go_home(self):
        if self.state == "run":
            self.leave()

    def leave(self):
        app = self.app
        self.exit_side = -1 if self.x < (app.L + app.R) / 2 else 1
        self.state, self.t = "leave", 0.0

    def update(self, dt):
        app, k = self.app, self.app.k
        self.t += dt
        st = self.state
        cat = app.cat
        if st == "peek":
            # slide the head out, sniff, look around
            out = clamp(self.t / 0.5, 0, 1)
            sniff = math.sin(self.t * 14) * 1.5 * k if self.t > 0.5 else 0.0
            self.x = self.hidden_x + (self.peek_x - self.hidden_x) * out + sniff * -self.side
            self.speed = 40 * k if self.t < 0.5 else 0.0
            self.phase += dt * 3
            if self.t > 0.6 and random.random() < dt * 1.2:
                app.particle(self.x - self.side * 30 * k, self.y - 28 * k, random.choice(["sniff", "?", "..."]),
                             "#c7a0a0", 9, life=0.8)
            near = math.hypot(cat.x - self.x, cat.y - self.y) < 260 * k
            if self.t > 0.7 and near and cat.state not in ("sleep",):
                self.state, self.t = "hide", 0.0
            elif self.t > random.uniform(1.8, 2.6):
                self.peeks -= 1
                if self.peeks > 0:
                    self.state, self.t = "hide", 0.0
                else:
                    self.state, self.t = "enter", 0.0
                    self.speed = 320 * k
        elif st == "hide":
            back = clamp(self.t / 0.25, 0, 1)
            self.x = self.peek_x + (self.hidden_x - self.peek_x) * back
            self.speed = 0.0
            if self.t > random.uniform(1.2, 2.2):
                self.state, self.t = "peek", 0.0
        elif st == "enter":
            self.vx, self.vy = -self.side * 320 * k, 0.0
            self.x += self.vx * dt
            self.phase += 320 * dt / 18
            if (self.side < 0 and self.x > app.L + 60 * k) or (self.side > 0 and self.x < app.R - 60 * k):
                self.state = "run"
        elif st == "caught":
            self.phase += dt * 25
            return
        elif st == "stunned":
            self.speed = 0
            if self.t > 0.6:
                self.leave()
        elif st == "leave":
            sp = 440 * k
            self.d = self.exit_side
            self.vx, self.vy = self.exit_side * sp, 0.0
            self.speed = sp
            self.x += self.vx * dt
            self.phase += sp / k * dt / 18
            if self.x < app.L - 80 * k or self.x > app.R + 80 * k:
                self.sprite.destroy()
                app.rats.remove(self)
                return
        elif st == "run":
            self.run(dt)
        self.sim_tail(dt)

    def run(self, dt):
        app, k = self.app, self.app.k
        cat = app.cat
        self.stamina = max(0.35, self.stamina - dt * 0.012)
        self.boost = max(0.0, self.boost - dt)
        dx, dy = self.x - cat.x, self.y - (cat.y - 20 * k)
        dist = max(1.0, math.hypot(dx, dy))
        panic = dist < 330 * k and cat.state in ("chase", "pounce", "alert")
        self.a += random.gauss(0, 1) * dt * 4
        vx, vy = math.cos(self.a), math.sin(self.a)
        if panic:
            vx += dx / dist * 2.2
            vy += dy / dist * 2.2
        m = 120 * k
        if self.x < app.L + m:
            vx += (app.L + m - self.x) / m * 3
        if self.x > app.R - m:
            vx -= (self.x - (app.R - m)) / m * 3
        if self.y < app.T + m:
            vy += (app.T + m - self.y) / m * 3
        if self.y > app.floor - m * 0.6:
            vy -= (self.y - (app.floor - m * 0.6)) / m * 3
        self.a = lerp_angle(self.a, math.atan2(vy, vx), min(1.0, dt * 7))
        if panic:
            self.pause = 0
            target = 400 * k * self.stamina * (1.6 if self.boost > 0 else 1.0)
            if random.random() < dt * 0.35:
                app.particle(self.x, self.y - 26 * k, "squeak!", "#e05a7a", 9, life=0.8)
        elif self.pause > 0:
            self.pause -= dt
            target = 0
        else:
            target = 170 * k
            if random.random() < dt * 0.4:
                self.pause = random.uniform(0.3, 1.1)
        # acceleration-limited speed (a rat can't stop or start instantly)
        self.speed += clamp(target - self.speed, -3000 * k * dt, 2600 * k * dt)
        self.vx = math.cos(self.a) * self.speed
        self.vy = math.sin(self.a) * self.speed
        self.x = clamp(self.x + self.vx * dt, app.L + 30, app.R - 30)
        self.y = clamp(self.y + self.vy * dt, app.T + 50, app.floor)
        if abs(self.vx) > 8 * k:
            self.d = 1 if self.vx > 0 else -1
        self.phase += self.speed / k * dt / 18

    def sim_tail(self, dt):
        k, t = self.app.k, self.app.now
        bx, by = self.x - self.d * 11 * k, self.y - 5 * k
        rest = [(bx, by)]
        x, y = bx, by
        for i in range(7):
            a = math.radians(180 + 14 * math.sin(t * 9 - i * 0.9) + i * 3)
            x += math.cos(a) * 6 * k * self.d
            y += math.sin(a) * 6 * k
            rest.append((x, y))
        if len(self.tail) != 8 or math.hypot(self.tail[0][0] - bx, self.tail[0][1] - by) > 100 * k:
            self.tail = [[x, y, x, y] for x, y in rest]
        p = self.tail
        p[0] = [bx, by, bx, by]
        for i in range(1, 8):
            x, y, px, py = p[i]
            vx, vy = (x - px) * 0.88, (y - py) * 0.88
            p[i][2], p[i][3] = x, y
            x += vx
            y += vy + 500 * k * dt * dt
            w = min(1.0, 5 * dt)
            p[i][0], p[i][1] = x + (rest[i][0] - x) * w, y + (rest[i][1] - y) * w
        for _ in range(2):
            for i in range(1, 8):
                dx, dy = p[i][0] - p[i - 1][0], p[i][1] - p[i - 1][1]
                dd = math.hypot(dx, dy) or 1e-6
                p[i][0] = p[i - 1][0] + dx / dd * 6 * k
                p[i][1] = min(self.y, p[i - 1][1] + dy / dd * 6 * k)

    def render(self):
        if self.state == "caught":
            return
        app, k = self.app, self.app.k
        R = app.render_R
        tail = [((x - self.x) * self.d / k, (y - self.y) / k) for x, y, _, _ in self.tail[1:]]
        pose = dict(t=app.now, phase=self.phase, speed=self.speed / k, tail=tail,
                    rise=self.rise if self.state in ("emerge", "dive") else 1.0)
        img, (ox, oy) = art.render_rat(pose, R)
        if self.d < 0:
            img = ImageOps.mirror(img)
            ox = img.width - ox
        sc = k / R
        img = img.resize((max(1, round(img.width * sc)), max(1, round(img.height * sc))), Image.LANCZOS)
        self.sprite.show(img, round(self.x - ox * sc), round(self.y - oy * sc))


# --------------------------------------------------------------------------- app

KEY = "#010101"


class App:
    def __init__(self):
        self.root = root = tk.Tk()
        root.title("CatBuddy")
        root.overrideredirect(True)
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        root.geometry(f"{sw}x{sh}+0+0")
        root.configure(bg=KEY)
        root.attributes("-topmost", True)
        root.attributes("-transparentcolor", KEY)
        self.cv = tk.Canvas(root, width=sw, height=sh, bg=KEY, highlightthickness=0, bd=0)
        self.cv.pack()
        root.update_idletasks()
        self.hwnd = user32.GetParent(root.winfo_id())
        no_activate(self.hwnd)

        self.L, self.T, self.R, b = work_area((0, 0, sw, sh))
        self.floor = b - 6
        self.now = time.perf_counter()
        self.ptr = root.winfo_pointerxy()
        self.ui_scale = max(1.0, sh / 1080)

        st = self.load_settings()
        self.random_variant = st.get("random_variant", True)
        v = st.get("variant")
        if self.random_variant or v not in art.VARIANTS:
            v = random.choice(list(art.VARIANTS))
        self.variant = v
        self.size_name = st.get("size") if st.get("size") in SIZES else "Medium"
        self.set_scale()
        self.rats_visit = st.get("rats_visit", True)

        self.music = MusicListener()
        self.music.enabled = st.get("music", True)
        self.music.sensitivity = st.get("sensitivity", "Normal") if st.get("sensitivity") in SENSITIVITY else "Normal"

        self.rats, self.parts = [], []
        self.dirty = []
        self.cat = Cat(self)
        self.next_visit = self.now + random.uniform(60, 150)
        if "--rat-now" in sys.argv:
            self.next_visit = self.now + 2.5
        self.next_top = 0.0
        self.hotkeys = queue.Queue()
        threading.Thread(target=self.hotkey_thread, daemon=True).start()
        self.build_menu()
        self.cv.bind("<ButtonPress-3>", self.on_menu)
        for a in sys.argv:
            if a.startswith("--mood="):
                self.music.force = a.split("=", 1)[1]
            if a == "--throw":
                root.after(2500, self.test_throw)
        self.last = time.perf_counter()
        self.tick()

    def test_throw(self):
        c, k = self.cat, self.k
        c.x, c.y, c.z = (self.L + self.R) / 2, self.T + 400 * k, 0.0
        c.vx, c.vy, c.theta, c.spin_v = 900 * k, -900 * k, 0.9, 4.0
        c.set_state("fly")

    # ---- settings
    def load_settings(self):
        try:
            with open(SETTINGS_FILE, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}

    def save_settings(self):
        try:
            with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
                json.dump({"variant": self.variant, "random_variant": self.random_variant,
                           "size": self.size_name, "music": self.music.enabled,
                           "sensitivity": self.music.sensitivity, "rats_visit": self.rats_visit}, f, indent=1)
        except Exception:
            log_error()

    def set_scale(self):
        self.k = SIZES[self.size_name] * self.ui_scale
        self.render_R = max(self.k, min(self.k * 1.15, 2.2))
        self.G = 2600 * self.k

    # ---- hotkeys (global): Ctrl+Alt+R = rat, Ctrl+Alt+C = come here
    def hotkey_thread(self):
        try:
            mods = 0x0001 | 0x0002 | 0x4000
            user32.RegisterHotKey(None, 1, mods, ord("R"))
            user32.RegisterHotKey(None, 2, mods, ord("C"))
            msg = wintypes.MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == 0x0312:
                    self.hotkeys.put(int(msg.wParam))
        except Exception:
            log_error()

    # ---- menu
    def build_menu(self):
        m = tk.Menu(self.root, tearoff=0)
        m.add_command(label="Call a rat        Ctrl+Alt+R", command=self.call_rat)
        m.add_command(label="Come here         Ctrl+Alt+C", command=lambda: self.cat.come_here())
        m.add_command(label="Nap time", command=lambda: self.cat.nap())
        self.var_variant = tk.StringVar(value=self.variant)
        vm = tk.Menu(m, tearoff=0)
        for name in art.VARIANTS:
            vm.add_radiobutton(label=name, variable=self.var_variant, value=name, command=self.set_variant)
        vm.add_separator()
        self.var_random = tk.BooleanVar(value=self.random_variant)
        vm.add_checkbutton(label="Surprise me with a new cat each start", variable=self.var_random,
                           command=self.set_random)
        m.add_cascade(label="Persian variant", menu=vm)
        self.var_size = tk.StringVar(value=self.size_name)
        sm = tk.Menu(m, tearoff=0)
        for name in SIZES:
            sm.add_radiobutton(label=name, variable=self.var_size, value=name, command=self.set_size)
        m.add_cascade(label="Size", menu=sm)
        mm = tk.Menu(m, tearoff=0)
        self.var_music = tk.BooleanVar(value=self.music.enabled)
        mm.add_checkbutton(label="React to music", variable=self.var_music, command=self.set_music)
        self.var_sens = tk.StringVar(value=self.music.sensitivity)
        for name in SENSITIVITY:
            mm.add_radiobutton(label=f"Loudness sensitivity: {name}", variable=self.var_sens, value=name,
                               command=self.set_sens)
        mm.add_separator()
        mm.add_command(label="What do you hear?", command=self.what_hear)
        m.add_cascade(label="Music", menu=mm)
        self.var_visit = tk.BooleanVar(value=self.rats_visit)
        m.add_checkbutton(label="Rats visit on their own", variable=self.var_visit, command=self.set_visit)
        m.add_separator()
        m.add_command(label="Quit CatBuddy", command=self.quit)
        self.menu = m

    def set_variant(self):
        self.variant = self.var_variant.get()
        self.cat.meow(random.choice(["new look!", "mrrp~", "*fluffs fur*"]), 1.5, 0.4)
        self.save_settings()

    def set_random(self):
        self.random_variant = self.var_random.get()
        self.save_settings()

    def set_size(self):
        self.size_name = self.var_size.get()
        self.set_scale()
        self.cat.tail = []
        self.save_settings()

    def set_music(self):
        self.music.enabled = self.var_music.get()
        self.save_settings()

    def set_sens(self):
        self.music.sensitivity = self.var_sens.get()
        self.save_settings()

    def set_visit(self):
        self.rats_visit = self.var_visit.get()
        self.save_settings()

    def what_hear(self):
        m = self.music
        if not m.ok:
            txt = "I can't hear your speakers..."
        else:
            txt = {"quiet": "it's quiet~", "soothing": "soothing music ♪", "normal": "some sounds ♪",
                   "loud": "TOO LOUD!"}[m.mood] + f"  ({int(m.level * 100)}%)"
        self.cat.say(txt, 2.5)

    def on_menu(self, e):
        try:
            user32.SetForegroundWindow(self.hwnd)
            self.menu.tk_popup(e.x_root, e.y_root)
        finally:
            self.menu.grab_release()

    def quit(self):
        self.root.destroy()

    # ---- world
    def call_rat(self):
        if len([r for r in self.rats if r.state in ("peek", "hide", "enter", "run")]) >= 3:
            self.cat.say("that's enough rats!", 1.5)
            return
        # come in on the side away from the cat when possible
        mid = (self.L + self.R) / 2
        side = 1 if self.cat.x < mid else -1
        if random.random() < 0.3:
            side = -side
        self.rats.append(Rat(self, side))
        self.next_visit = self.now + random.uniform(90, 240)

    def particle(self, x, y, text, color, size, vx=0.0, vy=-40.0, life=1.5, font="Segoe UI Symbol"):
        self.parts.append(dict(x=x, y=y, text=text, color=color, size=size, vx=vx, vy=vy,
                               life=life, max=life, font=font))

    def tick(self):
        t0 = time.perf_counter()
        try:
            now = t0
            dt = min(0.05, now - self.last)
            self.last = self.now = now
            try:
                self.ptr = self.root.winfo_pointerxy()
            except Exception:
                pass
            self.music.sample(now)
            while not self.hotkeys.empty():
                hk = self.hotkeys.get_nowait()
                if hk == 1:
                    self.call_rat()
                elif hk == 2:
                    self.cat.come_here()
            if self.rats_visit and now > self.next_visit:
                if not self.rats:
                    self.call_rat()
                else:
                    self.next_visit = now + 30
            self.cat.update(dt)
            for r in list(self.rats):
                r.update(dt)
            for pt in self.parts:
                pt["life"] -= dt
                pt["x"] += pt["vx"] * dt
                pt["y"] += pt["vy"] * dt
            self.parts = [pt for pt in self.parts if pt["life"] > 0]

            for r in self.rats:
                r.render()
            self.frame = getattr(self, "frame", 0) + 1
            busy = self.cat.state not in ("sit", "sleep", "vibing", "annoyed", "happy", "tired", "proud")                 or abs(self.cat.f) < 0.99
            if busy or self.frame % 2 == 0:
                self.cat.render()
            self.draw_overlay()
            if now > self.next_top:
                self.next_top = now + 2.0
                self.cat.shadow.raise_top()
                for r in self.rats:
                    r.sprite.raise_top()
                self.cat.sprite.raise_top()
                user32.SetWindowPos(self.hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_FLAGS)
        except Exception:
            log_error()
        spent = (time.perf_counter() - t0) * 1000
        self.root.after(max(4, int(33 - spent)), self.tick)

    def draw_overlay(self):
        cv, k = self.cv, self.k
        cv.delete("all")
        # Tk sometimes leaves 1px of last frame's outlines behind on the transparent overlay:
        # paint over everything drawn last frame (plus a margin) so nothing lingers.
        for x1, y1, x2, y2 in self.dirty:
            cv.create_rectangle(x1 - 6, y1 - 6, x2 + 6, y2 + 6, fill=KEY, outline="")
        for pt in self.parts:
            f = pt["life"] / pt["max"]
            size = max(6, int(pt["size"] * k * (0.6 + 0.4 * f)))
            cv.create_text(pt["x"], pt["y"], text=pt["text"], fill=pt["color"], font=(pt["font"], size, "bold"))
        self.cat.draw_bubble(cv)
        self.dirty = [cv.bbox(i) for i in cv.find_all() if cv.itemcget(i, "fill") != KEY]
        self.dirty = [b for b in self.dirty if b]


def main():
    kernel32.CreateMutexW(None, False, "CatBuddy_single_instance_mutex")
    if kernel32.GetLastError() == 183:
        return
    try:
        app = App()
        app.root.mainloop()
    except Exception:
        log_error()
        raise


if __name__ == "__main__":
    main()
