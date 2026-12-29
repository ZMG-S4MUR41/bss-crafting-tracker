"""Real keyboard input for the macro: SendInput with hardware scancodes, a focus guard and timer helpers.

Nothing here loads a Win32 function until it is first needed, so importing the module and building
objects is safe in tests. Every Win32 entry point (user32, winmm) can be passed in instead.
"""

import atexit
import ctypes
import functools
import time
import weakref
from contextlib import contextmanager
from ctypes import wintypes

from .contracts import KEYBOARD_KEYS, KEYS, MOUSE_KEYS, Controller, KeyBackend, RealClock, StopRequested

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_SCANCODE = 0x0008
KEYEVENTF_UNICODE = 0x0004

# Scancode set 1. Roblox reads hardware scancodes and ignores many virtual-key events.
SCANCODES = {
    "w": 0x11, "a": 0x1E, "s": 0x1F, "d": 0x20,
    "comma": 0x33, "period": 0x34, "pageup": 0x49, "pagedown": 0x51, "i": 0x17, "o": 0x18,
    "space": 0x39, "e": 0x12, "r": 0x13, "esc": 0x01, "enter": 0x1C, "shift": 0x2A, "tab": 0x0F,
    "1": 0x02, "2": 0x03, "3": 0x04, "4": 0x05, "5": 0x06, "6": 0x07, "7": 0x08,
}
EXTENDED = frozenset(("pageup", "pagedown"))

_missing = [k for k in KEYBOARD_KEYS if k not in SCANCODES]
assert not _missing, f"keys without a scancode: {_missing}"


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    """One SendInput event: 40 bytes on 64-bit Python, 28 on 32-bit."""
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


def key_input(key, up=False):
    """The INPUT struct for pressing or releasing one named key by scancode (or the left mouse button)."""
    if key in MOUSE_KEYS:
        inp = INPUT(type=INPUT_MOUSE)
        inp.mi = MOUSEINPUT(dx=0, dy=0, mouseData=0, dwFlags=MOUSEEVENTF_LEFTUP if up else MOUSEEVENTF_LEFTDOWN,
                            time=0, dwExtraInfo=0)
        return inp
    flags = KEYEVENTF_SCANCODE
    if up:
        flags |= KEYEVENTF_KEYUP
    if key in EXTENDED:
        flags |= KEYEVENTF_EXTENDEDKEY
    inp = INPUT(type=INPUT_KEYBOARD)
    inp.ki = KEYBDINPUT(wVk=0, wScan=SCANCODES[key], dwFlags=flags, time=0, dwExtraInfo=0)
    return inp


def type_text(text, user32=None, sleep=time.sleep):
    """Digits as characters for the text field that has the keyboard, not as keys. "\b": the Backspace key."""
    if not text or not set(text) <= set("0123456789\b"):
        raise ValueError("only digits are typed")
    user32 = user32 or _load_user32()
    for char in text:
        code, how = (0x0E, KEYEVENTF_SCANCODE) if char == "\b" else (ord(char), KEYEVENTF_UNICODE)
        for up in (0, KEYEVENTF_KEYUP):
            inp = INPUT(type=INPUT_KEYBOARD)
            inp.ki = KEYBDINPUT(wVk=0, wScan=code, dwFlags=how | up, time=0, dwExtraInfo=0)
            if not user32.SendInput(1, (INPUT * 1)(inp), ctypes.sizeof(INPUT)):
                raise OSError("SendInput took no character")
            sleep(0.03)


def _load_user32():
    """A private user32 handle (argtypes set here don't touch ctypes.windll.user32)."""
    u = ctypes.WinDLL("user32", use_last_error=True)
    u.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
    u.SendInput.restype = wintypes.UINT
    u.GetForegroundWindow.argtypes = []
    u.GetForegroundWindow.restype = ctypes.c_void_p
    u.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    u.FindWindowW.restype = ctypes.c_void_p
    return u


def find_game(user32):
    """The game's window, or None. Roblox's message boxes are called "Roblox" too, and one of them on top of the game
    was taken for it (2026-12-23): so by the kind of window first."""
    return user32.FindWindowW("WINDOWSCLIENT", "Roblox") or user32.FindWindowW(None, "Roblox")


def _load_winmm():
    try:
        return ctypes.WinDLL("winmm")
    except (OSError, AttributeError):
        return None


def _release_at_exit(ref):
    backend = ref()
    if backend is not None:
        try:
            backend.release_all()
        except Exception:
            pass


class SendInputBackend(KeyBackend):
    """Presses keys with user32.SendInput. Does nothing until arm() is called."""

    def __init__(self, user32=None):
        self._user32 = user32
        self.armed = False
        self.held = set()
        self._exit_hook = functools.partial(_release_at_exit, weakref.ref(self))
        atexit.register(self._exit_hook)

    @property
    def user32(self):
        if self._user32 is None:
            self._user32 = _load_user32()
        return self._user32

    def arm(self):
        self.armed = True

    def disarm(self):
        """Let go of everything held, then refuse further input."""
        try:
            self.release_all()
        finally:
            self.armed = False

    def close(self):
        self.disarm()
        atexit.unregister(self._exit_hook)

    def _send(self, key, up):
        if key not in SCANCODES and key not in MOUSE_KEYS:
            raise ValueError(f"unknown key {key!r}")
        events = (INPUT * 1)(key_input(key, up))
        sent = self.user32.SendInput(1, events, ctypes.sizeof(INPUT))
        if not sent:
            err = ctypes.get_last_error()
            raise OSError(f"SendInput sent 0 events for {key!r} {'up' if up else 'down'} (error {err})")

    def _check_armed(self):
        if not self.armed:
            raise RuntimeError("SendInputBackend is not armed")

    def key_down(self, key):
        self._check_armed()
        self._send(key, up=False)
        self.held.add(key)

    def key_up(self, key):
        if not self.armed and key not in self.held:
            return  # nothing to let go of (disarm already released everything)
        self._check_armed()
        self._send(key, up=True)
        self.held.discard(key)

    def release_all(self):
        """Key-up for every key pressed here and not yet released; tries them all, then re-raises."""
        first = None
        for k in sorted(self.held):
            try:
                self._send(k, up=True)
                self.held.discard(k)
            except Exception as e:
                first = first or e
        if first is not None:
            raise first


class FocusLost(StopRequested):
    """The game window stopped being in front; held keys were released."""


class FocusGuard(KeyBackend):
    """Wraps a backend and refuses to press keys unless window_ok() says the game is in front."""

    def __init__(self, inner, window_ok):
        self.inner = inner
        self.window_ok = window_ok
        self.held = set()

    def check(self):
        """Raise FocusLost (after releasing held keys) if the game window isn't in front."""
        if not self.window_ok():
            try:
                self.release_all()
            except OSError:  # Windows takes no key-ups on a lock screen: the inner backend keeps them to try again
                pass
            raise FocusLost("game window is not in front")

    def key_down(self, key):
        self.check()
        self.inner.key_down(key)
        self.held.add(key)

    def key_up(self, key):
        self.inner.key_up(key)
        self.held.discard(key)

    def release_all(self):
        first = None
        for k in sorted(self.held):
            try:
                self.inner.key_up(k)
            except Exception as e:
                first = first or e
            self.held.discard(k)
        if first is not None:
            raise first

    def release_left(self):
        """Once more for the keys that Windows took no key-up for. Whether there were any; OSError: it still doesn't."""
        left = bool(self.inner.held)
        self.inner.release_all()
        return left


def roblox_window_ok(hwnd_provider=None, user32=None):
    """A window_ok callable: True when the Roblox window is the foreground window."""
    state = {"u": user32}

    def u32():
        if state["u"] is None:
            state["u"] = _load_user32()
        return state["u"]

    def find_roblox():
        return find_game(u32())

    provider = hwnd_provider or find_roblox

    def window_ok():
        hwnd = provider()
        if not hwnd:
            return False
        front = u32().GetForegroundWindow()
        return bool(front) and int(front) == int(hwnd)

    return window_ok


@contextmanager
def high_resolution_timer(winmm=None):
    """Ask Windows for 1 ms timer resolution while inside the block; no-op if winmm isn't there."""
    mm = winmm if winmm is not None else _load_winmm()
    started = False
    if mm is not None:
        try:
            started = not mm.timeBeginPeriod(1)  # 0 = TIMERR_NOERROR
        except (OSError, AttributeError):
            started = False
    try:
        yield
    finally:
        if started:
            try:
                mm.timeEndPeriod(1)
            except (OSError, AttributeError):
                pass


@contextmanager
def stay_awake(kernel32=None):
    """While inside the block Windows neither goes to sleep nor turns the screen off by itself: on a lock screen the
    game takes no keys. To be entered and left on the same thread; it is over with the program at the latest."""
    def ask(flags):
        try:
            k = kernel32 if kernel32 is not None else ctypes.windll.kernel32
            k.SetThreadExecutionState(ctypes.c_uint(0x80000000 | flags))  # ES_CONTINUOUS
        except (OSError, AttributeError):  # not on Windows
            pass
    ask(0x1 | 0x2)  # ES_SYSTEM_REQUIRED, ES_DISPLAY_REQUIRED
    try:
        yield
    finally:
        ask(0)


def make_controller(stop=None, window_ok=None, armed=False, user32=None):
    """Controller(FocusGuard(SendInputBackend()), RealClock(), stop). Sends nothing while building."""
    sender = SendInputBackend(user32=user32)
    if armed:
        sender.arm()
    guard = FocusGuard(sender, window_ok or roblox_window_ok(user32=user32))
    return Controller(guard, RealClock(), stop)
