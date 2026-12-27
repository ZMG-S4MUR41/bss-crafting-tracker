"""How far down the list of pinned quests goes at the left of the picture (pinned.py reads it). For whoever looks at the
field or the hives behind it: the list has reds and greens of its own."""

TOP, WIDTH = 170, 262
SHORT = 380  # as far as two or three quests go; that much is always left out

_seen = 0


def pins_end(least=SHORT):
    return max(least, _seen)


def pins_seen(end):
    """end: the list's lower edge as just read, 0 with none pinned."""
    global _seen
    _seen = end
