"""Padlight Free: turns an APC mini mk2 MIDI controller into a desk lamp.

Not made by or affiliated with Akai Professional. APC is their trademark.

On the controller:
  Track buttons 1-3 and 8   mode: Solid, Gradient, Breathe, Off
  Scene buttons             color, top to bottom: warm white, amber, magenta, red, teal, blue, green, violet
  Faders 1-4                color, color strength, speed, spread
  Master fader              brightness
  Pads                      tap for a ripple

Talks to the controller with Windows' own MIDI calls (winmm), so there is nothing to install.
Close the window to turn the pads off. Settings are saved for next time.
"""
import ctypes, json, math, os, queue, random, re, sys, time, colorsys
import tkinter as tk
from ctypes import wintypes

HERE = os.path.dirname(os.path.abspath(__file__))
SAVE = os.path.join(os.environ.get("APPDATA", HERE), "Padlight Free", "settings.json")
os.makedirs(os.path.dirname(SAVE), exist_ok=True)

MODES = ["Solid", "Gradient", "Breathe", "Off"]
SWATCH = [  # (hue, saturation) for scene buttons
    (0.08, 0.45),  # warm white
    (0.10, 1.00),  # amber
    (0.91, 0.65),  # magenta
    (0.00, 1.00),  # red
    (0.48, 0.90),  # teal
    (0.62, 1.00),  # blue
    (0.33, 1.00),  # green
    (0.76, 0.90),  # violet
]

# ---------------- Windows MIDI (winmm) ----------------
winmm = ctypes.WinDLL("winmm")
CALLBACK_FUNCTION, MIM_DATA = 0x30000, 0x3C3


class MIDIINCAPSW(ctypes.Structure):
    _fields_ = [("wMid", wintypes.WORD), ("wPid", wintypes.WORD), ("vDriverVersion", wintypes.UINT),
                ("szPname", wintypes.WCHAR * 32), ("dwSupport", wintypes.DWORD)]


class MIDIOUTCAPSW(ctypes.Structure):
    _fields_ = [("wMid", wintypes.WORD), ("wPid", wintypes.WORD), ("vDriverVersion", wintypes.UINT),
                ("szPname", wintypes.WCHAR * 32), ("wTechnology", wintypes.WORD), ("wVoices", wintypes.WORD),
                ("wNotes", wintypes.WORD), ("wChannelMask", wintypes.WORD), ("dwSupport", wintypes.DWORD)]


class MIDIHDR(ctypes.Structure):
    pass


MIDIHDR._fields_ = [("lpData", ctypes.c_void_p), ("dwBufferLength", wintypes.DWORD), ("dwBytesRecorded", wintypes.DWORD),
                    ("dwUser", ctypes.c_size_t), ("dwFlags", wintypes.DWORD), ("lpNext", ctypes.POINTER(MIDIHDR)),
                    ("reserved", ctypes.c_size_t), ("dwOffset", wintypes.DWORD), ("dwReserved", ctypes.c_size_t * 8)]

MidiInProc = ctypes.WINFUNCTYPE(None, wintypes.HANDLE, wintypes.UINT, ctypes.c_size_t, ctypes.c_size_t, ctypes.c_size_t)
winmm.midiInOpen.argtypes = [ctypes.POINTER(wintypes.HANDLE), wintypes.UINT, ctypes.c_size_t, ctypes.c_size_t, wintypes.DWORD]
winmm.midiOutOpen.argtypes = [ctypes.POINTER(wintypes.HANDLE), wintypes.UINT, ctypes.c_size_t, ctypes.c_size_t, wintypes.DWORD]
for _f in ("midiInStart", "midiInStop", "midiInReset", "midiInClose", "midiOutReset", "midiOutClose"):
    getattr(winmm, _f).argtypes = [wintypes.HANDLE]
winmm.midiOutShortMsg.argtypes = [wintypes.HANDLE, wintypes.DWORD]
for _f in ("midiOutPrepareHeader", "midiOutUnprepareHeader", "midiOutLongMsg"):
    getattr(winmm, _f).argtypes = [wintypes.HANDLE, ctypes.POINTER(MIDIHDR), wintypes.UINT]
winmm.midiInGetDevCapsW.argtypes = [ctypes.c_size_t, ctypes.POINTER(MIDIINCAPSW), wintypes.UINT]
winmm.midiOutGetDevCapsW.argtypes = [ctypes.c_size_t, ctypes.POINTER(MIDIOUTCAPSW), wintypes.UINT]


def _ports(kind):
    caps_t = MIDIINCAPSW if kind == "in" else MIDIOUTCAPSW
    n = (winmm.midiInGetNumDevs if kind == "in" else winmm.midiOutGetNumDevs)()
    get = winmm.midiInGetDevCapsW if kind == "in" else winmm.midiOutGetDevCapsW
    out = []
    for i in range(n):
        c = caps_t()
        if get(i, ctypes.byref(c), ctypes.sizeof(c)) == 0:
            out.append((i, c.szPname))
    return out


def _pick(ports):
    for i, name in ports:  # the main port, not the MIDIIN2/MIDIOUT2 twin
        if re.search(r"apc\s*mini", name, re.I) and not re.search(r"MIDI(IN|OUT)2|\b2\b\)", name, re.I):
            return i
    for i, name in ports:
        if re.search(r"apc", name, re.I):
            return i
    return None


class APC:
    def __init__(self):
        self.q = queue.Queue()
        self.hin = self.hout = None
        self._cb = MidiInProc(self._on_midi)

    def _on_midi(self, h, msg, inst, p1, p2):
        if msg == MIM_DATA:
            self.q.put((p1 & 0xFF, (p1 >> 8) & 0xFF, (p1 >> 16) & 0xFF))

    def open(self):
        """Returns '' when connected, else a short reason."""
        pi, po = _pick(_ports("in")), _pick(_ports("out"))
        if pi is None or po is None:
            return "Plug in the APC mini"
        hin, hout = wintypes.HANDLE(), wintypes.HANDLE()
        if winmm.midiInOpen(ctypes.byref(hin), pi, ctypes.cast(self._cb, ctypes.c_void_p).value, 0, CALLBACK_FUNCTION):
            return "The APC is busy in another app. Close Ableton or any other music app using it."
        if winmm.midiOutOpen(ctypes.byref(hout), po, 0, 0, 0):
            winmm.midiInClose(hin)
            return "The APC is busy in another app. Close Ableton or any other music app using it."
        winmm.midiInStart(hin)
        self.hin, self.hout = hin, hout
        return ""

    def close(self):
        if self.hin:
            for f in ("midiInStop", "midiInReset", "midiInClose"):
                getattr(winmm, f)(self.hin)
        if self.hout:
            winmm.midiOutReset(self.hout)
            winmm.midiOutClose(self.hout)
        self.hin = self.hout = None

    def short(self, st, a, b):
        if self.hout:
            winmm.midiOutShortMsg(self.hout, st | (a << 8) | (b << 16))

    def sysex(self, data):
        if not self.hout:
            return False
        buf = ctypes.create_string_buffer(bytes(data), len(data))
        hdr = MIDIHDR()
        hdr.lpData = ctypes.cast(buf, ctypes.c_void_p)
        hdr.dwBufferLength = len(data)
        sz = ctypes.sizeof(MIDIHDR)
        if winmm.midiOutPrepareHeader(self.hout, ctypes.byref(hdr), sz):
            return False
        ok = winmm.midiOutLongMsg(self.hout, ctypes.byref(hdr), sz) == 0
        for _ in range(200):  # wait for Windows to finish with the buffer
            if winmm.midiOutUnprepareHeader(self.hout, ctypes.byref(hdr), sz) != 65:  # MIDIERR_STILLPLAYING
                break
            time.sleep(0.001)
        return ok

    def pads(self, colors):
        """colors: 64 (r,g,b) 0-255, index 0 = bottom-left.
        Sent as four messages of 16 pads, because the APC drops anything past
        about 32 pads in one message."""
        ok = True
        for start in range(0, 64, 16):
            body = []
            for n in range(start, start + 16):
                r, g, b = colors[n]
                body += [n, n, r >> 7, r & 127, g >> 7, g & 127, b >> 7, b & 127]
            ln = len(body)
            ok = self.sysex([0xF0, 0x47, 0x7F, 0x4F, 0x24, ln >> 7, ln & 127] + body + [0xF7]) and ok
        return ok


# ---------------- the lamp ----------------
FADERS = {0: "Color", 1: "Strength", 2: "Speed", 3: "Spread", 8: "Bright"}
TRACK = {0: 0, 1: 1, 2: 2, 7: 3}  # track button -> mode


class Lamp:
    def __init__(self):
        self.mode, self.hue, self.sat, self.speed, self.spread, self.bright = 0, 0.91, 0.65, 0.35, 0.35, 0.8
        self.load()
        self.t = 0.0
        self.ripples = []

    def load(self):
        try:
            d = json.load(open(SAVE))
            for k in ("mode", "hue", "sat", "speed", "spread", "bright"):
                setattr(self, k, d.get(k, getattr(self, k)))
            if not 0 <= self.mode < len(MODES):
                self.mode = 0
        except Exception:
            pass

    def save(self):
        try:
            json.dump({k: getattr(self, k) for k in ("mode", "hue", "sat", "speed", "spread", "bright")}, open(SAVE, "w"))
        except Exception:
            pass

    def rgb(self, h, s, v):
        return colorsys.hsv_to_rgb(h % 1.0, max(0, min(1, s)), max(0, min(1, v)))

    def tap(self, n):
        if MODES[self.mode] != "Off":
            self.ripples.append([n % 8, n // 8, 0.0])

    def frame(self, dt):
        self.t += dt * (0.15 + self.speed * 2.5)
        t, m = self.t, MODES[self.mode]
        if m == "Off":
            self.ripples = []
            return [(0, 0, 0)] * 64
        if m == "Solid":
            px = [self.rgb(self.hue, self.sat, 1)] * 64
        elif m == "Gradient":
            px = [self.rgb(self.hue + self.spread * 0.6 * ((n % 8 + n // 8) / 14 - 0.5) + 0.05 * math.sin(t * 0.5), self.sat, 1)
                  for n in range(64)]
        else:  # Breathe
            px = [self.rgb(self.hue, self.sat, 0.25 + 0.75 * (0.5 + 0.5 * math.sin(t * 1.2)))] * 64
        px = list(px)
        for rp in self.ripples:
            rp[2] += dt * 7
        self.ripples = [r for r in self.ripples if r[2] < 12]
        if self.ripples:
            w = self.rgb(self.hue + 0.5, self.sat * 0.4, 1)
            for n in range(64):
                x, y = n % 8, n // 8
                glow = 0.0
                for rx, ry, rad in self.ripples:
                    glow = max(glow, max(0.0, 1 - abs(math.hypot(x - rx, y - ry) - rad) * 1.2) * max(0.0, 1 - rad / 12))
                if glow:
                    px[n] = tuple(a + (b - a) * glow for a, b in zip(px[n], w))
        b = self.bright ** 1.6
        return [tuple(int(max(0, min(1, c)) * 255 * b) for c in p) for p in px]

    def get(self, i):
        return {0: self.hue, 1: self.sat, 2: self.speed, 3: self.spread, 8: self.bright}[i]

    def set(self, i, v):
        v = max(0.0, min(1.0, v))
        name = {0: "hue", 1: "sat", 2: "speed", 3: "spread", 8: "bright"}.get(i)
        if name:
            setattr(self, name, v * 0.999 if name == "hue" else v)


# ---------------- window, laid out like the controller ----------------
BG, BODY, RED, PLASTIC, BTN = "#0c0c0f", "#17171b", "#d3202b", "#2a2a30", "#4a4a52"
PW, PH, GAP = 46, 26, 6
GX, GY = 26, 44
SX = GX + 8 * (PW + GAP) + 10
TY = GY + 8 * (PH + GAP) + 6
FT, FB = TY + 40, TY + 160
W, H = SX + 26 + 26, FB + 52


class App:
    def __init__(self):
        self.apc, self.lamp = APC(), Lamp()
        self.status = ""
        self.last_try = 0
        self.prev = None
        self.root = tk.Tk()
        self.root.title("Padlight")
        self.root.configure(bg=BG)
        self.root.resizable(False, False)
        cv = self.cv = tk.Canvas(self.root, width=W, height=H, bg=BG, highlightthickness=0)
        cv.pack(padx=12, pady=(12, 4))
        cv.create_rectangle(6, 4, W - 6, H - 4, fill=BODY, outline="#26262c")
        cv.create_rectangle(6, 4, 11, H - 4, fill=RED, outline="")
        cv.create_rectangle(W - 11, 4, W - 6, H - 4, fill=RED, outline="")
        cv.create_text(GX, 24, text="Padlight", anchor="w", fill="#ececf2", font=("Segoe UI Black", 13))
        cv.create_text(SX + 26, 24, text="for APC mini mk2", anchor="e", fill="#8a8a98", font=("Segoe UI", 9))
        self.cells = []
        for n in range(64):
            x0, y0 = GX + (n % 8) * (PW + GAP), GY + (7 - n // 8) * (PH + GAP)
            it = cv.create_rectangle(x0, y0, x0 + PW, y0 + PH, fill=PLASTIC, outline="#000", width=1)
            cv.tag_bind(it, "<Button-1>", lambda e, n=n: self.press(n))
            self.cells.append(it)
        # scene buttons, top to bottom = notes 112-119
        self.scene = []
        for i in range(8):
            cy = GY + i * (PH + GAP) + PH / 2
            it = cv.create_rectangle(SX, cy - 6, SX + 26, cy + 6, fill=BTN, outline="#000")
            cv.tag_bind(it, "<Button-1>", lambda e, i=i: self.press(112 + i))
            self.scene.append(it)
            r, g, b = colorsys.hsv_to_rgb(SWATCH[i][0], SWATCH[i][1], 1)
            cv.create_rectangle(SX + 30, cy - 3, SX + 36, cy + 3, fill="#%02x%02x%02x" % (int(r * 255), int(g * 255), int(b * 255)), outline="")
        self.track = {}
        for i in range(8):
            cx = GX + i * (PW + GAP) + PW / 2
            it = cv.create_rectangle(cx - 15, TY, cx + 15, TY + 11, fill=BTN if i in TRACK else "#26262c", outline="#000")
            if i in TRACK:
                cv.tag_bind(it, "<Button-1>", lambda e, i=i: self.press(100 + i))
                self.track[i] = it
                cv.create_text(cx, TY + 22, text=MODES[TRACK[i]], fill="#9a9aa6", font=("Segoe UI", 7))
        self.caps = []
        for i, name in FADERS.items():
            cx = GX + i * (PW + GAP) + PW / 2 if i < 8 else SX + 13
            cv.create_rectangle(cx - 2, FT, cx + 2, FB, fill="#000", outline="#33333a", tags=f"f{i}")
            cap = cv.create_rectangle(0, 0, 0, 0, fill="#222227", outline="#000", tags=f"f{i}")
            line = cv.create_line(0, 0, 0, 0, fill="#e8e8ee", width=2, tags=f"f{i}")
            self.caps.append((i, cx, cap, line))
            cv.create_text(cx, FB + 22, text=name, fill="#b8b8c4", font=("Segoe UI", 7))
            for ev in ("<Button-1>", "<B1-Motion>"):
                cv.tag_bind(f"f{i}", ev, lambda e, i=i: self.lamp.set(i, (FB - e.y) / (FB - FT)))
        self.info = tk.Label(self.root, fg="#e8e8f0", bg=BG, font=("Segoe UI", 11), justify="left")
        self.info.pack(padx=14, anchor="w")
        tk.Label(self.root, fg="#8a8a98", bg=BG, font=("Segoe UI", 9), justify="left", text=(
            "Track buttons pick the mode. Scene buttons pick the color.\n"
            "Faders 1 to 4 set color, strength, speed and spread. The master fader sets brightness.\n"
            "Tap a pad for a ripple. Close this window to turn the lamp off.")).pack(padx=14, pady=(2, 14), anchor="w")
        self.root.protocol("WM_DELETE_WINDOW", self.quit)
        if "--min" in sys.argv:
            self.root.iconify()
        self.t0 = time.time()
        self.tick()
        self.root.mainloop()

    def press(self, note):
        L = self.lamp
        if note < 64:
            L.tap(note)
        elif note - 100 in TRACK:
            L.mode = TRACK[note - 100]
        elif 112 <= note <= 119:
            L.hue, L.sat = SWATCH[note - 112]
        self.leds()

    def handle(self, st, a, b):
        kind = st & 0xF0
        if kind == 0x90 and b > 0:
            self.press(a)
        elif kind == 0xB0 and 48 <= a <= 56:
            self.lamp.set(a - 48, b / 127)
            if a in (48, 49):
                self.leds()

    def lit_scene(self, i):
        sw = SWATCH[i]
        return abs((sw[0] - self.lamp.hue + 0.5) % 1 - 0.5) < 0.02 and abs(sw[1] - self.lamp.sat) < 0.05

    def leds(self):
        for i in range(8):
            self.apc.short(0x90, 100 + i, 1 if TRACK.get(i) == self.lamp.mode else 0)
            self.apc.short(0x90, 112 + i, 1 if self.lit_scene(i) else 0)

    def draw(self, px):
        cv, L = self.cv, self.lamp
        for n, (r, g, b) in enumerate(px):
            cv.itemconfigure(self.cells[n], fill="#%02x%02x%02x" % (42 + r * 213 // 255, 42 + g * 213 // 255, 48 + b * 207 // 255))
        for i, it in self.track.items():
            cv.itemconfigure(it, fill="#ff3b2f" if TRACK[i] == L.mode else BTN)
        for i in range(8):
            cv.itemconfigure(self.scene[i], fill="#3be36e" if self.lit_scene(i) else BTN)
        for i, cx, cap, line in self.caps:
            y = FB - L.get(i) * (FB - FT)
            cv.coords(cap, cx - 15, y - 8, cx + 15, y + 8)
            cv.coords(line, cx - 13, y, cx + 13, y)

    def tick(self):
        now = time.time()
        dt, self.t0 = min(0.1, now - self.t0), now
        if not self.apc.hout and now - self.last_try > 3:
            self.last_try = now
            self.status = self.apc.open()
            if not self.status:
                self.prev = None
                self.leds()
        while not self.apc.q.empty():
            self.handle(*self.apc.q.get())
        px = self.lamp.frame(dt)
        if px != self.prev and self.apc.hout:
            if not self.apc.pads(px):
                self.apc.close()
                self.status = "Lost the APC. Reconnecting..."
            self.prev = px
        self.draw(px)
        L = self.lamp
        self.info.configure(text=(f"{self.status}\n" if self.status else "Connected to the APC mini\n") +
                            f"Mode: {MODES[L.mode]}    Brightness: {int(L.bright * 100)}%    Speed: {int(L.speed * 100)}%")
        self.root.after(33, self.tick)

    def quit(self):
        self.lamp.save()
        if self.apc.hout:
            self.apc.pads([(0, 0, 0)] * 64)
            for i in range(8):
                self.apc.short(0x90, 100 + i, 0)
                self.apc.short(0x90, 112 + i, 0)
            time.sleep(0.05)
        self.apc.close()
        self.root.destroy()


if __name__ == "__main__":
    App()
