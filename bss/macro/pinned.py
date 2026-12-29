"""The quests pinned to the left of the screen, and what they tell without opening the quest menu.

A pinned quest shows its heading, with an x that unpins it, and one bar for everything that is still to be done.
What is done isn't shown any more; of a finished quest there is only "Complete! Talk to Polar Bear." The list is see-through,
so it is read by its words and by where they stand, not by its colours. Nothing in this file clicks: pinning is
quests.QuestMenu.pin, and nothing ever unpins.
"""

import re

from bss.macro import quests as q
from bss.macro.covered import TOP, WIDTH, pins_end, pins_seen

TALL = 700      # so far down from TOP the list is looked for
TEXT_X = 34     # a heading begins left of this; the text of a bar stands in the middle, however long it is
CROSS_X = 232   # the x of each heading
MIDDLE, OFF = 128, 7
FACE = 28       # the giver's picture before the heading: what is read there are no words
SAME_BAR = 17   # the two lines of a bar are 12 to 14 apart, two bars 22 or more
NEXT_BAR = (18, 26)   # from the last line before a bar to its first one
NEXT_HEAD = (26, 33)  # from the last line of a quest to the next heading
GAP = 75        # a bar of two lines that was passed over leaves up to 62
ROOM = 640      # no quest is pinned that would make the list go on below this: it lies over the field
OF_A_BAR = re.compile(r"\d\s*/\s*\d|omplete!")
HEAD, BAR = 28, 35    # about how much of the list a heading takes, and a bar of two lines at most


def cards(lines):
    """[(x, y, right, text)] -> [(heading, [text of each bar], whether a line between them seems to be missing)]."""
    rows = []
    for x, y, right, text in sorted(lines, key=lambda line: (line[1], line[0])):
        text = text.strip()
        if x >= CROSS_X or right <= FACE or not re.search(r"\w", text):
            continue
        if rows and abs(y - rows[-1][1]) <= 6:  # one line read as two pieces
            rows[-1][2], rows[-1][3] = right, f"{rows[-1][3]} {text}"
        else:
            rows.append([x, y, right, text])
    out, before, lines_here = [], None, 0
    for x, y, right, text in rows:
        gap = None if before is None else y - before
        centred = abs((x + right) / 2 - MIDDLE) <= OFF
        task = bool(q.VERB.match(text)) or "omplete" in text
        head = x <= TEXT_X and not task and (gap is None or gap >= NEXT_HEAD[0] - 1) and (
            not centred or gap is None or NEXT_HEAD[0] <= gap <= NEXT_HEAD[1])
        if head:
            out.append([text, [], gap is not None and gap > NEXT_HEAD[1]])
            if out[-1][2] and len(out) > 1:  # what is missing may just as well be the end of the one before
                out[-2][2] = True
            lines_here = 0
        elif out:
            if gap <= SAME_BAR and out[-1][1] and lines_here == 1:
                out[-1][1][-1] += " " + text
                lines_here = 2
            else:
                if not NEXT_BAR[0] <= gap <= NEXT_BAR[1]:
                    out[-1][2] = True
                out[-1][1].append(text)
                lines_here = 1
        before = y
    return [tuple(card) for card in out]


def quest_of(card):
    """The Quest of a card, or None. Its objectives are only the ones left to do; with something of it missing or not
    understood it has more boxes than objectives, so that nothing is taken for done."""
    text, bars, missing = card
    named = q.heading(text, True, True)
    if named is None:
        clean = re.sub(r"^\W+", "", text)
        giver = q.giver_of(clean)
        named = giver, q.HONEY_HUNT if giver == "Honey Bee" else clean
    own = [q.parse_objective(bar) for bar in bars]
    talks = [q._talk_to(o.text) for o in own]
    if any(t is not None for t in talks):
        giver = q.giver_name(named[0])
        if missing or len(own) > 1 or talks[0] and giver and talks[0] != giver:
            # It is all that is left of a finished quest: here it belongs to the next one, whose heading was passed over
            own, missing = [o for o, t in zip(own, talks) if t is None], True
    good = [o for o in own if o.done or q._verb(o.text) and q._shape(q._task(o.text)) or o.kind != "other"]
    return q.Quest(*named, good, len(own) + (missing or not own)) if named[1] else None


def _below(panel, ocr, line):
    """What stands under the last line that was read. A line passed over further up leaves a gap, but not one at the end:
    it is looked for once more, larger. [line] as in cards."""
    y = int(line[1]) + 9
    if y + 20 > panel.height:
        return []
    strip = panel.crop(0, y, CROSS_X, 42)
    result, out = ocr(q.larger(strip, 2)) or {}, []
    k = strip.width / (result.get("width") or 2 * strip.width)
    for words, text in ((x.get("words"), x["text"]) for x in result.get("lines", [])):
        if words and (OF_A_BAR.search(text) or q.VERB.match(text.strip())):
            x, right = words[0]["x"] * k, (words[-1]["x"] + words[-1]["w"]) * k
            if abs((x + right) / 2 - MIDDLE) <= OFF:
                out.append([x, y + sorted(w["y"] for w in words)[len(words) // 2] * k, right, text])
    return sorted(out, key=lambda line: line[1])


def _strip_again(panel, ocr, y, size):
    """The second line of a bar once more, larger: "0/1" comes out as "on" now and then."""
    strip = q.larger(panel.crop(8, max(0, int(y) - 4), CROSS_X, 20), size)
    return " ".join(line["text"] for line in (ocr(strip) or {}).get("lines", []))


def read(frame, ocr):
    """[Quest] of the pinned list, top to bottom; [] with none pinned. None: it can't be told, as there is no picture,
    the quest menu lies over it or nothing could be read."""
    if frame is None or q.blocks(q.QuestMenu._panel(frame)[0]):
        return None
    panel = q.without_colours(frame.crop(0, TOP, WIDTH, min(TALL, frame.height - TOP)))
    result = ocr(panel)
    if result is None:
        return None
    k = WIDTH / (result.get("width") or WIDTH)
    lines = []
    for line in result.get("lines", []):
        words = line.get("words") or []
        if words:
            lines.append([words[0]["x"] * k, sorted(w["y"] for w in words)[len(words) // 2] * k, (words[-1]["x"] + words[-1]["w"]) * k,
                          line["text"]])
    lines = _the_list(sorted(lines, key=lambda line: line[1]))
    for _ in range(3):  # bars at the end, one after the other
        more = _below(panel, ocr, lines[-1]) if lines else []
        if not more:
            break
        lines += more
    for line in lines:
        x, y, right, text = line
        # the last words of a bar are how far it is
        if x < CROSS_X and re.search(r"\w", text) and not re.search(r"/|omplete", text) and abs(
                (x + right) / 2 - MIDDLE) <= OFF and not any(0 < o[1] - y <= SAME_BAR for o in lines):
            again = next((a for a in (_strip_again(panel, ocr, y, size) for size in (2, 3))
                          if OF_A_BAR.search(a)), None)
            line[3] = again or text
    listed = cards(lines)
    if lines and not listed:
        return None  # words, but no quest's: the menu sliding in, or the game behind an empty list
    found = [quest_of(card) for card in listed]
    pins_seen(int(TOP + max(line[1] for line in lines) + 24) if lines else 0)
    return [quest for quest in found if quest]


def _the_list(lines):
    """The lines that belong to it. It begins right under the buttons and has no gaps: words further down are something
    in the game behind it."""
    out = []
    for line in lines:
        if line[1] - (out[-1][1] if out else 0) > (GAP if out else 30):
            break
        out.append(line)
    return out


def named(quests, title):
    """The pinned one with this title, or None."""
    same = q._named([(x, x) for x in quests or ()], title)
    return same[0][1] if len(same) == 1 else None


def asks(o):
    return o.kind, o.field, o.colour, o.mob


def match(o, others):
    """Which of the objectives is this one, or None: by its words, else by what it asks for and how much. Blue Ability and
    Blueberry Tokens ask for the same as far as gathering goes: there the amount tells."""
    def amount(x):
        return x.need or q._amount(q._task(x.text))
    like = [x for x in others if q._same(x.text, o.text) and q._shape(q._task(x.text))]
    if not like:
        like = [x for x in others if o.kind != "other" and asks(x) == asks(o)
                and (amount(x) == amount(o) or not amount(x) or not amount(o))]
    return next((x for x in like if amount(x) == amount(o)), like[0]) if like else None


def update(quests, pinned):
    """The menu's quests brought up to date with the pinned ones, or None when only a look at the menu can tell:
    a quest that wasn't there before, one begun anew, or something that wasn't read well. Quests that aren't pinned
    stay as they were."""
    out = list(quests)
    for p in pinned:
        old = named(quests, p.title)
        if old is None or old.unread or old.aside:
            return None
        if p.done and old.done:
            continue
        if p.done:
            talk = [o for o in p.objectives if q._talk_to(o.text) is not None]
            new = [q.replace(o, done=True, have=o.need) for o in old.objectives] + talk
            out[out.index(old)] = q.replace(old, objectives=new, boxes=len(new))
            continue
        if p.unread:
            return None
        left, new, seen = [o for o in old.objectives if not o.done], [], []
        pairs = [None] * len(old.objectives)
        for which in (match, lambda o, others: next((x for x in others if not o.done and q.may_be(o, x)), None)):
            for i, o in enumerate(old.objectives):
                if pairs[i] is None:
                    pairs[i] = which(o, [x for x in p.objectives if not any(x is s for s in seen)])
                    seen += [pairs[i]] if pairs[i] else []
        for o, now in zip(old.objectives, pairs):
            if now is None:  # isn't shown any more
                new.append(q.replace(o, done=True, have=o.need))
                continue
            if o.done:
                return None
            back = now.have is not None and o.have is not None and now.have < o.have
            if back:
                return None  # misread, or begun anew
            # Not read is None: with the old number it would look as if nothing came of the stay
            new.append(q.replace(o, have=now.have, need=o.need or now.need))
        if len(seen) != len(p.objectives) or len(p.objectives) > len(left):
            return None
        out[out.index(old)] = q.replace(old, objectives=new, boxes=max(old.boxes or 0, len(new)))
    return out


def height(quest):
    """About how much of the list it will take."""
    return HEAD + BAR * max(1, sum(not o.done for o in quest.objectives) + quest.unread)


class Tracker:
    """The quests as the last look at the menu had them, kept up to date from the pinned list. The menu is opened only
    when that isn't enough.

    menu: quests.QuestMenu. read(only): the look at the menu (live.quest_reader). now(): seconds that go on during a
    run. looks(): a picture's pinned quests, or None. log(message)."""

    OFTEN_S = 30 * 60  # quests that aren't pinned get further too
    LOOKS = 3          # pictures of the list before the menu is opened
    ROUGHLY_S = 8 * 60  # so soon after a look at the menu it does without the next one when the list can't be read
    TRIES = 2          # so often in that time the menu is opened to pin the same quest

    def __init__(self, menu, read, looks, now, wait, log=None):
        self.menu, self.full, self.looks, self.now, self.wait = menu, read, looks, now, wait
        self.log = log or (lambda message: None)
        self.quests, self.at = None, 0.0
        self.last = []  # the menu's, as last read
        self.working = None  # the title of the quest that the last stay was for
        self.tried = {}  # title -> when
        self.shown = ()  # the titles that were pinned at the last look
        self.sure = set()  # objectives that were seen to be done during the last stay, see _newly

    def stale(self):
        """The next look has to be at the menu: something was handed in or taken."""
        self.quests, self.sure = None, set()

    def knows(self, quests, title=None, objective=None):
        """What a stay has shown: the quests as they are now, and the objective that was seen to be done there. When its bar
        isn't in the list any more either, that needs no look at the menu (2026-12-29: 25 s after every second visit)."""
        if self.quests is not None:
            self.quests = list(quests)
            if objective is not None:
                self.sure.add((title, *asks(objective), objective.need))

    def glance(self):
        """The quests by the pinned list alone, wherever the character stands, or None when it doesn't tell. What isn't
        in it any more counts as done only when it was seen to be."""
        said = None
        for more in range(self.LOOKS if self.quests is not None else 0):
            if more:
                self.wait(0.5)
            seen = self.looks()
            new = update(self.quests, seen) if seen else None
            if new is None or self.gone(seen):
                continue
            done = _newly(self.quests, new)
            before, said = said, _finished(self.quests, new, seen)
            if done <= self.sure or said and said == before:
                self.quests = new
                return new
        return None

    def pinned(self):
        """The pinned quests, twice the same titles, or None."""
        first = self.looks()
        if not first:
            self.wait(0.4)
            return self.looks()
        return first

    def gone(self, seen):
        """Whether a quest that was pinned at the last look isn't any more."""
        return seen is not None and any(not named(seen, title) for title in self.shown)

    def look(self, only=None):
        """(quests, whether the menu was opened): as QuestMenu.read, from the pinned list if that will do."""
        seen = self.pinned()
        if self.gone(seen):
            self.wait(0.7)
            seen = self.looks() or seen
            if self.gone(seen):  # you handed it in, or unpinned it
                self.stale()
        self.shown = [x.title for x in seen] if seen is not None else self.shown
        over, changed = None, False
        for more in range(self.LOOKS if self.quests is not None and self.now() - self.at < self.OFTEN_S else 0):
            if more:  # a word that came out wrong may be read right in the next picture
                self.wait(0.7)
                seen = self.looks()
            new = update(self.quests, seen) if seen else None
            # Something is done: by a bar that isn't there any more, or that was passed over. The menu tells, this once.
            # Not for "Complete! Talk to Polar Bear." in two pictures in a row: nothing that is passed over says that
            changed = changed or new is not None and not _newly(self.quests, new) <= self.sure
            before, over = over, _finished(self.quests, new, seen) if new is not None else None
            if new is not None and (_newly(self.quests, new) <= self.sure or over and over == before) and (
                    only is None and (not self.working or named(seen, self.working))
                    or only is not None and named(seen, only)):
                self.quests = new
                return new, False
        if self.quests is not None and only is None and self.now() - self.at < self.ROUGHLY_S and seen and not changed \
                and named(seen, self.working or "") and not named(seen, self.working).done:
            return self.quests, False  # a word in it can't be read, but the quest is there and goes on
        quests = self.full(only)
        self.sure = set()
        if only is None:
            gone = {x.title for x in self.last if not x.done} - {x.title for x in quests or ()}
            # Misread, or handed in: whoever asks looks once more, and then it has to be the menu again
            self.quests, self.at = None if gone else quests, self.now()
            self.last = quests or self.last
        return quests, True

    def pin(self, wanted):
        """Pin these quests, if they aren't: [Quest], the most important first. The titles that show in the list now."""
        seen = self.pinned()
        if seen is None:
            return []
        shown = [x for x in wanted if named(seen, x.title)]
        todo, below = [], pins_end(TOP)
        for x in wanted:
            tried = [at for at in self.tried.get(x.title, ()) if self.now() - at < self.OFTEN_S]
            if x in shown or len(tried) >= self.TRIES or below + height(x) > ROOM:
                continue
            todo.append(x)
            below += height(x)
        if todo:
            for x in todo:  # one that can't be clicked as well, or whose heading in the list is never read right
                self.tried[x.title] = [*self.tried.get(x.title, ()), self.now()][-self.TRIES:]
            self.menu.pin([x.title for x in todo])
            seen = self.pinned() or []
            shown = [x for x in wanted if named(seen, x.title)]
            new = [x.title for x in shown if x in todo]
            if new:
                self.log("pinned " + ", ".join(new))
        return [x.title for x in shown]


def _finished(quests, new, pinned):
    """The titles of the quests that got finished, if the list says so in words of each of them and nothing else is
    done; else None."""
    change = [x.title for x, old, now in zip(new, _done(quests), _done(new)) if old != now]
    said = [named(pinned, title) for title in change]
    return change if change and all(
        p and any(q._talk_to(o.text) is not None for o in p.objectives) for p in said) else None


def _newly(quests, new):
    """The objectives that are done now and weren't before, as Tracker.sure has them."""
    return {(x.title, *asks(o), o.need) for x, y in zip(quests, new) for o, now in zip(x.objectives, y.objectives)
            if now.done and not o.done}


def _done(quests):
    return [(x.title, x.done, sum(o.done for o in x.objectives)) for x in quests]
