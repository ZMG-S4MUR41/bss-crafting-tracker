"""Screen questions as data-driven detectors, so a BSS UI update means a new profile, not new code.

A detector ("is the cannon prompt up?", "how full is the backpack?") is a list of strategies tried in
order or combined. Each strategy reads one Frame and returns an answer, or None for "can't tell".
Regions, colours, keywords and thresholds all come from a ui_profile JSON file; code holds no pixel
numbers. Nothing here captures the screen or runs OCR itself: frames and the OCR callable are passed in.

Regions are fractions of the game window's inside: {"x": 0.40, "y": 0.05, "w": 0.20, "h": 0.05}.
A region can instead follow an anchor point another detector found (an OCR word, say):
{"anchor": "pollen_word", "dx": 0.02, "dy": -0.01, "w": 0.20, "h": 0.03}, falling back to its own
"x"/"y" when the anchor wasn't found. Anchors are fractional (x, y) points in ctx["anchors"].
"""

import difflib
import json
import re
from collections import Counter
from pathlib import Path

DEFAULT_PROFILE = Path(__file__).resolve().parent.parent / "data" / "ui_profile.json"
STATUSES = ("ok", "uncalibrated", "no answer")


# ================================================================ regions and colours

def resolve_region(region, width, height, anchors=None):
    """Region spec -> pixel rect (x, y, w, h) clipped to the frame, or None if it can't be placed.

    No region (None) means the whole frame.
    """
    if region is None:
        return 0, 0, width, height
    fx, fy = region.get("x"), region.get("y")
    name = region.get("anchor")
    if name and anchors and name in anchors:
        ax, ay = anchors[name]
        fx, fy = ax + region.get("dx", 0.0), ay + region.get("dy", 0.0)
    if fx is None or fy is None:
        return None  # anchored region whose anchor wasn't found, with no fixed fallback
    x, y = round(fx * width), round(fy * height)
    w, h = max(1, round(region.get("w", 0.0) * width)), max(1, round(region.get("h", 0.0) * height))
    x0, y0, x1, y1 = max(0, x), max(0, y), min(width, x + w), min(height, y + h)
    if x1 <= x0 or y1 <= y0:
        return None
    return x0, y0, x1 - x0, y1 - y0


def _region(spec, ctx):
    """The strategy's region: a name from the profile's region table or an inline dict."""
    region = spec.get("region")
    if isinstance(region, str):
        table = ctx.get("regions") or {}
        if region not in table:
            raise ValueError(f"unknown region {region!r}")
        region = table[region]
    return region


def _colour(value, ctx, default_tol=30):
    """(rgb, tol) from [r, g, b], {"rgb": [...], "tol": n} or a name in the profile's colour table."""
    if isinstance(value, str):
        table = ctx.get("colours") or {}
        if value not in table:
            raise ValueError(f"unknown colour {value!r}")
        value = table[value]
    if isinstance(value, dict):
        return tuple(value["rgb"]), value.get("tol", default_tol)
    return tuple(value), default_tol


def _near(px, rgb, tol):
    return max(abs(px[0] - rgb[0]), abs(px[1] - rgb[1]), abs(px[2] - rgb[2])) <= tol


def _key(text):
    return re.sub(r"[^a-z]", "", text.lower())  # same normalising as ocr_parse._key


# ================================================================ strategies

STRATEGIES = {}


def register_strategy(name, fn=None):
    """Add a strategy type: fn(frame, spec, ctx) -> answer or None. Usable as a decorator."""
    if fn is None:
        return lambda f: register_strategy(name, f)
    STRATEGIES[name] = fn
    return fn


@register_strategy("colour_probe")
def colour_probe(frame, spec, ctx):
    """Check pixels against expected colours. Points are fractions of the region (or the frame).

    spec: {"points": [{"x", "y", "rgb", "tol"}], "mode": "all"|"any", "region"?}
    """
    rect = resolve_region(_region(spec, ctx), frame.width, frame.height, ctx.get("anchors"))
    points = spec.get("points") or []
    if rect is None or not points:
        return None
    rx, ry, rw, rh = rect
    hits = []
    for p in points:
        x, y = rx + min(rw - 1, int(p["x"] * rw)), ry + min(rh - 1, int(p["y"] * rh))
        rgb, tol = _colour(p.get("colour", p.get("rgb")), ctx, spec.get("tol", 30))
        hits.append(_near(frame.pixel(x, y), rgb, p.get("tol", tol)))
    return any(hits) if spec.get("mode", "all") == "any" else all(hits)


@register_strategy("colour_fraction")
def colour_fraction(frame, spec, ctx):
    """Fraction 0..1 of a grid of sample points in the region that match a colour.

    spec: {"region", "colour", "step": 12, "above"?: 0.6}. With "above" the answer is yes/no.
    """
    rect = resolve_region(_region(spec, ctx), frame.width, frame.height, ctx.get("anchors"))
    if rect is None or "colour" not in spec:
        return None
    rx, ry, rw, rh = rect
    rgb, tol = _colour(spec["colour"], ctx)
    step = max(1, int(spec.get("step", 12)))
    n = hit = 0
    for y in range(ry, ry + rh, step):
        for x in range(rx, rx + rw, step):
            n += 1
            hit += _near(frame.pixel(x, y), rgb, tol)
    if not n:
        return None
    frac = hit / n
    return frac > spec["above"] if "above" in spec else frac


@register_strategy("flat_fraction")
def flat_fraction(frame, spec, ctx):
    """Fraction 0..1 of a grid of sample points in the region that have its commonest colour, whichever that is.

    spec: {"region", "step": 12, "tol": 8, "brightest"?: 110, "also"?: a colour}. brightest: that colour doesn't count
    when it is lighter than this. also: points of this colour count too.
    """
    rect = resolve_region(_region(spec, ctx), frame.width, frame.height, ctx.get("anchors"))
    if rect is None:
        return None
    rx, ry, rw, rh = rect
    step, tol = max(1, int(spec.get("step", 12))), spec.get("tol", 8)
    points = [tuple(frame.pixel(x, y)[:3]) for y in range(ry, ry + rh, step) for x in range(rx, rx + rw, step)]
    if not points:
        return None
    (r, g, b), _n = Counter(tuple(v // 6 for v in p) for p in points).most_common(1)[0]
    near = [p for p in points if abs(p[0] // 6 - r) <= 1 and abs(p[1] // 6 - g) <= 1 and abs(p[2] // 6 - b) <= 1]
    mean = [sum(p[i] for p in near) / len(near) for i in range(3)]
    known = [(mean, tol)] if max(mean) <= spec.get("brightest", 255) else []
    if "also" in spec:
        known.append(_colour(spec["also"], ctx))
    return sum(any(_near(p, rgb, t) for rgb, t in known) for p in points) / len(points)


@register_strategy("bar_fill")
def bar_fill(frame, spec, ctx):
    """How full a bar is, 0..1, sampling along a line through the region.

    spec: {"region", "fill", "empty"?, "axis": "x"|"y", "line": 0.5, "samples": 50, "min_seen": 0.1}
    The answer is fill / (fill + empty) samples when an empty colour is given, else fill / samples.
    None when too few samples look like the bar at all (min_seen), i.e. the bar isn't on screen.
    """
    rect = resolve_region(_region(spec, ctx), frame.width, frame.height, ctx.get("anchors"))
    if rect is None or "fill" not in spec:
        return None
    rx, ry, rw, rh = rect
    fill, fill_tol = _colour(spec["fill"], ctx)
    empty = _colour(spec["empty"], ctx) if spec.get("empty") is not None else None
    vertical = spec.get("axis", "x") == "y"
    length = rh if vertical else rw
    n = max(1, min(length, spec.get("samples", 50)))
    across = spec.get("line", 0.5)
    filled = empties = 0
    for i in range(n):
        along = int((i + 0.5) * length / n)
        if vertical:
            x, y = rx + min(rw - 1, int(across * rw)), ry + rh - 1 - along  # vertical bars fill upwards
        else:
            x, y = rx + along, ry + min(rh - 1, int(across * rh))
        px = frame.pixel(x, y)
        if _near(px, fill, fill_tol):
            filled += 1
        elif empty and _near(px, *empty):
            empties += 1
    if filled + empties < max(1, spec.get("min_seen", 0.1) * n):
        return None
    return filled / (filled + empties) if empty else filled / n


@register_strategy("meter")
def meter(frame, spec, ctx):
    """How full a bar is whose filled part is one flat colour, whichever, from the left, and whose rest is grey.

    spec: {"region": the bar without its frame, "line": 0.5, "tol": 12, "least"?: 0.02, "beside"?: [r, g, b, tol]}
    None when the region doesn't look like such a bar, or it is less than `least` full (too little to measure).
    beside: the colour just outside both its ends, as a sign that the bar is where it should be.
    """
    row, tol = _meter_row(frame, spec, ctx), spec.get("tol", 12)
    if row is None or max(row[0][:3]) - min(row[0][:3]) < 40:
        return None  # grey from the start: (almost) empty
    rw = len(row)
    full = next((i for i, px in enumerate(row) if not _near(px, row[0], tol)), rw)
    rest = row[full + 1:]  # the pixel between them can be a mix
    if any(max(px[:3]) - min(px[:3]) > 40 or max(px[:3]) > 170 for px in rest):
        return None
    share = full / rw
    return share if share >= spec.get("least", 0.0) else None


def _meter_row(frame, spec, ctx):
    """The pixels along a bar, or None where its ends don't have the colour beside it."""
    rect = resolve_region(_region(spec, ctx), frame.width, frame.height, ctx.get("anchors"))
    if rect is None:
        return None
    rx, ry, rw, rh = rect
    y = ry + min(rh - 1, int(spec.get("line", 0.5) * rh))
    if "beside" in spec:
        *rgb, near = spec["beside"]
        if not all(0 <= x < frame.width and _near(frame.pixel(x, y), rgb, near) for x in (rx - 4, rx + rw + 3)):
            return None
    return [frame.pixel(x, y) for x in range(rx, rx + rw)]


@register_strategy("meter_empty")
def meter_empty(frame, spec, ctx):
    """Whether such a bar has no filled part at all: grey all along. None when it isn't on the screen.

    spec: as for meter, and "grey": [darkest, lightest] of the empty part. The bar is a little see-through.
    """
    row = _meter_row(frame, spec, ctx)
    if row is None:
        return None
    low, high = spec.get("grey", (0, 255))
    return all(max(px[:3]) - min(px[:3]) <= 40 and low <= min(px[:3]) and max(px[:3]) <= high for px in row)


def _ocr_words(result):
    return [line.get("words", []) for line in (result or {}).get("lines", [])]


@register_strategy("ocr_text")
def ocr_text(frame, spec, ctx):
    """Whether keywords are printed in the region, read by the injected OCR callable.

    spec: {"region", "keywords": [...], "mode": "any"|"all", "threshold": 0.8, "thresholds"?, "clearer"?, "anchor_as"?}
    "thresholds": {keyword: its own threshold}.
    "clearer": {"with": "mak", "without": "honey", "masks": [levels]}: what is read has the one in it but not the other,
    so it was read badly: once more, the bright letters alone too.
    ctx["ocr"](frame_crop) must return the tracker's OCR JSON (lines -> words with t/x/y/w/h in the
    crop's pixels). Keywords may be several words ("Make Honey"); matching is fuzzy (difflib ratio).
    With "anchor_as", the first matched word's centre is saved as an anchor for later regions.
    """
    ocr = ctx.get("ocr")
    keywords = spec.get("keywords") or []
    rect = resolve_region(_region(spec, ctx), frame.width, frame.height, ctx.get("anchors"))
    if ocr is None or rect is None or not keywords:
        return None
    rx, ry, rw, rh = rect
    crop, clearer = frame.crop(rx, ry, rw, rh), spec.get("clearer")
    result = _call_ocr(ocr, crop, spec.get("masks"))
    if not isinstance(result, dict):
        return None
    if clearer:
        text = "".join(_key(w.get("t", "")) for words in _ocr_words(result) for w in words)
        if clearer["with"] in text and clearer["without"] not in text:
            again = _call_ocr(ocr, crop, clearer["masks"])
            result = again if isinstance(again, dict) else result
    # OCR may have read an upscaled copy; its width/height say so
    sx = rw / result["width"] if result.get("width") else 1.0
    sy = rh / result["height"] if result.get("height") else 1.0
    found = []
    for kw in keywords:
        threshold = spec.get("thresholds", {}).get(kw, spec.get("threshold", 0.8))
        target, size = _key(kw), len(kw.split())
        best = None
        for words in _ocr_words(result):
            for i in range(len(words)):
                for span in {size, 1}:  # OCR may read "Make Honey" as one word or two
                    part = words[i:i + span]
                    if len(part) < span:
                        continue
                    ratio = difflib.SequenceMatcher(None, _key(" ".join(w.get("t", "") for w in part)), target).ratio()
                    if ratio >= threshold and (best is None or ratio > best[0]):
                        best = (ratio, part)
        found.append(best)
    hit = any(found) if spec.get("mode", "any") == "any" else all(found)
    name = spec.get("anchor_as")
    if hit and name:
        part = next(f[1] for f in found if f)
        x0, y0 = min(w["x"] for w in part), min(w["y"] for w in part)
        x1, y1 = max(w["x"] + w["w"] for w in part), max(w["y"] + w["h"] for w in part)
        ctx.setdefault("anchors", {})[name] = ((rx + (x0 + x1) / 2 * sx) / frame.width,
                                               (ry + (y0 + y1) / 2 * sy) / frame.height)
    return hit


_RATIO = re.compile(r"(\d[\d,.]*)\s*/\s*(\d[\d,.]*)")
_NUMBER = re.compile(r"\d{1,3}(?:[,;'`]\d{3})+|\d+")  # OCR reads some commas as ; ' or `


def _ocr_lines(frame, spec, ctx):
    """Text lines OCR reads in the strategy's region, or None when it can't be read."""
    ocr = ctx.get("ocr")
    rect = resolve_region(_region(spec, ctx), frame.width, frame.height, ctx.get("anchors"))
    if ocr is None or rect is None:
        return None
    crop = frame.crop(*rect)
    if spec.get("pad"):
        crop = _padded(crop, int(spec["pad"]), tuple(spec.get("pad_rgb", (90, 90, 90))))
    result = _call_ocr(ocr, crop, spec.get("masks"))
    if not isinstance(result, dict):
        return None
    return [line.get("text") or " ".join(w.get("t", "") for w in line.get("words", []))
            for line in result.get("lines", [])]


def _padded(frame, margin, rgb):
    """The frame inside a plain border: Windows OCR reads text touching the edge less reliably."""
    from bss.core.contracts import Frame
    w, h = frame.width + 2 * margin, frame.height + 2 * margin
    buf = bytearray(Frame.solid(w, h, rgb).bgra)
    for y in range(frame.height):
        d = ((y + margin) * w + margin) * 4
        buf[d:d + frame.width * 4] = frame.bgra[y * frame.width * 4:(y + 1) * frame.width * 4]
    return Frame(w, h, bytes(buf))


def _call_ocr(ocr, crop, masks=None):
    """Run the OCR callable, asking for extra bright-text passes when the spec lists mask levels."""
    try:
        if masks:
            try:
                return ocr(crop, masks=masks)
            except TypeError:  # an OCR callable without mask support
                pass
        return ocr(crop)
    except Exception:
        return None


def _int(text):
    digits = re.sub(r"[^\d]", "", text)
    return int(digits) if digits else None


@register_strategy("ocr_ratio")
def ocr_ratio(frame, spec, ctx):
    """A printed "amount/capacity" (the pollen bar's "1,234/5,000") as amount / capacity, 0..1.

    spec: {"region", "min_capacity"?: 1, "masks"?: [levels], "pad"?: px, "pad_rgb"?: [r, g, b]}. The most common reading wins when OCR reads it more than once.
    None when no such text is found, or the amount is above the capacity (a misread).
    """
    lines = _ocr_lines(frame, spec, ctx)
    if lines is None:
        return None
    votes = {}
    for text in lines:
        for a, b in _RATIO.findall(text.replace(" ", "")):
            amount, cap = _int(a), _int(b)
            if amount is None or not cap or cap < spec.get("min_capacity", 1) or amount > cap:
                continue
            votes[(amount, cap)] = votes.get((amount, cap), 0) + 1
    if not votes:
        return None
    amount, cap = max(votes, key=lambda k: (votes[k], k[1]))
    return amount / cap


@register_strategy("ocr_number")
def ocr_number(frame, spec, ctx):
    """The longest number printed in the region (the honey counter), as an int.

    spec: {"region", "after"?: "Honey"}: with "after", only the text following that word on a line counts.
    """
    lines = _ocr_lines(frame, spec, ctx)
    if lines is None:
        return None
    after = _key(spec["after"]) if spec.get("after") else None
    best = None
    for text in lines:
        if after:
            words = text.split()
            idx = next((i for i, w in enumerate(words) if _key(w) == after), None)
            if idx is None:
                continue
            text = " ".join(words[idx + 1:])
        for m in _NUMBER.findall(text):
            if best is None or len(m) > len(best):
                best = m
    return _int(best) if best else None


@register_strategy("scene_changed")
def scene_changed(frame, spec, ctx):
    """Whether the region changed a lot since ctx["prev"] (a Frame of the same size).

    spec: {"region"?, "threshold": 0.3, "step": 4, "pixel_delta": 60}. Samples every step-th pixel
    like capture.changed_fraction.
    """
    prev = ctx.get("prev")
    if prev is None or (prev.width, prev.height) != (frame.width, frame.height):
        return None
    rect = resolve_region(_region(spec, ctx), frame.width, frame.height, ctx.get("anchors"))
    if rect is None:
        return None
    return changed_fraction(frame, prev, rect, spec.get("step", 4), spec.get("pixel_delta", 60)) \
        > spec.get("threshold", 0.3)


def changed_fraction(a, b, rect, step=4, pixel_delta=60):
    """Share of sampled pixels in a rect that clearly differ between two Frames of the same size."""
    rx, ry, rw, rh = rect
    width, pa, pb = a.width, a.bgra, b.bgra
    changed = total = 0
    for y in range(ry, ry + rh, step):
        row = y * width * 4
        for x in range(rx, rx + rw, step):
            i = row + x * 4
            total += 1
            if abs(pa[i] - pb[i]) + abs(pa[i + 1] - pb[i + 1]) + abs(pa[i + 2] - pb[i + 2]) > pixel_delta:
                changed += 1
    return changed / max(1, total)


# ================================================================ detectors

class Strategy:
    """One configured strategy: its type plus its spec. "below"/"above" turn a number into True/False."""

    def __init__(self, kind, spec=None):
        if kind not in STRATEGIES:
            raise ValueError(f"unknown strategy type {kind!r}")
        self.kind, self.spec = kind, dict(spec or {})

    def run(self, frame, ctx):
        value = STRATEGIES[self.kind](frame, self.spec, ctx)
        if value is None:
            return None
        if "below" in self.spec:
            return value < self.spec["below"]
        if "above" in self.spec:
            return value > self.spec["above"]
        return value


class DetectorResult:
    def __init__(self, name, value, strategy_used, ok):
        self.name, self.value, self.strategy_used, self.ok = name, value, strategy_used, ok

    def __repr__(self):
        return f"DetectorResult({self.name!r}, {self.value!r}, {self.strategy_used!r}, ok={self.ok})"


class Detector:
    """A named screen question answered by strategies.

    combine "first": the first strategy with an answer wins.
    combine "all" / "any": three-valued AND / OR over True/False answers; a strategy that can't tell
    only matters when it could change the result.
    """

    COMBINES = ("first", "all", "any")

    def __init__(self, name, strategies, combine="first", calibrated=True, note=""):
        if combine not in self.COMBINES:
            raise ValueError(f"unknown combine {combine!r}")
        self.name, self.strategies, self.combine = name, list(strategies), combine
        self.calibrated, self.note = calibrated, note

    def run(self, frame, ctx=None):
        ctx = {} if ctx is None else ctx
        if self.combine == "first":  # stop at the first answer: OCR is slow
            for s in self.strategies:
                value = s.run(frame, ctx)
                if value is not None:
                    return DetectorResult(self.name, value, s.kind, True)
            return DetectorResult(self.name, None, None, False)
        answers = [(s.kind, s.run(frame, ctx)) for s in self.strategies]
        known = [(k, bool(v)) for k, v in answers if v is not None]
        used = "+".join(k for k, _ in known) or None
        decider = self.combine == "any"  # AND is settled by a False, OR by a True
        if any(v == decider for _, v in known):
            return DetectorResult(self.name, decider, used, True)
        if known and len(known) == len(answers):
            return DetectorResult(self.name, not decider, used, True)
        return DetectorResult(self.name, None, used, False)

    def __repr__(self):
        return f"Detector({self.name!r}, {[s.kind for s in self.strategies]}, combine={self.combine!r})"


# ================================================================ profiles

class Profile:
    """Every region, colour, keyword and threshold for one UI version, as loaded from JSON."""

    def __init__(self, ui_version, detectors, regions=None, colours=None, note=""):
        self.ui_version, self.detectors = ui_version, dict(detectors)
        self.regions, self.colours, self.note = dict(regions or {}), dict(colours or {}), note

    def context(self, ocr=None, prev=None, anchors=None):
        return {"ocr": ocr, "prev": prev, "anchors": dict(anchors or {}),
                "regions": self.regions, "colours": self.colours}

    def run(self, name, frame, ocr=None, prev=None, anchors=None, ctx=None):
        """Run one detector. Pass the same ctx to several calls to share anchors between them."""
        if name not in self.detectors:
            raise KeyError(f"no detector {name!r} in profile {self.ui_version!r}")
        return self.detectors[name].run(frame, ctx if ctx is not None else self.context(ocr, prev, anchors))

    def uncalibrated(self):
        return [n for n, d in self.detectors.items() if not d.calibrated]


def profile_from_dict(data):
    detectors = {}
    for name, d in (data.get("detectors") or {}).items():
        strategies = [Strategy(s["type"], {k: v for k, v in s.items() if k != "type"})
                      for s in d.get("strategies", [])]
        detectors[name] = Detector(name, strategies, d.get("combine", "first"),
                                   bool(d.get("calibrated", False)), d.get("note", ""))
    return Profile(data.get("ui_version", "unknown"), detectors, data.get("regions"), data.get("colours"),
                   data.get("note", ""))


def load_profile(path=None):
    """Build a Profile from a ui_profile JSON file (the shipped one by default)."""
    with open(path or DEFAULT_PROFILE, encoding="utf-8") as f:
        return profile_from_dict(json.load(f))


def check_profile(profile, frame, ocr=None, prev=None, names=None):
    """Start-up check: [(detector name, "ok" | "uncalibrated" | "no answer")].

    Uncalibrated detectors aren't run. scene_changed compares the frame with itself unless prev is
    given, which checks it can answer. The macro should refuse to start unless everything is "ok".
    """
    ctx = profile.context(ocr, prev if prev is not None else frame)
    out = []
    for name in names or profile.detectors:
        det = profile.detectors[name]
        if not det.calibrated:
            out.append((name, "uncalibrated"))
        else:
            out.append((name, "ok" if det.run(frame, ctx).ok else "no answer"))
    return out


def all_ok(statuses):
    return bool(statuses) and all(s == "ok" for _, s in statuses)
