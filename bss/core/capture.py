"""Screen capture, the Roblox window, mouse input and a small PNG writer (Win32 through ctypes).
"""

import ctypes
import struct
import time
import zlib
from ctypes import wintypes
from pathlib import Path

from bss.core.input import find_game


def write_png(path, width, height, bgra):
    """Save 32-bit BGRA pixels as an RGB PNG using only the standard library."""
    rgb = bytearray(width * height * 3)
    rgb[0::3], rgb[1::3], rgb[2::3] = bgra[2::4], bgra[1::4], bgra[0::4]
    stride = width * 3
    raw = b"".join(b"\x00" + rgb[r * stride:(r + 1) * stride] for r in range(height))

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    Path(path).write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
                           + chunk(b"IDAT", zlib.compress(bytes(raw), 3)) + chunk(b"IEND", b""))


class _BIH(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", ctypes.c_long), ("biHeight", ctypes.c_long),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", ctypes.c_long),
                ("biYPelsPerMeter", ctypes.c_long), ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


class _MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD)]


class ScreenDriver:
    """Screenshots and mouse-wheel scrolling for the whole-inventory scan.

    Create it on the worker thread: it makes that thread DPI-aware, so screenshots are full
    resolution on scaled displays without changing how the tracker window itself is drawn.
    """

    def __init__(self):
        self.u = u = ctypes.windll.user32
        self.g = g = ctypes.windll.gdi32
        try:
            u.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
            u.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
            u.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))  # per-monitor aware v2
        except AttributeError:
            pass
        for name in ("GetDC", "CreateCompatibleDC", "CreateCompatibleBitmap", "SelectObject", "MonitorFromPoint"):
            fn = getattr(u, name, None) or getattr(g, name)
            fn.restype = ctypes.c_void_p
        u.GetDC.argtypes = [ctypes.c_void_p]
        u.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        g.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
        g.CreateCompatibleBitmap.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
        g.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        g.BitBlt.argtypes = [ctypes.c_void_p] + [ctypes.c_int] * 4 + [ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
                                                                         wintypes.DWORD]
        g.GetDIBits.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT, wintypes.UINT, ctypes.c_void_p,
                                ctypes.c_void_p, wintypes.UINT]
        g.DeleteObject.argtypes = [ctypes.c_void_p]
        g.DeleteDC.argtypes = [ctypes.c_void_p]
        u.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
        u.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        u.mouse_event.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.c_size_t]

    def cursor(self):
        p = wintypes.POINT()
        self.u.GetCursorPos(ctypes.byref(p))
        return p.x, p.y

    def monitor(self, x, y):
        """(left, top, width, height) of the monitor under a point."""
        info = _MONITORINFO()
        info.cbSize = ctypes.sizeof(info)
        self.u.GetMonitorInfoW(self.u.MonitorFromPoint(wintypes.POINT(x, y), 2), ctypes.byref(info))
        r = info.rcMonitor
        return r.left, r.top, r.right - r.left, r.bottom - r.top

    def grab(self, left, top, width, height):
        """Raw BGRA pixels of a screen rectangle."""
        screen = self.u.GetDC(None)
        mem = self.g.CreateCompatibleDC(screen)
        bmp = self.g.CreateCompatibleBitmap(screen, width, height)
        old = self.g.SelectObject(mem, bmp)
        try:  # whatever goes wrong, nothing stays behind: Windows gives a program 10,000 of these, and a run lasts days
            self.g.BitBlt(mem, 0, 0, width, height, screen, left, top, 0x00CC0020 | 0x40000000)  # SRCCOPY | CAPTUREBLT
            info = _BIH(ctypes.sizeof(_BIH), width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
            buf = ctypes.create_string_buffer(width * height * 4)
            self.g.GetDIBits(mem, bmp, 0, height, buf, ctypes.byref(info), 0)
            return buf.raw
        finally:
            self.g.SelectObject(mem, old)
            self.g.DeleteObject(bmp)
            self.g.DeleteDC(mem)
            self.u.ReleaseDC(None, screen)

    def game_window(self):
        """(hwnd, left, top, width, height) of the Roblox window's inside, or None if it isn't open."""
        u = self.u
        u.FindWindowW.restype = ctypes.c_void_p
        u.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
        hwnd = find_game(u)
        if not hwnd or u.IsIconic(ctypes.c_void_p(hwnd)):
            return None
        rect, origin = wintypes.RECT(), wintypes.POINT(0, 0)
        u.GetClientRect(ctypes.c_void_p(hwnd), ctypes.byref(rect))
        u.ClientToScreen(ctypes.c_void_p(hwnd), ctypes.byref(origin))
        if rect.right < 200 or rect.bottom < 200:
            return None
        return hwnd, origin.x, origin.y, rect.right, rect.bottom

    def minimized(self):
        """The game window's hwnd when it is open but minimised (game_window is None then too), else None."""
        u = self.u
        u.FindWindowW.restype = ctypes.c_void_p
        u.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
        hwnd = find_game(u)
        return hwnd if hwnd and u.IsIconic(ctypes.c_void_p(hwnd)) else None

    def unminimize(self):
        """Bring a minimised game window back up; does nothing when it isn't minimised or isn't open."""
        hwnd = self.minimized()
        if hwnd:
            self.u.ShowWindow(ctypes.c_void_p(hwnd), 9)  # SW_RESTORE: as large as it was
            time.sleep(1.0)  # the game draws nothing for a moment

    def game_hangs(self):
        """Whether the game is open and hasn't answered Windows for 5 seconds. A picture of it would take until it does."""
        gw = self.game_window()
        return bool(gw and self.u.IsHungAppWindow(ctypes.c_void_p(gw[0])))

    def grab_window(self, hwnd, width, height):
        """Raw BGRA pixels of a window's inside via PrintWindow: works while other windows cover it."""
        u, g = self.u, self.g
        u.PrintWindow.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
        screen = u.GetDC(None)
        mem = g.CreateCompatibleDC(screen)
        bmp = g.CreateCompatibleBitmap(screen, width, height)
        old = g.SelectObject(mem, bmp)
        try:
            if not u.PrintWindow(ctypes.c_void_p(hwnd), mem, 1 | 2):  # PW_CLIENTONLY | PW_RENDERFULLCONTENT
                return None
            info = _BIH(ctypes.sizeof(_BIH), width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
            buf = ctypes.create_string_buffer(width * height * 4)
            g.GetDIBits(mem, bmp, 0, height, buf, ctypes.byref(info), 0)
            return buf.raw
        finally:
            g.SelectObject(mem, old)
            g.DeleteObject(bmp)
            g.DeleteDC(mem)
            u.ReleaseDC(None, screen)

    def game_frame(self):
        """The Roblox window's inside as a Frame, or None when the game isn't open (read-only)."""
        from bss.core.contracts import Frame
        gw = self.game_window()
        if gw is None:
            return None
        hwnd, _, _, w, h = gw
        raw = self.grab_window(hwnd, w, h)
        return Frame(w, h, raw) if raw else None

    def focus(self, hwnd):
        try:
            self.u.SetForegroundWindow(ctypes.c_void_p(hwnd))
        except OSError:
            pass
        time.sleep(0.25)

    def move(self, x, y):
        self.u.SetCursorPos(int(x), int(y))
        self.u.mouse_event(0x0001, 1, 0, 0, 0)  # nudge so the game notices the pointer
        self.u.mouse_event(0x0001, 0xFFFFFFFF, 0, 0, 0)
        time.sleep(0.08)

    def click(self, x, y):
        self.move(x, y)
        self.u.mouse_event(0x0002, 0, 0, 0, 0)  # left button down
        time.sleep(0.06)
        self.u.mouse_event(0x0004, 0, 0, 0, 0)  # left button up
        time.sleep(0.1)

    def drag(self, x1, y1, x2, y2, steps=12):
        """Press at the first point, move to the second in small steps, let go. Always lets go."""
        self.move(x1, y1)
        self.u.mouse_event(0x0002, 0, 0, 0, 0)
        try:
            time.sleep(0.12)
            for i in range(1, steps + 1):
                self.u.SetCursorPos(int(x1 + (x2 - x1) * i / steps), int(y1 + (y2 - y1) * i / steps))
                self.u.mouse_event(0x0001, 1, 0, 0, 0)
                self.u.mouse_event(0x0001, 0xFFFFFFFF, 0, 0, 0)
                time.sleep(0.02)
            time.sleep(0.12)
        finally:
            self.u.mouse_event(0x0004, 0, 0, 0, 0)
        time.sleep(0.1)

    def wheel(self, x, y, notches):
        """Scroll at (x, y): positive notches scroll up, negative scroll down."""
        self.u.SetCursorPos(x, y)
        self.u.mouse_event(0x0001, 1, 0, 0, 0)  # nudge so the game notices the pointer is over the list
        self.u.mouse_event(0x0001, 0xFFFFFFFF, 0, 0, 0)
        time.sleep(0.05)
        delta = 120 if notches > 0 else -120
        for _ in range(abs(notches)):
            self.u.mouse_event(0x0800, 0, 0, delta & 0xFFFFFFFF, 0)
            time.sleep(0.04)


def changed_fraction(a, b, width, height, step=4):
    """Share of sampled pixels that clearly changed between two BGRA grabs of the same size."""
    if a is None or b is None or len(a) != len(b):
        return 1.0
    changed = total = 0
    for y in range(0, height, step):
        row = y * width * 4
        for x in range(0, width, step):
            i = row + x * 4
            total += 1
            if abs(a[i] - b[i]) + abs(a[i + 1] - b[i + 1]) + abs(a[i + 2] - b[i + 2]) > 60:
                changed += 1
    return changed / max(1, total)
