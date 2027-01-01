"""The fruit farm: mode "fruit" gathers where the chosen fruits drop most often and goes for their tokens first.

One fruit: its best field, for the whole run. Several: the best field of each in turn, each for its own setup's minutes.
The tokens are found and walked to as those of a quest are (course.WISH): before everything else, whatever the pattern.

How often a fruit drops is from a player's post on the game's wiki ("field drop chances", 2026-01-01): one in so many.
Our own logs say the same of blueberries: 4.1 a minute in Pine Tree, 3.6 in Blue Flower; in Bamboo 5.8, but in 5 minutes
only. The others haven't been timed."""

FRUITS = {"blueberry": "blueberries", "strawberry": "strawberries", "pineapple": "pineapples",
          "sunflower_seed": "sunflower seeds"}
# The fields that drop it, the best first, and one in how many
FIELDS = {"blueberry": {"Pine Tree": 7, "Blue Flower": 8, "Bamboo": 8, "Cactus": 40},
          "strawberry": {"Strawberry": 8, "Mushroom": 12, "Rose": 20, "Cactus": 40, "Pepper": 50},
          "pineapple": {"Pineapple": 5}, "sunflower_seed": {"Sunflower": 5}}


def best_field(fruit):
    return min(FIELDS[fruit], key=FIELDS[fruit].get)


def chosen(fruits):
    """Those of them that are fruits, each once; the first of all if none is."""
    return [f for f in FRUITS if f in fruits] or [next(iter(FRUITS))]


def wish(fruits, field):
    """The kinds of tokens to go for first in a field: the chosen fruits that drop there, or None. Only those, as in a
    field of white flowers some of them pass for a blueberry (2027-01-01, 9 of 450 pictures of Pineapple)."""
    return {f for f in chosen(fruits) if field in FIELDS[f]} or None


def settled(settings):
    """The settings a run goes by: for the fruit farm its fields take the place of the chosen ones, and the camera looks
    down and tokens are gone for, as it is about nothing else."""
    if settings["mode"] != "fruit":
        return settings
    fields = [best_field(f) for f in chosen(settings["fruits"])]
    return {**settings, "field": fields[0], "rotation": fields if len(fields) > 1 else [], "overhead": True,
            "tokens": {**settings["tokens"], "on": True}}


def names(settings):
    """"blueberries", "blueberries and pineapples"."""
    *most, last = [FRUITS[f] for f in chosen(settings["fruits"])]
    return f"{', '.join(most)} and {last}" if most else last
