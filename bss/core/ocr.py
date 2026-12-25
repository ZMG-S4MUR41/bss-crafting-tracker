"""Run the Windows OCR script (bss_ocr.ps1) through PowerShell and collect its JSON.
"""

import json
import os
import subprocess
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path

from bss.paths import OCR_SCRIPT
from bss.tracker.inventory_grid import add_grid
from bss.tracker.ocr_parse import _count_votes, _top_vote, add_count_reads, count_spots


def _require_script():
    """bss_ocr.ps1 next to the tracker is the only copy of the OCR script; it is never rewritten."""
    if not OCR_SCRIPT.exists():
        raise RuntimeError(f"The OCR script is missing: {OCR_SCRIPT.name} should be next to bss_tracker.py.")


def run_ocr(image=None, capture=None, timeout=90, counts=True):
    """Run Windows OCR (through PowerShell) on an image file, or capture the screen first."""
    _require_script()
    args = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(OCR_SCRIPT)]
    args += ["-Capture", str(capture)] if capture else ["-Image", str(image)]
    flags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
    proc = subprocess.run(args, capture_output=True, timeout=timeout, creationflags=flags)
    out = proc.stdout.decode("utf-8", "replace").strip()
    if proc.returncode != 0 or not out.startswith("{"):
        err = proc.stderr.decode("utf-8", "replace").strip().splitlines()
        raise RuntimeError(next((e for e in err if e.strip()), "Windows OCR didn't return any text."))
    result = json.loads(out)
    return read_counts([add_grid(result)])[0] if counts else result


def read_counts(ocrs, timeout=300):
    """Second pass: zoom into every count spot found in these OCR results and read them again."""
    jobs = []
    for o in ocrs:
        spots = count_spots(o)
        if spots and o.get("image"):
            jobs.append((o, spots))
    if not jobs:
        return ocrs
    _require_script()
    spec = Path(tempfile.gettempdir()) / "bss_ocr_crops.json"
    spec.write_text(json.dumps([{"image": o["image"], "rects": [list(r) for r in spots]} for o, spots in jobs]),
                    encoding="utf-8")
    args = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(OCR_SCRIPT), "-Crops", str(spec)]
    flags = 0x08000000 if os.name == "nt" else 0
    try:
        proc = subprocess.run(args, capture_output=True, timeout=timeout, creationflags=flags)
    except subprocess.TimeoutExpired:
        return ocrs  # keep the first pass
    outs = [json.loads(l) for l in proc.stdout.decode("utf-8", "replace").splitlines() if l.startswith("{")]
    for (o, spots), out in zip(jobs, outs):
        reads = out.get("reads") or []
        if isinstance(reads, list) and len(reads) == len(spots):
            add_count_reads(o, spots, [r if isinstance(r, list) else [r] for r in reads])
    return ocrs


def run_ocr_many(paths, progress=None, timeout=600):
    """Read several screenshots in one PowerShell run; progress(done, total) after each."""
    _require_script()
    listing = Path(tempfile.gettempdir()) / "bss_ocr_list.txt"
    listing.write_text("\n".join(str(p) for p in paths), encoding="utf-8")
    args = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(OCR_SCRIPT), "-List", str(listing)]
    flags = 0x08000000 if os.name == "nt" else 0
    proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=flags)
    results, start = [], time.time()
    for raw in proc.stdout:
        line = raw.decode("utf-8", "replace").strip()
        if line.startswith("{"):
            results.append(json.loads(line))
            if progress:
                progress(len(results), len(paths))
        if time.time() - start > timeout:
            proc.kill()
            break
    err = proc.stderr.read().decode("utf-8", "replace").strip().splitlines()
    proc.wait()
    if len(results) != len(paths):
        raise RuntimeError(next((e for e in err if e.strip()), "Windows OCR stopped before reading every screen."))
    if progress:
        try:
            progress(len(paths), len(paths), "counts")  # tell the caller the count pass has started
        except TypeError:
            pass  # a caller that only takes (done, total)
    return read_counts([add_grid(o) for o in results])


def _run_crops(jobs, timeout=300):
    """Run the OCR script's crop reader on [{"image", "rects", "zoom"?}]; one result per job, or []."""
    if not jobs:
        return []
    _require_script()
    spec = Path(tempfile.gettempdir()) / "bss_ocr_recheck.json"
    spec.write_text(json.dumps(jobs), encoding="utf-8")
    args = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(OCR_SCRIPT), "-Crops", str(spec)]
    flags = 0x08000000 if os.name == "nt" else 0
    try:
        proc = subprocess.run(args, capture_output=True, timeout=timeout, creationflags=flags)
    except subprocess.TimeoutExpired:
        return []
    outs = [json.loads(l) for l in proc.stdout.decode("utf-8", "replace").splitlines() if l.startswith("{")]
    return outs if len(outs) == len(jobs) else []


def _spot_for(ocr, name_box):
    """The count spot that belongs to the item title in name_box."""
    best = None
    for x, y, w, h in count_spots(ocr):
        gap = y - name_box["y"]
        if 0 < gap < 4 * max(name_box["h"], 10) and x < name_box["x"] and (best is None or gap < best[0]):
            best = (gap, (x, y, w, h))
    return best[1] if best else None


RECHECK_ZOOMS = (3, 5, 6)


def recheck_counts(merged, ocrs, per_page, budget=120, progress=None):
    """Read every unsure count again, harder: more zoom levels and slightly shifted crops on each screen
    the item was seen on. A clear winner makes the value sure; otherwise it stays flagged for the player."""
    unsure = {d["item"]: d for d in merged if d["item"] != "Honey" and d["confidence"] != "high"}
    many = len(unsure) > 8
    per_item, zooms = (1, (5,)) if many else (2, RECHECK_ZOOMS)  # lots of unsure counts: one quick look each
    seen = Counter()
    jobs, owners = [], []  # one job per screen and zoom level; owners[job][rect] = item
    for page, dets in enumerate(per_page):
        o = ocrs[page] if page < len(ocrs) else {}
        if not o.get("image"):
            continue
        rects, who = [], []
        for pd in dets:
            if pd["item"] not in unsure or not pd.get("name_box") or seen[pd["item"]] >= per_item:
                continue
            spot = pd.get("spot") or _spot_for(o, pd["name_box"])
            if not spot:
                continue
            seen[pd["item"]] += 1
            x, y, w, h = spot
            for r in ([x, y, w, h], [max(0, x - 3), y, w, h], [x + 3, y, w, h], [x, max(0, y - 3), w, h],
                      [x, y + 3, w, h]):
                rects.append(r)
                who.append(pd["item"])
        if rects:
            for z in zooms:
                jobs.append({"image": o["image"], "rects": rects, "zoom": z})
                owners.append(who)
    texts = defaultdict(list)
    start, chunk = time.time(), 4
    for k in range(0, len(jobs), chunk):  # in batches, so a slow PC stops at the time limit with what it has
        left = budget - (time.time() - start)
        if left < 5:
            break
        if progress:
            progress(k, len(jobs))
        for who, out in zip(owners[k:k + chunk], _run_crops(jobs[k:k + chunk], timeout=left)):
            reads = out.get("reads") or []
            if len(reads) == len(who):
                for item, r in zip(who, reads):
                    texts[item] += r if isinstance(r, list) else [r]
    for item, d in unsure.items():
        votes = _count_votes(texts.get(item, []))
        if not votes:
            continue
        top = _top_vote(votes)
        second = max((n for v, n in votes.items() if v != top), default=0)
        need = 2 if many else 4  # fewer reads were taken when many counts were unsure
        if votes[top] >= need and votes[top] >= 2 * second:
            d.update(value=top, confidence="high", sure_after_recheck=True)
            d.pop("conflict", None)
        elif votes[top] >= 1 and votes[top] > votes.get(d["value"], 0):
            d["value"] = top  # a better guess, still flagged
    return merged
