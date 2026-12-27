import json
import types
import unittest
from pathlib import Path

from bss.core.contracts import Controller, FakeClock, Frame, RecordingBackend
from bss.core.png import load_png
from bss.macro.buffs import BAR_Y, DIGITS, FADED, ICON, TEMPLATE, HasteReader, LiveSpeed
from bss.macro.movement import SpeedModel, Walker
from bss.macro.routes import RouteRunner, validate

W, H = 1920, 1009


def blank(rgb=(40, 90, 60)):
    px = bytes((rgb[2], rgb[1], rgb[0], 255))
    return bytearray(px * (W * H))


def paste(buf, icon, slot):
    for y in range(icon.height):
        row = icon.bgra[y * icon.width * 4:(y + 1) * icon.width * 4]
        o = ((BAR_Y + y) * W + slot * ICON) * 4
        buf[o:o + len(row)] = row


def draw_digit(buf, slot, digit):
    d = json.loads(DIGITS.read_text(encoding="utf-8"))
    cx, cy, _, _ = d["cell"]
    rows = next(t["rows"] for t in d["templates"] if t["digit"] == digit)
    for y, row in enumerate(rows):
        for x, ch in enumerate(row):
            if ch == "#":
                o = ((BAR_Y + cy + y) * W + slot * ICON + cx + x) * 4
                buf[o:o + 4] = b"\x10\x10\x10\xff"


class Haste(unittest.TestCase):
    def setUp(self):
        self.icon = load_png(TEMPLATE)
        self.reader = HasteReader()

    def test_no_icon_no_haste(self):
        self.assertEqual(self.reader.read(Frame(W, H, bytes(blank()))), (0, False))

    def test_icon_found_in_its_slot_one_stack(self):
        buf = blank()
        paste(buf, self.icon, 5)
        f = Frame(W, H, bytes(buf))
        self.assertEqual(self.reader.find(f), [5])
        self.assertEqual(self.reader.read(f), (1, False))

    def test_far_to_the_right_with_a_full_bar(self):
        """2026-12-27: at the 15th to 18th place it counted as none, and every walk went a tenth too far for a stack."""
        for slot in (14, 17, 23):
            buf = blank()
            paste(buf, self.icon, slot)
            draw_digit(buf, slot, "3")
            self.assertEqual(self.reader.read(Frame(W, H, bytes(buf))), (3, False), slot)

    def test_count_read_from_digit(self):
        for digit, want in (("3", 3), ("6", 6), ("0", 10)):
            buf = blank()
            paste(buf, self.icon, 2)
            draw_digit(buf, 2, digit)
            self.assertEqual(self.reader.read(Frame(W, H, bytes(buf))), (want, False), digit)

    def test_icon_that_runs_out_is_read_to_the_end(self):
        """2026-12-23, Bamboo: x6 half faded read as no Haste, and the walk home went far past the ramp."""
        faded = load_png(FADED)
        for gone in range(0, ICON - 6, 4):  # rows from the top that are see-through
            rows = [(faded if y < gone else self.icon).bgra[y * ICON * 4:(y + 1) * ICON * 4] for y in range(ICON)]
            buf = blank()
            paste(buf, Frame(ICON, ICON, b"".join(map(bytes, rows))), 5)
            draw_digit(buf, 5, "6")
            self.assertEqual(self.reader.read(Frame(W, H, bytes(buf))), (6, False), gone)

    def test_a_wall_behind_the_bar_is_not_haste(self):
        """Its shades differ by a little, and a little can look like anything."""
        faint = bytearray(self.icon.bgra)
        for i in range(0, len(faint), 4):
            faint[i:i + 3] = [60 + v // 32 for v in faint[i:i + 3]]
        buf = blank()
        paste(buf, Frame(ICON, ICON, bytes(faint)), 7)
        self.assertEqual(self.reader.read(Frame(W, H, bytes(buf))), (0, False))

    def test_colourful_icon_is_not_haste(self):
        buf = blank()
        red = Frame(ICON, ICON, bytes((30, 30, 220, 255)) * (ICON * ICON))
        paste(buf, red, 4)
        self.assertEqual(self.reader.read(Frame(W, H, bytes(buf))), (0, False))

    def test_coconut_haste(self):
        """2026-12-26, Spider: 1, 2 and 3 seconds after the character caught a falling coconut. The bar as it was."""
        for name, want in (("coconut_haste_1", (1, True)), ("coconut_haste_2", (2, True)), ("coconut_haste_3", (2, True)),
                           ("coconut_haste_4", (2, False))):
            bar, buf = load_png(Path(__file__).parent / "pictures" / f"{name}.png"), blank()
            for y in range(bar.height):
                o = (BAR_Y + y) * W * 4
                buf[o:o + bar.width * 4] = bar.bgra[y * bar.width * 4:(y + 1) * bar.width * 4]
            self.assertEqual(self.reader.read(Frame(W, H, bytes(buf))), want, name)


class Live(unittest.TestCase):
    class Reader:
        def __init__(self, answers):
            self.answers, self.calls = list(answers), 0

        def read(self, frame):
            self.calls += 1
            return self.answers.pop(0) if len(self.answers) > 1 else self.answers[0], False

    def test_refresh_sets_stacks_and_waits_between_looks(self):
        t = [0.0]
        reader = self.Reader([3, 3, 0, 0])
        model = SpeedModel(base=27)
        live = LiveSpeed(model, lambda: None, reader, min_gap_s=1.0, now=lambda: t[0])
        live.refresh()
        self.assertEqual(model.haste_stacks, 0)  # one look isn't enough
        t[0] = 0.5
        live.refresh()  # too soon: no look
        self.assertEqual(reader.calls, 1)
        t[0] = 1.6
        live.refresh()
        self.assertAlmostEqual(live(), 27 * 1.3)
        for k in range(2):
            t[0] = 3.0 + 1.5 * k
            live.refresh()
        self.assertEqual(model.haste_stacks, 0)

    def test_a_single_odd_look_is_ignored(self):
        t = [0.0]
        reader = self.Reader([6, 6, 0, 6, 6, 2, 6])
        model = SpeedModel(base=27)
        live = LiveSpeed(model, lambda: None, reader, min_gap_s=1.0, now=lambda: t[0])
        seen = []
        for k in range(7):
            t[0] = 1.5 * k
            live.refresh()
            seen.append(model.haste_stacks)
        self.assertEqual(seen, [0, 6, 6, 6, 6, 6, 6])

    def test_walk_looks_before_keys_go_down(self):
        clock = FakeClock()
        backend = RecordingBackend(clock)
        c = Controller(backend, clock)
        order = []

        class Speed:
            def refresh(self):
                order.append(("refresh", len(backend.events)))

            def __call__(self):
                return 27.0
        Walker(c, Speed()).walk(2, "w")
        self.assertEqual(order, [("refresh", 0)])

    def walk_with(self, stacks, tiles):
        """A walk of so many tiles while the buff bar shows stacks(time); returns the tiles really walked."""
        clock = FakeClock()
        c = Controller(RecordingBackend(clock), clock)
        model = SpeedModel(base=20)
        reader = types.SimpleNamespace(read=lambda frame: (stacks(clock.now()), False))
        live = LiveSpeed(model, lambda: None, reader, now=clock.now, background=lambda: None, start=lambda look: look())
        model.haste_stacks = stacks(0)
        walked = [0.0]
        sleep = clock.sleep

        def moving(seconds):
            walked[0] += seconds * 5 * (1 + 0.1 * stacks(clock.now())) * bool(c.held)
            sleep(seconds)
        clock.sleep = moving
        Walker(c, live).walk(tiles, "w")
        return walked[0]

    def test_haste_that_ends_on_the_way(self):
        self.assertAlmostEqual(self.walk_with(lambda t: 7 if t < 3 else 0, 60), 60, delta=3.5)  # was: 40
        self.assertAlmostEqual(self.walk_with(lambda t: 0 if t < 2.0 else 3, 60), 60, delta=1.6)
        self.assertAlmostEqual(self.walk_with(lambda t: 2, 60), 60, delta=0.1)

    def test_a_coconut_caught_on_the_way(self):
        """4 seconds of Coconut Haste (10 on the base speed of 27, before Haste): counted, it doesn't walk past."""
        clock, walked = FakeClock(), [0.0]
        c, model = Controller(RecordingBackend(clock), clock), SpeedModel(base=27)
        caught = lambda: 1 <= clock.now() < 5  # noqa: E731
        live = LiveSpeed(model, lambda: None, types.SimpleNamespace(read=lambda _f: (int(caught()), caught())),
                         now=clock.now, background=lambda: None, start=lambda look: look())
        sleep = clock.sleep

        def moving(seconds):
            walked[0] += seconds / 4 * (37 * 1.1 if caught() else 27) * bool(c.held)
            sleep(seconds)
        clock.sleep = moving
        Walker(c, live).walk(50, "w")
        self.assertAlmostEqual(walked[0], 50, delta=3)  # was: 61

    def test_timed_key_sequence_does_not_look(self):
        clock = FakeClock()
        c = Controller(RecordingBackend(clock), clock)
        looks = []

        class Speed:
            def refresh(self):
                looks.append(1)

            def __call__(self):
                return 27.0
        r = RouteRunner(c, Walker(c, Speed()), lambda n: None)
        r._cache["t"] = validate({"name": "t", "measured": True,
                                  "steps": [{"keys": {"ops": [["down", "w"], ["ms", 100], ["up", "w"]]}}]})
        r.run("t")
        self.assertEqual(looks, [])  # a cannon flight's steering can't wait for a look
        r._cache["u"] = validate({"name": "u", "measured": True,
                                  "steps": [{"keys": {"ops": [["down", "w"], ["tiles", 1], ["up", "w"]]}}]})
        r.run("u")
        self.assertEqual(looks, [1])


if __name__ == "__main__":
    unittest.main()
