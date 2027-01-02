"""Download BSS pictures and fit each one into square frames.

    python tools/get_icons.py bss_icons [Name ...] [Name=WikiFile.png ...] [Name=address or file ...]

Items come from the wiki's image server, the bees of the Hive builder from bssmeta.org, stickers and the other beequips from
bssmvalues.com.

Only pictures that aren't there yet are made; naming one makes it again. Needs Pillow (the tracker itself
doesn't): a picture is scaled to fit by its longer side, so a tall one (Tide Popper) stays in its frame.
"""
import hashlib
import io
import sys
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageEnhance

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bss.tracker.hive import BEEQUIPS, BEES  # noqa: E402

SIZES = (24, 40, 80)
NAMES = ["Gummy Boots", "Tide Popper", "Honey", "Blue Extract", "Red Extract", "Glitter", "Glue", "Stinger",
         "Tropical Drink", "Swirled Wax", "Super Smoothie", "Comforting Vial", "Satisfying Vial",
         "Motivating Vial", "Purple Potion", "Hard Wax", "Soft Wax", "Moon Charm", "Gumdrops", "Magic Bean",
         "Oil", "Enzymes", "Royal Jelly", "Blueberry", "Strawberry", "Pineapple", "Sunflower Seed",
         "Bitterberry", "Neonberry", "Honeysuckle", "Coconut", "Star Jelly", "Caustic Wax", "Whirligig",
         "Field Dice", "Smooth Dice", "Loaded Dice", "Turpentine",
         "Dark Scythe", "Gummyballer", "Gummy Mask", "Demon Mask", "Coconut Belt", "Planter of Plenty",
         "Invigorating Vial", "Refreshing Vial", "Ticket", "Ant Pass",
         "Black Bear", "Brown Bear", "Bucko Bee", "Honey Bee", "Polar Bear", "Riley Bee", "Mother Bear",
         "Panda Bear", "Science Bear", "Spirit Bear", "Onett",
         # What the macro collects, matches and plants
         "Treat", "Star Treat", "Jelly Beans", "Micro-Converter", "Festive Bean", "Cloud Vial", "Gingerbread Bear",
         "Night Bell", "Silver Egg", "Gold Egg", "Diamond Egg", "Mythic Egg", "Snowflake", "Beequip Case",
         "Memory Match", "Mega Memory Match", "Winter Memory Match", "Wealth Clock", "Honey Wreath", "Beesmas Feast",
         "Honeyday Candles", "Samovar", "Gummy Beacon",
         *(f"{kind} Planter" for kind in ("Plastic", "Candy", "Red Clay", "Blue Clay", "Tacky", "Pesticide",
                                          "Heat-Treated", "Hydroponic", "Petal", "Paper", "Ticket", "Festive"))]
# A field's picture is the sticker of its stamp
STAMPS = {**{f: f"{f} Field" for f in ("Sunflower", "Dandelion", "Mushroom", "Blue Flower", "Clover", "Strawberry", "Spider",
                                       "Bamboo", "Stump", "Cactus", "Rose", "Mountain Top", "Coconut")},
          "Pineapple": "Pineapple Patch", "Pumpkin": "Pumpkin Patch", "Pepper": "Pepper Patch",
          "Pine Tree": "Pine Tree Forest"}
NAMES += [f"{field} Stamp" for field in STAMPS]
WIKI_FILE = {"Planter of Plenty": "The_Planter_Of_Plenty.png",  # wiki file names that differ from the item name
             "Panda Bear": "Panda.png", "Honey Bee": "HoneyBee.png", "Onett": "Onett2023.png",
             "Mega Memory Match": "MegaMemoryMatch.png",
             **{f"{field} Stamp": f"Hivesticker_{name.lower().replace(' ', '_')}_stamp.png" for field, name in STAMPS.items()}}
META, VALUES = "https://bssmeta.org/assets/img", "https://bssmvalues.com/images"
# A bear is its hive sticker. Panda Bear has none
STICKERS = {"Black Bear": "uplooking_bear", "Brown Bear": "shy_brown_bear", "Mother Bear": "sitting_mother_bear",
            "Polar Bear": "chef_hat_polar_bear", "Science Bear": "panicked_science_bear",
            "Spirit Bear": "sideways_spirit_bear"}
WEBP = ("bomber", "cobalt", "demon", "fire", "frosty", "rascal")
OTHERS = {"lump-of-coal": "Lump_of_Coal.png", "demon-talisman": "demon_talisman_1782076177517_45407b06.webp",
          **{b: f"{b.replace('-', '_').title()}.png" for b in (
              "bandage", "bang-snap", "bottle-cap", "bubble-light", "camo-bandana", "electric-candle", "icicles", "pink-eraser",
              "single-mitten", "thimble", "thumbtack", "warm-scarf")}}
HIVE = {f"Hive {b}": f"{META}/bees/{b}.{'webp' if b in WEBP else 'png'}" for b in BEES}
WORN = {f"Beequip {b}": f"{VALUES}/{OTHERS[b]}" if b in OTHERS else f"{META}/beequips/{b}.png" for b in BEEQUIPS}
WIKI_FILE.update({name: f"{VALUES}/Hivesticker_{s}.webp" for name, s in STICKERS.items()}, **HIVE, **WORN)
NAMES += [*HIVE, *WORN]
SLOT = 88, 62, 20     # a slot of the Hive builder: wide, high, how far its slanted sides reach in
SIZES_OF = {**dict.fromkeys(HIVE, (32, SLOT[0])), **dict.fromkeys(WORN, (24, 32)),  # as the Hive builder shows them
            **dict.fromkeys(STICKERS, (24, 32, 40, 80))}
# The part to use, as shares of the trimmed picture: a whole bear, or a bee with both wings, is too small at 24 pixels
PART = {"Panda Bear": (0.08, 0, 0.92, 0.55), "Onett": (0.28, 0, 0.72, 0.245),
        "Bucko Bee": (0.24, 0, 0.92, 1), "Riley Bee": (0.24, 0, 0.92, 1), "Honey Bee": (0.2, 0, 0.92, 1),
        # A machine of Beesmas without the hall it stands in
        "Honey Wreath": (0.14, 0.06, 0.86, 0.52), "Honeyday Candles": (0.12, 0.22, 0.88, 0.66),
        "Samovar": (0.3, 0.08, 0.78, 0.68), "Beesmas Feast": (0.2, 0, 1, 0.52), "Wealth Clock": (0.12, 0, 0.88, 0.42)}
LIGHTER = {"Bucko Bee": 1.35, "Riley Bee": 1.25}  # too dark to make out on the dark pages
AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
         "Chrome/131.0 Safari/537.36")


def download(fname):
    if Path(fname).is_file():
        return Image.open(fname).convert("RGBA")
    h = hashlib.md5(fname.encode()).hexdigest()
    url = (f"https://static.wikia.nocookie.net/bee-swarm-simulator/images/{h[0]}/{h[:2]}/"
           f"{urllib.parse.quote(fname)}/revision/latest?format=original")
    from_wiki = not fname.startswith("https://")
    req = urllib.request.Request(url if from_wiki else fname, headers={"User-Agent": AGENT, "Accept": "image/png,*/*", **(
        {"Referer": "https://bee-swarm-simulator.fandom.com/"} if from_wiki else {})})
    data = urllib.request.urlopen(req, timeout=20).read()
    if not data.startswith((b"\x89PNG", b"RIFF")):
        raise ValueError(f"not a PNG or WebP: {data[:12]!r}")
    return Image.open(io.BytesIO(data)).convert("RGBA")


def trim(picture):
    """Without its empty border."""
    return picture.crop(picture.getchannel("A").point(lambda a: 255 * (a > 8)).getbbox())


def fitted(picture, size):
    """The whole picture in the middle of a square with sides of size pixels."""
    k = size / max(picture.size)
    small = picture.resize([max(1, round(n * k)) for n in picture.size], Image.LANCZOS)
    out = Image.new("RGBA", (size, size))
    out.paste(small, ((size - small.width) // 2, (size - small.height) // 2))
    return out


def in_slot(picture):
    """A bee as large as its slot allows, without what would stick out of it."""
    w, h, slant = SLOT
    k = min((w - 6) / picture.width, h / picture.height)
    small = picture.resize([round(n * k) for n in picture.size], Image.LANCZOS)
    out, big = Image.new("RGBA", (w, h)), 4
    out.paste(small, ((w - small.width) // 2, (h - small.height) // 2))
    mask = Image.new("L", (w * big, h * big))
    corners = ((2, h / 2), (slant + 1, 2), (w - slant - 1, 2), (w - 2, h / 2), (w - slant - 1, h - 2), (slant + 1, h - 2))
    ImageDraw.Draw(mask).polygon([(x * big, y * big) for x, y in corners], fill=255)
    out.putalpha(ImageChops.multiply(out.getchannel("A"), mask.resize((w, h), Image.LANCZOS)))
    return out


def main(folder, *wanted):
    folder = Path(folder)
    folder.mkdir(exist_ok=True)
    files = {**WIKI_FILE, **dict(w.split("=", 1) for w in wanted if "=" in w)}
    again = {w.split("=", 1)[0] for w in wanted}

    def make(name):
        paths = {s: folder / f"{name.replace(' ', '_')}_{s}.png" for s in SIZES_OF.get(name, SIZES)}
        if name not in again and all(p.exists() for p in paths.values()):
            return
        try:
            picture = trim(download(files.get(name) or name.replace(" ", "_") + ".png"))
            if name in PART:
                w, h = picture.size
                x0, y0, x1, y1 = PART[name]
                picture = trim(picture.crop((round(x0 * w), round(y0 * h), round(x1 * w), round(y1 * h))))
            if name in LIGHTER:
                picture = ImageEnhance.Brightness(picture).enhance(LIGHTER[name])
            for size, path in paths.items():
                (in_slot(picture) if size == SLOT[0] else fitted(picture, size)).save(path, optimize=True)
            print(f"{name:18} ok")
        except Exception as e:  # one missing picture shouldn't stop the others
            print(f"{name:18} FAILED {e}")
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(make, dict.fromkeys(NAMES + sorted(again))))


if __name__ == "__main__":
    main(*sys.argv[1:])
