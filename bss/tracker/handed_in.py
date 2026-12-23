"""The quests the macro handed in, for the tracker's Quests tab: one line each in bss_quests_done.jsonl.

The macro runs in a process of its own, and the tracker may be closed meanwhile or write its own file at any moment.
So the macro only adds lines here, and the tracker adds them to its numbers. In bss_progress.json, beside those numbers,
it keeps a mark of the last line it counted: each counts once, however often the tracker is opened.
"""

import json
import time
import uuid
from pathlib import Path

from bss.paths import HERE

FILE = HERE / "bss_quests_done.jsonl"


def record(giver, quest, path=None, now=None):
    """The macro handed this quest in: giver "Bucko Bee", quest "Picnic"."""
    line = {"id": uuid.uuid4().hex, "t": round(time.time() if now is None else now, 1), "giver": giver, "quest": quest}
    with open(path or FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(line) + "\n")


def new_since(mark, path=None):
    """([entry, ...], new mark): what was handed in after the mark, a {"id", "t"} from the last call (None: nothing
    counted yet). A line that is damaged, or still being written, is passed over."""
    try:
        text = Path(path or FILE).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return [], mark
    found = []
    for line in text.splitlines():
        try:
            e = json.loads(line)
            if all(isinstance(e[k], str) for k in ("id", "giver", "quest")) and isinstance(e["t"], (int, float)):
                found.append(e)
        except (ValueError, KeyError, TypeError):
            continue
    if mark:
        at = next((i for i, e in enumerate(found) if e["id"] == mark.get("id")), None)
        # The file was emptied or cut in the meantime: then by the time
        found = found[at + 1:] if at is not None else [e for e in found if e["t"] > mark.get("t", 0)]
    return found, {"id": found[-1]["id"], "t": found[-1]["t"]} if found else mark
