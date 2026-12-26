"""The OCR strategies that read numbers, and the long-running OCR worker (with a fake PowerShell)."""
import io
import json
import os
import shutil
import threading
import unittest
from pathlib import Path

from bss.core.contracts import Frame
from bss.core.ocr_service import OcrService
from bss.core.vision import STRATEGIES, load_profile

ROOT = Path(__file__).resolve().parent.parent
LOCAL = ROOT / "tests" / "fixtures" / "local"


def lines_ocr(*texts):
    return lambda crop: {"lines": [{"text": t, "words": [{"t": w} for w in t.split()]} for t in texts]}


def run(kind, ocr, **spec):
    return STRATEGIES[kind](Frame.solid(200, 40, (90, 90, 90)), spec, {"ocr": ocr})


class OcrRatio(unittest.TestCase):
    def test_reads_amount_over_capacity(self):
        self.assertEqual(run("ocr_ratio", lines_ocr("Pollen", "0/149,699,072")), 0.0)
        self.assertAlmostEqual(run("ocr_ratio", lines_ocr("74,849,536 / 149,699,072")), 0.5, places=4)

    def test_majority_reading_wins(self):
        r = run("ocr_ratio", lines_ocr("10/100", "10/100", "70/100"))
        self.assertAlmostEqual(r, 0.1)

    def test_misreads_and_nothing_found(self):
        self.assertIsNone(run("ocr_ratio", lines_ocr("500/100")))  # amount above capacity
        self.assertIsNone(run("ocr_ratio", lines_ocr("Pollen")))
        self.assertIsNone(run("ocr_ratio", None))
        self.assertIsNone(run("ocr_ratio", lambda crop: None))
        self.assertIsNone(run("ocr_ratio", lambda crop: 1 / 0))


class OcrNumber(unittest.TestCase):
    def test_longest_number(self):
        self.assertEqual(run("ocr_number", lines_ocr("Honey", "4,285,369,569,798")), 4285369569798)

    def test_after_word(self):
        self.assertEqual(run("ocr_number", lines_ocr("x2 Honey 1,234"), after="Honey"), 1234)
        self.assertIsNone(run("ocr_number", lines_ocr("x2 1,234"), after="Honey"))
        self.assertIsNone(run("ocr_number", lines_ocr("Honey")))


class FakeProc:
    """Stands in for powershell bss_ocr.ps1 -Serve: answers each request line with a JSON line."""

    def __init__(self, answer, ready=True, hang_after=None):
        self.answer, self.hang_after, self.served = answer, hang_after, 0
        self._out_r, self._out_w = os.pipe()
        self.stdout = os.fdopen(self._out_r, "rb")
        self._w = os.fdopen(self._out_w, "wb")
        self.stdin = self
        self.requests, self.killed, self._buf = [], False, b""
        if ready:
            self._send({"ready": True})

    def _send(self, obj):
        self._w.write(json.dumps(obj).encode() + b"\n")
        self._w.flush()

    # stdin side
    def write(self, data):
        self._buf += data

    def flush(self):
        while b"\n" in self._buf:
            line, self._buf = self._buf.split(b"\n", 1)
            if not line.strip():
                self._w.close()
                return
            self.requests.append(line.decode())
            self.served += 1
            if self.hang_after is not None and self.served > self.hang_after:
                continue
            self._send(self.answer(line.decode()))

    def poll(self):
        return 1 if self.killed or self._w.closed else None

    def wait(self, timeout=None):
        return 0

    def kill(self):
        self.killed = True
        if not self._w.closed:
            self._w.close()


class Service(unittest.TestCase):
    def setUp(self):
        self.procs = []

    def popen(self, answer, **kw):
        def make(*args, **kwargs):
            p = FakeProc(answer, **kw)
            self.procs.append(p)
            return p
        return make

    def test_reads_frames_and_paths(self):
        svc = OcrService(popen=self.popen(lambda req: {"width": 4, "height": 2, "lines": [{"text": req}]}))
        self.addCleanup(svc.stop)
        r = svc(Frame.solid(4, 2, (1, 2, 3)))
        self.assertTrue(r["lines"][0]["text"].endswith(".png"))
        self.assertTrue(Path(r["lines"][0]["text"]).exists())  # the crop was written for PowerShell
        self.assertEqual(svc("x.png")["lines"][0]["text"], "x.png")
        self.assertEqual(len(self.procs), 1)  # one worker for every read

    def test_each_worker_has_a_temp_folder_of_its_own(self):
        """bss_ocr.ps1 writes its masks there under fixed names, and up to three workers read at the same time."""
        seen, fake = [], self.popen(lambda req: {"lines": []})
        for _ in range(2):
            svc = OcrService(popen=lambda *a, **kw: seen.append(kw["env"]) or fake(*a, **kw))
            self.addCleanup(svc.stop)
            svc("x.png")
        self.assertNotEqual(seen[0]["TMP"], seen[1]["TMP"])
        self.assertTrue(all(env["TMP"] == env["TEMP"] and Path(env["TMP"]).is_dir() and "PATH" in {k.upper() for k in env}
                            for env in seen))

    def test_masks_go_in_a_json_request(self):
        svc = OcrService(masks=[0.22], popen=self.popen(lambda req: {"lines": [{"text": req}]}))
        self.addCleanup(svc.stop)
        self.assertEqual(json.loads(svc("x.png")["lines"][0]["text"]), {"image": "x.png", "masks": [0.22]})

    def test_error_answer_is_none(self):
        svc = OcrService(popen=self.popen(lambda req: {"error": "bad image"}))
        self.addCleanup(svc.stop)
        self.assertIsNone(svc("x.png"))

    def test_hung_worker_times_out_and_restarts(self):
        svc = OcrService(timeout=0.2, popen=self.popen(lambda req: {"lines": []}, hang_after=0))
        self.addCleanup(svc.stop)
        self.assertIsNone(svc("x.png"))  # no answer: gives up
        self.assertTrue(self.procs[0].killed or self.procs[0].poll() is not None)
        svc("y.png")
        self.assertEqual(len(self.procs), 2)  # started a fresh worker

    def test_worker_that_never_gets_ready(self):
        svc = OcrService(start_timeout=0.2, popen=self.popen(lambda req: {}, ready=False))
        with self.assertRaisesRegex(RuntimeError, "didn't start"):
            svc.start()
        self.assertIsNone(svc("x.png"))  # reads just fail instead of raising

    def test_missing_script(self):
        svc = OcrService(script=ROOT / "no_such_script.ps1", popen=self.popen(lambda req: {}))
        with self.assertRaisesRegex(RuntimeError, "OCR script is missing"):
            svc.start()


@unittest.skipUnless((LOCAL / "hive_empty.png").exists() and shutil.which("powershell"),
                     "needs tests/fixtures/local/hive_empty.png and Windows OCR")
class RealFrame(unittest.TestCase):
    """A real game screenshot (kept out of git): the measured detectors must read it."""

    def test_measured_detectors(self):
        from bss.core.png import load_png
        frame, profile = load_png(LOCAL / "hive_empty.png"), load_profile()
        with OcrService() as svc:
            self.assertEqual(profile.run("backpack_pct", frame, ocr=svc).value, 0.0)
            self.assertGreater(profile.run("honey", frame, ocr=svc).value, 10 ** 12)
            self.assertTrue(profile.run("hive_banner", frame, ocr=svc).value)
            self.assertFalse(profile.run("cannon_prompt", frame, ocr=svc).value)

    @unittest.skipUnless((LOCAL / "cannon_prompt.png").exists() and (LOCAL / "trade_prompt.png").exists(),
                         "needs the local cannon and trade prompt screenshots")
    def test_cannon_prompt_and_not_a_trade_request(self):
        from bss.core.png import load_png
        profile = load_profile()
        with OcrService() as svc:
            self.assertTrue(profile.run("cannon_prompt", load_png(LOCAL / "cannon_prompt.png"), ocr=svc).value)
            self.assertFalse(profile.run("cannon_prompt", load_png(LOCAL / "trade_prompt.png"), ocr=svc).value)


@unittest.skipUnless(shutil.which("powershell"), "needs Windows OCR")
class RealPrompt(unittest.TestCase):
    def test_the_offer_to_make_honey_before_light_bees(self):
        from bss.core.png import load_png
        part = load_png(Path(__file__).parent / "pictures" / "make_honey_bees.png")
        width, height, x, y = 1920, 1009, 768, 55  # where in the game's picture it was
        picture = bytearray(width * height * 4)
        for row in range(part.height):
            at = ((y + row) * width + x) * 4
            picture[at:at + part.width * 4] = part.bgra[row * part.width * 4:(row + 1) * part.width * 4]
        profile, frame = load_profile(), Frame(width, height, bytes(picture))
        with OcrService() as svc:
            self.assertIs(profile.run("hive_prompt", frame, ocr=svc).value, True)
            self.assertIs(profile.run("hive_converting", frame, ocr=svc).value, False)


if __name__ == "__main__":
    unittest.main()
