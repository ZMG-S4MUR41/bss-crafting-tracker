"""The honey of a run as a line graph on black: how much came in an hour, all through the session, and under it when quests
were turned in and Vicious Bees defeated. Over it honey per hour, since the last full hour, in this session, and how many
of those there were.

data() makes the numbers from a run's file (or from the run itself, live.run_summary). layout() says what to draw where,
and picture() draws it, for Discord and for the tracker's Honey tab. That one uses Windows' own drawing in memory, as the
screenshots do: no window, no focus, and the tracker's fonts. The lines are drawn three times as large and made smaller,
which gives them smooth edges.

The honey between two counts is spread evenly over the time between them. What a pause took has no honey in it.
"""

import bisect
import ctypes
import functools
import itertools
import math
import time
from collections import Counter, defaultdict
from ctypes import wintypes

from bss.core.contracts import Frame
from bss.macro.session import believable, short
from bss.tracker.planning import three_digits

MOST_HOURS = 24
WHOLE_S = 55 * 60  # an hour that was measured for less is shown as part of one
RATE_S = 60        # honey per hour from less than this says nothing
# The fonts and text colours of bss/ui/theme.py, which the macro can't import: that would load Tk. A test compares them.
# The two kinds of marks can be told apart on black by the colour-blind too, and have different shapes besides
HEAD, BODY = "Bahnschrift SemiBold", "Segoe UI"
BLACK, GRID, CREAM, MUTED, HONEY, QUEST, BEE = (
    "#000000", "#262626", "#f4f8f1", "#a9b2ad", "#ffc02e", "#199e70", "#3987e5")
GLOW = "#5c4410"   # under the line, where it is highest; it fades to black
WIDTH, HEIGHT = 960, 540  # layout's sizes are for this one
LARGER = 1.3       # and the picture for Discord is this much larger, as it can be opened there (webhook.png halves over 1280)
SLOTS = (300, 600, 900, 1200, 1800, 3600)  # seconds from one point of the line to the next
MOST_POINTS = 30


# -- the numbers

def hour_of(t):
    """When the hour of the clock began that t is in."""
    t = int(t)
    there = time.localtime(t)
    return t - there.tm_min * 60 - there.tm_sec


def began_of(run):
    """When the run began. A file from before that was kept says it to the minute."""
    began = run.get("began")
    return began if began is not None else time.mktime(time.strptime(run["started"], "%Y-%m-%d %H:%M"))


def _spans(marks, starts, a, b):
    """The run seconds a to b as times of day, (from, to) pairs: more than one when a pause lies between. starts: the
    run seconds of the marks."""
    i = max(0, bisect.bisect_right(starts, a) - 1)
    while a < b:
        t, unix = marks[i]
        end = min(b, starts[i + 1]) if i + 1 < len(marks) else b
        if end > a:
            yield unix + a - t, unix + end - t
            a = end
        i += 1


def line(run, marks, starts, begins, ends):
    """(seconds from one point to the next, [(time, honey per hour or None)]): None where nothing was counted, as during a
    pause. The line has a gap there."""
    slot = next((s for s in SLOTS if (ends - begins) / s <= MOST_POINTS), SLOTS[-1])
    honey, measured = defaultdict(float), defaultdict(float)
    for (a, before), (b, after) in itertools.pairwise(run.get("readings") or []):
        made = after - before if believable(before, after) else 0
        for start, end in _spans(marks, starts, a, b):
            i = max(0, math.floor((start - begins) / slot))
            while start < end and begins + i * slot < ends:
                stop = min(end, begins + (i + 1) * slot)
                if stop > start:
                    honey[i] += made * (stop - start) / (b - a)
                    measured[i] += stop - start
                    start = stop
                i += 1
    return slot, [(begins + (i + 0.5) * slot, honey[i] * 3600 / measured[i] if measured.get(i, 0) >= min(RATE_S, slot) else None)
                  for i in range(math.ceil((ends - begins) / slot - 1e-9))]


def data(run, now=None, most=MOST_HOURS):
    """What the chart shows of a run's summary. now: the time, for a run that is still on; None: it is over.

    points: of the line, see line(). quests_at, vicious_at: the times of the marks under it. begins, ends: of all that.
    bars: one for each hour, the last `most` of them, {"at": when it began, "honey": None if nothing was counted in it,
    "measured": seconds, "quests": how many, "names": of these, "vicious": Vicious Bees defeated, "whole": or
    only part of the hour}. older: how many hours came before those. as_of: the last count. The other numbers are for the
    whole session, None if not known (yet). A file from before the bees' times were kept has only how many there were."""
    marks = run.get("marks") or [[0.0, began_of(run)]]
    starts = [t for t, _unix in marks]
    readings, turned_in = run.get("readings") or [], run.get("handed_in") or []
    honey, measured, names = defaultdict(float), defaultdict(float), defaultdict(list)
    for (a, before), (b, after) in itertools.pairwise(readings):
        made = after - before if believable(before, after) else 0  # else a misread, or honey was spent
        for start, end in _spans(marks, starts, a, b):
            while start < end:
                hour = hour_of(start)
                stop = min(end, hour + 3600)
                honey[hour] += made * (stop - start) / (b - a)
                measured[hour] += stop - start
                start = stop
    for at, giver, quest in turned_in:
        names[hour_of(at)].append(f"{giver}: {quest}")
    vicious = Counter(hour_of(at) for at in run.get("vicious") or ())
    as_of = None
    if readings:
        t, unix = marks[max(0, bisect.bisect_left(starts, readings[-1][0]) - 1)]
        as_of = unix + readings[-1][0] - t
    first = hour_of(began_of(run))
    if now is not None:
        hour = hour_of(max(now, as_of or now))
    else:  # the one that ends when the last count comes on the stroke of an hour
        hour = max(first, hour_of(math.ceil(as_of) - 1)) if as_of is not None else first
    latest = hour  # the numbers above the chart are about this one
    if now is None:
        hour = max([hour, *names, *vicious])  # a quest can have been turned in later, or a bee defeated
    bars = []
    while not bars or hour >= first and len(bars) < most:
        bars.append({"at": hour, "honey": honey[hour] if hour in honey else None, "measured": measured.get(hour, 0),
                     "quests": len(names.get(hour, ())), "names": names.get(hour, []),
                     "vicious": vicious[hour], "whole": measured.get(hour, 0) >= WHOLE_S})
        hour = hour_of(hour - 1)  # not 3600 less: that is the same when the clocks are changed
    bars.reverse()
    begins = max(bars[0]["at"], began_of(run))
    ends = max(begins + 60, *([now] if now is not None else [as_of or begins, *(at for at, _g, _q in turned_in),
                                                            *(run.get("vicious") or ())]))
    begins -= begins % 300  # on the stroke of five minutes
    slot, points = line(run, marks, starts, begins, ends)
    return {"bars": bars, "slot": slot, "points": points, "begins": begins, "ends": max(ends, begins + 1800),
            "quests_at": [at for at, _giver, _quest in turned_in if begins <= at <= ends],
            "vicious_at": [at for at in run.get("vicious") or () if begins <= at <= ends],
            "older": max(0, round((bars[0]["at"] - first) / 3600)), "as_of": as_of,
            "running": now is not None, "minutes": run.get("minutes"),
            "per_hour": run["honey_per_hour"] if run.get("measured_seconds", 0) >= RATE_S else None,
            "hour": latest, "this_hour": honey.get(latest), "session": run["honey_gained"] if len(readings) > 1 else None,
            "quests": run.get("events", {}).get("handed_in", 0),
            "vicious": run.get("events", {}).get("vicious_defeated", 0)}


# -- in words

def clock(t):
    return time.strftime("%H:%M", time.localtime(t))


def _count(d, n):
    return short(n) if n is not None else "not yet" if d["running"] else "no count"


def _hour(d):
    """The hour that this_hour is about: "since 12:00", and once the run is over "12:00 to 12:32"."""
    at = clock(d["hour"])
    return f"since {at}" if d["running"] or d["as_of"] is None else f"{at} to {clock(d['as_of'])}"


def fields(d):
    """The five numbers as (name, value) for a Discord message: honey per hour, this hour, this session, quests, Vicious
    Bees."""
    hour = _count(d, d["this_hour"])
    return [("Honey per hour", _count(d, d["per_hour"])),
            ("Honey this hour" if d["running"] else "Honey in the last hour",
             hour if d["this_hour"] is None else f"{hour} ({_hour(d)})"),
            ("Honey this session" if d["running"] else "Honey last session", _count(d, d["session"])),
            ("Quests turned in", str(d["quests"])), ("Vicious Bees", str(d["vicious"]))]


def about(bar):
    """What a bar stands for, in a line."""
    honey = "nothing counted" if bar["honey"] is None else short(bar["honey"])
    minutes = round(bar["measured"] / 60)
    part = f" in {minutes} minute{'' if minutes == 1 else 's'}" if bar["honey"] is not None and not bar["whole"] else ""
    bees = f". {bar['vicious']} Vicious Bee{'' if bar['vicious'] == 1 else 's'} defeated" if bar["vicious"] else ""
    quests = f". Turned in: {', '.join(bar['names'])}" if bar["names"] else ""
    return f"{clock(bar['at'])} to {clock(bar['at'] + 3600)}: {honey}{part}{bees}{quests}"


# -- where everything goes

def _step(top):
    """From one line of the axis to the next: 1, 2 or 5 and noughts, with two or three steps up to top."""
    if top <= 0:
        return 1
    size = 10 ** math.floor(math.log10(top / 3))
    return next(n * size for n in (1, 2, 5, 10) if n * size >= top / 3 * (1 - 1e-9))


def _across(d, w, k):
    """(where the line can begin, where it ends, the pixels of a second)."""
    left, right = 92 * k, w - 34 * k
    return left, right, (right - left) / (d["ends"] - d["begins"])


def bar_at(d, w, x, k=1.0):
    """The hour that x is in, or None."""
    left, right, second = _across(d, w, k)
    at = hour_of(d["begins"] + (x - left) / second)
    return next((b for b in d["bars"] if b["at"] == at), None) if left <= x <= right else None


def _hours(d, w, k):
    """The times that are named under the line: on the hour, or every quarter of one when it is short."""
    second = _across(d, w, k)[2]
    every = next((s for s in (900, 1800, 3600, 7200, 10800, 14400, 21600) if s * second >= 88 * k), 21600)
    first = hour_of(d["begins"])
    times = [first + i * every for i in range(math.ceil((d["ends"] - first) / every) + 1)]
    return [t for t in times if d["begins"] <= t <= d["ends"]]


def _gathered(times, room):
    """[(where, how many)] of marks at these places, those closer than room to each other as one."""
    out = []
    for x in sorted(times):
        if out and x - sum(out[-1]) / len(out[-1]) < room:
            out[-1].append(x)
        else:
            out.append([x])
    return [(sum(xs) / len(xs), len(xs)) for xs in out]


def layout(d, w=WIDTH, h=HEIGHT, k=1.0):
    """What to draw, in this order, colours last but for text: ("rect", x0, y0, x1, y1, colour), ("area", points, floor,
    colour at the top, colour at the floor), ("line", points, width, colour), ("dot" | "diamond", x, y, radius, colour) and
    ("text", x, y, text, pixels, colour, family, "left" | "center" | "right"), y being the top of the text. k: how large, 1
    being right for 960 x 540."""
    out = []

    def text(x, y, words, px, colour=CREAM, family=HEAD, align="left"):
        out.append(("text", round(x), round(y), words, round(px * k), colour, family, align))
    pad, hour = 34 * k, _hour(d)
    text(pad, 22 * k, "Honey per hour", 23, MUTED, BODY)
    text(pad, 50 * k, _count(d, d["per_hour"]), 62)
    for along, name, value in (  # the counts need less room than the honey
            (0.345, hour[0].upper() + hour[1:], _count(d, d["this_hour"])),
            (0.58, "This session" if d["running"] else "Last session", _count(d, d["session"])),
            (0.79, "Quests", str(d["quests"])), (0.9, "Vicious", str(d["vicious"]))):
        x = pad + along * (w - 2 * pad)
        text(x, 22 * k, name, 23, MUTED, BODY)
        text(x, 66 * k, value, 38)

    left, right, second = _across(d, w, k)
    marks = [(name, colour, shape, d[key]) for name, colour, shape, key in (
        ("Quest turned in", QUEST, "dot", "quests_at"), ("Vicious Bee defeated", BEE, "diamond", "vicious_at")) if d[key]]
    top, bottom = 172 * k, h - 92 * k - 30 * k * bool(marks)
    rates = [rate for _t, rate in d["points"] if rate is not None]
    highest = max(rates, default=0)
    step = _step(highest)
    steps = max(1, math.ceil(highest / step - 1e-9))

    def place(t, rate):
        return left + (min(max(t, d["begins"]), d["ends"]) - d["begins"]) * second, bottom - (bottom - top) * rate / (steps * step)
    for i in range(steps + 1):
        y = round(place(d["begins"], i * step)[1])
        out.append(("rect", round(left), y, round(right), y + max(1, round(k)), GRID))
        if i == 0 or highest:
            text(left - 12 * k, y - 15 * k, three_digits(i * step), 22, MUTED, BODY, "right")
    for t in _hours(d, w, k):
        text(place(t, 0)[0], bottom + 8 * k, clock(t), 22, MUTED, BODY, "center")
    if not rates:
        text((left + right) / 2, (top + bottom) / 2 - 16 * k,
             "Nothing counted yet. The first count comes when it makes honey." if d["running"] else
             "Nothing was counted.", 25, MUTED, BODY, "center")

    pieces = [list(piece) for counted, piece in itertools.groupby(d["points"], lambda p: p[1] is not None) if counted]
    for piece in pieces:  # one point alone is as wide as the time it stands for
        half = d["slot"] / 2
        if len(piece) == 1:
            piece[:] = [(piece[0][0] - half, piece[0][1]), (piece[0][0] + half, piece[0][1])]
        spots = [place(*p) for p in piece]
        out += [("area", spots, bottom, GLOW, BLACK), ("line", spots, 3 * k, HONEY)]
    if rates:
        best = max((p for p in d["points"] if p[1] is not None), key=lambda p: p[1])
        for (t, rate), words in ((best, True), (next(p for p in reversed(d["points"]) if p[1] is not None), False)):
            x, y = place(t, rate)
            out += [("dot", x, y, 8 * k, BLACK), ("dot", x, y, 5.5 * k, HONEY)]
            if words:
                x = min(max(x, left + 62 * k), right - 62 * k)
                out.append(("rect", x - 60 * k, y - 40 * k, x + 60 * k, y - 11 * k, BLACK))  # no line through the number
                text(x, y - 40 * k, f"Best {three_digits(rate)}", 24, align="center")

    row = bottom + 53 * k
    for _name, colour, shape, times in marks:
        for x, many in _gathered([place(t, 0)[0] for t in times], 26 * k):
            size = (12 if many > 1 else 8) * k
            out += [(shape, x, row, size + 2.5 * k, BLACK), (shape, x, row, size, colour)]  # apart from its neighbour
            if many > 1:
                text(x, row - 13 * k, str(many), 19, CREAM, HEAD, "center")
    x, foot = pad, h - 38 * k
    for name, colour, shape, _times in marks:
        out.append((shape, x + 8 * k, foot + 15 * k, 8 * k, colour))
        text(x + 24 * k, foot, name, 21, MUTED, BODY)
        x += 205 * k
    if d["as_of"] is not None:
        day = "" if d["running"] else time.strftime("%d %b, ", time.localtime(d["as_of"]))
        text(right, foot, f"Counted {day or 'at '}{clock(d['as_of'])}", 21, MUTED, BODY, "right")
    return out


# -- the picture

class _BitmapInfo(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("width", wintypes.LONG), ("height", wintypes.LONG),
                ("planes", wintypes.WORD), ("bits", wintypes.WORD)] + [
                    (name, wintypes.DWORD) for name in ("compression", "bytes", "x", "y", "used", "important")]


class _Corner(ctypes.Structure):  # TRIVERTEX
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)] + [(c, wintypes.USHORT) for c in ("red", "green", "blue", "alpha")]


FINE = 3  # so much larger the lines are drawn at first


@functools.cache
def _windows():
    """(gdi32, user32), loaded apart from the ones everybody shares (ctypes.windll), whose argument types others set."""
    gdi, user = ctypes.WinDLL("gdi32"), ctypes.WinDLL("user32")
    handle, number, dword = ctypes.c_void_p, ctypes.c_int, wintypes.DWORD
    for dll, name, gives, takes in (
            (gdi, "CreateCompatibleDC", handle, [handle]),
            (gdi, "CreateDIBSection", handle, [handle, handle, wintypes.UINT, handle, handle, dword]),
            (gdi, "CreateFontW", handle, [number] * 5 + [dword] * 8 + [wintypes.LPCWSTR]),
            (gdi, "CreateSolidBrush", handle, [dword]),
            (gdi, "SelectObject", handle, [handle, handle]),
            (gdi, "DeleteObject", number, [handle]),
            (gdi, "DeleteDC", number, [handle]),
            (gdi, "SetBkMode", number, [handle, number]),
            (gdi, "SetTextColor", dword, [handle, dword]),
            (gdi, "SetTextAlign", wintypes.UINT, [handle, wintypes.UINT]),
            (gdi, "TextOutW", number, [handle, number, number, wintypes.LPCWSTR, number]),
            (gdi, "GdiFlush", number, []),
            (gdi, "ExtCreatePen", handle, [dword, dword, handle, dword, handle]),
            (gdi, "Polyline", number, [handle, handle, number]),
            (gdi, "Polygon", number, [handle, handle, number]),
            (gdi, "Ellipse", number, [handle] + [number] * 4),
            (gdi, "CreatePolygonRgn", handle, [handle, number, number]),
            (gdi, "SelectClipRgn", number, [handle, handle]),
            (gdi, "GetStockObject", handle, [number]),
            (gdi, "SetStretchBltMode", number, [handle, number]),
            (gdi, "SetBrushOrgEx", number, [handle, number, number, handle]),
            (gdi, "StretchBlt", number, [handle] + [number] * 4 + [handle] + [number] * 4 + [dword]),
            (gdi, "GdiGradientFill", number, [handle, handle, dword, handle, dword, dword]),
            (user, "FillRect", number, [handle, handle, handle])):
        function = getattr(dll, name)
        function.restype, function.argtypes = gives, takes
    return gdi, user


def _colour(c):
    return int(c[5:7] + c[3:5] + c[1:3], 16)  # Windows has blue first


def _points(points, n=1):
    return (wintypes.POINT * len(points))(*((round(x * n), round(y * n)) for x, y in points))


class _Sheet:
    """A picture in memory that Windows draws on. Everything it takes for that it gives back."""

    def __init__(self, w, h):
        self.gdi, self.user = _windows()
        self.w, self.h, self.bitmap, self.fonts = w, h, None, {}
        self.dc, self.bits = self.gdi.CreateCompatibleDC(None), ctypes.c_void_p()
        info = _BitmapInfo(ctypes.sizeof(_BitmapInfo), w, -h, 1, 32)  # minus: the top row first
        self.bitmap = self.gdi.CreateDIBSection(self.dc, ctypes.byref(info), 0, ctypes.byref(self.bits), None, 0)
        if not self.dc or not self.bitmap:
            self.close()
            raise OSError("Windows gave no room for the picture")
        self.gdi.SelectObject(self.dc, self.bitmap)
        self.gdi.SetBkMode(self.dc, 1)  # nothing behind the letters

    def close(self):
        self.gdi.DeleteDC(self.dc)  # first: what is chosen in it can't be deleted
        for thing in (self.bitmap, *self.fonts.values()):
            self.gdi.DeleteObject(thing)

    def using(self, thing, draw):
        """draw() with a pen or a brush chosen, which goes away after it."""
        before = self.gdi.SelectObject(self.dc, thing)
        draw()
        self.gdi.SelectObject(self.dc, before)
        self.gdi.DeleteObject(thing)

    def rect(self, x0, y0, x1, y1, colour, n=1):
        brush = self.gdi.CreateSolidBrush(_colour(colour))
        self.user.FillRect(self.dc, ctypes.byref(wintypes.RECT(*(round(v * n) for v in (x0, y0, x1, y1)))), brush)
        self.gdi.DeleteObject(brush)

    def line(self, points, wide, colour, n=1):
        look = (wintypes.DWORD * 4)(0, _colour(colour), 0, 0)  # LOGBRUSH: plain, and no hatching
        pen = self.gdi.ExtCreatePen(0x10000, max(1, round(wide * n)), ctypes.byref(look), 0, None)  # round ends and corners
        self.using(pen, lambda: self.gdi.Polyline(self.dc, _points(points, n), len(points)))

    def area(self, points, floor, colour, below, n=1):
        """From the line down to the floor, one colour turning into the other."""
        corners = _points([(points[0][0], floor), *points, (points[-1][0], floor)], n)
        region = self.gdi.CreatePolygonRgn(corners, len(corners), 1)
        self.gdi.SelectClipRgn(self.dc, region)
        top = min(y for _x, y in points)
        ends = (_Corner * 2)(*(_Corner(round(x * n), round(y * n), *(int(c[i:i + 2], 16) << 8 for i in (1, 3, 5)), 0)
                               for x, y, c in ((points[0][0], top, colour), (points[-1][0], floor, below))))
        self.gdi.GdiGradientFill(self.dc, ends, 2, (wintypes.DWORD * 2)(0, 1), 1, 1)  # downwards
        self.gdi.SelectClipRgn(self.dc, None)
        self.gdi.DeleteObject(region)

    def dot(self, x, y, r, colour, n=1):
        self._filled(colour, lambda: self.gdi.Ellipse(self.dc, *(round(v * n) for v in (x - r, y - r, x + r, y + r))))

    def diamond(self, x, y, r, colour, n=1):
        r *= 1.2  # to look as large as a dot
        corners = _points([(x, y - r), (x + r, y), (x, y + r), (x - r, y)], n)
        self._filled(colour, lambda: self.gdi.Polygon(self.dc, corners, 4))

    def _filled(self, colour, draw):
        self.gdi.SelectObject(self.dc, self.gdi.GetStockObject(8))  # no edge
        self.using(self.gdi.CreateSolidBrush(_colour(colour)), draw)

    def smaller(self, other):
        """The other picture, made as large as this one."""
        self.gdi.SetStretchBltMode(self.dc, 4)  # the middle of the points that become one
        self.gdi.SetBrushOrgEx(self.dc, 0, 0, None)
        self.gdi.StretchBlt(self.dc, 0, 0, self.w, self.h, other.dc, 0, 0, other.w, other.h, 0xCC0020)

    def text(self, x, y, words, px, colour, family, align):
        if (family, px) not in self.fonts:  # 4: smooth edges in grey. A font that isn't there is replaced by Windows
            self.fonts[family, px] = self.gdi.CreateFontW(-px, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 4, 0, family)
        self.gdi.SelectObject(self.dc, self.fonts[family, px])
        self.gdi.SetTextColor(self.dc, _colour(colour))
        self.gdi.SetTextAlign(self.dc, {"left": 0, "right": 2, "center": 6}[align])
        self.gdi.TextOutW(self.dc, x, y, words, len(words))

    def frame(self):
        self.gdi.GdiFlush()
        return Frame(self.w, self.h, ctypes.string_at(self.bits, self.w * self.h * 4))


def picture(d, w=round(WIDTH * LARGER), h=round(HEIGHT * LARGER), k=None):
    """The chart as a Frame, for webhook.png. Works on any thread."""
    ops, sheet = layout(d, w, h, k or w / WIDTH), _Sheet(w, h)
    try:
        large = _Sheet(w * FINE, h * FINE)
        try:
            large.rect(0, 0, w, h, BLACK, FINE)
            for kind, *rest in ops:
                if kind != "text":
                    getattr(large, kind)(*rest, FINE)
            sheet.smaller(large)
        finally:
            large.close()
        for kind, *rest in ops:
            if kind == "text":
                sheet.text(*rest)
        return sheet.frame()
    finally:
        sheet.close()
