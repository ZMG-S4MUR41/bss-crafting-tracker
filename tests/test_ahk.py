"""Running Natro-style .ahk gather patterns: the language, what is refused, and the keys pressed."""

import threading
import unittest

from bss.core.contracts import Controller, FakeClock, RecordingBackend
from bss.macro.ahk import AhkError, AhkPattern, Hands
from bss.macro.movement import Walker


def end(text, **kw):
    r = AhkPattern(text).rehearse(**kw)
    return round(r.x, 3), round(r.y, 3)


class Language(unittest.TestCase):
    def test_walks_loops_and_size(self):
        self.assertEqual(end("loop reps {\n nm_Walk(2 * size, FwdKey)\n}", size="S", reps=3), (0, 3))

    def test_send_down_walk_up(self):
        self.assertEqual(end('send "{" TCLRKey " down}"\nWalk(4)\nsend "{" TCLRKey " up}{" TCFBKey " down }"\n'
                             'Walk(1, 10)\nsend "{" TCFBKey " up}"'), (-4, 1))

    def test_inverted_directions(self):
        self.assertEqual(end('send "{" TCLRKey " down}{" TCFBKey " down}"\nWalk(2 ** 0.5)', invert_lr=True,
                             invert_fb=True), (1, -1))

    def test_helper_functions_defined_below_their_use(self):
        self.assertEqual(end("go(3, LeftKey)\ngo(3, FwdKey, 1)\ngo(t, d, s:=0) => (s ? nm_Walk(t, d) : nm_Walk(1, d), "
                             "Sleep(20), 0)"), (-1, 3))

    def test_optional_parameter_and_list(self):
        text = ("align()\nalign(1)\nalign(dir?) {\n m:=IsSet(dir)?[BackKey,FwdKey]:[RightKey, LeftKey]\n"
                " nm_Walk(IsSet(dir)?6:13,m[1])\n}")
        self.assertEqual(end(text), (13, -6))

    def test_sums_index_and_conditions(self):
        self.assertEqual(end("l := 6.25\ns := l/4 ; short\nh:=l/2, k := 0\nif k\n    l:=1, h:=1\nloop 2 {\n"
                             " nm_Walk(h + A_Index, FwdKey)\n if (A_Index = 2)\n  nm_Walk(s, RightKey)\n}"),
                         (round(6.25 / 4, 3), 9.25))

    def test_block_comment_and_stray_brace(self):
        self.assertEqual(end('/**\n * @Settings {"a":1}\n**/\nsend "{" FwdKey " down}}"\nWalk(2)'), (0, 2))

    def test_camera_turns_change_the_way(self):
        self.assertEqual(end('nm_CameraRotation("Right", 2)\nnm_Walk(3, FwdKey)'), (3, 0))


class Refused(unittest.TestCase):
    def test_other_functions(self):
        for text in ('Run("calc.exe")', 'FileDelete "x"', 'Click "down"', 'DllCall("x")'):
            with self.assertRaises(AhkError, msg=text):
                AhkPattern(text).rehearse()

    def test_item_keys_and_e_are_never_pressed(self):
        for text in ('send "{2}"', 'send "{e down}"', 'nm_Walk(1, "7")', 'send "{enter}"', 'send "hello"'):
            with self.assertRaises(AhkError, msg=text):
                AhkPattern(text).rehearse()

    def test_a_loop_that_never_ends(self):
        with self.assertRaises(AhkError):
            AhkPattern("loop {\n nm_Walk(1, FwdKey)\n}").rehearse()


class Pressing(unittest.TestCase):
    def test_keys_and_time(self):
        clock = FakeClock()
        backend = RecordingBackend(clock)
        c = Controller(backend, clock, threading.Event())
        AhkPattern('nm_CameraRotation("Left", 2)\nnm_Walk(27/4, FwdKey, LeftKey)\nsend "{" FwdKey " down}"').run(
            Hands(Walker(c, lambda: 27.0)))
        self.assertEqual(c.held, set())  # the key left down at the end is let go
        downs = [e[-1] if isinstance(e, tuple) else e for e in backend.events]
        self.assertEqual(str(downs).count("comma"), str(downs).count("period"))  # and the camera is turned back
        self.assertAlmostEqual(clock.now(), 1.0 + 0.4, delta=0.35)


if __name__ == "__main__":
    unittest.main()
