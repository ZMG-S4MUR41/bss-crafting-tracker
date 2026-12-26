"""Which field the player is gathering in, read from the game's message feed.

While you gather, the bottom-right feed fills with lines such as "+18,237 Honey (from Dandelion Field)"
or "+1 Sunflower Seed (from Sunflower Field)". The newest line that names a field says where you are.
Lines stay up for a while after you leave, so read it only after gathering a few seconds.
"""

import re

# The game's own names: most end in Field, three in Patch, one in Forest.
GAME_NAMES = {
    "Sunflower Field": "Sunflower", "Dandelion Field": "Dandelion", "Mushroom Field": "Mushroom",
    "Blue Flower Field": "Blue Flower", "Clover Field": "Clover", "Strawberry Field": "Strawberry",
    "Spider Field": "Spider", "Bamboo Field": "Bamboo", "Pineapple Patch": "Pineapple",
    "Stump Field": "Stump", "Cactus Field": "Cactus", "Pumpkin Patch": "Pumpkin",
    "Pine Tree Forest": "Pine Tree", "Rose Field": "Rose", "Mountain Top Field": "Mountain Top",
    "Coconut Field": "Coconut", "Pepper Patch": "Pepper",
}
_KEYS = sorted(GAME_NAMES, key=len, reverse=True)  # "Blue Flower Field" before "Flower Field" style clashes
_SQUASH = re.compile(r"[^a-z]")

FEED = (0.76, 0.70, 0.236, 0.28)  # x, y, w, h as shares of the game area: the bottom-right message feed


def field_in_line(text):
    """The field a feed line names ("... (from Rose Field)"), or None. Tolerates OCR slips like
    'Hone' and braces in place of brackets by comparing letters only."""
    if "from" not in text.lower():
        return None
    tail = _SQUASH.sub("", text.lower().split("from", 1)[1])
    for name in _KEYS:
        if tail.startswith(_SQUASH.sub("", name.lower())):
            return GAME_NAMES[name]
    return None


def lines_field(lines):
    """The newest (lowest) feed line that names a field."""
    for text in reversed(lines):
        name = field_in_line(text)
        if name:
            return name
    return None


def feed_rows(frame, ocr):
    """[(y, text)] of the message feed, top to bottom; None when it couldn't be read. y: pixels from the feed's top. A
    line can show more than once: two colour masks."""
    x, y, w, h = FEED
    left, top = int(frame.width * x), int(frame.height * y)
    crop = frame.crop(left, top, min(int(frame.width * w), frame.width - left), min(int(frame.height * h), frame.height - top))
    try:
        result = ocr(crop, masks=[0.22, 0.5])
    except TypeError:
        result = ocr(crop)
    if result is None:
        return None
    return [((line.get("words") or [{}])[0].get("y", 0), line["text"]) for line in result.get("lines", [])]


def feed_lines(frame, ocr):
    """The texts of feed_rows; none when it couldn't be read."""
    return [text for _y, text in feed_rows(frame, ocr) or ()]


def current_field(frame, ocr):
    """Read the feed in a game frame; the field name (as in fields.json) or None when no line names one."""
    return lines_field(feed_lines(frame, ocr))


def fields_here(frame, ocr):
    """Every field the feed names, newest first."""
    out = []
    for text in reversed(feed_lines(frame, ocr)):
        name = field_in_line(text)
        if name and name not in out:
            out.append(name)
    return out


def sprinkler_refusal(lines):
    """Why the game didn't place a sprinkler: "field" ("You must be standing in a field to build a
    Sprinkler."), "close" ("Cannot place sprinklers this close to eachother.") or None."""
    text = _SQUASH.sub("", " ".join(lines).lower())
    if "standinginafield" in text or "tobuildasprinkler" in text:
        return "field"
    return "close" if "sprinklersthisclose" in text or "closetoeachother" in text else None


# "The hive balloon granted you x4 of Balloon Blessing!", "The hive balloon refreshed your Balloon Blessing!"
_BLESSING = re.compile(r"(ant[ec]d|r[ec]sh[ec]d)[a-z]{0,14}ba[a-z]{2,6}[a-z]l?[ec]s{1,2}ing")


def blessing_in(lines):
    """Whether the feed says that the hive's balloon is used up and gave its Balloon Blessing, allowing for letters
    the reader took for digits or lost. "+1,234 Honey (from Hive Balloon)" comes while it is still being used up."""
    text = " ".join(lines).lower().translate(str.maketrans("0135|", "oiesl"))
    return bool(_BLESSING.search(_SQUASH.sub("", text)))
