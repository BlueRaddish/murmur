"""Run: python tests/test_plugins_ui.py [--screenshots DIR | --screen-screenshots DIR].
No provider or microphone.

Exercises real Tk controls against a controlled host, off-screen without desktop focus.
Keyboard binding commands receive Tk event fields directly; no system keys are injected.
"""
import ctypes
from ctypes import wintypes
import re
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import tkinter as tk
import plugins
import window as W


class Host:
    def __init__(self):
        self.status = dict(state="off", message="Enable RaddishHub input to connect.", active=False,
                           available=True, connected=False, credential=False, installing=False,
                           mode="realtime", pending_command=False, command_recording=False)
        self.calls = []
        self.cfg = None

    def connect(self):
        self.calls.append("connect")
        self.status.update(state="connecting", message="Connecting to RaddishHub")

    def toggle(self):
        self.calls.append("toggle")
        if self.status["active"]:
            self.stop()
        else:
            self.status.update(state="connecting", message="Starting Hub voice", active=True)

    def stop(self):
        self.calls.append("stop")
        self.status.update(state="off", message="Hub voice is off", active=False)

    def sync_config(self):
        self.calls.append("sync")
        if not self.cfg["voice_enabled"]:
            self.stop()

    def open_settings(self):
        self.calls.append("open")

    def start_command(self):
        self.calls.append("command")
        self.status["command_recording"] = not self.status["command_recording"]

    def retry_command(self):
        self.calls.append("retry")
        self.status["pending_command"] = False


def pump(root):
    for _ in range(8):
        root.update()
        time.sleep(0.01)


def key(widget, sequence):
    """Run the actual Tk binding through its Tcl command without foregrounding the window."""
    script = widget.bind(sequence)
    assert script, sequence
    command = re.search(r'\[([^ ]+)', script).group(1)
    fields = ("1", "??", "0", "0", "13", "0", "0", "0", "0", "0", "\r", "0",
              "Return", "65293", str(widget), "2", "0", "0", "0")
    widget.tk.call(command, *fields)


def labels(widget):
    result = [str(widget.cget("text"))] if isinstance(widget, tk.Label) else []
    for child in widget.winfo_children():
        result.extend(labels(child))
    return result


def screenshot(widget, target):
    """Capture only this QA window; the screen mode checks its unobscured client region."""
    if screen_capture and "conversation" not in target.name:
        return
    from PIL import Image
    user, gdi = ctypes.windll.user32, ctypes.windll.gdi32
    user.GetAncestor.argtypes, user.GetAncestor.restype = [wintypes.HWND, wintypes.UINT], wintypes.HWND
    user.GetWindowDC.argtypes, user.GetWindowDC.restype = [wintypes.HWND], wintypes.HDC
    user.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user.GetDC.argtypes, user.GetDC.restype = [wintypes.HWND], wintypes.HDC
    user.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
    user.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
    user.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                  ctypes.c_int, ctypes.c_int, wintypes.UINT]
    user.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    gdi.CreateCompatibleDC.argtypes, gdi.CreateCompatibleDC.restype = [wintypes.HDC], wintypes.HDC
    gdi.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    gdi.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    gdi.SelectObject.argtypes, gdi.SelectObject.restype = [wintypes.HDC, wintypes.HANDLE], wintypes.HANDLE
    gdi.DeleteObject.argtypes = [wintypes.HANDLE]
    gdi.DeleteDC.argtypes = [wintypes.HDC]
    gdi.BitBlt.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                          wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.DWORD]
    hwnd = user.GetAncestor(widget.winfo_id(), 2)
    rect = wintypes.RECT()
    assert user.GetWindowRect(hwnd, ctypes.byref(rect))
    width, height = rect.right - rect.left, rect.bottom - rect.top
    # Tk omits some canvas/ttk painting outside the monitor. Render a disabled window
    # behind every other HWND, without activation, then restore its off-screen position.
    foreground = user.GetForegroundWindow()
    user.SetWindowPos(hwnd, -1 if screen_capture else 1, 40, 40, width, height, 0x10 | 0x40)
    pump(root)
    if screen_capture:
        client, origin = wintypes.RECT(), wintypes.POINT()
        assert user.GetClientRect(hwnd, ctypes.byref(client))
        assert user.ClientToScreen(hwnd, ctypes.byref(origin))
        width, height = client.right, client.bottom
        # Exclude DWM's rounded corner pixels, which may expose the window beneath.
        origin.x += 12
        origin.y += 12
        width -= 24
        height -= 24
        assert 0 <= origin.x and 0 <= origin.y and origin.x + width <= user.GetSystemMetrics(0)
        assert origin.y + height <= user.GetSystemMetrics(1)
        # Refuse a screen capture if another visible HWND lies above any part of the
        # opaque app client rectangle. No title, contents or pixels of another app are read.
        overlaps, reached = [], []
        callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        @callback_type
        def inspect(other, _):
            if other == hwnd:
                reached.append(True)
                return False
            bounds = wintypes.RECT()
            if user.IsWindowVisible(other) and not user.IsIconic(other) and user.GetWindowRect(other, ctypes.byref(bounds)):
                if (bounds.left < origin.x + width and bounds.right > origin.x and
                        bounds.top < origin.y + height and bounds.bottom > origin.y):
                    overlaps.append(other)
            return True

        user.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
        user.EnumWindows(inspect, 0)
        assert reached and not overlaps, "QA window is obscured; refuse other-app pixels"
        ctypes.windll.dwmapi.DwmFlush()
    dc = user.GetDC(None) if screen_capture else user.GetWindowDC(hwnd)
    mem = gdi.CreateCompatibleDC(dc)
    bitmap = gdi.CreateCompatibleBitmap(dc, width, height)
    old = gdi.SelectObject(mem, bitmap)
    try:
        if screen_capture:
            assert gdi.BitBlt(mem, 0, 0, width, height, dc, origin.x, origin.y, 0x00CC0020), "Client capture failed"
        else:
            assert user.PrintWindow(hwnd, mem, 0), "PrintWindow failed"

        class Header(ctypes.Structure):
            _fields_ = [("size", wintypes.DWORD), ("width", ctypes.c_long), ("height", ctypes.c_long),
                        ("planes", wintypes.WORD), ("bits", wintypes.WORD), ("compression", wintypes.DWORD),
                        ("image_size", wintypes.DWORD), ("x", ctypes.c_long), ("y", ctypes.c_long),
                        ("colors", wintypes.DWORD), ("important", wintypes.DWORD)]

        info = Header(ctypes.sizeof(Header), width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
        buffer = ctypes.create_string_buffer(width * height * 4)
        gdi.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
                                 ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
        gdi.SelectObject(mem, old)
        assert gdi.GetDIBits(mem, bitmap, 0, height, buffer, ctypes.byref(info), 0) == height
        im = Image.frombuffer("RGB", (width, height), buffer, "raw", "BGRX", 0, 1)
        assert im.getextrema() != ((0, 0), (0, 0), (0, 0)), "Blank window render"
        assert user.GetForegroundWindow() == foreground, "QA window changed desktop focus"
        im.save(target.with_name(f"screen-selector-{target.stem.rsplit('-', 1)[-1]}.png") if screen_capture else target)
    finally:
        gdi.SelectObject(mem, old)
        gdi.DeleteObject(bitmap)
        gdi.DeleteDC(mem)
        user.ReleaseDC(None if screen_capture else hwnd, dc)
        user.SetWindowPos(hwnd, -2 if screen_capture else 1, rect.left, rect.top,
                          rect.right - rect.left, rect.bottom - rect.top, 0x10)
        user.SetWindowPos(hwnd, 1, rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top, 0x10)


root = tk.Tk()
root.withdraw()
screen_capture = len(sys.argv) == 3 and sys.argv[1] == "--screen-screenshots"
captures = Path(sys.argv[2]) if len(sys.argv) == 3 and sys.argv[1] in ("--screenshots", "--screen-screenshots") else None
if captures:
    captures.mkdir(parents=True, exist_ok=True)

for theme in ("light", "dark"):
    cfg = dict(plugins.DEFAULTS, retention_days=7, color="#1f9a3a", color_busy="#11782a",
               opacity=0.85, haze=True, model="small.en", language=None, mic=None, trigger_vk=0xB3)
    host, saves = Host(), []
    host.cfg = cfg
    history = W.History(Path(tempfile.mkdtemp()) / "history.jsonl", 7)
    win = W.AppWindow(root, history, cfg, lambda c: saves.append(dict(c)), theme=theme, plugins=host)
    win.prebuild()
    win.win.geometry("780x560+20000+20000")
    win.win.attributes("-disabled", True)
    win.win.deiconify()
    win.motion = False
    win.go("plugins")
    pump(root)
    assert list(win.nav) == ["history", "promptify", "plugins", "devices", "settings"]
    key(win.win, "<Control-Key-5>")
    assert win.view == "devices"
    key(win.win, "<Control-Key-3>")
    assert win.view == "settings"
    key(win.win, "<Control-Key-4>")
    assert win.view == "plugins"
    assert not win.b_voice.on and win.b_voice_settings.on
    assert not win.b_voice_command.on
    copy = "\n".join(labels(win.views["plugins"]))
    assert "RaddishHub input" in copy and "Local command capture" in copy
    assert not hasattr(win, "e_voice_key") and not hasattr(win, "r_voice_model")
    key(win.ctl["voice_enabled"], "<space>")
    assert cfg["voice_enabled"] and saves[-1]["voice_enabled"] and win.b_voice.on
    key(win.b_voice_connect.f, "<Return>")
    assert host.calls[-1] == "connect" and not win.b_voice_connect.on
    host.status.update(state="off", connected=True, message="Connected to Hub")
    win._voice_refresh()
    assert win.b_voice_command.on
    key(win.b_voice_settings.f, "<Return>")
    assert host.calls[-1] == "open"
    if captures:
        screenshot(win.win, captures / f"plugins-ready-{theme}.png")
    # Starting provides cancellation immediately, without waiting for connecting.
    key(win.b_voice.f, "<space>")
    assert host.status["active"] and win.b_voice.on and win.b_voice.f.cget("text") == "Stop Hub voice"
    key(win.b_voice.f, "<Return>")
    assert not host.status["active"]
    host.status.update(state="listening", active=True, mode="local", message="Local commands ready")
    win._voice_refresh()
    key(win.b_voice_command.f, "<Return>")
    assert host.status["command_recording"] and win.b_voice_command.f.cget("text") == "Send command"
    key(win.b_voice_command.f, "<Return>")
    assert not host.status["command_recording"]
    host.status.update(pending_command=True, state="error", message="Connection interrupted. Command saved for retry.")
    win._voice_refresh()
    assert win.r_voice_retry.shown and win.b_voice_retry.on
    key(win.b_voice_retry.f, "<Return>")
    win._voice_refresh()
    assert host.calls[-1] == "retry" and not win.r_voice_retry.shown
    before = cfg["voice_autostart"]
    key(win.ctl["voice_autostart"], "<Return>")
    assert cfg["voice_autostart"] != before and saves[-1]["voice_autostart"] == cfg["voice_autostart"]
    if captures:
        win.win.geometry("600x440+20000+20000")
        pump(root)
        screenshot(win.win, captures / f"plugins-conversation-{theme}.png")
    win.hide()
    assert host.status["active"], "Closing the panel stopped Hub voice"
    win.win.deiconify()
    pump(root)
    key(win.ctl["voice_enabled"], "<space>")
    assert not cfg["voice_enabled"] and not host.status["active"]
    win._cancel_all()
    win.win.destroy()
root.destroy()
print("Murmur Hub input panel light/dark, keyboard, cancellation and retry checks passed")
