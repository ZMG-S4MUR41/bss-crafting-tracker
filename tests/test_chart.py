"""The honey chart: which hour the honey counts for, and that both pictures of it come out right."""

import ctypes
import math
import time
import unittest

from bss.core.png import decode_png
from bss.macro import chart
from bss.macro.session import HoneyMeter
from bss.macro.webhook import png
from bss.ui import theme

B = 10 ** 9
MIDNIGHT = time.mktime((2026, 1, 15, 0, 0, 0, 0, 0, -1))  # no clocks are changed around then


def at(hours, minutes=0):
    return MIDNIGHT + 3600 * hours + 60 * minutes


def run(began, *counts, marks=None, turned_in=(), vicious=(), **more):
    """A run's file: counts are (minutes since the start, billions)."""
    meter = HoneyMeter()
    for minutes, honey in counts:
        meter.readings.append((minutes * 60.0, round(honey * B)))
    meter.base = meter.readings[0] if meter.readings else None
    return {"began": began, "started": time.strftime("%Y-%m-%d %H:%M", time.localtime(began)),
            "marks": marks or [[0.0, began]], "handed_in": list(turned_in), "vicious": list(vicious),
            "events": {"handed_in": len(turned_in), "vicious_defeated": len(vicious)}, **meter.summary(), **more}


def days(hours, began=at(0), rate=2):
    """A run of so many hours with a count every ten minutes."""
    return run(began, *((10 * i, 1000 + rate * i / 6) for i in range(6 * hours + 1)))


class Numbers(unittest.TestCase):
    def honey(self, d):
        return [(chart.clock(b["at"]), None if b["honey"] is None else round(b["honey"] / B, 3)) for b in d["bars"]]

    def test_spread_evenly_over_the_full_hour(self):
        d = chart.data(run(at(3, 30), (0, 1000), (60, 1006), (75, 1009)), at(4, 50))
        self.assertEqual(self.honey(d), [("03:00", 3), ("04:00", 6)])
        self.assertEqual([b["whole"] for b in d["bars"]], [False, False])
        self.assertEqual((d["session"], round(d["this_hour"]), d["as_of"], d["running"], d["older"]),
                         (9 * B, 6 * B, at(4, 45), True, 0))
        self.assertEqual(d["per_hour"], round(9 * B / 1.25))

    def test_a_pause_gets_none(self):
        """Half an hour of work before it and after it, and 3 hours of standing still between two counts."""
        marks = [[0.0, at(8, 30)], [1800.0, at(12)]]
        d = chart.data(run(at(8, 30), (0, 1000), (60, 1010), marks=marks), at(12, 31))
        self.assertEqual(self.honey(d), [("08:00", 5), ("09:00", None), ("10:00", None), ("11:00", None), ("12:00", 5)])
        self.assertEqual(d["as_of"], at(12, 30))
        d = chart.data(run(at(8, 30), (0, 1000), (30, 1010), marks=marks))  # counted just when it began
        self.assertEqual((self.honey(d), d["as_of"]), ([("08:00", 10)], at(9)))

    def test_over_midnight(self):
        d = chart.data(run(at(23), (0, 1000), (120, 1008)), at(25))
        self.assertEqual(self.honey(d), [("23:00", 4), ("00:00", 4), ("01:00", None)])

    def test_the_bars_add_up_to_the_session(self):
        readings = [(0, 1000)]
        for i in range(1, 200):
            readings.append((readings[-1][0] + 1 + i * 7 % 13, readings[-1][1] + i % 5))
        for marks in (None, [[0.0, at(3)], [5000.0, at(9)], [5000.1, at(12, 7)], [20000.0, at(20)]]):
            r = run(at(3), *readings, marks=marks)
            d = chart.data(r, None, most=1000)
            self.assertAlmostEqual(sum(b["honey"] or 0 for b in d["bars"]), r["honey_gained"], delta=1)
            self.assertAlmostEqual(sum(b["measured"] for b in d["bars"]), r["measured_seconds"], delta=0.01)

    def test_honey_that_was_spent_does_not_count(self):
        d = chart.data(run(at(3), (0, 1000), (10, 1002), (20, 500), (30, 503)), at(3, 31))
        self.assertEqual(self.honey(d), [("03:00", 5)])

    def test_nothing_and_one_count(self):
        for r in ({"began": at(3)}, run(at(3, 10)), run(at(3, 10), (1, 1000))):
            for now in (at(3, 20), None):
                d = chart.data(r, now)
                self.assertEqual([(b["honey"], b["whole"]) for b in d["bars"]], [(None, False)])
                self.assertEqual((d["session"], d["per_hour"], d["this_hour"]), (None, None, None))
                self.assertIn("not yet" if now else "no count", [value for _name, value in chart.fields(d)])
        self.assertEqual(d["as_of"], at(3, 11))
        d = chart.data(run(at(3), (0, 1000), (0.1, 1000)))  # six seconds: no rate
        self.assertEqual((d["session"], d["per_hour"]), (0, None))

    def test_a_new_hour_has_no_honey_yet(self):
        r = run(at(3), (0, 1000), (55, 1010))
        self.assertEqual(self.honey(chart.data(r, at(4, 1)))[-1], ("04:00", None))
        d = chart.data(r)  # it ended before
        self.assertEqual((self.honey(d), d["bars"][-1]["whole"]), ([("03:00", 10)], True))

    def test_only_the_last_24_hours_are_drawn(self):
        d = chart.data(days(30))
        self.assertEqual((len(d["bars"]), d["older"], d["session"]), (24, 6, 60 * B))
        self.assertEqual((d["bars"][0]["at"], d["bars"][-1]["at"]), (at(6), at(29)))
        self.assertTrue(all(b["whole"] for b in d["bars"]))
        # the computer's clock was years behind when it began
        self.assertEqual(len(chart.data({**days(2), "began": 1000.0, "marks": [[0.0, 1000.0], [60.0, at(3)]]})["bars"]), 24)

    def test_quests_in_their_hour(self):
        quests = [[at(3, 59), "Polar Bear", "Ladybug Poppers"], [at(4), "Bucko Bee", "Petals"],
                  [at(4, 30), "Bucko Bee", "Bombard"]]
        d = chart.data(run(at(3), (0, 1000), (100, 1010), turned_in=quests), at(4, 45))
        self.assertEqual([(b["quests"], b["names"]) for b in d["bars"]],
                         [(1, ["Polar Bear: Ladybug Poppers"]), (2, ["Bucko Bee: Petals", "Bucko Bee: Bombard"])])
        self.assertEqual(d["quests"], 3)
        self.assertEqual(chart.about(d["bars"][0]),
                         "03:00 to 04:00: 6.00B. Turned in: Polar Bear: Ladybug Poppers")
        self.assertIn(" in 40 minutes. Turned in: ", chart.about(d["bars"][1]))

    def test_a_quest_turned_in_after_the_last_count(self):
        """Its hour stayed on the chart only as long as the run was on."""
        r = run(at(8), (0, 1000), (50, 1005), turned_in=[[at(9, 15), "Polar Bear", "Petals"]])
        for now in (at(9, 20), None):
            d = chart.data(r, now)
            self.assertEqual([(b["honey"] is None, b["quests"]) for b in d["bars"]], [(False, 0), (True, 1)])
        words = dict(chart.fields(d))
        self.assertEqual((words["Honey in the last hour"], words["Quests turned in"]), ("5.00B (08:00 to 08:50)", "1"))
        self.assertIn("08:00 to 08:50", " ".join(str(part) for piece in chart.layout(d, 960, 540) for part in piece))

    def test_vicious_bees_in_their_hour(self):
        r = run(at(3), (0, 1000), (120, 1010), vicious=[at(3, 59), at(4), at(4, 30), at(6, 10)])
        for now in (at(6, 20), None):  # the last one came after the last count
            d = chart.data(r, now)
            self.assertEqual(([b["vicious"] for b in d["bars"]], d["vicious"]), ([1, 2, 0, 1], 4))
        self.assertEqual([chart.about(b) for b in d["bars"][:3]], [
            "03:00 to 04:00: 5.00B. 1 Vicious Bee defeated", "04:00 to 05:00: 5.00B. 2 Vicious Bees defeated",
            "05:00 to 06:00: nothing counted"])
        self.assertEqual(chart.fields(d)[4], ("Vicious Bees", "4"))
        self.assertEqual(d["vicious_at"], [at(3, 59), at(4), at(4, 30), at(6, 10)])
        marks = [op for op in chart.layout(d) if op[0] == "diamond" and op[4] == chart.BEE]
        self.assertEqual(len(marks), 3 + 1)  # 03:59 and 04:00 as one with a 2 in it, and one in the legend
        self.assertIn("2", [op[3] for op in chart.layout(d) if op[0] == "text"])

    def test_the_points_of_the_line(self):
        d = chart.data(run(at(3), (0, 1000), (60, 1006), (90, 1008)), at(4, 31))
        self.assertEqual((d["slot"], len(d["points"])), (300, 19))
        rates = [rate and round(rate / B, 1) for _t, rate in d["points"]]
        self.assertEqual(rates, [6.0] * 12 + [4.0] * 6 + [None])  # nothing is counted yet after 04:30
        self.assertEqual(d["points"][0][0], at(3, 2) + 30)  # the middle of its five minutes
        for hours in (3, 10, 24, 60):  # never more of them than can be told apart, and all of the honey is in them
            d = chart.data(days(hours))
            self.assertLessEqual(len(d["points"]), chart.MOST_POINTS)
            self.assertTrue(all(abs(rate - 2 * B) < 1e6 for _t, rate in d["points"]), hours)

    def test_a_pause_is_a_gap_in_the_line(self):
        r = run(at(3), (0, 1000), (60, 1006), (120, 1012), marks=[[0.0, at(3)], [3600.0, at(6)]])
        d = chart.data(r)  # an hour, two hours of nothing, an hour
        self.assertEqual(sum(rate is None for _t, rate in d["points"]) * d["slot"], 7200)
        self.assertEqual(sum(op[0] == "line" for op in chart.layout(d)), 2)

    def test_a_file_from_before(self):
        r = run(at(3), (0, 1000), (120, 1010), turned_in=[[at(3), "x", "y"]], vicious=[at(4)] * 3)
        for key in ("began", "marks", "handed_in", "vicious"):
            del r[key]
        d = chart.data(r)
        self.assertEqual(self.honey(d), [("03:00", 5), ("04:00", 5)])
        self.assertEqual((d["quests"], [b["quests"] for b in d["bars"]]), (1, [0, 0]))
        self.assertEqual((d["vicious"], [b["vicious"] for b in d["bars"]]), (3, [0, 0]))

    def test_in_words(self):
        d = chart.data(run(at(11), (0, 1000), (92, 1009.2)), at(12, 40))
        self.assertEqual(chart.fields(d), [
            ("Honey per hour", "6.00B"), ("Honey this hour", "3.20B (since 12:00)"), ("Honey this session", "9.20B"),
            ("Quests turned in", "0"), ("Vicious Bees", "0")])
        d = chart.data(run(at(11), (0, 1000), (92, 1009.2)))
        self.assertEqual(chart.fields(d)[1:3], [("Honey in the last hour", "3.20B (12:00 to 12:32)"),
                                                ("Honey last session", "9.20B")])

    def test_short_numbers(self):
        self.assertEqual([chart.three_digits(n) for n in (0, 7, 999.6e9, 999.4e9, 40e9, 31.88e9, 2.409e9, 100e6, 5000)],
                         ["0", "7", "1T", "999B", "40B", "31.9B", "2.41B", "100M", "5K"])

    def test_steps_of_the_axis(self):
        for top in (1, 7, 30 * B, 31.9 * B, 999 * B, 1.2e15):
            step = chart._step(top)
            self.assertIn(f"{step:.0e}"[0], "125")
            self.assertIn(math.ceil(top / step - 1e-9), (2, 3), top)


class Drawn(unittest.TestCase):
    def test_the_trackers_colours_and_fonts(self):
        for name in ("CREAM", "HONEY"):
            self.assertEqual(getattr(chart, name), getattr(theme, name), name)
        self.assertEqual(chart.BLACK, "#000000")
        self.assertEqual((chart.HEAD, chart.BODY), ("Bahnschrift SemiBold", theme.BODY_FAMILY))

    def test_everything_is_inside(self):
        for hours in (0, 1, 10, 24, 40):
            for now in (at(hours), None):
                d = chart.data(days(hours), now)
                d["quests_at"] = [d["begins"], d["ends"], (d["begins"] + d["ends"]) / 2] * 6
                d["vicious_at"] = d["quests_at"][:3]
                for w, h, k in ((960, 540, 1), (664, 340, 0.68), (1130, 340, 0.68)):
                    for op in chart.layout(d, w, h, k):
                        if op[0] == "rect":
                            _, x0, y0, x1, y1, _colour = op
                            self.assertTrue(0 <= x0 < x1 <= w and 0 <= y0 < y1 <= h, op)
                        elif op[0] in ("line", "area"):
                            self.assertTrue(all(0 <= x <= w and 0 <= y <= h for x, y in op[1]), op)
                        elif op[0] in ("dot", "diamond"):
                            _, x, y, r, _colour = op
                            self.assertTrue(0 <= x - r and x + r <= w and 0 <= y - r and y + r <= h, op)
                        else:
                            _, x, y, text, px, _colour, _family, align = op
                            wide = 0.55 * px * len(text)  # more than either font takes
                            x -= {"left": 0, "center": wide / 2, "right": wide}[align]
                            self.assertTrue(-8 <= x and x + wide <= w + 8 and 0 <= y and y + 1.35 * px <= h, op)

    def test_the_hour_under_the_pointer(self):
        d = chart.data(days(24))
        for w, h, k in ((960, 540, 1), (664, 340, 0.68)):
            x0, *_, x1 = [x for op in chart.layout(d, w, h, k) if op[0] == "line" for x, _y in op[1]]
            found = [chart.bar_at(d, w, x, k) for x in range(math.ceil(x0), int(x1))]
            self.assertEqual([b for i, b in enumerate(found) if b not in found[:i]], d["bars"])
            self.assertIsNone(chart.bar_at(d, w, 5, k))
            self.assertIsNone(chart.bar_at(d, w, w - 2, k))

    def test_the_picture(self):
        d = chart.data(run(at(3), (0, 1000), (60, 1006), (90, 1008), turned_in=[[at(3, 40), "x", "y"]]), at(4, 31))
        frame = decode_png(png(chart.picture(d)))
        self.assertEqual((frame.width, frame.height), (1248, 702))  # as it was drawn, not every second pixel of it
        self.assertEqual(frame.pixel(2, 2), (0, 0, 0))
        ops = chart.layout(d, 1248, 702, 1.3)
        (x0, y0), (x1, _y) = next(op for op in ops if op[0] == "line")[1][2:4]
        for one, other in zip(frame.pixel(round((x0 + x1) / 2), round(y0)), theme.rgb(chart.HONEY)):
            self.assertAlmostEqual(one, other, delta=12)
        under, lower = (frame.pixel(round(x0), round(y0) + down) for down in (12, 120))
        self.assertTrue(under[0] > under[2] and sum(under) > sum(lower) > 0, (under, lower))  # it fades
        _, x, y, _r, colour = next(op for op in ops if op[0] == "dot" and op[4] == chart.QUEST)
        self.assertEqual(frame.pixel(round(x), round(y)), theme.rgb(colour))
        number = frame.crop(36, 65, 260, 78)
        colours = {number.pixel(x, y) for x in range(260) for y in range(78)}
        self.assertIn(theme.rgb(chart.CREAM), colours)
        self.assertGreater(len(colours), 5)  # smooth edges

    def test_it_gives_back_what_it_takes_from_windows(self):
        user, kernel = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        user.GetGuiResources.argtypes = [ctypes.c_void_p, ctypes.c_uint]

        def held():
            return user.GetGuiResources(kernel.GetCurrentProcess(), 0)
        d = chart.data(days(5), at(5))
        chart.picture(d)
        before = held()
        for _ in range(200):
            chart.picture(d, 320, 180)
        self.assertLessEqual(held(), before)


if __name__ == "__main__":
    unittest.main()
