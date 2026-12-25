"""Turn Windows OCR results into items and counts, and combine the screens of a scrolling scan.

Pure functions on the OCR JSON (lines -> words with t/x/y/w/h); no screen, files or UI.
"""

import difflib
import re
from collections import Counter, defaultdict

from bss.tracker.data import ITEMS


# ================================================================ OCR

def _plural_forms(name):
    forms = {name}
    if name.endswith("y") and not name.endswith("ey"):
        forms.add(name[:-1] + "ies")
    elif name.endswith(("x", "sh", "ch")):
        forms.add(name + "es")
    elif not name.endswith("s"):
        forms.add(name + "s")
    return forms


def _key(text):
    return re.sub(r"[^a-z]", "", text.lower())


ALIASES = {_key(form): name for name in ITEMS for form in _plural_forms(name)}
_NUM_RE = re.compile(r"\d{1,3}(?:[,.]\d{3})+|\d+")


def _ocr_number(text):
    t = text.strip().lstrip("xX\u00d7*:").rstrip(".,:;")
    t = re.sub(r"(?<=[\dlI])[rRi';`](?=\d{3}(?!\d))", ",", t)  # a comma read as r, i, ', ; or `
    t = t.translate(str.maketrans({"O": "0", "o": "0", "D": "0", "l": "1", "I": "1", "i": "1", "|": "1", "S": "5"}))
    if _NUM_RE.fullmatch(t):
        return int(re.sub(r"[,.]", "", t))
    return None


def _ocr_count(text):
    """Read an inventory count: "x740", "x3,120", or "have/max" such as "269/500" (gives 269).

    Returns (value, formatted) where formatted says the text looked like a count (an x or a slash),
    or None when it isn't a count.
    """
    t = text.strip().lstrip("-~\u2014\u2013\u2022.,'`\"")
    if "%" in t or "+" in t:
        return None  # "+100%" in a description
    t = re.sub(r"^[^\dxX\u00d7*]{1,2}(?=[xX\u00d7*]['`,.]?\d)", "", t)  # "cX'10487": junk before the x
    t = t.replace("\u00d6", "0").replace("\u00f6", "0")  # "x1Ö487"
    t = re.sub(r"^(?:\d?[<>]|[kK])(?=\d)", "x", t)  # the x read as "k" or "3<" ("k523", "3<131")
    formatted = t[:1] in "xX\u00d7*" or "/" in t
    if t[:1] in "xX\u00d7*":
        t = t[1:].lstrip("-~\u2014.,:;'`*\u2022 kK")  # "x,521", "x.138", "x-372", "*k131"
    t = re.sub(r"(?<=\d)['`J\u00b4](?=\d{1,2}(?!\d))", "", t)  # "4392'3": a stray mark between digits
    if "/" in t:
        t = t.split("/")[0].strip(" )'`")
        if not t:
            return None
    value = _ocr_number(t)
    return None if value is None else (value, formatted)


def _box(words):
    x0 = min(w["x"] for w in words)
    y0 = min(w["y"] for w in words)
    x1 = max(w["x"] + w["w"] for w in words)
    y1 = max(w["y"] + w["h"] for w in words)
    return {"x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0}


def _center(b):
    return b["x"] + b["w"] / 2, b["y"] + b["h"] / 2


def read_honey(ocr):
    """Read the honey counter at the top centre of the game screen ("Honey 3,330,040,082,627 (+2.2M/sec)").

    Uses the zoomed-in OCR pass of the top strip when there is one, then the whole screen. Returns a
    detection, or None when the counter isn't on this screenshot (no guessing from other numbers).
    """
    width, height = ocr.get("width") or 0, ocr.get("height") or 0
    if not width or not height:
        return None

    def at_top(b):
        cx = b["x"] + b["w"] / 2
        return b["y"] < height * 0.16 and width * 0.2 < cx < width * 0.8

    labelled, plain = [], []
    for source in ("top", "lines"):
        # OCR often puts the label and the number on separate lines, so match words by position instead
        words = [w for line in ocr.get(source) or [] for w in line.get("words", []) if at_top(w)]
        labels = [w for w in words if difflib.SequenceMatcher(None, _key(w["t"]), "honey").ratio() >= 0.75
                  and len(_key(w["t"])) <= 7]
        for lab in labels:
            row = sorted((w for w in words if w is not lab and w["x"] > lab["x"]
                          and abs((w["y"] + w["h"] / 2) - (lab["y"] + lab["h"] / 2)) < max(lab["h"], w["h"]) * 0.7
                          and w["x"] - (lab["x"] + lab["w"]) < lab["h"] * 12), key=lambda w: w["x"])
            # digits right after the label, which OCR may split into several words; stop at the rate "(+...)"
            seen, digits, parts = set(), "", []
            for nxt in row:
                if (nxt["x"], nxt["t"]) in seen:
                    continue  # the same word read by two passes
                seen.add((nxt["x"], nxt["t"]))
                t = nxt["t"]
                if t.startswith(("(", "+")) or "/" in t:
                    break
                if parts and nxt["x"] < parts[-1]["x"] + parts[-1]["w"] - 2:
                    continue  # overlaps the previous word
                if parts and nxt["x"] - (parts[-1]["x"] + parts[-1]["w"]) > max(nxt["h"], 8) * 1.5:
                    break
                if not re.fullmatch(r"[\dOolIi,.:;'`rR]+", t):  # commas may be read as ; ' or `
                    if parts:
                        break
                    continue
                digits += t
                parts.append(nxt)
            value = _ocr_number(digits) if digits else None
            if value is not None and value >= 1000:
                labelled.append({"item": "Honey", "value": value, "confidence": "high", "score": 0,
                                 "name_box": _box([lab]), "num_box": _box(parts), "source": source})
        for w in words:
            if w["t"].startswith(("(", "+")) or "/" in w["t"]:
                continue
            value = _ocr_number(w["t"])
            if value is not None and value >= 1_000_000:
                plain.append({"item": "Honey", "value": value, "confidence": "medium", "score": 0,
                              "name_box": None, "num_box": _box([w]), "source": source})
        if labelled:
            break  # the zoomed pass found the counter; trust it over the full-screen pass
    if labelled:
        counts = Counter(d["value"] for d in labelled)
        return max(labelled, key=lambda d: (counts[d["value"]], len(str(d["value"]))))
    if plain:
        return max(plain, key=lambda d: d["value"])
    return None


def _names_and_numbers(ocr):
    """Item titles and count-like numbers found in an OCR result."""
    names, numbers = [], []
    for line in ocr.get("lines", []):
        words = line.get("words", [])
        used = set()
        line_names = []
        for size in (3, 2, 1):
            for i in range(len(words) - size + 1):
                if any(j in used for j in range(i, i + size)):
                    continue
                k = _key(" ".join(w["t"] for w in words[i:i + size]))
                if len(k) < 3:
                    continue
                item = ALIASES.get(k)
                score = 1.0
                if item is None and len(k) >= 5:
                    close = difflib.get_close_matches(k, ALIASES, n=1, cutoff=0.84)
                    if close:
                        item = ALIASES[close[0]]
                        score = difflib.SequenceMatcher(None, k, close[0]).ratio()
                if item == "Honey":  # read from the counter at the top instead (see read_honey)
                    used.update(range(i, i + size))
                elif item:
                    used.update(range(i, i + size))
                    line_names.append({"item": item, "box": _box(words[i:i + size]), "score": score,
                                       "span": (i, i + size)})
        # An item's title stands on its own line. A name inside a description ("Drops a huge Coconut into
        # the field") has other words around it, so it isn't a title.
        for n in line_names:
            others = [w for j, w in enumerate(words) if not (n["span"][0] <= j < n["span"][1])
                      and re.search(r"[A-Za-z]{2,}", w["t"]) and _ocr_count(w["t"]) is None]
            if not others:
                names.append(n)
        i = 0
        while i < len(words):
            if i in used:
                i += 1
                continue
            # A count is sometimes split in two ("x1" "6,335"): join close neighbours that make one number
            best = None
            for size in (3, 2, 1):
                part = words[i:i + size]
                if len(part) < size or any(j in used for j in range(i, i + size)):
                    continue
                close = all(part[k + 1]["x"] - (part[k]["x"] + part[k]["w"]) < max(part[k]["h"], 8) * 0.9
                            for k in range(size - 1))
                got = _ocr_count("".join(w["t"] for w in part)) if close else None
                if got is not None:
                    best = (size, got, part)
                    break
            if best:
                size, (value, formatted), part = best
                numbers.append({"value": value, "box": _box(part), "formatted": formatted,
                                "zoom": any(w.get("z") for w in part),
                                "votes": next((w["votes"] for w in part if w.get("votes")), None),
                                "strength": max((w.get("strength", 0) for w in part), default=0)})
                i += size
            else:
                i += 1

    def dedupe(entries, same):
        out = []
        for e in entries:
            cx, cy = _center(e["box"])
            dup = False
            for o in out:
                ox, oy = _center(o["box"])
                if same(e, o) and abs(cx - ox) < 14 and abs(cy - oy) < 10:
                    if e.get("zoom") or (not o.get("zoom") and len(str(e.get("value", ""))) > len(str(o.get("value", "")))):
                        o.update(e)
                    dup = True
                    break
            if not dup:
                out.append(dict(e))
        return out

    names = dedupe(names, lambda a, b: a["item"] == b["item"])
    numbers = dedupe(numbers, lambda a, b: True)
    return names, numbers


def _row_height(names):
    """Median gap between item titles stacked in one column (about 5 title heights in the game)."""
    gaps = []
    for n in names:
        below = [o["box"]["y"] - n["box"]["y"] for o in names
                 if o is not n and abs(_center(o["box"])[0] - _center(n["box"])[0]) < 160
                 and o["box"]["y"] - n["box"]["y"] > n["box"]["h"] * 2]
        if below:
            gaps.append(min(below))
    gaps.sort()
    return gaps[len(gaps) // 2] if gaps else None


def _row_for(name, rows):
    lh = max(name["box"]["h"], 10)
    return min(max(rows or lh * 5, lh * 3), lh * 8)


def count_spots(ocr):
    """Where each item title's count should be: the bottom-left of its picture. [(x, y, w, h)]"""
    if ocr.get("grid"):
        return [tuple(cell["spot"]) for cell in ocr["grid"] if cell.get("count") is None]
    names, _numbers = _names_and_numbers(ocr)
    rows = _row_height(names)
    words = [w for line in ocr.get("lines", []) for w in line.get("words", [])]
    width, height = ocr.get("width") or 10**5, ocr.get("height") or 10**5
    spots = []
    for n in names:
        if n["item"] == "Honey":
            continue
        b, row = n["box"], _row_for(n, rows)
        cx = b["x"] + b["w"] / 2
        y0, y1 = b["y"] + 0.34 * row, min(height, b["y"] + 0.8 * row)  # just the count, not the picture
        # Stop at the white description area, which would read as a stray "1" once cleaned up
        desc = [w["x"] for w in words if re.search(r"[A-Za-z]{2,}", w["t"]) and w["x"] > cx - 1.6 * row
                and y0 - 0.1 * row < w["y"] < y1]
        x0 = max(0, cx - 2.1 * row)
        x1 = max(0, min([cx - 1.15 * row] + [d - 4 for d in desc]))
        x1 = min(x1, width)
        if x1 - x0 > 10 and y1 - y0 > 8:
            spots.append((int(x0), int(y0), int(x1 - x0), int(y1 - y0)))
    return spots


def _count_votes(texts):
    """Every reading of one count -> Counter {value: votes}."""
    got = [c[0] for c in (_ocr_count(t) for t in texts) if c and c[1]]
    # Weak backup: a count-looking read with stray letters between the digits ("x1f1r280" -> 11280)
    weak = []
    for t in texts:
        m = re.match(r"^\W{0,2}[xX\u00d7*]\W*(.*)$", t.strip())
        if m and _ocr_count(t) is None:
            digits = re.sub(r"\D", "", m.group(1).split("/")[0])
            if len(digits) >= 3 and not digits.startswith("0"):
                weak.append(int(digits))
    votes = Counter()
    for v in weak:
        votes[v] += 0.5
    for v in got:
        votes[v] += 1
        digits = str(v)
        # Outlined digits often gain a stray "1"; a read with an extra 1 also backs the number without it
        for shorter in {digits[:i] + digits[i + 1:] for i, ch in enumerate(digits) if ch == "1"}:
            if shorter and not shorter.startswith("0"):
                votes[int(shorter)] += 0.6
    return votes


def _top_vote(votes):
    return max(votes, key=lambda v: (votes[v], -len(str(v))))  # ties go to the shorter number


def add_count_reads(ocr, spots, reads):
    """Put the zoomed count reads back into the OCR result as words where the counts are."""
    first = [w for line in ocr.get("lines", []) for w in line.get("words", []) if not w.get("z")]
    lines = []
    for (x, y, w, h), texts in zip(spots, reads):
        # Every reading of this count: the zoomed reads plus what the whole-screen pass saw there
        texts = list(texts or []) + [f["t"] for f in first
                                     if x - 6 <= f["x"] <= x + w and y - 6 <= f["y"] <= y + h]
        votes = _count_votes(texts)
        if not votes:
            continue
        value = _top_vote(votes)
        word = {"t": f"x{value}", "x": int(x + 0.1 * w), "y": int(y + 0.3 * h), "w": int(0.5 * w),
                "h": max(8, int(0.4 * h)), "z": True, "votes": dict(votes), "strength": votes[value]}
        lines.append({"text": word["t"], "words": [word]})
    ocr["lines"] = list(ocr.get("lines", [])) + lines
    return ocr


def _grid_items(ocr):
    """Grid View (inventory_grid): the pictures told the items and the digits' shapes the counts. Where those weren't
    clear, the zoomed OCR reads at the item's spot are what there is, and never sure."""
    reads = [w for line in ocr.get("lines", []) for w in line.get("words", []) if w.get("z")]
    found = {}
    for cell in ocr["grid"]:
        x, y, w, h = cell["spot"]
        bx, by, bw, bh = cell["box"]
        known = {"item": cell["item"], "score": 0, "name_box": {"x": bx, "y": by, "w": bw, "h": bh}, "spot": (x, y, w, h)}
        if cell.get("count") is not None:
            found[cell["item"]] = {**known, "value": cell["count"], "confidence": "high",
                                   "num_box": {"x": x, "y": y, "w": w, "h": h}}
            continue
        read = next((r for r in reads if x <= r["x"] < x + w and y <= r["y"] < y + h), None)
        if read is None or cell["item"] in found:
            continue
        found[cell["item"]] = {**known, "value": _top_vote(read["votes"]), "confidence": "medium",
                               "num_box": {k: read[k] for k in "xywh"}, "votes": read["votes"]}
    return found


def parse_ocr(ocr):
    """Match item names to the counts printed next to them.

    Returns detections [{item, value, confidence, name_box, num_box}] and the text that was read.
    """
    names, numbers = _names_and_numbers(ocr)
    rows = _row_height(names)

    pairs = []
    for ni, n in enumerate(names):
        ib = n["box"]
        icx, icy = _center(ib)
        lh = max(ib["h"], 10)
        row = _row_for(n, rows)
        for mi, m in enumerate(numbers):
            nb = m["box"]
            ncx, ncy = _center(nb)
            dy = ncy - icy
            # The game: count at the bottom-left of the item's picture, left of the title and below it
            if (0.2 * row < dy < 0.85 * row and nb["x"] + nb["w"] <= ib["x"] - 0.12 * row
                    and nb["x"] <= ib["x"] - 0.55 * row and ncx > icx - 2.6 * row):
                score = abs(dy - 0.52 * row) + (0 if m["formatted"] else row)
                rank = -1 if m.get("zoom") else (0 if m["formatted"] else 1)  # zoomed reads are the clearest
                sure = m["formatted"] and (not m.get("zoom") or m.get("strength", 0) >= 1.5)  # one lone read: check it
                pairs.append((rank, score, ni, mi, "high" if sure else "medium"))
            # Other layouts: a count on the same line, to the right of the name ("Glue   x510")
            elif abs(dy) < lh * 0.8 and nb["x"] >= ib["x"] + ib["w"] - 6 and m["formatted"]:
                score = (nb["x"] - ib["x"] - ib["w"]) * 0.6
                if score <= lh * 30:
                    pairs.append((2, score, ni, mi, "high"))
    if any(p[0] < 2 for p in pairs):  # the game's layout: ignore numbers further along the same row
        pairs = [p for p in pairs if p[0] < 2]
    pairs.sort(key=lambda p: (p[0], p[1]))
    taken_n, taken_m, found = set(), set(), {}
    for _rank, score, ni, mi, conf in pairs:
        if ni in taken_n or mi in taken_m:
            continue
        item = names[ni]["item"]
        if item in found:  # pairs are in order of preference
            continue
        taken_n.add(ni)
        taken_m.add(mi)
        if names[ni]["score"] < 0.95 and conf == "high":
            conf = "medium"
        found[item] = {"item": item, "value": numbers[mi]["value"], "confidence": conf, "score": score,
                       "name_box": names[ni]["box"], "num_box": numbers[mi]["box"]}
        if numbers[mi].get("votes"):
            found[item]["votes"] = numbers[mi]["votes"]
    if ocr.get("grid"):
        found = _grid_items(ocr)

    honey = read_honey(ocr)
    if honey:
        found["Honey"] = honey
    order = {name: i for i, name in enumerate(ITEMS)}
    detections = sorted(found.values(), key=lambda d: order.get(d["item"], 999))
    text = "\n".join(line.get("text", "") for line in ocr.get("lines", []))
    return detections, text


RANK = {"high": 3, "medium": 2, "guess": 1}


def merge_pages(page_detections):
    """Combine the items found on each screen of a scrolling scan into one list.

    An item seen on several screens keeps the most confident reading; if confident readings
    disagree, it is flagged so the player checks it. Honey is only guessed from the first screen.
    """
    cands = defaultdict(list)
    for page, dets in enumerate(page_detections):
        for d in dets:
            if d["item"] == "Honey" and page > 0:  # only the first screen shows the whole honey counter
                continue
            cands[d["item"]].append(dict(d, page=page))
    merged = []
    for item, ds in cands.items():
        counts = Counter(d["value"] for d in ds)
        best = dict(max(ds, key=lambda d: (RANK[d["confidence"]], counts[d["value"]], len(str(d["value"])))))
        strong = {d["value"] for d in ds if RANK[d["confidence"]] >= RANK[best["confidence"]]}
        if len(strong) > 1:
            # Screens disagree: add up every individual read of the count from all screens
            total = Counter()
            for d in ds:
                if RANK[d["confidence"]] >= RANK[best["confidence"]]:
                    for v, n in (d.get("votes") or {d["value"]: 1}).items():
                        total[int(v)] += n
            pick = max(total, key=lambda v: (total[v], -len(str(v))))
            same = [d for d in ds if d["value"] == pick]
            best = dict(same[0]) if same else dict(best, value=pick)
        if len(strong) > 1:
            best["confidence"] = "medium"
            best["conflict"] = True
        merged.append(best)
    order = {name: i for i, name in enumerate(ITEMS)}
    return sorted(merged, key=lambda d: order.get(d["item"], 999))
