"""On-screen indicator: a glassy stick with a soft glow that becomes a live spectrum.

Rendered with PIL at physical DPI (supersampled, anti-aliased) into a Win32 layered
window with per-pixel alpha, so it is crisp on HiDPI and has real shadows and glow
rather than colour-keyed corners. Click-through and never takes focus.

Why not tkinter's canvas: it is not DPI-aware (Windows bitmap-scales it) and draws
without anti-aliasing, which is what looked pixelated.
"""
import ctypes
import ctypes.wintypes as wt
import queue
import time

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32

WS_POPUP = 0x80000000
WS_EX_LAYERED = 0x80000
WS_EX_TRANSPARENT = 0x20
WS_EX_TOPMOST = 0x8
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOOLWINDOW = 0x80
SW_SHOWNOACTIVATE = 4
ULW_ALPHA = 2
AC_SRC_OVER = 0
AC_SRC_ALPHA = 1
HWND_TOPMOST = -1
SWP_NOMOVE, SWP_NOSIZE, SWP_NOACTIVATE = 0x2, 0x1, 0x10

COLORS = {"idle": (220, 220, 230), "arming": (255, 170, 50), "recording": (230, 60, 60), "persistent": (230, 60, 60),
          "busy": (255, 170, 50), "loading": (255, 170, 50)}


def hex_rgb(h: str, fallback):
    """'#rrggbb' -> (r, g, b); anything else -> fallback."""
    try:
        h = h.strip().lstrip("#")
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        if len(h) != 6:
            return fallback
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    except (ValueError, AttributeError):
        return fallback

WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)

# 64-bit handles: without argtypes ctypes truncates them to C int
user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.DefWindowProcW.restype = ctypes.c_ssize_t
user32.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int, ctypes.c_int,
                                   ctypes.c_int, ctypes.c_int, wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID]
user32.CreateWindowExW.restype = wt.HWND
user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
user32.DestroyWindow.argtypes = [wt.HWND]
user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT]
user32.GetDC.argtypes = [wt.HWND]
user32.GetDC.restype = wt.HDC
user32.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
user32.UpdateLayeredWindow.argtypes = [wt.HWND, wt.HDC, ctypes.c_void_p, ctypes.c_void_p, wt.HDC,
                                       ctypes.c_void_p, wt.COLORREF, ctypes.c_void_p, wt.DWORD]
gdi32.CreateBitmap.argtypes = [ctypes.c_int, ctypes.c_int, wt.UINT, wt.UINT, ctypes.c_void_p]
gdi32.CreateBitmap.restype = wt.HBITMAP
gdi32.CreateCompatibleDC.argtypes = [wt.HDC]
gdi32.CreateCompatibleDC.restype = wt.HDC
gdi32.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]
gdi32.SelectObject.restype = wt.HGDIOBJ
gdi32.DeleteObject.argtypes = [wt.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wt.HDC]


class WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", wt.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", wt.HINSTANCE), ("hIcon", wt.HICON),
                ("hCursor", wt.HANDLE), ("hbrBackground", wt.HBRUSH), ("lpszMenuName", wt.LPCWSTR),
                ("lpszClassName", wt.LPCWSTR)]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [("BlendOp", ctypes.c_byte), ("BlendFlags", ctypes.c_byte),
                ("SourceConstantAlpha", ctypes.c_byte), ("AlphaFormat", ctypes.c_byte)]


def set_dpi_aware() -> float:
    """Per-monitor DPI awareness for the process; returns the primary monitor's scale."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass
    try:
        return user32.GetDpiForSystem() / 96.0
    except Exception:
        return 1.0


# The waveform styles (Settings > Appearance > Waveform), chosen by the user from a rendered lineup
# (2026-09-15; scratchpad wavevar/). Each: `bands` spectrum bands, drawn as `cols` columns; `attack`
# and `fall` set how fast a column rises and sinks (the old single look used 0.65 / 0.9 and read as
# too slow); `spread` lifts neighbouring bands; `smooth` blurs columns into each other; `wobble` Hz
# scales each column's own slow shimmer; `mirror` puts the lows in the middle (else the bands are
# scattered so neighbouring columns never match).
WAVES = {
    "ribbon": dict(bands=40, cols=40, attack=0.8, fall=0.7, spread=1, smooth=1.0, wobble=1.8, mirror=True),
    "equaliser": dict(bands=26, cols=13, attack=0.85, fall=0.7, spread=0, smooth=0.0, wobble=1.4, mirror=False),
    "liquid": dict(bands=32, cols=21, attack=0.8, fall=0.72, spread=1, smooth=0.8, wobble=1.0, mirror=True),
}
WAVE_DEFAULT = "ribbon"
# the equaliser's split: its pills grow out of the stick and melt back into it over time, so the
# transformation itself is seen (the user: "when it pops up, it needs to be a bit slower... the
# merging a bit slower"). Seconds to ~95 %, and how long a pause between words is held open.
SPLIT_S, MERGE_S, SPLIT_HOLD_S = 0.5, 0.7, 0.15


class Overlay:
    """A small glass stick at the bottom centre. Near-invisible at rest. While recording the
    stick *is* the visualizer: a live frequency spectrum (FFT -> log bands -> neighbour
    spreading -> gravity fall-off, the cava/easyeffects recipe) becomes one solid glowing
    silhouette, mirrored about the centre line, lows in the middle and highs pinching back
    into the stick's tips. Red; amber in persistent mode. An orange-to-yellow pulse runs
    along it while transcribing. Call tick() from the UI thread's timer (~25 fps);
    post(state) from any thread. The haze (a wide soft glow) reaches well past the stick's
    canvas, so with it on the window grows by HAZE_PAD each side: the expensive per-pixel
    work stays on the small core canvas, the blurred haze layer is built on the big one and
    the core is composited over it.

    Resolution: shapes are DRAWN at SS x device pixels (masks only - that is the anti-aliasing),
    then `_mask` reduces to device pixels and every per-pixel layer (fill, pulse, haze, glass,
    dissolve) works there. Lighting the supersample instead cost 4x the pixels: 30 ms a frame of
    the 36-49 ms at 200 %, against a 40 ms budget, which is what read as choppy (2026-09-15)."""

    W, H = 48, 7     # stick size in logical px
    PAD = 22         # headroom for the waveform, glow and shadow
    HAZE_PAD = 36    # extra margin each side with the haze on: its blur reaches ~3 sigma past the shape
    SS = 2           # supersampling
    ENTER, EXIT = 0.18, 0.65   # seconds: light up at once, let go over ~0.65 s and be *gone*
    COLOR_SHIFT = 0.24        # presentation only; capture never waits for a colour transition

    def __init__(self, get_samples, scale: float = 1.0, window: bool = True):
        self.get_samples = get_samples   # () -> last ~2048 samples at 16 kHz, or None
        self.wave = None
        self._set_wave(WAVE_DEFAULT)
        self.colors = dict(COLORS)
        self.opacity = 0.9               # 0..1, from config
        self.haze = False
        self.busymix = 0.0               # 0 = accent colour, 1 = transcribing colour; eased
        self.pulse_gain = 1.0            # frozen with the colour when the exit starts
        self.rng = np.random.default_rng(7)
        self.scale = scale
        self.cw = int((self.W + 2 * self.PAD) * scale)     # the core canvas: stick, glow, shadow
        self.ch = int((self.H + 2 * self.PAD) * scale)
        self.ext = 0                                        # the haze margin, device px
        self.w, self.h = self.cw, self.ch                   # the window (= core + 2 * ext)
        self.x = self.y = 0
        self.q: queue.Queue = queue.Queue()
        self.state = "idle"
        self.frame = 0
        # transitions are time-based, not per-frame: this CPU drops frames and a frame-count
        # exponential then stutters *and* leaves a long dim tail. One curve, one dissolve.
        self.clock = time.monotonic       # attribute so tests can inject a clock
        self.t_last = self.clock()
        self.level = 0.0                  # 0 = idle look, 1 = active look
        self.level_from = self.level_to = 0.0
        self.level_t0, self.level_dur = self.t_last, self.EXIT
        self.tint = None
        self.tint_from = None
        self.tint_key = None
        self.tint_blending = False
        self.tint_state = "idle"
        self.tint_t0 = self.t_last
        self.animate_colors = True
        self._refresh_motion_preference()
        self.ctime = 0.0                  # seconds of *active* time: colour/pulse phase
        self.split = 0.0                  # equaliser: 0 = pills fused into the stick, 1 = apart
        self.voice_t = -1e9               # when the voice was last loud enough to split
        self.last: Image.Image | None = None   # last rendered frame (also when there is no window)
        self.peak = 1.0   # running spectrum reference, so the display fills for any mic gain
        self._cache: dict = {}
        self.hwnd = None
        if window:
            self._make_window()

    def configure(self, cfg: dict) -> None:
        """Look from config: 'color' for recording/persistent, 'color_busy' for the
        transcribing pulse, opacity and haze. Next frame - the haze resizes the window then
        (UpdateLayeredWindow takes the size with every frame)."""
        rec = hex_rgb(cfg.get("color", ""), COLORS["recording"])
        busy = hex_rgb(cfg.get("color_busy", ""), COLORS["busy"])
        self.colors.update(recording=rec, persistent=rec, busy=busy, loading=busy)
        try:
            self.opacity = min(1.0, max(0.2, float(cfg.get("opacity", 0.9))))
        except (TypeError, ValueError):
            self.opacity = 0.9
        self.haze = bool(cfg.get("haze", False))
        wave = cfg.get("wave") if cfg.get("wave") in WAVES else WAVE_DEFAULT
        if wave != self.wave:            # only a real change resets the shape: Save mid-take keeps it
            self._set_wave(wave)
        self.ext = int(self.HAZE_PAD * self.scale) if self.haze else 0
        self.w, self.h = self.cw + 2 * self.ext, self.ch + 2 * self.ext
        self._place()
        self._cache.clear()

    def _place(self) -> None:
        """Centred, 40 px above the bottom edge - the STICK's position, whatever margin the
        window carries around it."""
        sw, sh = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
        self.x = (sw - self.w) // 2
        self.y = sh - self.ch - int(40 * self.scale) - self.ext

    # --- window -------------------------------------------------------------
    def _refresh_motion_preference(self) -> None:
        enabled = wt.BOOL()
        if user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(enabled), 0):
            self.animate_colors = bool(enabled.value)

    def _window_proc(self, hwnd, message, wparam, lparam):
        if message == 0x001A:             # WM_SETTINGCHANGE: observe the native preference at runtime
            self._refresh_motion_preference()
        return user32.DefWindowProcW(hwnd, message, wparam, lparam)

    def _make_window(self) -> None:
        self._wndproc = WNDPROC(self._window_proc)
        wc = WNDCLASSW()
        wc.lpfnWndProc = self._wndproc
        ctypes.windll.kernel32.GetModuleHandleW.restype = wt.HMODULE
        wc.hInstance = ctypes.windll.kernel32.GetModuleHandleW(None)
        wc.lpszClassName = "murmur_overlay"
        user32.RegisterClassW(ctypes.byref(wc))
        self._place()
        ex = WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW
        self.hwnd = user32.CreateWindowExW(ex, "murmur_overlay", "murmur", WS_POPUP, self.x, self.y,
                                           self.w, self.h, None, None, wc.hInstance, None)
        user32.ShowWindow(self.hwnd, SW_SHOWNOACTIVATE)

    def _blit(self, img: Image.Image) -> None:
        if not self.hwnd:
            return
        w, h = img.size
        arr = np.asarray(img).astype(np.uint16)           # RGBA straight alpha
        a = arr[..., 3:4]
        pre = (arr[..., :3] * a // 255).astype(np.uint8)  # UpdateLayeredWindow wants premultiplied
        bgra = np.concatenate([pre[..., 2:3], pre[..., 1:2], pre[..., 0:1], a.astype(np.uint8)], axis=2)
        px = bytearray(np.ascontiguousarray(bgra).tobytes())
        buf = (ctypes.c_char * len(px)).from_buffer(px)
        hbmp = gdi32.CreateBitmap(w, h, 1, 32, buf)
        hdc_screen = user32.GetDC(None)
        hdc = gdi32.CreateCompatibleDC(hdc_screen)
        old = gdi32.SelectObject(hdc, hbmp)
        pos = wt.POINT(self.x, self.y)
        size = wt.SIZE(w, h)
        src = wt.POINT(0, 0)
        blend = BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)
        user32.UpdateLayeredWindow(self.hwnd, hdc_screen, ctypes.byref(pos), ctypes.byref(size), hdc,
                                   ctypes.byref(src), 0, ctypes.byref(blend), ULW_ALPHA)
        gdi32.SelectObject(hdc, old)
        gdi32.DeleteObject(hbmp)
        gdi32.DeleteDC(hdc)
        user32.ReleaseDC(None, hdc_screen)

    # --- drawing ------------------------------------------------------------
    def _geom(self):
        S = self.SS * self.scale
        n_w, n_h = self.cw * self.SS, self.ch * self.SS      # the core canvas
        x0, y0 = self.PAD * S, self.PAD * S
        x1, y1 = x0 + self.W * S, y0 + self.H * S
        return n_w, n_h, x0, y0, x1, y1, (y1 - y0) / 2

    def _mask(self, m: Image.Image) -> Image.Image:
        """An SS-drawn mask at device pixels, anti-aliased by the box filter."""
        return m.reduce(self.SS)

    def _stick1(self) -> Image.Image:
        """The resting stick at device pixels, cached (the pulse and the equaliser's merge use it)."""
        if "stick1" not in self._cache:
            self._cache["stick1"] = self._mask(self._stick_mask())
        return self._cache["stick1"]

    def _stick_mask(self) -> Image.Image:
        n_w, n_h, x0, y0, x1, y1, r = self._geom()
        m = Image.new("L", (n_w, n_h), 0)
        ImageDraw.Draw(m).rounded_rectangle((x0, y0, x1, y1), radius=r, fill=255)
        return m

    # --- spectrum ----------------------------------------------------------------
    def _set_wave(self, name) -> None:
        self.wave, self.spec = name, WAVES[name]
        sp = self.spec
        self.bands = np.zeros(sp["bands"], dtype=np.float32)
        rng = np.random.default_rng(7)                   # the same scatter and shimmer every run
        self.perm = rng.permutation(sp["cols"])
        self.jit_ph = rng.uniform(0, 2 * np.pi, (2, sp["cols"]))
        self.jit_hz = rng.uniform(0.6, 2.2, (2, sp["cols"]))

    def _analyse(self, x) -> None:
        """Update self.bands from raw samples: FFT, log-spaced bands, auto-gain, neighbour
        spreading (a band lifts its neighbours by 1/1.6^distance), then the style's attack / fall."""
        sp, n = self.spec, len(self.bands)
        if x is None or len(x) < 512:
            target = np.zeros(n, dtype=np.float32)
        else:
            x = np.asarray(x, dtype=np.float32)
            x = x - x.mean()
            spec = np.abs(np.fft.rfft(x * np.hanning(len(x))))
            df = 16000 / len(x)
            edges = np.geomspace(90, 6000, n + 1) / df
            target = np.zeros(n, dtype=np.float32)
            for i in range(n):
                lo, hi = int(edges[i]), max(int(edges[i]) + 1, int(edges[i + 1]))
                target[i] = spec[lo:hi].mean()
            target = np.log1p(target * 4.0) * (1 + 0.6 * np.linspace(0, 1, n))  # lift the highs a little
            self.peak = max(float(target.max()), self.peak * 0.994, 0.5)
            target = np.clip(target / self.peak, 0, 1) ** 1.3
            if sp["spread"]:
                spread = target.copy()
                for d in range(1, sp["spread"] + 1):
                    f = 1.6 ** d
                    spread[d:] = np.maximum(spread[d:], target[:-d] / f)
                    spread[:-d] = np.maximum(spread[:-d], target[d:] / f)
                target = spread
        rising = target > self.bands
        self.bands = np.where(rising, self.bands * (1 - sp["attack"]) + target * sp["attack"],
                              self.bands * sp["fall"])

    def _columns(self):
        """The bands as `cols` column heights (0..1), top and bottom. Mirrored styles put the lows in
        the middle; the others scatter the bands. Each column shimmers on its own clock (active time
        only, so the shape freezes while a take fades out); an envelope tapers the tips."""
        sp, n = self.spec, self.spec["cols"]
        if sp["mirror"]:
            half = np.interp(np.linspace(0, len(self.bands) - 1, (n + 1) // 2), np.arange(len(self.bands)), self.bands)
            base = np.concatenate([half[::-1], half[1 if n % 2 else 0:]])[:n]
        else:
            base = np.interp(np.linspace(0, len(self.bands) - 1, n), np.arange(len(self.bands)), self.bands)[self.perm]
        env = np.sin(np.linspace(0.12, np.pi - 0.12, n)) ** 0.5
        out = []
        for side in (0, 1):
            jit = 0.72 + 0.28 * np.sin(2 * np.pi * self.jit_hz[side] * self.ctime * sp["wobble"] + self.jit_ph[side])
            p = base * jit * env
            if sp["smooth"]:
                k = np.exp(-0.5 * (np.arange(-3, 4) / sp["smooth"]) ** 2)
                p = np.convolve(np.pad(p, 3, mode="edge"), k / k.sum(), mode="valid")
            out.append(np.clip(p, 0, 1))
        return out[0], out[1] * 0.88

    def _spectrum_mask(self, amp: float) -> Image.Image:
        """The active silhouette for the current style, from `_columns`; `amp` (the entry/exit
        level) scales how far it reaches beyond the stick."""
        top, bot = self._columns()
        n_w, n_h, x0, y0, x1, y1, r = self._geom()
        S = self.SS * self.scale
        cy = (y0 + y1) / 2
        hmax = min(self.H * S * 4.0, (self.PAD - 3) * S) * amp
        m = Image.new("L", (n_w, n_h), 0)
        d = ImageDraw.Draw(m)
        n = len(top)
        if self.wave == "equaliser":
            # separate glass pills that grow out of the stick. `split` (eased in tick) opens the gaps,
            # raises the pills and fades the stick out under them; while it is between, the shape is
            # also pushed through the liquid ramp, so neighbouring pills pinch apart like liquid
            # instead of cross-fading - the transformation is part of the look
            sp = self.split
            pitch = (x1 - x0) / n
            bw = pitch * (1.0 - 0.34 * sp) / 2
            for i in range(n):
                xc = x0 + pitch * (i + 0.5)
                d.rounded_rectangle((xc - bw, cy - r * 0.8 - hmax * top[i] * sp, xc + bw, cy + r * 0.8 + hmax * bot[i] * sp),
                                    radius=min(bw, r), fill=255)
            if sp < 1.0:
                m = ImageChops.lighter(m, self._stick_mask().point(lambda v: v * (1.0 - sp)))
            crisp = m.filter(ImageFilter.GaussianBlur(0.35 * S))
            if sp > 0.98:
                return crisp
            liquid = m.filter(ImageFilter.GaussianBlur((0.6 + 1.0 * (1.0 - sp)) * S)).point(
                lambda v: max(0, min(255, (v - 110) * 6)))
            liquid = ImageChops.lighter(liquid, self._stick_mask().point(lambda v: v * (1.0 - sp)))
            return Image.blend(crisp, liquid, float(np.clip(1.0 - sp, 0.0, 1.0) ** 0.6))
        d.rounded_rectangle((x0, y0, x1, y1), radius=r, fill=255)
        if self.wave == "ribbon":
            # a ribbon whose thickness and centre line both follow the voice
            hmax *= 0.8
            xs = np.linspace(x0 + r, x1 - r, n)
            fine = np.linspace(xs[0], xs[-1], 200)
            th = np.interp(fine, xs, (top + bot) / 2)
            wob = np.interp(fine, xs, top - bot)
            for x, t, w in zip(fine, th, wob):
                yc = cy - hmax * 0.55 * w
                h = r * 0.55 + hmax * t
                d.ellipse((x - S * 1.4, yc - h, x + S * 1.4, yc + h), fill=255)
            return m.filter(ImageFilter.GaussianBlur(0.8 * S)).point(lambda v: max(0, min(255, (v - 100) * 4)))
        # liquid: overlapping lobes blurred and pushed through a hard contrast ramp (liquid-gooey),
        # a droplet thrown above the loudest peaks, the exact stick laid back in
        pitch = (x1 - x0 - 2 * r) / n
        rx = pitch * 0.62
        for i in range(n):
            xc = x0 + r + pitch * (i + 0.5)
            ht, hb = r + hmax * top[i], r + hmax * bot[i]
            d.ellipse((xc - rx, cy - ht, xc + rx, cy + hb), fill=255)
            if top[i] > 0.72 and amp > 0.5:
                dr = r * 0.48
                dy = cy - ht - dr * (0.2 + 3.2 * (top[i] - 0.72))
                d.ellipse((xc - dr, dy - dr, xc + dr, dy + dr), fill=255)
        liquid = m.filter(ImageFilter.GaussianBlur(0.8 * S)).point(lambda v: max(0, min(255, (v - 110) * 6)))
        return ImageChops.lighter(liquid, self._stick_mask())

    @staticmethod
    def _lerp(a, b, m):
        return tuple(int(a[i] + (b[i] - a[i]) * m) for i in range(3))

    def _target_color(self, state: str):
        if state == "arming":
            return self.colors["arming"]
        if state in ("busy", "loading"):
            return self.colors["busy"]
        acc = self.colors["recording"]
        light = tuple(min(255, int(c * 0.6 + 255 * 0.4)) for c in acc)
        breath = 0.5 + 0.5 * np.sin(2 * np.pi * self.ctime * 0.45)
        return self._lerp(acc, light, 0.18 * breath)

    def _live_color(self, state: str):
        # Direct render callers can still select a state without running a clock.
        return self.tint if self.tint is not None and state == self.tint_state else self._target_color(state)

    def _advance_color(self, now: float) -> None:
        if self.state == "idle":
            # Freeze the exact displayed shade, even if cancellation interrupts a blend.
            self.tint_state = "idle"
            self.tint_key = None         # resuming the same state must retarget from this frozen shade
            return
        group = "recording" if self.state == "persistent" else self.state
        key = (group, self.colors[group])
        target = self._target_color(self.state)
        if key != self.tint_key:
            self.tint_from = self.tint if self.tint is not None and self.level > 0 else target
            self.tint_t0, self.tint_key = now, key
        x = min(1.0, max(0.0, (now - self.tint_t0) / self.COLOR_SHIFT)) if self.animate_colors else 1.0
        ease = x * x * (3 - 2 * x)
        self.tint = self._lerp(self.tint_from, target, ease)
        self.tint_blending = self.tint != target
        self.tint_state = self.state

    def _fill(self, img: Image.Image, mask: Image.Image, col) -> None:
        """Liquid glass in the state colour. Denser at the edge than in the middle (Fresnel: glass
        seen at a grazing angle), lighter in the body; a crisp white specular line riding the top
        contour, a lighter caustic along the bottom (light gathers where glass curves under), a
        thin dark edge so it reads on white, and one tight glow. Every layer comes from the one
        mask, so the shape and its lighting never disagree. _dissolve fades them together."""
        n_w, n_h = mask.size
        S = self.scale                      # device px per logical px: this runs at screen resolution
        op = self.opacity
        m = np.asarray(mask, dtype=np.float32) / 255
        base = np.array(col, np.float32)
        light = base * 0.72 + 255 * 0.28
        deep = base * 0.62
        # distance-to-edge, cheaply: a small blur is ~1 deep inside and ~0.5 on the edge
        inner = np.asarray(mask.filter(ImageFilter.GaussianBlur(2.2 * S)), dtype=np.float32) / 255
        edge = np.clip((1.0 - inner) * 2.0, 0, 1) * m                 # 1 at the rim, 0 deep inside
        # top-to-bottom position inside the shape, per column
        lit = m > 0.5
        ys = np.arange(n_h, dtype=np.float32)[:, None]
        top = np.where(lit.any(axis=0), np.argmax(lit, axis=0), 0).astype(np.float32)[None, :]
        bot = np.where(lit.any(axis=0), n_h - 1 - np.argmax(lit[::-1], axis=0), 1).astype(np.float32)[None, :]
        v = np.clip((ys - top) / np.maximum(bot - top, 1.0), 0, 1)
        rgb = light[None, None, :] * (1 - v[..., None]) * 0.6 + base[None, None, :] * (0.4 + 0.6 * v[..., None])
        rgb = rgb * (1 - edge[..., None] * 0.55) + deep[None, None, :] * (edge[..., None] * 0.55)
        alpha = 255 * op * m * (0.78 + 0.22 * edge)
        # a thin dark edge just outside the shape, for legibility on light grounds
        # a 1 px grow: a slight blur pushed through a gain (MaxFilter(3) cost 2.2 ms a frame, this 0.6)
        grow = np.asarray(mask.filter(ImageFilter.GaussianBlur(0.6 * S)).point(lambda q: min(255, q * 3)),
                          dtype=np.float32) / 255
        outline = np.clip(grow - m, 0, 1)
        glow = mask.filter(ImageFilter.GaussianBlur(3 * S)).point(lambda q: min(255, q * 1.5) * 0.5 * op)
        g = Image.new("RGBA", (n_w, n_h), tuple(col) + (255,))
        g.putalpha(glow)
        img.alpha_composite(g)
        dark = Image.new("RGBA", (n_w, n_h), (0, 0, 0, 0))
        dark.putalpha(Image.fromarray((outline * 60 * op).astype(np.uint8), "L"))
        img.alpha_composite(dark)
        img.alpha_composite(Image.fromarray(np.concatenate([rgb, alpha[..., None]], 2).clip(0, 255).astype(np.uint8), "RGBA"))
        # specular: the top rim (the shape minus itself moved down), softened a touch
        sh = int(round(1.4 * S))
        down = np.zeros_like(m); down[sh:] = m[:-sh]
        spec = np.clip(m - down, 0, 1)
        spec = np.asarray(Image.fromarray((spec * 255).astype(np.uint8), "L").filter(ImageFilter.GaussianBlur(0.5 * S)),
                          dtype=np.float32) / 255
        hi = Image.new("RGBA", (n_w, n_h), (255, 255, 255, 0))
        hi.putalpha(Image.fromarray((spec * 235 * op).astype(np.uint8), "L"))
        img.alpha_composite(hi)
        # caustic: the bottom rim, in a lighter tint of the colour
        up = np.zeros_like(m); up[:-sh] = m[sh:]
        caus = np.clip(m - up, 0, 1)
        cl = Image.new("RGBA", (n_w, n_h), tuple(int(c) for c in (base * 0.3 + 255 * 0.7)) + (0,))
        cl.putalpha(Image.fromarray((caus * 120 * op).astype(np.uint8), "L"))
        img.alpha_composite(cl)

    def _glass(self, mask: Image.Image) -> Image.Image:
        """Shadow + frosted glass body for a shape mask. Only the resting look comes through
        here now: every active state is drawn by _fill, so the old tinted /
        glowing half of this (and _base's state argument) is gone."""
        n_w, n_h = mask.size
        S = self.scale
        img = Image.new("RGBA", (n_w, n_h), (0, 0, 0, 0))
        # shadow below
        # (blur the single-channel mask, then colour it: 4x cheaper than blurring RGBA)
        shm = Image.new("L", (n_w, n_h), 0)
        shm.paste(mask, (0, int(2 * S)))
        shm = shm.filter(ImageFilter.GaussianBlur(3 * S)).point(lambda v: v * 0.28)
        sh = Image.new("RGBA", (n_w, n_h), (0, 0, 0, 255))
        sh.putalpha(shm)
        img.alpha_composite(sh)
        # body: a frosted, whitish glass with a fine grain
        body = Image.new("RGBA", (n_w, n_h), (0, 0, 0, 0))
        grain = self.rng.normal(0, 1, (n_h, n_w))
        grain = Image.fromarray(np.clip(128 + grain * 22, 0, 255).astype(np.uint8), "L").filter(ImageFilter.GaussianBlur(0.5))
        frost = Image.new("RGBA", (n_w, n_h), (240, 240, 245, 0))
        frost.putalpha(Image.fromarray((np.asarray(grain, dtype=np.float32) * 0.9 * self.opacity).astype(np.uint8), "L"))
        body.paste(frost, (0, 0), mask)
        # specular: a blurred bright band across the upper part of the shape
        arr = np.asarray(mask, dtype=np.float32) / 255
        ys = np.arange(n_h, dtype=np.float32)[:, None]
        top = np.argmax(arr > 0.5, axis=0).astype(np.float32)[None, :]           # first lit row per column
        height = (arr > 0.5).sum(axis=0).astype(np.float32)[None, :] + 1e-3
        band = np.clip(1 - (ys - top) / (0.45 * height), 0, 1) * arr
        hl = Image.fromarray((band * 70 * self.opacity).astype(np.uint8), "L").filter(ImageFilter.GaussianBlur(1.0 * S))
        spec = Image.new("RGBA", (n_w, n_h), (255, 255, 255, 0))
        spec.putalpha(hl)
        body.alpha_composite(spec)
        # rim: the mask's edge, brighter on top
        edge = np.asarray(mask.filter(ImageFilter.FIND_EDGES), dtype=np.float32)
        rim = Image.new("RGBA", (n_w, n_h), (255, 255, 255, 0))
        rim.putalpha(Image.fromarray(np.clip(edge * 0.35 * self.opacity, 0, 150).astype(np.uint8), "L"))
        body.alpha_composite(rim)
        img.alpha_composite(body)
        return img

    def _haze(self, mask: Image.Image, col, blur: float, k: float, gain: float) -> Image.Image:
        """The wide glow on the BIG canvas: the core mask pasted at the margin, blurred, so
        nothing of it is clipped by the window edge (it used to cut straight through)."""
        S = self.scale
        bw, bh, off = self.w, self.h, self.ext
        m = Image.new("L", (bw, bh), 0)
        m.paste(mask, (off, off))
        # the haze is a very wide blur: doing it at half resolution and scaling back up is four
        # times less work and indistinguishable (measured 18.5 -> 12 ms a frame at 200 %)
        half = m.resize((max(1, bw // 2), max(1, bh // 2)), Image.BILINEAR)
        hz = half.filter(ImageFilter.GaussianBlur(blur * S / 2)).resize((bw, bh), Image.BILINEAR)
        hz = hz.point(lambda v: min(255, v * k) * gain * self.opacity)
        layer = Image.new("RGBA", (bw, bh), tuple(col) + (255,))
        layer.putalpha(hz)
        return layer

    def _frame(self, core: Image.Image, mask: Image.Image, col, blur, k, gain, ckey=None) -> Image.Image:
        """The window-sized frame: the core alone without the haze, else the haze layer with
        the core composited over it. `ckey` caches the layer for a static shape."""
        if not self.haze:
            return core
        layer = self._cache.get(ckey) if ckey else None
        if layer is None:
            layer = self._haze(mask, col, blur, k, gain)
            if ckey:
                self._cache[ckey] = layer
        big = layer.copy()
        big.alpha_composite(core, (self.ext, self.ext))
        return big

    def _base(self) -> Image.Image:
        """The resting stick. Static, so it is built once per configure() and cached."""
        if "idle" not in self._cache:
            mask = self._stick1()
            self._cache["idle"] = self._frame(self._glass(mask), mask, (245, 245, 250), 11, 2.2, 0.22)
        return self._cache["idle"]

    def _pulse(self, img, alpha_scale: float = 1.0) -> None:
        """Orange-to-yellow gradient sweeping along the stick, breathing in brightness."""
        stick = np.asarray(self._stick1(), dtype=np.float32) / 255
        n_h, n_w = stick.shape
        t = self.ctime
        xs = np.linspace(0, 1, n_w, dtype=np.float32)
        wave = 0.5 + 0.5 * np.sin(2 * np.pi * (xs * 1.5 - t * 0.8))
        base = self._live_color(self.state)  # the sweep shares the glass's evolving shade
        orange = np.array(base, np.float32)
        yellow = np.array([min(255, c * 0.55 + 255 * 0.45) for c in base], np.float32)
        row = orange[None, :] * (1 - wave[:, None]) + yellow[None, :] * wave[:, None]
        breathe = 0.65 + 0.35 * np.sin(2 * np.pi * t * 0.9)
        a = np.full((n_w, 1), int(190 * breathe * alpha_scale * self.opacity), np.float32)
        rgba = np.concatenate([row, a], axis=1)
        grad = np.broadcast_to(rgba[None, :, :], (n_h, n_w, 4)).copy()
        # inside the stick, a pixel in from its edge: the cached stick alpha eroded by a small blur
        # (redrawing the rounded rect at SS and reducing it cost a draw and a reduce every frame)
        inner = np.clip(stick * 1.6 - 0.6, 0, 1)
        grad[..., 3] *= inner
        img.alpha_composite(Image.fromarray(np.rint(grad).astype(np.uint8), "RGBA"))

    @staticmethod
    def _dissolve(idle: Image.Image, active: Image.Image, level: float) -> Image.Image:
        """Cross-fade idle -> active in PREMULTIPLIED alpha. Straight-alpha blending (what
        Image.blend does) drags the colour of transparent pixels into the mix and steps the
        alpha; here every layer of the active image - glow, haze, body, rim, pulse - fades
        together under this one factor."""
        if level <= 0.0:
            return idle
        if level >= 1.0:
            return active
        a = np.asarray(idle, dtype=np.float32)
        b = np.asarray(active, dtype=np.float32)
        prem = (a[..., :3] * a[..., 3:4] * (1 - level) + b[..., :3] * b[..., 3:4] * level) / 255.0
        al = a[..., 3:4] * (1 - level) + b[..., 3:4] * level
        rgb = np.divide(prem * 255.0, al, out=np.zeros_like(prem), where=al > 0)   # un-premultiply
        # rounded, not truncated: astype alone always rounds down, shaving up to one alpha level off
        # every soft pixel, so the last frames of a fade sat below the idle stick and stepped up onto it
        return Image.fromarray(np.rint(np.concatenate([np.clip(rgb, 0, 255), al], 2)).astype(np.uint8), "RGBA")

    def _render(self) -> Image.Image:
        """One renderer per look: idle is the resting glass, *every* active state is the lit
        stick, and `level` dissolves between the two. No renderer swap mid-transition, so
        nothing can jump."""
        idle = self._base()
        img = idle
        if self.level > 0.0:
            col = self._live_color(self.state)
            # with the bands relaxed lobes() is 0 everywhere, so the mask no longer depends on
            # `frame`; once level and the colour have settled the fill is bit-identical frame to
            # frame. That is the whole model load and everything past the first ~2 s of a take,
            # and _fill's per-pixel float32 work is ~17 ms a frame on a CPU already busy with
            # whisper - so keep one slot (core + mask + haze layer) and re-sweep only the pulse.
            key = (col, self.haze)
            slot = self._cache.get("fill")
            static = (self.level >= 1.0 and self.bands.max() == 0.0 and self.split == 0.0
                      and not self.tint_blending)  # transient shades must not retain a haze image each
            if static and slot is not None and slot[0] == key:
                core, mask = slot[1].copy(), slot[2]
            else:
                mask = self._mask(self._spectrum_mask(self.level))        # bands at 0 -> plain stick
                core = Image.new("RGBA", (self.cw, self.ch), (0, 0, 0, 0))
                self._fill(core, mask, col)
                if static:
                    self._cache["fill"] = (key, core.copy(), mask)
            if self.busymix > 0.02:
                self._pulse(core, self.busymix * self.pulse_gain)
            act = self._frame(core, mask, col, 12, 2.4, 0.45, ckey=("haze", key) if static else None)
            img = self._dissolve(idle, act, self.level)
        return img

    # --- API ----------------------------------------------------------------
    def post(self, state: str) -> None:
        self.q.put(state)

    def tick(self) -> None:
        while not self.q.empty():
            self.state = self.q.get()
        if self.state == "arming":
            self.bands[:] = 0            # a steady orange stick, never a pretend microphone waveform
            self.split = self.busymix = 0.0
        now = self.clock()
        dt = min(0.2, max(0.0, now - self.t_last))     # a dropped frame must not jump the eases
        self.t_last = now
        to = 0.0 if self.state == "idle" else 1.0
        if to != self.level_to:                        # new segment, from wherever we are now
            self.level_from, self.level_to = self.level, to
            self.level_t0, self.level_dur = now, self.ENTER if to else self.EXIT
        x = min(1.0, max(0.0, (now - self.level_t0) / self.level_dur))
        e = 1 - (1 - x) ** 3 if self.level_to else x * x * (3 - 2 * x)   # ease-out in, smoothstep out
        self.level = self.level_from + (self.level_to - self.level_from) * e
        self.frame += 1
        if self.state != "idle":
            # colour, pulse and breath advance only while active: during the exit they are frozen
            # and only `level` moves, so the fade cannot drift back towards the accent colour
            self.ctime += dt
            self.pulse_gain = 1.0 if self.state == "busy" else 0.6
            bm = 1.0 if self.state in ("busy", "loading") else 0.0
            tau = (0.25 if bm > self.busymix else 0.30) / 3      # ~95% there in 250 / 300 ms
            self.busymix += (bm - self.busymix) * (1 - np.exp(-dt / tau))
        elif self.level <= 0.0:
            self.busymix = 0.0                         # the take is over: forget its colour
            self.bands[:] = 0                          # and its shape
            self.tint = self.tint_key = None
        self._advance_color(now)
        if self.state in ("recording", "persistent"):
            self._analyse(self.get_samples())
            if self.bands.max() > 0.12:
                self.voice_t = now
        # the equaliser's split eases toward open while the voice is present (a short pause between
        # words holds it) and toward closed otherwise - timed, so it cannot pop
        speaking = (self.wave == "equaliser" and self.state in ("recording", "persistent")
                    and now - self.voice_t < SPLIT_HOLD_S)
        target = 1.0 if speaking else 0.0
        tau = (SPLIT_S if target > self.split else MERGE_S) / 3
        self.split += (target - self.split) * (1 - np.exp(-dt / tau))
        # settle the exponential's tails exactly: at 2 % a pill gap moves well under a pixel, and a
        # split that never quite reaches 0 kept the resting stick from ever being a cached still
        if target == 0.0 and self.split < 0.02:
            self.split = 0.0
        elif target == 1.0 and self.split > 0.98:
            self.split = 1.0
        if self.bands.max() > 0.01 and self.state not in ("recording", "persistent"):
            self._analyse(None)                        # keeps relaxing at the style's fall while it fades
            if self.bands.max() <= 0.01:
                self.bands[:] = 0                      # under a third of a pixel of bar: settle
                #   exactly rather than leave a residue that stops decaying (tick would no longer
                #   call _analyse), so the relaxed silhouette stops depending on `frame` at all
        if self.state == "idle" and self.level <= 0.0 and self.bands.max() <= 0.01 and self.busymix < 0.02 \
                and self.split == 0.0 and self.frame % 10:
            return  # idle look is static: no need to redraw every frame
        self.last = self._render()
        if self.hwnd:
            self._blit(self.last)
            user32.SetWindowPos(self.hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)

    def close(self) -> None:
        if self.hwnd:
            user32.DestroyWindow(self.hwnd)
