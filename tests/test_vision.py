import random
import struct
import tempfile
import time
import unittest
import zlib
from pathlib import Path

from bss.core.capture import write_png
from bss.core.contracts import Frame
from bss.core.png import decode_png, load_png
from bss.core.vision import (DEFAULT_PROFILE, Detector, Strategy, all_ok, check_profile, load_profile,
                             profile_from_dict, register_strategy, resolve_region)
from bss.paths import SCAN_DIR

GREY, YELLOW, DARK, WHITE, RED = (90, 90, 90), (255, 200, 40), (60, 60, 60), (255, 255, 255), (200, 30, 30)


# ================================================================ PNG

def _paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    return a if pa <= pb and pa <= pc else (b if pb <= pc else c)


def encode_png(width, height, pixels, bpp, filters):
    """A PNG with a chosen filter on each row (filters cycles), for testing the decoder."""
    stride, raw, prev = width * bpp, bytearray(), bytes(width * bpp)
    for r in range(height):
        row = pixels[r * stride:(r + 1) * stride]
        kind = filters[r % len(filters)]
        out = bytearray(stride)
        for i in range(stride):
            a = row[i - bpp] if i >= bpp else 0
            b, c = prev[i], (prev[i - bpp] if i >= bpp else 0)
            pred = (0, a, b, (a + b) >> 1, _paeth(a, b, c))[kind]
            out[i] = (row[i] - pred) & 255
        raw += bytes([kind]) + out
        prev = row

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    colour = {3: 2, 4: 6}[bpp]
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, colour, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(raw))) + chunk(b"IEND", b""))


def random_bytes(n, seed):
    rng = random.Random(seed)
    return bytes(rng.randrange(256) for _ in range(n))


class Png(unittest.TestCase):
    def test_round_trip_with_write_png(self):
        frame = Frame.solid(37, 23, GREY).with_rect(5, 4, 10, 6, YELLOW).with_rect(30, 20, 20, 20, RED)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "f.png"
            write_png(path, frame.width, frame.height, frame.bgra)
            got = load_png(path)
        self.assertEqual((got.width, got.height), (37, 23))
        self.assertEqual(got.bgra, frame.bgra)

    def test_every_filter_rgb_and_rgba(self):
        w, h = 13, 10
        for bpp in (3, 4):
            px = random_bytes(w * h * bpp, bpp)
            for filters in ([0], [1], [2], [3], [4], [0, 1, 2, 3, 4]):
                with self.subTest(bpp=bpp, filters=filters):
                    f = decode_png(encode_png(w, h, px, bpp, filters))
                    for y in range(h):
                        for x in range(w):
                            i = (y * w + x) * bpp
                            self.assertEqual(f.pixel(x, y), tuple(px[i:i + 3]))
                            alpha = px[i + 3] if bpp == 4 else 255
                            self.assertEqual(f.bgra[(y * w + x) * 4 + 3], alpha)

    def test_one_pixel_wide_sub(self):
        px = random_bytes(1 * 5 * 3, 9)
        f = decode_png(encode_png(1, 5, px, 3, [1, 3, 4]))
        self.assertEqual([f.pixel(0, y) for y in range(5)], [tuple(px[y * 3:y * 3 + 3]) for y in range(5)])

    def test_unsupported(self):
        with self.assertRaises(ValueError):
            decode_png(b"GIF89a....")
        data = bytearray(encode_png(2, 2, bytes(12), 3, [0]))
        data[24] = 16  # bit depth 16
        with self.assertRaisesRegex(ValueError, "bit depth 16"):
            decode_png(bytes(data))
        data = bytearray(encode_png(2, 2, bytes(12), 3, [0]))
        data[25] = 3  # palette
        with self.assertRaisesRegex(ValueError, "colour type 3"):
            decode_png(bytes(data))
        data = bytearray(encode_png(2, 2, bytes(12), 3, [0]))
        data[28] = 1  # interlaced
        with self.assertRaisesRegex(ValueError, "interlaced"):
            decode_png(bytes(data))

    def test_real_scan_if_present(self):
        scans = sorted(SCAN_DIR.glob("*.png")) if SCAN_DIR.is_dir() else []
        if not scans:
            self.skipTest("no screenshots in bss_scans/")
        start = time.perf_counter()
        f = load_png(scans[0])
        took = time.perf_counter() - start
        self.assertGreater(f.width, 100)
        self.assertGreater(f.height, 100)
        self.assertEqual(len(f.bgra), f.width * f.height * 4)
        self.assertEqual(len(f.pixel(f.width - 1, f.height - 1)), 3)
        self.assertLess(took, 10)


# ================================================================ regions

class Regions(unittest.TestCase):
    def test_fractions_at_two_sizes(self):
        r = {"x": 0.40, "y": 0.05, "w": 0.20, "h": 0.05}
        self.assertEqual(resolve_region(r, 1920, 1080), (768, 54, 384, 54))
        self.assertEqual(resolve_region(r, 1280, 720), (512, 36, 256, 36))

    def test_none_is_whole_frame_and_clipping(self):
        self.assertEqual(resolve_region(None, 100, 50), (0, 0, 100, 50))
        self.assertEqual(resolve_region({"x": 0.9, "y": 0.9, "w": 0.5, "h": 0.5}, 100, 100), (90, 90, 10, 10))
        self.assertIsNone(resolve_region({"x": 1.2, "y": 0.1, "w": 0.1, "h": 0.1}, 100, 100))

    def test_anchor_and_fallback(self):
        r = {"anchor": "pollen", "dx": 0.05, "dy": -0.01, "x": 0.4, "y": 0.02, "w": 0.1, "h": 0.02}
        self.assertEqual(resolve_region(r, 1000, 1000, {"pollen": (0.30, 0.03)}), (350, 20, 100, 20))
        self.assertEqual(resolve_region(r, 1000, 1000, {}), (400, 20, 100, 20))
        self.assertIsNone(resolve_region({"anchor": "pollen", "w": 0.1, "h": 0.1}, 1000, 1000))


# ================================================================ strategies

def run(kind, frame, ctx=None, **spec):
    return Strategy(kind, spec).run(frame, ctx if ctx is not None else {})


class ColourProbe(unittest.TestCase):
    frame = Frame.solid(200, 100, GREY).with_rect(80, 0, 40, 20, WHITE)
    region = {"x": 0.4, "y": 0.0, "w": 0.2, "h": 0.2}

    def test_all_and_any(self):
        pts = [{"x": 0.5, "y": 0.5, "rgb": WHITE, "tol": 10}, {"x": 0.5, "y": 0.5, "rgb": RED, "tol": 10}]
        self.assertFalse(run("colour_probe", self.frame, region=self.region, points=pts))
        self.assertTrue(run("colour_probe", self.frame, region=self.region, points=pts, mode="any"))
        self.assertTrue(run("colour_probe", self.frame, region=self.region, points=pts[:1]))

    def test_whole_frame_and_named_colour(self):
        ctx = {"colours": {"bg": {"rgb": [95, 85, 90], "tol": 10}}}
        self.assertTrue(run("colour_probe", self.frame, ctx, points=[{"x": 0.1, "y": 0.9, "colour": "bg"}]))

    def test_cannot_tell(self):
        self.assertIsNone(run("colour_probe", self.frame, points=[]))
        self.assertIsNone(run("colour_probe", self.frame, region={"anchor": "gone", "w": 0.1, "h": 0.1},
                              points=[{"x": 0.5, "y": 0.5, "rgb": WHITE}]))


class FlatFraction(unittest.TestCase):
    """The inside of the hive wall: one flat colour that changes with the time of day."""
    spec = {"region": {"x": 0, "y": 0, "w": 1, "h": 1}, "step": 5, "brightest": 110}

    def share(self, colour, *rects, **spec):
        frame = Frame.solid(200, 100, colour)
        for rect in rects:
            frame = frame.with_rect(*rect)
        return run("flat_fraction", frame, **self.spec, **spec)

    def test_any_dark_colour_will_do(self):
        for colour in ((20, 20, 21), (16, 12, 24), (55, 47, 72)):
            self.assertEqual(self.share(colour), 1.0)
        self.assertEqual(self.share((90, 170, 250)), 0.0)  # the sky by day

    def test_the_turn_beside_it(self):
        beside = self.share((55, 47, 72), (150, 0, 50, 100, (255, 255, 0)))
        self.assertAlmostEqual(beside, 0.75, places=2)

    def test_near_black_counts_too(self):
        half = (100, 0, 100, 100, (10, 5, 0))
        self.assertAlmostEqual(self.share((55, 47, 72), half), 0.5, places=2)
        self.assertEqual(self.share((55, 47, 72), half, also={"rgb": [15, 15, 15], "tol": 15}), 1.0)


class Meter(unittest.TestCase):
    """The pollen bar: 200 pixels between light ends, the filled part from green to red, the rest grey."""

    def share(self, pixels, colour=(68, 250, 132), rest=(100, 104, 101), ends=(230, 228, 235), **spec):
        frame = Frame.solid(300, 20, ends).with_rect(50, 0, 200, 20, rest).with_rect(50, 0, pixels, 20, colour)
        return run("meter", frame, region={"x": 50 / 300, "y": 0, "w": 200 / 300, "h": 1}, least=0.02,
                   beside=[228, 228, 228, 45], **spec)

    def test_any_colour(self):
        for colour in ((68, 250, 132), (140, 150, 88), (193, 76, 56), (247, 0, 23)):
            self.assertAlmostEqual(self.share(90, colour), 0.45, places=2)

    def test_full(self):
        self.assertEqual(self.share(200, (247, 0, 23)), 1.0)

    def test_almost_empty_is_for_the_text(self):
        self.assertIsNone(self.share(0))
        self.assertIsNone(self.share(2))

    def test_something_else_there(self):
        self.assertIsNone(self.share(90, rest=(23, 72, 31)))
        self.assertIsNone(self.share(90, ends=(16, 12, 24)))


class MeterEmpty(unittest.TestCase):
    """backpack_empty, as the shipped profile has it: the pollen bar grey from end to end."""

    def see(self, part=None, rest=(99, 99, 99), ends=(215, 215, 220)):
        frame = Frame.solid(1920, 1009, (40, 60, 50))
        rx, ry, rw, rh = resolve_region(load_profile().regions["pollen_meter"], 1920, 1009)
        frame = frame.with_rect(rx - 10, ry, rw + 20, rh, ends).with_rect(rx, ry, rw, rh, rest)
        if part:
            left, wide, colour = part
            frame = frame.with_rect(rx + int(left * rw), ry, max(1, int(wide * rw)), rh, colour)
        return load_profile().run("backpack_empty", frame, ocr=lambda *a, **k: self.fail("no text is needed")).value

    def test_grey_from_end_to_end(self):
        for grey in ((99, 99, 99), (97, 110, 121), (112, 101, 98)):  # a little of the game shines through
            self.assertIs(self.see(rest=grey), True)

    def test_any_colour_in_it(self):
        for part in ((0, 0.01, (68, 250, 132)), (0, 0.4, (140, 150, 88)), (0, 1, (247, 0, 23)),
                     (0.5, 0.02, (255, 255, 255))):
            self.assertIs(self.see(part), False, part)

    def test_no_bar_there(self):
        self.assertIsNone(self.see(ends=(40, 60, 50)))  # the game's own picture
        self.assertIs(self.see(rest=(12, 12, 12)), False)  # all dark, like the inside of a hive


class BarFill(unittest.TestCase):
    def bar(self, filled):
        f = Frame.solid(400, 100, GREY).with_rect(100, 10, 200, 10, DARK)
        return f.with_rect(100, 10, int(200 * filled), 10, YELLOW)

    spec = {"region": {"x": 0.25, "y": 0.1, "w": 0.5, "h": 0.1}, "fill": {"rgb": YELLOW, "tol": 20},
            "empty": {"rgb": DARK, "tol": 20}, "samples": 100}

    def test_fill_fractions(self):
        for filled in (0.0, 0.3, 0.75, 1.0):
            with self.subTest(filled=filled):
                self.assertAlmostEqual(run("bar_fill", self.bar(filled), **self.spec), filled, delta=0.02)

    def test_bar_not_on_screen(self):
        self.assertIsNone(run("bar_fill", Frame.solid(400, 100, RED), **self.spec))

    def test_vertical_bar_fills_upwards(self):
        f = Frame.solid(100, 200, GREY).with_rect(40, 0, 20, 200, DARK).with_rect(40, 150, 20, 50, YELLOW)
        spec = dict(self.spec, region={"x": 0.4, "y": 0.0, "w": 0.2, "h": 1.0}, axis="y")
        self.assertAlmostEqual(run("bar_fill", f, **spec), 0.25, delta=0.02)

    def test_below_turns_it_into_yes_no(self):
        self.assertTrue(run("bar_fill", self.bar(0.0), below=0.03, **self.spec))
        self.assertFalse(run("bar_fill", self.bar(0.5), below=0.03, **self.spec))
        self.assertIsNone(run("bar_fill", Frame.solid(400, 100, RED), below=0.03, **self.spec))


def fake_ocr(text, calls=None, scale=1):
    """An OCR callable that 'reads' text as words laid out left to right in the crop."""
    def ocr(crop):
        if calls is not None:
            calls.append((crop.width, crop.height))
        words, x = [], 4
        for t in text.split():
            words.append({"t": t, "x": x * scale, "y": 2 * scale, "w": 10 * len(t) * scale, "h": 12 * scale})
            x += 10 * len(t) + 6
        out = {"lines": [{"text": text, "words": words}] if words else []}
        if scale != 1:
            out.update(width=crop.width * scale, height=crop.height * scale)
        return out
    return ocr


class OcrText(unittest.TestCase):
    frame = Frame.solid(1000, 500, GREY)
    region = {"x": 0.3, "y": 0.1, "w": 0.4, "h": 0.1}

    def test_fuzzy_match(self):
        calls = []
        ctx = {"ocr": fake_ocr("Fire Cannnon", calls)}
        self.assertTrue(run("ocr_text", self.frame, ctx, region=self.region, keywords=["Cannon"]))
        self.assertEqual(calls, [(400, 50)])  # only the region was read

    def test_no_match_and_all_mode(self):
        ctx = {"ocr": fake_ocr("Fire Cannnon")}
        self.assertFalse(run("ocr_text", self.frame, ctx, region=self.region, keywords=["Make Honey"]))
        self.assertFalse(run("ocr_text", self.frame, ctx, keywords=["Fire", "Honey"], mode="all"))
        self.assertTrue(run("ocr_text", self.frame, ctx, keywords=["Fire", "Cannon"], mode="all"))

    def test_multi_word_keywords(self):
        self.assertTrue(run("ocr_text", self.frame, {"ocr": fake_ocr("Press E to Make Honey")},
                            keywords=["Make Honey"]))
        self.assertTrue(run("ocr_text", self.frame, {"ocr": fake_ocr("MakeHoney")}, keywords=["Make Honey"]))

    def test_cannot_tell(self):
        self.assertIsNone(run("ocr_text", self.frame, {}, keywords=["Fire"]))

        def broken(crop):
            raise RuntimeError("OCR script failed")
        self.assertIsNone(run("ocr_text", self.frame, {"ocr": broken}, keywords=["Fire"]))
        self.assertIsNone(run("ocr_text", self.frame, {"ocr": lambda crop: None}, keywords=["Fire"]))

    def test_anchor_from_matched_word(self):
        ctx = {"ocr": fake_ocr("Pollen 1,000/5,000", scale=2)}
        self.assertTrue(run("ocr_text", self.frame, ctx, region=self.region, keywords=["Pollen"], anchor_as="pollen"))
        ax, ay = ctx["anchors"]["pollen"]
        # word at crop (4..64, 2..14) in unscaled pixels; crop starts at (300, 50)
        self.assertAlmostEqual(ax, (300 + 34) / 1000)
        self.assertAlmostEqual(ay, (50 + 8) / 500)


class SceneChanged(unittest.TestCase):
    def test_changed_or_not(self):
        a = Frame.solid(100, 100, GREY)
        b = a.with_rect(0, 0, 100, 60, RED)
        self.assertTrue(run("scene_changed", b, {"prev": a}, threshold=0.5))
        self.assertFalse(run("scene_changed", b, {"prev": a}, threshold=0.7))
        self.assertFalse(run("scene_changed", b, {"prev": a}, region={"x": 0, "y": 0.7, "w": 1, "h": 0.3}))
        self.assertFalse(run("scene_changed", a, {"prev": a}))

    def test_cannot_tell(self):
        a = Frame.solid(100, 100, GREY)
        self.assertIsNone(run("scene_changed", a, {}))
        self.assertIsNone(run("scene_changed", a, {"prev": Frame.solid(50, 50, GREY)}))


# ================================================================ detectors and profiles

@register_strategy("const")
def const(frame, spec, ctx):
    ctx.setdefault("ran", []).append(spec.get("value"))
    return spec.get("value")


def det(combine, *values):
    return Detector("d", [Strategy("const", {"value": v}) for v in values], combine)


class Detectors(unittest.TestCase):
    frame = Frame.solid(10, 10, GREY)

    def test_first_skips_unknown_and_stops_early(self):
        ctx = {}
        r = det("first", None, 0.4, 0.9).run(self.frame, ctx)
        self.assertEqual((r.value, r.strategy_used, r.ok), (0.4, "const", True))
        self.assertEqual(ctx["ran"], [None, 0.4])
        r = det("first", None, None).run(self.frame)
        self.assertEqual((r.value, r.strategy_used, r.ok), (None, None, False))

    def test_all(self):
        self.assertTrue(det("all", True, True).run(self.frame).value)
        self.assertIs(det("all", True, False).run(self.frame).value, False)
        self.assertIs(det("all", None, False).run(self.frame).value, False)  # settled without the unknown
        r = det("all", True, None).run(self.frame)
        self.assertEqual((r.value, r.ok), (None, False))

    def test_any(self):
        self.assertTrue(det("any", False, True).run(self.frame).value)
        self.assertTrue(det("any", None, True).run(self.frame).ok)
        self.assertIs(det("any", False, False).run(self.frame).value, False)
        self.assertFalse(det("any", False, None).run(self.frame).ok)
        self.assertFalse(det("any").run(self.frame).ok)

    def test_bad_config(self):
        with self.assertRaises(ValueError):
            Strategy("no_such_strategy")
        with self.assertRaises(ValueError):
            Detector("d", [], combine="most")


MEASURED = {"backpack_pct", "backpack_empty", "honey", "hive_banner", "hive_converting", "facing_away_from_hive", "cannon_prompt", "hive_prompt", "disconnected", "portal_prompt"}  # checked on real screenshots
NEEDED = {"cannon_prompt", "hive_prompt", "backpack_pct", "health_empty", "disconnected", "scene_changed"}


class Profiles(unittest.TestCase):
    def test_shipped_profile_loads_and_only_measured_detectors_are_calibrated(self):
        p = load_profile()
        self.assertTrue(p.ui_version.startswith("pre-update"))
        self.assertTrue(NEEDED <= set(p.detectors))
        self.assertEqual(set(p.detectors) - set(p.uncalibrated()), MEASURED)
        self.assertEqual([s.kind for s in p.detectors["cannon_prompt"].strategies], ["ocr_text"])  # never E on colour alone
        # every named region and colour the strategies use exists
        frame = Frame.solid(320, 180, GREY)
        for name in p.detectors:
            p.run(name, frame, ocr=fake_ocr(""), prev=frame)

    def test_honey_being_made_is_told_from_the_offer_to_make_it(self):
        """E starts it on "Make Honey" and stops it on "Stop Making Honey", also when the reader loses the "Stop"."""
        p, frame = load_profile(), Frame.solid(320, 180, GREY)

        def says(text):
            return [p.run(name, frame, ocr=fake_ocr(text)).value for name in ("hive_converting", "hive_prompt")]
        for text in ("Stop Making Honey", "Stcp Maklng Honey", "StopMakingHoney", "Stop Making", "Making Honey",
                     "5t0p Maklng Honey", "MakingHoney", "op Making Honey", "Mak1ng Honey", "Making Honev"):
            self.assertIs(says(text)[0], True, text)
        self.assertEqual(says("Make Honey"), [False, True])
        for i in range(len("Make Honey")):  # any letter misread or lost: what is taken for the offer stays one
            for c in ("", *"abcdefghijklmnopqrstuvwxyz1|"):
                text = "Make Honey"[:i] + c + "Make Honey"[i + 1:]
                self.assertIs(says(text)[0], False, text)
        for text in ("E Make Honey", "Press E to Make Honey", "MakeHoney", "Send Trade Request",
                     "To Make Honey, Collect Pollen From Flower Fields"):
            self.assertIs(says(text)[0], False, text)

    def test_a_prompt_that_is_read_badly_is_read_again(self):
        """2026-12-26: only "Make" was read of "Make Honey" before light bees, for 8 seconds, and the way home began anew."""
        p, frame, asked = load_profile(), Frame.solid(320, 180, GREY), []

        def reader(first, clearer):
            def ocr(crop, masks=None):
                asked.append(masks)
                return fake_ocr(clearer if masks else first)(crop)
            return ocr
        for first, clearer, making, offer in (("Make", "Make Make Honey", False, True), ("Make Hy.ey.", "Make Honey", False, True),
                                              ("Making", "Stop Making Honey", True, None), ("Make", "Make", False, False)):
            ocr = reader(first, clearer)
            self.assertIs(p.run("hive_converting", frame, ocr=ocr).value, making, first)
            if offer is not None:
                self.assertIs(p.run("hive_prompt", frame, ocr=ocr).value, offer, first)
        asked.clear()  # and otherwise one look is enough
        for text in ("", "Make Honey", "Stop Making Honey", "Check inside the Stockings", "Send Trade Request"):
            p.run("hive_prompt", frame, ocr=reader(text, text))
        self.assertEqual(asked, [None] * 5)

    def test_check_profile_reports_uncalibrated(self):
        p = load_profile(DEFAULT_PROFILE)
        statuses = check_profile(p, Frame.solid(320, 180, GREY), ocr=fake_ocr(""))
        self.assertEqual({n for n, _ in statuses}, set(p.detectors))
        self.assertTrue(all(s == "uncalibrated" for n, s in statuses if n not in MEASURED))
        self.assertTrue(all(s != "uncalibrated" for n, s in statuses if n in MEASURED))
        self.assertFalse(all_ok(statuses))

    def test_check_profile_ok_and_no_answer(self):
        p = profile_from_dict({
            "ui_version": "test",
            "regions": {"prompt": {"x": 0.3, "y": 0.1, "w": 0.4, "h": 0.1}},
            "detectors": {
                "prompt": {"calibrated": True, "strategies": [{"type": "ocr_text", "region": "prompt",
                                                               "keywords": ["Fire"]}]},
                "bar": {"calibrated": True, "strategies": [{"type": "bar_fill", "region": "prompt",
                                                            "fill": [255, 200, 40], "empty": [60, 60, 60]}]},
                "moved": {"calibrated": True, "strategies": [{"type": "scene_changed"}]},
            }})
        frame = Frame.solid(200, 100, RED)  # no bar colours anywhere
        self.assertEqual(check_profile(p, frame, ocr=fake_ocr("Fire Cannon")),
                         [("prompt", "ok"), ("bar", "no answer"), ("moved", "ok")])
        self.assertEqual(check_profile(p, frame), [("prompt", "no answer"), ("bar", "no answer"), ("moved", "ok")])
        self.assertTrue(all_ok(check_profile(p, frame, ocr=fake_ocr("Fire"), names=["prompt", "moved"])))

    def test_anchor_shared_between_detectors(self):
        p = profile_from_dict({
            "ui_version": "test",
            "detectors": {
                "find_pollen": {"calibrated": True, "strategies": [
                    {"type": "ocr_text", "keywords": ["Pollen"], "anchor_as": "pollen"}]},
                "backpack": {"calibrated": True, "strategies": [
                    {"type": "bar_fill", "region": {"anchor": "pollen", "dx": 0.1, "dy": -0.05, "w": 0.4, "h": 0.1},
                     "fill": [255, 200, 40], "empty": [60, 60, 60], "samples": 40}]},
            }})
        # "Pollen" read at (4..64, 2..14) -> centre (34, 8); bar 5% right of it, half full
        frame = Frame.solid(400, 100, GREY).with_rect(74, 3, 160, 10, DARK).with_rect(74, 3, 80, 10, YELLOW)
        ctx = p.context(ocr=fake_ocr("Pollen"))
        self.assertTrue(p.run("find_pollen", frame, ctx=ctx).value)
        self.assertAlmostEqual(p.run("backpack", frame, ctx=ctx).value, 0.5, delta=0.03)
        self.assertFalse(p.run("backpack", frame).ok)  # no anchor and no fixed fallback


if __name__ == "__main__":
    unittest.main()
