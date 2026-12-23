"""The macro's list of quests it handed in, which the tracker counts once each."""

import tempfile
import unittest
from pathlib import Path

from bss.tracker import handed_in


class HandedIn(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "done.jsonl"

    def new(self, mark=None):
        found, mark = handed_in.new_since(mark, self.path)
        return [(e["giver"], e["quest"]) for e in found], mark

    def test_each_counts_once(self):
        self.assertEqual(self.new(), ([], None))  # no file yet
        handed_in.record("Bucko Bee", "Picnic", self.path)
        handed_in.record("Polar Bear", "Extreme Stir-Fry", self.path)
        found, mark = self.new()
        self.assertEqual(found, [("Bucko Bee", "Picnic"), ("Polar Bear", "Extreme Stir-Fry")])
        self.assertEqual(self.new(mark), ([], mark))
        handed_in.record("Bucko Bee", "Picnic", self.path)  # the same quest comes round again
        self.assertEqual(self.new(mark)[0], [("Bucko Bee", "Picnic")])

    def test_a_damaged_line_is_passed_over(self):
        handed_in.record("Bucko Bee", "Picnic", self.path)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write('nonsense\n[1]\n{"id": "x", "t": "late", "giver": "A", "quest": "B"}\n{"id": "half')
        found, mark = self.new()
        self.assertEqual((found, self.new(mark)[0]), ([("Bucko Bee", "Picnic")], []))

    def test_an_emptied_file_does_not_count_again(self):
        handed_in.record("Bucko Bee", "Picnic", self.path, now=100)
        handed_in.record("Bucko Bee", "Clean-up", self.path, now=200)
        _found, mark = self.new()
        self.path.write_text("", encoding="utf-8")
        self.assertEqual(self.new(mark), ([], mark))
        handed_in.record("Bucko Bee", "Abilities", self.path, now=300)
        self.assertEqual(self.new(mark)[0], [("Bucko Bee", "Abilities")])


if __name__ == "__main__":
    unittest.main()
