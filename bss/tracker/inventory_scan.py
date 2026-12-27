"""Open the in-game inventory, scroll it, and take a screenshot of every screen.
"""

import tempfile
import time
from pathlib import Path

from bss.core.capture import ScreenDriver, changed_fraction, write_png
from bss.core.contracts import Frame
from bss.core.ocr import run_ocr
from bss.paths import SCAN_DIR
from bss.tracker import inventory_grid
from bss.tracker.ocr_parse import _center, _key, _names_and_numbers, _row_height


# Where the game's inventory button (the egg, first of the menu buttons at the top left) sits, in pixels from
# the top-left corner of the Roblox window's inside
INVENTORY_BUTTON = (28, 128)


# A plain spot of the egg and of three buttons beside it (quests, stickers, shop): x, y, width, height
_EGG, _OTHERS = (18, 132, 20, 10), ((66, 118, 8, 24), (126, 112, 28, 5), (290, 141, 5, 7))


def _whiteness(frame, box):
    """The least of red, green and blue in a spot, on average."""
    x, y, w, h = box
    lows = [min(frame.bgra[i:i + 3]) for row in range(y, y + h)
            for i in range((row * frame.width + x) * 4, (row * frame.width + x + w) * 4, 4)]
    return sum(lows) / len(lows)


def button_says(frame):
    """Is the inventory open? By its button in a picture of the game's window: all white while it is; else, like the
    others, white that lets a fifth of what is behind it through (204 and more: grey at night, bluish against the sky).
    None when that can't be told: no button there, or something white behind them all."""
    if frame.width < 300 or frame.height < 150:
        return None
    egg = _whiteness(frame, _EGG)
    if egg < 250:
        return False if egg > 195 else None
    others = sorted(_whiteness(frame, box) for box in _OTHERS)
    return True if others[1] < 248 else None  # one of them may be the open one


def inventory_layout(ocr):
    """Find the open inventory's item list in a screenshot.

    Returns {"cx", "left", "right", "top", "bottom"} in image pixels, or None when no item list shows.
    Uses item titles; failing that, the "Sticker Book" and "Beequip Case" buttons above the list.
    """
    width = ocr.get("width") or 10**5
    names, _numbers = _names_and_numbers(ocr)
    titles = [n for n in names if n["item"] != "Honey" and _center(n["box"])[0] < width * 0.5]
    if len(titles) >= 2:
        rows = _row_height(titles) or max(n["box"]["h"] for n in titles) * 5
        xs = sorted(_center(n["box"])[0] for n in titles)
        cx = xs[len(xs) // 2]
        top = min(n["box"]["y"] for n in titles) - 0.3 * rows
        bottom = max(n["box"]["y"] for n in titles) + 0.9 * rows
        return {"cx": cx, "left": cx - 2.3 * rows, "right": cx + 1.1 * rows, "top": top, "bottom": bottom}
    words = [w for line in ocr.get("lines", []) for w in line.get("words", [])]
    marks = [w for w in words if _key(w["t"]) in ("sticker", "beequip") and _center(w)[0] < width * 0.5]
    if marks:
        h = max(w["h"] for w in marks)
        rows = h * 7.5
        cx = sum(_center(w)[0] for w in marks) / len(marks) + 0.3 * rows
        top = max(w["y"] + w["h"] for w in marks) + 0.4 * rows
        return {"cx": cx, "left": cx - 2.3 * rows, "right": cx + 1.1 * rows, "top": top, "bottom": top + 6 * rows}
    return None


def prepare_inventory(sd, report):
    """Make sure the inventory is open and the pointer rests on its item list, opening it if needed.

    Returns the screen point to scroll at, or raises RuntimeError when the inventory can't be found.
    """
    sd.unminimize()
    game = sd.game_window()
    if game:
        hwnd, gl, gt, gw, gh = game
    else:
        hwnd = None
        gl, gt, gw, gh = sd.monitor(*sd.cursor())
    check = Path(tempfile.gettempdir()) / "bss_scan_check.png"
    clicks = 0
    while True:
        shot = sd.grab(gl, gt, gw, gh)
        found = inventory_grid.cells(Frame(gw, gh, bytes(shot)))
        if len(found) >= 2 * inventory_grid.COLUMNS:
            x, y = inventory_grid.between_columns(found)
            if hwnd:
                sd.focus(hwnd)
            sd.move(gl + x, gt + y)  # wherever it was: over a cell it would bring up a name that covers others
            return gl + x, gt + y
        write_png(check, gw, gh, shot)
        # The pinned quests stand in the same place while it is closed, and they name items too
        closed = hwnd and button_says(Frame(gw, gh, bytes(shot))) is False
        layout = None if closed else inventory_layout(run_ocr(image=check, counts=False))
        if layout:
            break
        if not hwnd or clicks >= 2:
            raise RuntimeError("Couldn't find your inventory on screen. Open it in Bee Swarm Simulator "
                               "(the egg button at the top left) and scan again.")
        report("Opening your inventory\u2026")
        sd.focus(hwnd)
        sd.click(gl + INVENTORY_BUTTON[0], gt + INVENTORY_BUTTON[1])
        clicks += 1
        time.sleep(1.2)
    x, y = sd.cursor()
    inside = (gl + layout["left"] <= x <= gl + layout["right"] and gt + layout["top"] <= y <= gt + layout["bottom"])
    if inside:
        return x, y
    report("Moving the pointer onto your item list\u2026")
    if hwnd:
        sd.focus(hwnd)
    tx = int(gl + layout["cx"])
    ty = int(gt + (layout["top"] + min(layout["bottom"], gh - 20)) / 2)
    sd.move(tx, ty)
    return tx, ty


def auto_scan(steps, max_screens, stop, report):
    """Open the inventory if needed, then scroll through it, saving a screenshot of every screen.

    Returns (list of image paths, reason it stopped). report(text) shows progress.
    """
    sd = ScreenDriver()
    report("Looking for your inventory\u2026")
    x, y = prepare_inventory(sd, report)
    ml, mt, mw, mh = sd.monitor(x, y)
    # The item list is a column around the pointer; the first screen is kept whole for the honey counter.
    band_l = max(ml, x - mw // 4)
    band_w = min(ml + mw, x + mw // 4) - band_l
    probe = (max(ml, x - 160), mt + mh // 8, min(320, ml + mw - max(ml, x - 160)), mh * 3 // 4)

    def look():
        return sd.grab(*probe)

    # Start from the very top, however far down the list is: keep scrolling up until two checks in a row
    # show the list no longer moving (one still check can just be the game lagging behind)
    report("Scrolling to the top of your inventory\u2026")
    before, still = look(), 0
    for _ in range(25):
        sd.wheel(x, y, 15)
        time.sleep(0.4)
        now = look()
        if changed_fraction(before, now, probe[2], probe[3]) < 0.02:
            still += 1
            if still >= 2:
                break
        else:
            still = 0
        before = now

    SCAN_DIR.mkdir(exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    paths, previous, reason = [], None, "Reached the end of the list."
    for page in range(max_screens):
        if stop.is_set():
            reason = "Stopped when you pressed the scan key."
            break
        cx, cy = sd.cursor()
        if abs(cx - x) > 40 or abs(cy - y) > 40:
            reason = "Stopped because the mouse moved."
            break
        current = look()
        if page and changed_fraction(previous, current, probe[2], probe[3]) < 0.02:
            break
        previous = current
        report(f"Taking screenshot {page + 1}\u2026")
        rect = (ml, mt, mw, mh) if page == 0 else (band_l, mt, band_w, mh)
        path = SCAN_DIR / f"scan_{stamp}_{page + 1:02d}.png"
        write_png(path, rect[2], rect[3], sd.grab(*rect))
        paths.append(path)
        sd.wheel(x, y, -steps)
        time.sleep(0.45)
    else:
        reason = f"Stopped after {max_screens} screens, the most it takes."
    return paths, reason
