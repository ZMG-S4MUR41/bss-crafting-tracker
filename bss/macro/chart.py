"""The honey of a run as a chart: a bar for each hour of the clock, and over them honey per hour, since the last full
hour, in this session, the quests turned in and the Vicious Bees defeated.

data() makes the numbers from a run's file (or from the run itself, live.run_summary). layout() says what to draw where,
and two painters draw it: the tracker's Honey tab, and picture() for Discord. That one uses Windows' own drawing in
memory, as the screenshots do: no window, no focus, and the tracker's fonts with smooth edges.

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
# The colours and fonts of bss/ui/theme.py, which the macro can't import: that would load Tk. A test compares them
HEAD, BODY = "Bahnschrift SemiBold", "Segoe UI"
WAX, EDGE, CREAM, MUTED, HONEY, LEAF, POLLEN, INK = (
    "#20383e", "#31505a", "#f4f8f1", "#b3c8ca", "#ffc02e", "#97e08c", "#86ccff", "#14211f")
PALE = "#907c36"   # halfway from WAX to HONEY
WIDTH, HEIGHT = 960, 540  # of the picture; layout's sizes are for this one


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


def data(run, now=None, most=MOST_HOURS):
    """What the chart shows of a run's summary. now: the time, for a run that is still on; None: it is over.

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
    return {"bars": bars, "older": max(0, round((bars[0]["at"] - first) / 3600)), "as_of": as_of,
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
    """(where the bars begin, where they end, the room for each)."""
    left, right = 90 * k, w - 28 * k
    return left, right, (right - left) / max(len(d["bars"]), 6)


def bar_at(d, w, x, k=1.0):
    """The bar over or under x, or None."""
    left, _right, slot = _across(d, w, k)
    i = math.floor((x - left) / slot)
    return d["bars"][i] if 0 <= i < len(d["bars"]) else None


def layout(d, w=WIDTH, h=HEIGHT, k=1.0):
    """What to draw, in this order: ("rect", x0, y0, x1, y1, colour) and ("text", x, y, text, pixels, colour, family,
    "left" | "center" | "right"), y being the top of the text. k: how large, 1 being right for 960 x 540."""
    out, bars = [], d["bars"]

    def text(x, y, words, px, colour=CREAM, family=HEAD, align="left"):
        out.append(("text", round(x), round(y), words, round(px * k), colour, family, align))

    def rect(x0, y0, x1, y1, colour):
        out.append(("rect", round(x0), round(y0), round(x1), round(y1), colour))
    pad = 28 * k
    hour = _hour(d)
    for along, name, value in (  # the counts need less room than the honey
            (0, "Honey per hour", _count(d, d["per_hour"])),
            (0.215, hour[0].upper() + hour[1:], _count(d, d["this_hour"])),
            (0.43, "This session" if d["running"] else "Last session", _count(d, d["session"])),
            (0.645, "Quests turned in", str(d["quests"])), (0.855, "Vicious Bees", str(d["vicious"]))):
        x = pad + along * (w - 2 * pad)
        text(x, 20 * k, name, 23, MUTED, BODY)
        text(x, 50 * k, value, 46)

    left, right, slot = _across(d, w, k)
    more = 29 * k if any(b["vicious"] for b in bars) else 0  # a second row of marks
    top, bottom = 168 * k, h - 108 * k - more
    highest = max((b["honey"] or 0 for b in bars), default=0)
    step = _step(highest)
    steps = max(1, math.ceil(highest / step - 1e-9))

    def y(honey):
        return bottom - (bottom - top) * honey / (steps * step)
    counted = any(b["honey"] is not None for b in bars)
    for i in range(steps + 1):
        line = round(y(i * step))
        rect(left, line, right, line + 1, EDGE)
        if i == 0 or highest:
            text(left - 10 * k, line - 15 * k, three_digits(i * step), 22, MUTED, BODY, "right")
    if not counted:
        text((left + right) / 2, (top + bottom) / 2 - 16 * k,
             "Nothing counted yet. The first count comes when it makes honey." if d["running"] else
             "Nothing was counted.", 25, MUTED, BODY, "center")
    wide = min(slot - 4 * k, 44 * k)
    every = max(1, math.ceil(54 * k / slot))
    best = max(range(len(bars)), key=lambda i: bars[i]["honey"] or 0)
    for i, b in enumerate(bars):
        x, honey = left + slot * (i + 0.5), b["honey"]
        if honey:
            rect(x - wide / 2, min(y(honey), bottom - 2), x + wide / 2, bottom, HONEY if b["whole"] else PALE)
        # The latest only where it has room beside its neighbours: it is among the big numbers too
        if honey and (i == best or i == len(bars) - 1 and slot >= 70 * k):
            text(max(x, left + 30 * k), min(y(honey), bottom - 2) - 31 * k, three_digits(honey), 24, align="center")
        if (len(bars) - 1 - i) % every == 0:
            text(x, bottom + 6 * k, time.strftime("%H", time.localtime(b["at"])), 24, MUTED, BODY, "center")
        for many, colour, under in ((b["quests"], LEAF, 39 * k), (b["vicious"], POLLEN, 39 * k + more)):
            if many:
                half, mark = 13 * k, bottom + under
                rect(x - half, mark, x + half, mark + 26 * k, colour)
                text(x, mark - k, str(many), 22, INK, HEAD, "center")

    x, foot = pad, h - 34 * k
    for colour, words, room in ((HONEY, f"Last {len(bars)} hours" if d["older"] else "Honey in each hour", 217),
                                (PALE, "Part of an hour", 180), (LEAF, "Quests", 105),
                                (POLLEN, "Vicious Bees", 0)):
        rect(x, foot + 8 * k, x + 14 * k, foot + 22 * k, colour)
        text(x + 21 * k, foot, words, 21, MUTED, BODY)
        x += room * k
    if d["as_of"] is not None:
        day = "" if d["running"] else time.strftime("%d %b, ", time.localtime(d["as_of"]))
        text(right, foot, f"Counted {day or 'at '}{clock(d['as_of'])}", 21, MUTED, BODY, "right")
    return out


# -- the picture for Discord

class _BitmapInfo(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("width", wintypes.LONG), ("height", wintypes.LONG),
                ("planes", wintypes.WORD), ("bits", wintypes.WORD)] + [
                    (name, wintypes.DWORD) for name in ("compression", "bytes", "x", "y", "used", "important")]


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
            (user, "FillRect", number, [handle, handle, handle])):
        function = getattr(dll, name)
        function.restype, function.argtypes = gives, takes
    return gdi, user


def _colour(c):
    return int(c[5:7] + c[3:5] + c[1:3], 16)  # Windows has blue first


def picture(d, w=WIDTH, h=HEIGHT):
    """The chart as a Frame, for webhook.png. Works on any thread."""
    gdi, user = _windows()
    dc, bitmap, fonts = gdi.CreateCompatibleDC(None), None, {}
    try:
        bits = ctypes.c_void_p()
        info = _BitmapInfo(ctypes.sizeof(_BitmapInfo), w, -h, 1, 32)  # minus: the top row first
        bitmap = gdi.CreateDIBSection(dc, ctypes.byref(info), 0, ctypes.byref(bits), None, 0)
        if not dc or not bitmap:
            raise OSError("Windows gave no room for the picture")
        gdi.SelectObject(dc, bitmap)
        gdi.SetBkMode(dc, 1)  # nothing behind the letters
        for kind, *rest in [("rect", 0, 0, w, h, WAX), *layout(d, w, h, w / WIDTH)]:
            if kind == "rect":
                *corners, colour = rest
                brush = gdi.CreateSolidBrush(_colour(colour))
                user.FillRect(dc, ctypes.byref(wintypes.RECT(*corners)), brush)
                gdi.DeleteObject(brush)
                continue
            x, y, words, px, colour, family, align = rest
            if (family, px) not in fonts:  # 4: smooth edges in grey. A font that isn't there is replaced by Windows
                fonts[family, px] = gdi.CreateFontW(-px, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 4, 0, family)
            gdi.SelectObject(dc, fonts[family, px])
            gdi.SetTextColor(dc, _colour(colour))
            gdi.SetTextAlign(dc, {"left": 0, "right": 2, "center": 6}[align])
            gdi.TextOutW(dc, x, y, words, len(words))
        gdi.GdiFlush()
        return Frame(w, h, ctypes.string_at(bits, w * h * 4))
    finally:
        gdi.DeleteDC(dc)  # first: what is chosen in it can't be deleted
        for thing in (bitmap, *fonts.values()):
            gdi.DeleteObject(thing)
