"""Record how the tracker reads your own saved scans, so a later change can be checked against it.

    python -m tests.scan_snapshot          (re-record after you change reading on purpose)

Fixtures live in tests/fixtures/local/ (ignored by git: they come from your own screenshots, which
can show other players' names). Each <scan>.json is the OCR result of one screenshot; expected.json
holds what read_honey, parse_ocr, count_spots, inventory_layout and merge_pages made of them.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from bss.tracker.inventory_scan import inventory_layout  # noqa: E402
from bss.tracker.ocr_parse import count_spots, merge_pages, parse_ocr, read_honey  # noqa: E402

LOCAL = ROOT / "tests" / "fixtures" / "local"
EXPECTED = LOCAL / "expected.json"


def scan_files():
    return sorted(p for p in LOCAL.glob("*.json") if p.name != EXPECTED.name)


def snapshot():
    """Read every saved OCR result; returns plain JSON-able data."""
    res, pages = {}, {}
    for p in scan_files():
        ocr = json.loads(p.read_text(encoding="utf-8"))
        dets, text = parse_ocr(json.loads(json.dumps(ocr)))
        res[p.stem] = {"honey": read_honey(ocr), "parse": [dets, text],
                       "spots": count_spots(ocr), "layout": inventory_layout(ocr)}
        pages.setdefault(p.stem.rsplit("_", 1)[0], []).append(dets)
    for session, dets in pages.items():
        res["merge " + session] = merge_pages(json.loads(json.dumps(dets)))
    return json.loads(json.dumps(res, sort_keys=True, default=repr))


if __name__ == "__main__":
    EXPECTED.write_text(json.dumps(snapshot(), indent=1, sort_keys=True), encoding="utf-8")
    print(f"Recorded {len(scan_files())} scans to {EXPECTED.relative_to(ROOT)}")
