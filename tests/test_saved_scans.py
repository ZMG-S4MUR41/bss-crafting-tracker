"""Your saved scans must still read the same way. Skipped when there are no local fixtures."""
import json
import unittest

from tests.scan_snapshot import EXPECTED, scan_files, snapshot


@unittest.skipUnless(EXPECTED.exists() and scan_files(), "no local scan fixtures (see tests/scan_snapshot.py)")
class SavedScans(unittest.TestCase):
    def test_reads_match_recording(self):
        expected = json.loads(EXPECTED.read_text(encoding="utf-8"))
        got = snapshot()
        self.assertEqual(sorted(got), sorted(expected))
        for key in expected:
            with self.subTest(scan=key):
                self.assertEqual(got[key], expected[key])


if __name__ == "__main__":
    unittest.main()
