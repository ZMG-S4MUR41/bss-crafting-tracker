"""Stops or pauses a run of the macro from outside, however it was started: the tracker's buttons and keys, or the
run's own keys.

As long as a run is on, a Windows event with a name exists. Setting it (stop_run) is the stop: a small thread in the
run waits for it, and the Controller then lets go of every key within about 10 ms. The event goes away with the last
program that has it open, so a stop is never left over for the next run. The tracker opens it before it starts its run
and keeps it until that has ended: a stop that comes while the run is still loading waits for it there.

A second event beside it stands for the pause: set, the run is to be paused; not set, it goes on (pausing.py). A third
one, for as long as the run is on, says that the player wants this pause: it doesn't end by itself then. The Discord bot
(bot.py) and the tracker have one each as well, to be asked from outside in the same way. And one, set, asks the run to go
to another server (hop.py).
"""

import ctypes
import functools
import os
import subprocess
import threading
import time
import types

from bss.core.contracts import KEYS
from bss.core.hotkey import HotKey, cue
from bss.core.input import INPUT, _load_user32, key_input
from bss.macro.pausing import Pause

NAME = "Local\\bss_macro_stop"
# In the environment of a run that the tracker started: the tracker's process id. The tracker has the stop key then
BY_TRACKER = "BSS_MACRO_BY_TRACKER"
NOTICE_S = 2   # by then a run has let go of its keys, or it hangs
END_S = 15     # to finish what a run does at its end: the last message to Discord may take 8 s, reading a picture 5
LAST_S = 20    # after this the tracker ends the process itself
RETRY_S = 10


@functools.cache
def _kernel32():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateEventW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_wchar_p]
    k.OpenEventW.argtypes = [ctypes.c_uint, ctypes.c_int, ctypes.c_wchar_p]
    k.OpenProcess.argtypes = [ctypes.c_uint, ctypes.c_int, ctypes.c_uint]
    k.CreateEventW.restype = k.OpenEventW.restype = k.OpenProcess.restype = ctypes.c_void_p
    k.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    k.SetEvent.argtypes = k.ResetEvent.argtypes = k.CloseHandle.argtypes = [ctypes.c_void_p]
    return k


class Signal:
    """The event, open. there_before: somebody had it open already, so a run is on."""

    def __init__(self, name=None):
        self.handle = _kernel32().CreateEventW(None, True, False, name or NAME)
        if not self.handle:
            raise OSError(f"no stop signal: error {ctypes.get_last_error()}")
        self.there_before = ctypes.get_last_error() == 183  # ERROR_ALREADY_EXISTS
        self._lock = threading.Lock()

    def ask(self):
        with self._lock:
            if self.handle:
                _kernel32().SetEvent(self.handle)

    def clear(self):
        with self._lock:
            if self.handle:
                _kernel32().ResetEvent(self.handle)

    def wait(self, seconds):
        return _kernel32().WaitForSingleObject(self.handle, int(seconds * 1000)) == 0

    def close(self):
        with self._lock:
            handle, self.handle = self.handle, None
        if handle:
            _kernel32().CloseHandle(handle)


def _open(name=None):
    # May set it, and may look at it
    return _kernel32().OpenEventW(0x0002 | 0x00100000, False, name or NAME) if os.name == "nt" else None


def pause_name():
    return NAME + "_pause"


def hold_name():
    """Set: the pause is the player's own, even if another window in front of the game began it."""
    return NAME + "_hold"


def bot_name():
    """There as long as the Discord bot runs; set, it ends."""
    return NAME + "_bot"


def hop_name():
    """There as long as a run is on; set, the player wants it to go to another server (hop.py)."""
    return NAME + "_hop"


def tracker_name():
    """There while a tracker is open that listens for it; set, it starts the macro as its start key does."""
    return NAME + "_tracker"


def pause_signal():
    """The pause's event, open. Whoever starts a run opens it beside the Signal, and as long."""
    return Signal(pause_name())


def run_is_on(name=None):
    """Whether a run is on, in this program or another."""
    handle = _open(name)
    if handle:
        _kernel32().CloseHandle(handle)
    return bool(handle)


def stop_run(name=None):
    """Ask the run that is on to stop. False: there is none."""
    handle = _open(name)
    if not handle:
        return False
    _kernel32().SetEvent(handle)
    _kernel32().CloseHandle(handle)
    return True


def is_paused():
    """Whether the run that is on is paused, or is going to be as soon as it has loaded."""
    return is_set(pause_name())


def is_set(name=None):
    """Whether somebody has the event and it is set."""
    handle = _open(name)
    if not handle:
        return False
    try:
        return _kernel32().WaitForSingleObject(handle, 0) == 0
    finally:
        _kernel32().CloseHandle(handle)


def set_pause(on):
    """Pause the run that is on, for as long as the player likes, or let it go on. Returns "pause", "go on", "already",
    or None: there is no run, or it is stopping."""
    ending, pause, hold = handles = _open(), _open(pause_name()), _open(hold_name())
    k = _kernel32() if os.name == "nt" else None
    try:
        if not ending or not pause or k.WaitForSingleObject(ending, 0) == 0:
            return None
        if hold:  # first: see Pause._by_itself
            (k.SetEvent if on else k.ResetEvent)(hold)
        if (k.WaitForSingleObject(pause, 0) == 0) == on:
            return "already"
        (k.SetEvent if on else k.ResetEvent)(pause)
        return "pause" if on else "go on"
    finally:
        for handle in filter(None, handles):
            k.CloseHandle(handle)


def ask_hop():
    """Tell the run that is on to go to another server. True; False: it was told already; None: there is no run, or it
    is stopping."""
    if not run_is_on(hop_name()) or not run_is_on() or is_set():
        return None
    return False if is_set(hop_name()) else stop_run(hop_name()) or None


def toggle_pause():
    """Pause the run that is on, or let it go on. Returns as set_pause."""
    now = set_pause(not is_paused())
    return None if now == "already" else now  # it changed in this very moment


def let_go(user32=None):
    """Key-ups for everything the macro can hold. A process that was ended leaves them down in the game. Returns whether
    Windows took them all: it may not while the lock screen, or a program run as administrator, is in front."""
    user32 = user32 or _load_user32()
    return all([user32.SendInput(1, (INPUT * 1)(key_input(key, up=True)), ctypes.sizeof(INPUT)) for key in KEYS])


def see_it_end(process, seconds=LAST_S):
    """Wait for a run that was asked to stop. One that doesn't end by itself is ended. Returns whether it did."""
    try:
        process.wait(seconds)
        return True
    except subprocess.TimeoutExpired:
        process.kill()
        try:
            process.wait(5)
        except subprocess.TimeoutExpired:
            pass
        let_go()
        return False


class StopFlag(threading.Event):
    """A run's stop event that remembers whether the run has looked at it since it was set. pause: a pausing.Pause."""

    pause = hop = None

    def __init__(self):
        super().__init__()
        self.runner, self.noticed = threading.get_ident(), False

    def _look(self, there):
        if there and threading.get_ident() == self.runner:
            self.noticed = True
        return there

    def is_set(self):
        return self._look(super().is_set())

    def wait(self, timeout=None):
        return self._look(super().wait(timeout))


def _tracker():
    """The tracker that started this run, to notice when it is gone without a goodbye; None: started by hand; 0: it was
    gone before this program had loaded. By its own number: with a venv, the parent process is only Python's launcher."""
    pid = os.environ.get(BY_TRACKER)
    if not pid:
        return None
    return _kernel32().OpenProcess(0x00100000, False, int(pid)) or (0 if ctypes.get_last_error() == 87 else None)


class Ear:
    """Listens for the stop signal as long as a run is on (with ...), and sets the run's stop event. key: this one
    stops the run too; None: the tracker has it, and when that breaks off the run stops as well. A key that another
    program has is tried again now and then, because that can be a tracker which is closed later.
    pause_key: the same for the pause. The run asks for that by itself (stop.pause)."""

    def __init__(self, stop, key=None, end=os._exit, *, pause_key=None):
        self.stop, self.end = stop, end
        self.hotkeys = [(HotKey(self._pressed), key), (HotKey(press_pause), pause_key)]
        self.over = threading.Event()

    def __enter__(self):
        self.signal = Signal()
        if self.signal.there_before and not os.environ.get(BY_TRACKER):
            self.signal.close()
            raise RuntimeError("the macro is running already: stop that run first")
        self.pausing = pause_signal()
        self.stop.pause = Pause(self.pausing, self.stop)
        self.stop.pause.hold = self.holding = Signal(hold_name())
        self.stop.hop = self.hopping = Signal(hop_name())
        if self.signal.wait(0):  # it came while this program was loading
            self.stop.set()
        self.thread = threading.Thread(target=self._listen, name="stop-signal", daemon=True)
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.over.set()
        self.thread.join(2)
        for hotkey, _key in self.hotkeys:
            hotkey.stop()
        self.hopping.close()
        self.holding.close()
        self.pausing.close()  # first: a new run can begin as soon as the other one is gone, and mustn't begin paused
        self.signal.close()
        return False

    def _pressed(self):
        self.signal.ask()
        cue("stop")

    def _listen(self):
        tried, tracker = None, _tracker()
        while not self.over.is_set():
            if self.signal.wait(0.1) or tracker == 0 or tracker and _kernel32().WaitForSingleObject(tracker, 0) == 0:
                self._stop()
                return
            self.stop.pause.overdue(let_go)
            wanted = [(hotkey, key) for hotkey, key in self.hotkeys if key and not hotkey.ok]
            if wanted and (tried is None or time.monotonic() - tried > RETRY_S):
                tried = time.monotonic()
                for hotkey, key in wanted:
                    hotkey.start(key)

    def _stop(self):
        self.stop.set()
        if self.over.wait(NOTICE_S):
            return
        if not getattr(self.stop, "noticed", True):
            let_go()  # it hangs, over a picture of a game that hangs, say: the character must not walk on meanwhile
        if not self.over.wait(END_S - NOTICE_S):
            let_go()
            self.end(1)


def stoppable(run):
    """live.run with an ear for the stop signal."""
    @functools.wraps(run)
    def listening(*args, stop=None, **kw):
        stop = stop or StopFlag()
        mine = not os.environ.get(BY_TRACKER)
        with Ear(stop, stop_key() if mine else None, pause_key=pause_key() if mine else None):
            if not stop.pause.before_the_start(kw.get("print_fn", print)):
                return types.SimpleNamespace(result="stopped")
            return run(*args, stop=stop, **kw)
    return listening


def press_pause():
    """The pause key, on its own thread."""
    now = toggle_pause()
    cue(now or "no")
    return now


def stop_key():
    from bss.macro import settings
    return settings.load()["keys"]["stop"]


def pause_key():
    from bss.macro import settings
    return settings.load()["keys"]["pause"]
