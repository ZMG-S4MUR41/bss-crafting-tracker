"""bss_ocr.ps1 is the only copy of the OCR script: nothing rewrites it."""
import inspect
import unittest
from pathlib import Path
from unittest import mock

import bss.core.ocr as ocr
from bss import paths

ROOT = Path(__file__).resolve().parent.parent


class OcrScript(unittest.TestCase):
    def test_paths_point_at_project_folder(self):
        self.assertEqual(paths.HERE, ROOT)
        self.assertTrue(paths.OCR_SCRIPT.exists())

    def test_no_embedded_copy_and_no_writes(self):
        source = inspect.getsource(ocr)
        self.assertNotIn("OCR_PS1", source)
        self.assertNotIn("OCR_SCRIPT.write_text", source)
        for py in (ROOT / "bss").rglob("*.py"):
            self.assertNotIn("OCR_PS1", py.read_text(encoding="utf-8"), py)

    def test_missing_script_is_a_clear_error(self):
        with mock.patch.object(ocr, "OCR_SCRIPT", ROOT / "no_such_script.ps1"):
            with self.assertRaisesRegex(RuntimeError, "OCR script is missing"):
                ocr.run_ocr(image="x.png")

    def test_script_file_unchanged_by_running(self):
        before = paths.OCR_SCRIPT.read_bytes()
        with mock.patch.object(ocr.subprocess, "run", side_effect=OSError("not running PowerShell in tests")):
            with self.assertRaises(OSError):
                ocr.run_ocr(image="x.png")
        self.assertEqual(paths.OCR_SCRIPT.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
