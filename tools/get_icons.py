"""Download BSS item pictures from the wiki image server into Downloads/bss_icons."""
import hashlib, sys, urllib.parse, urllib.request
from pathlib import Path

OUT = Path(sys.argv[1])
SIZES = (24, 40, 80)
NAMES = ["Gummy Boots", "Tide Popper", "Honey", "Blue Extract", "Red Extract", "Glitter", "Glue", "Stinger",
         "Tropical Drink", "Swirled Wax", "Super Smoothie", "Comforting Vial", "Satisfying Vial",
         "Motivating Vial", "Purple Potion", "Hard Wax", "Soft Wax", "Moon Charm", "Gumdrops", "Magic Bean",
         "Oil", "Enzymes", "Royal Jelly", "Blueberry", "Strawberry", "Pineapple", "Sunflower Seed",
         "Bitterberry", "Neonberry", "Honeysuckle", "Coconut", "Star Jelly", "Caustic Wax", "Whirligig",
         "Field Dice", "Smooth Dice", "Loaded Dice", "Turpentine",
         "Dark Scythe", "Gummyballer", "Gummy Mask", "Demon Mask", "Coconut Belt", "Planter of Plenty",
         "Invigorating Vial", "Refreshing Vial", "Ticket"]
OVERRIDE = {n: a for n, a in (arg.split("=", 1) for arg in sys.argv[2:])}  # Name=WikiFile.png
WIKI_FILE = {"Planter of Plenty": "The_Planter_Of_Plenty.png"}  # wiki file names that differ from the item name


def url(fname, width):
    h = hashlib.md5(fname.encode()).hexdigest()
    return (f"https://static.wikia.nocookie.net/bee-swarm-simulator/images/{h[0]}/{h[:2]}/"
            f"{urllib.parse.quote(fname)}/revision/latest/scale-to-width-down/{width}?format=original")


OUT.mkdir(exist_ok=True)
for name in NAMES:
    fname = OVERRIDE.get(name) or WIKI_FILE.get(name) or name.replace(" ", "_") + ".png"
    status = "ok"
    for size in SIZES:
        dest = OUT / f"{name.replace(' ', '_')}_{size}.png"
        if dest.exists() and name not in OVERRIDE:
            continue
        try:
            req = urllib.request.Request(url(fname, size), headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36", "Referer": "https://bee-swarm-simulator.fandom.com/", "Accept": "image/png,*/*"})
            data = urllib.request.urlopen(req, timeout=20).read()
            if not data.startswith(b"\x89PNG"):
                raise ValueError(f"not png: {data[:12]!r}")
            dest.write_bytes(data)
        except Exception as e:
            status = f"FAIL {e}"
            break
    print(f"{name:16} {status}")
