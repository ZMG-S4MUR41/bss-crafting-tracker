"""Pauses a run and lets it go on, from anywhere: the pause key, or the button on the tracker's Macro page.

A Windows event with a name (stopping.py) says whether the run is to be paused. The Controller asks for it at every wait
and before every key (check_pause), and then sits the pause out here: every key is up, nothing is pressed or clicked, no
window is brought to the front, and the run's clock stands still. The run's own waits and time limits are none the
shorter for it; what goes by real time (cooldowns, mobs that come back) is moved on by it (passed).

The player may do anything meanwhile. So the keys that walk or turn the camera are watched (Hands), and when one was
pressed in the game the macro doesn't go on from a place it only believes in: BrokenOff, and back to the hive. live.py
says what is looked at before it goes on (Pause.look).

Another window in front of the game, or a game that closed by itself, is a pause too, one that ends by itself: when the
game is in front again, or when nobody has used the mouse or the keyboard for a while. A popup in the night was the end
of the run before (2026-12-26). Minimising the game still ends it, and so does closing it and using the computer.
"""

import ctypes
import functools
import re
import threading
import time
from difflib import SequenceMatcher

from bss.core.contracts import BrokenOff, StopRequested
from bss.core.hotkey import cue
from bss.core.input import _load_user32, roblox_window_ok

LOOK_S = 0.03       # between two looks at the keys and at whether the pause is over
SETTLE_S = 0.1      # after that the macro's own key-ups have arrived, and a key that is down is the player's
NOTICE_S = 0.3      # the run is reading a picture, say: then somebody else lets go of its keys
BUTTON_S = 1.0      # from the click that takes the game's focus until the tracker's button says "pause"
LONG_S = 0.6        # so long nobody holds a key while writing in the chat
AWAY_S = 120        # nobody has touched the computer for so long: the game may be brought to the front again
BACK_S = 5          # the same when it is there already, as somebody may be playing
EVERY_S = 0.5       # between two looks at where its window is
AGAIN_S = 60        # until the next try, when it couldn't go on

# Where the game's window is
FRONT, COVERED, MINIMISED, CLOSED = "in front", "covered", "minimised", "closed"

# Windows' numbers for what the player may press. The first ones move the character or the camera (e fires a cannon, r
# and Esc reset, Shift locks the camera to the mouse); the others can open or close something on the screen. Not i and
# o: how far the camera is out is put right before the macro goes on.
MOVES = {"w": 0x57, "a": 0x41, "s": 0x53, "d": 0x44, "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
         "space": 0x20, "comma": 0xBC, "period": 0xBE, "pageup": 0x21, "pagedown": 0x22, "e": 0x45, "r": 0x52,
         "esc": 0x1B, "shift": 0x10, "right button": 0x02}
OPENS = {"left button": 0x01, "enter": 0x0D, "tab": 0x09, "chat": 0xBF}


@functools.cache
def _user32():
    u = _load_user32()
    u.GetAsyncKeyState.argtypes, u.GetAsyncKeyState.restype = [ctypes.c_int], ctypes.c_short
    return u


def key_state(number):
    """(is down, has gone down since it was last asked for)"""
    state = _user32().GetAsyncKeyState(number)
    return bool(state & 0x8000), bool(state & 1)


class _LastInput(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint), ("at", ctypes.c_uint)]


def untouched():
    """For how many seconds nobody has used the mouse or the keyboard, the macro included."""
    last = _LastInput(ctypes.sizeof(_LastInput), 0)
    if not _user32().GetLastInputInfo(ctypes.byref(last)):
        return 0.0
    return ((ctypes.windll.kernel32.GetTickCount() - last.at) & 0xFFFFFFFF) / 1000


class Hands:
    """What the player did in the game during a pause. Only asks which keys are down; nothing is kept but these answers.
    in_front(): whether the game is the window in front."""

    def __init__(self, in_front=None, state=key_state, now=time.perf_counter):
        self.in_front, self.state, self.now = in_front or roblox_window_ok(), state, now
        self.begin()

    def begin(self):
        """A pause begins: what was pressed until now doesn't count."""
        self.moved = self.clicked = False  # something of MOVES, of OPENS
        self.typing = False                # the chat is open, and the keys write in it
        self.was_front, self.focusing, self.since = False, False, {}
        for number in (*MOVES.values(), *OPENS.values()):
            self.state(number)

    def look(self):
        front, was, now = self.in_front(), self.was_front, self.now()
        self.was_front, down, new = front, {}, set()
        for name, number in (*MOVES.items(), *OPENS.items()):
            down[name], pressed = self.state(number)
            if down[name] or pressed and was:
                new.add(name)
            if not down[name]:
                self.since.pop(name, None)
        if not front:
            self.since.clear()
            return
        if not was and down["left button"]:  # the click that brought the game to the front does nothing in it
            self.focusing = True
        if self.focusing:
            new.discard("left button")
            self.focusing = down["left button"]
        for name in new:
            self.since.setdefault(name, now)
        writing = self.typing
        if writing and new & {"enter", "esc", "left button", "right button"}:
            self.typing = False
        elif "chat" in new:
            self.typing = True
        if writing or self.typing:  # these only write; but not one that is held down
            new = {n for n in new if n in ("right button", "left button")
                   or n in MOVES and n != "shift" and now - self.since[n] > LONG_S}
        self.moved = self.moved or not new.isdisjoint(MOVES)
        self.clicked = self.clicked or not new.isdisjoint(OPENS)


def same_prompt(before, after):
    """Whether two readings are of the same prompt, allowing for letters the reader lost and a time that went on. Not
    being able to read one is a no."""
    a, b = (re.sub("[^a-z]", "", (text or "").lower()) for text in (before, after))
    return bool(a and b) and SequenceMatcher(None, a, b, autojunk=False).ratio() >= 0.8


class _Again(Exception):
    """Paused again before it went on."""


class Pause:
    """signal: the named event (stopping.Signal). stop: the run's stop event. The rest is put in by live.run:
    clock: the run's (Controller.clock). hands: a Hands.
    prompt(): what the E prompt says.
    look(key_was, key, resting, flying): the game to the front, and whether the run can go on: (why it has to stay
    paused or None, why the macro has lost its place or None). It waits with settle().
    passed(seconds): so long it took. off_course(why): the macro lost its place.
    window(): where the game's window is, FRONT... As long as nobody says, it counts as minimised.
    untouched(): for how many seconds nobody has used the computer.
    let_go(): keys that Windows didn't take the key-up for, on a lock screen, once more. Whether there were any."""

    def __init__(self, signal, stop, say=cue):
        self.signal, self.stop, self.cue = signal, stop, say
        self.hold = None        # a Signal: set, the player wants it paused, whatever it was that began the pause
        self.clock = self.hands = None
        self.log = lambda event, **info: None
        self.prompt = lambda: ""
        self.look = lambda *_a: (None, None)
        self.passed, self.off_course = lambda seconds: None, lambda why: None
        self.window, self.untouched, self.let_go = lambda: MINIMISED, untouched, lambda: False
        self.away = None        # since when the game isn't in front, if that is why it is paused
        self._try_at, self._told = 0.0, None  # when it may go on by itself at the earliest; why it couldn't, as logged
        self._look_at, self._closed = 0.0, None  # when the window is looked for again; since when there is none
        self.clicked = 0        # after how many pauses something in the game had been clicked
        self.sitting = False    # the run has noticed, and does nothing
        self.lost = None        # why the macro has lost its place, as somebody saw it meanwhile
        self._late, self._behind = None, False  # since when the run hasn't noticed; its keys were let go of for it
        self._lock = threading.Lock()

    @property
    def on(self):
        """For the threads that look at the picture: what they see now is the player's doing."""
        return self.sitting or self.signal.wait(0)

    @property
    def behind(self):
        """The run hasn't noticed for a while, and its keys were let go of for it."""
        return self._behind

    # -- the run's thread
    def wanted(self):
        return not self.sitting and (self._behind or bool(self.lost) or self.signal.wait(0))

    def before_the_start(self, say=print):
        """A pause from before the run had loaded: nothing is done until it is over. False: the run was stopped."""
        if self.signal.wait(0):
            say("Paused before it began. The pause key or Continue starts it.")
            self.sitting = True
            while self.signal.wait(0) and not self.stop.wait(LOOK_S):
                pass
            self.sitting = False
        return not self.stop.is_set()

    def comes(self):
        """The game isn't in front any more: is that because the player pressed the tracker's Pause button? The button
        works when the mouse button comes up, and the click has taken the focus before that. If not, it is paused
        until the game can be in front again (_by_itself). False: that is the end of the run."""
        self.clock.stand_still()
        self.away = None  # of a pause just before this one
        end = time.monotonic() + BUTTON_S
        while not self.signal.wait(0):
            late = time.monotonic() > end
            if self.stop.wait(LOOK_S) or late and self.window() == MINIMISED:
                self.over()
                return False
            if late:
                self.away, self._try_at, self._told = time.monotonic(), 0.0, None
                self._look_at, self._closed = 0.0, None
                self.signal.ask()
        return True

    def _by_itself(self):
        """Paused because the game went out of the front: whether that is over."""
        if self._held():
            return
        now = time.monotonic()
        if now < self._look_at:
            return
        self._look_at = now + EVERY_S
        where, still = self.window(), self.untouched()
        self._closed = (self._closed or now) if where == CLOSED else None
        if where == MINIMISED:
            self._end("the game was minimised")
        if where == CLOSED and still < now - self._closed:  # else it closed by itself, and live.py opens it again
            self._end("the game was closed")
        if now >= self._try_at and still >= (BACK_S if where == FRONT else AWAY_S):
            self.signal.clear()
            if self._held():  # just now, and its pause was cleared with this one
                self.signal.ask()

    def _held(self):
        """Whether the player has asked for the pause meanwhile. Then it is theirs, and only they end it."""
        if self.hold and self.hold.wait(0):
            self.away = None
            return True
        return False

    def _end(self, why):
        """For good: who puts things right on the way out, the camera say, is not to begin another pause."""
        self.stop.set()
        self.signal.clear()
        raise StopRequested(why)

    def _let_go_late(self):
        if time.monotonic() < self._late_at:
            return
        self._late_at = time.monotonic() + EVERY_S
        try:
            if self.let_go() and self.hands:
                self.stop.wait(SETTLE_S)
                self.hands.begin()  # those were the macro's
        except OSError:  # the lock screen is still there
            pass

    def sit_out(self, key=None, resting=False, flying=False):
        """Returns when the run goes on. See Controller.check_pause, which has let go of the keys."""
        with self._lock:
            self.sitting, watched = True, self._behind  # overdue() has watched the hands since then
        began, self._late_at = time.perf_counter(), 0.0
        self.log("paused", message="every key is up; the pause key or Continue goes on" if self.away is None else
                 f"the game isn't in front any more ({self.window()}); every key is up, and it goes on by itself when "
                 f"nobody has used the mouse or the keyboard for {in_words(AWAY_S)}")
        before = None
        if key == "e" and not resting:
            try:
                before = self.prompt()
            except Exception:  # not readable just now: then E isn't pressed
                before = ""
        if self.hands and not watched:
            self.stop.wait(SETTLE_S)
            self.hands.begin()
        while True:
            try:
                while self.signal.wait(0):
                    self._nap()
                    self._let_go_late()
                    if self.away is not None:
                        self._by_itself()
                stay, lost = self.look(before, key, resting, flying)
                self.settle(0)
            except _Again:  # the player's own pause now
                self.away = None
                continue
            except StopRequested:
                raise
            except Exception as e:  # nobody knows what is there, then
                stay, lost = None, f"the game couldn't be looked at ({type(e).__name__}: {e})"
            if not stay:
                break
            self.signal.ask()
            if self.away is None or stay != self._told:  # it tries again every minute, all night perhaps
                self.cue("no")
                self.log("paused", message=f"still paused: {stay}")
            self._try_at, self._told = time.monotonic() + AGAIN_S, stay
        seconds = time.perf_counter() - began
        self.passed(seconds)
        lost = lost or self.lost or (self.hands and self.hands.moved and MOVED) or None
        self.log("continued", paused_for=in_words(seconds), **({"message": f"{lost}: on from the hive"} if lost else {}))
        if lost:
            self.break_off(lost, resting)
        elif self.hands and self.hands.clicked:
            self.clicked += 1

    def break_off(self, why, resting=False):
        self.off_course(why)
        if not resting:
            raise BrokenOff(why)

    def careful(self, check):
        """Before a click: check(), in which a pause may be sat out. If the player clicked something in the game then,
        what was to be clicked needn't be there any more."""
        before = self.clicked
        check()
        if self.clicked != before:
            self.break_off("you clicked in the game just as it was about to")

    def _nap(self):
        if self.stop.wait(LOOK_S):
            raise StopRequested()
        if self.hands:
            self.hands.look()

    def settle(self, seconds):
        """Wait on the way back into the run, by real time."""
        end = time.monotonic() + seconds
        while True:
            self._nap()
            if self.signal.wait(0):
                raise _Again()
            if time.monotonic() >= end:
                return

    def over(self):
        if self.hold:
            self.hold.clear()
        with self._lock:
            self.sitting, self.lost, self._late, self._behind, self.away = False, None, None, False, None
            self.clock.go_on()

    # -- other threads
    def overdue(self, let_go):
        """Asked again and again (stopping.Ear). A run that is busy reading a picture can hold a key down meanwhile: let
        go of it, and stop its clock, so that it counts no steps that weren't walked."""
        with self._lock:
            if self.sitting or not self.clock or not self.signal.wait(0):
                self._late = None
            elif self._behind:
                if self.hands:
                    self.hands.look()
            elif self._late is None:
                self._late = time.monotonic()
            elif time.monotonic() - self._late >= NOTICE_S:
                self._behind = True
                self.clock.stand_still()
                let_go()
                if self.hands:
                    self.stop.wait(SETTLE_S)
                    self.hands.begin()

    def lose(self, why):
        """Seen while it was on: the character isn't where the macro left it."""
        self.lost = why


MOVED = "you moved the character or the camera"


def in_words(seconds):
    minutes, seconds = divmod(round(seconds), 60)
    return f"{minutes} min {seconds} s" if minutes else f"{seconds} s"
