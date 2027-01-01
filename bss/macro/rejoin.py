"""Get back into the game after a disconnect, and claim a hive.

rejoin() handles Roblox's "Disconnected" dialog (idle kick, lost connection, server shutdown):
it reads the dialog with OCR, clicks its Reconnect button (found by reading the word, so a moved
button still works), and if there is no button, or Roblox isn't open at all or shows its own pages, starts Bee Swarm
Simulator with a roblox:// link, or the player's private server (server_link). Then it waits until the game's top bar
(honey count) can be read. The link is opened
once at most: when it gives up, the caller tries again later (live.bring_back).

face_hives() turns the camera until the hive wall is in the picture: the game starts it any way round.
natro_claim() then goes to a hive that the wall shows to be free, on Natro Macro's measured path from where
you spawn (nm_claimHiveSlot, GPL-3.0). If that doesn't end on a "Claim Hive" prompt, claim_hive() finds one.

claim_hive() walks along the hive row from the cannon end reading the E prompt at each pad and
claims the first free one ("Claim Hive"). Every other prompt it passes ("Send Trade Request to ..."
on another player's pad) is left alone: E is only ever pressed on a prompt it has just read.
It returns the slot it claimed, counted from the cannon end like the routes' hive_slot.

Both work through small seams (driver, ocr, sleep, launch) so they can be tested without the game.
"""

import json
import os
import re
import time

from bss.core.contracts import Frame, StopRequested
from bss.paths import HERE

BSS_PLACE_ID = 1537690962
JOIN_LINK = f"roblox://placeId={BSS_PLACE_ID}"
# The two kinds of links that Roblox gives for a private server. What opens them without a browser is Natro Macro's
# (RunDeeplink, GPL-3.0)
GAME_LINK = re.compile(r"roblox\.com/(?:[a-z]{2}(?:-[a-z]{2})?/)?games/(\d+)[^\s?]*\?(?:[^\s#]*&)?privateServerLinkCode=([\w-]{8,64})(?![\w-])",
                       re.IGNORECASE)
SHARE_LINK = re.compile(r"roblox\.com/share(?:-links)?/?\?([^\s#]+)", re.IGNORECASE)

MAKE_HONEY = HERE / "bss" / "data" / "icons" / "make_honey.json"
DIALOG = (0.35, 0.33, 0.30, 0.34)  # where Roblox draws its disconnect dialog (fractions of the window)
PROMPT = (0.35, 0.05, 0.30, 0.08)  # the E prompt band at the top
HUD = (0.33, 0.015, 0.35, 0.045)   # honey and pollen counters

# Hive row, measured 2026-12-20: pad k (1 = cannon end) is centred about 9.6 x k - 5.6 tiles from the
# ramp's side, and its prompt shows from about 2 tiles before the centre.
PAD_SPACING, PAD_OFFSET, PAD_ZONE_EDGE = 9.6, -5.6, 2
SCAN_FURTHER = 1.6
SCAN_OUT = 3.6  # tiles out from a hive: "Make Honey" shows 3 to 7.5 out (2026-12-24: at 3 a scan missed the own pad;
                # from the posts between the hives, 1.5 tiles farther out, it is 1.5 to 5.5), "Claim Hive" only on the
                # white pads nearer the hives (missed at 4.5 after the ramp drift, 2026-12-21). And from 4.5 out the
                # character climbs the ramp when it is pushed against it, so never line up on it from there


def server_link(text):
    """What opens the private server of this link, or ValueError with what is wrong with it. Whoever has such a link can
    join: it is a secret like the webhook's address, never print or log it."""
    text = text.strip()
    game = GAME_LINK.search(text)
    if game:
        if int(game[1]) != BSS_PLACE_ID:
            raise ValueError("That is a private server of another game.")
        return f"{JOIN_LINK}&linkCode={game[2]}"
    share = SHARE_LINK.search(text)
    if share:
        parts = dict(p.partition("=")[::2] for p in share[1].split("&"))
        if parts.get("type", "").lower() != "server":
            raise ValueError("That link doesn't lead to a private server.")
        if re.fullmatch(r"[\w-]{8,64}", parts.get("code", "")):
            return f"roblox://navigation/share_links?code={parts['code']}&type=Server"
    raise ValueError("That isn't a private server link. Copy it from the game's page on Roblox, under Servers.")


def _crop(frame, box):
    x, y, w, h = box
    return frame.crop(int(frame.width * x), int(frame.height * y), int(frame.width * w), int(frame.height * h))


def _lines(ocr, frame, box):
    try:
        result = ocr(_crop(frame, box))
    except Exception:
        return []
    return (result or {}).get("lines", []) if isinstance(result, dict) else []


def read_text(ocr, frame, box):
    return " | ".join(line.get("text", "") for line in _lines(ocr, frame, box))


def disconnected(ocr, frame):
    """True when Roblox's disconnect dialog is showing."""
    text = read_text(ocr, frame, DIALOG).lower()
    return "disconnected" in text or ("reconnect" in text and "leave" in text)


def reconnect_button(ocr, frame):
    """(x, y) inside the window of the word "Reconnect", or None."""
    crop = _crop(frame, DIALOG)
    x0, y0 = int(frame.width * DIALOG[0]), int(frame.height * DIALOG[1])
    try:
        result = ocr(crop)
    except Exception:
        return None
    if not isinstance(result, dict):
        return None
    k = crop.width / (result.get("width") or crop.width)  # OCR may have read an enlarged copy
    for line in result.get("lines", []):
        for word in line.get("words", []):
            if word.get("t", "").lower().startswith("reconnect"):
                return x0 + (word["x"] + word["w"] / 2) * k, y0 + (word["y"] + word["h"] / 2) * k
    return None


def in_game(ocr, frame):
    """True once the top bar shows the honey counter (the game has loaded and you're in it)."""
    text = read_text(ocr, frame, HUD)
    return "Honey" in text and bool(re.search(r"\d", text))


def rejoin(driver, ocr, log=print, timeout_s=180, sleep=time.sleep, launch=os.startfile, now=time.monotonic,
           again=False, paused=lambda: False, own_pages=lambda: False, server=None):
    """Get back into BSS. Returns True when the game has loaded, False on timeout. again: the last call gave up. A
    window that shows neither the game nor the dialog (Roblox's own pages, another message) is then no reason to wait
    any more: after a minute the link is opened over it. paused(): the run is to be; sleep() sits that out.
    own_pages(): Roblox is known to show its own pages, so there is nothing to wait for. server: a private server's
    server_link(), opened instead of any public server; Reconnect isn't clicked then, it may lead to another one."""
    start = now()
    clicked = launched = False
    while now() - start < timeout_s:
        if paused():
            sleep(0)
        if driver.minimized():  # by the player, who wants it to stop: it isn't closed, so don't start it again
            if paused():  # just now
                continue
            raise StopRequested()
        win = driver.game_window()
        frame = driver.game_frame() if win else None
        if frame is not None and in_game(ocr, frame) and not disconnected(ocr, frame):
            log("rejoin: in the game")
            return True
        if paused():  # while that was read: afterwards the picture may be another one
            continue
        lost = frame is not None and disconnected(ocr, frame)
        if lost and not server:
            button = None if clicked else reconnect_button(ocr, frame)
            if button is not None:
                _, left, top, _, _ = win
                driver.focus(win[0])
                driver.click(left + button[0], top + button[1])
                log("rejoin: clicked Reconnect")
                clicked = True
                sleep(10)
                continue
        stuck = clicked or again and frame is not None
        at_once = not launched and (lost and bool(server) or frame is not None and own_pages())
        if (frame is None or stuck or at_once) and not launched and now() - start > (60 if stuck and not at_once else 0):
            try:  # Roblox closed, or Reconnect didn't bring us back: start the game anew
                launch(server or JOIN_LINK)
            except OSError:  # its text has the link in it
                raise RuntimeError("Windows couldn't open Roblox. Is it installed?") from None
            log("rejoin: started Bee Swarm Simulator" + (" in your private server" if server else ""))
            launched = True
            sleep(20)
            continue
        sleep(3)
    log("rejoin: gave up")
    return False


def prompt_text(ocr, frame):
    return read_text(ocr, frame, PROMPT)


# The prompt's own box in pixels, from the window's middle and top (measured 2026-12-22 on 13 different prompts:
# x 780-1136 of 1920, y 58-124; Natro counts from the middle too). PROMPT is wider, and what stands behind it is
# read as well: "Talk to Brown Bear | Shop", from the sign on a building.
PROMPT_BOX = (-194, 50, 384, 81)
CLEARER = 0.35  # only what is this white: found letters the plain picture lost ("Usethe S raw erry", 2026-12-22)


class PromptText(str):
    """What the prompt says. red: its box is red, so E does nothing now. key: the grey E key is shown beside it."""
    red = key = None


def prompt_box_text(ocr, frame):
    """What the E prompt says (a PromptText), without what is beside it. Read twice, plain and with only the white
    letters left; both readings are returned when they differ, so a word against pressing E counts in either."""
    red, key = prompt_signs(frame)
    dx, y, w, h = PROMPT_BOX
    x = max(0, frame.width // 2 + dx)
    try:
        result = ocr(frame.crop(x, y, min(w, frame.width - x), min(h, frame.height - y)), masks=[CLEARER])
        lines = [line.get("text", "") for line in (result or {}).get("lines", [])]
        if red and lines and not any(_TIME.search(line) for line in lines):
            lines += prompt_time(ocr, frame)
        if key and any("honey" in line.lower() for line in lines) and _SPEND.search(" ".join(lines)) and \
                not any(re.search(r"\d", line) for line in lines):
            lines += prompt_price(ocr, frame)
    except Exception:
        lines = []
    text = PromptText(" | ".join(dict.fromkeys(lines)))
    text.red, text.key = red, key
    return text


def prompt_signs(frame):
    """(red, key), from the colours of the prompt's box (measured 2026-12-22): when E does nothing now ("Use the
    Blueberry Dispenser (3:59:56)", "You Already Have 10 or More Ant Passes", "A challenge is in progress") the
    whole box is red, about (200, 80, 75) over whatever is behind it; when E works, its left end is the E key,
    (238, 238, 242), and the rest blue. Both False: no prompt, or one without E."""
    mid = frame.width // 2
    if mid < 200 or frame.height < 130:
        return False, False

    def share(points, fits):
        return sum(fits(*frame.pixel(mid + dx, y)) for dx, y in points) / len(points)
    red = share([(dx, y) for dx in (-172, -168, 168, 172) for y in (65, 90, 116)],
                lambda r, g, b: r - g > 50 and r - b > 50)
    key = share([(dx, y) for dx in (-174, -168, -164, -118) for y in (68, 78, 100, 112)],
                lambda r, g, b: min(r, g, b) > 215 and max(r, g, b) - min(r, g, b) < 14)
    return red > 0.8, key > 0.8


def view_hive_key(frame):
    """Whether the R key of "View Hive" is shown, right of the own hive's prompt or banner (measured 2026-12-27 at
    1920x1009: the key x 1145-1184, y 72-108, as white as the E key; the blue beside it lets through what is behind)."""
    mid = frame.width // 2
    if mid < 250 or frame.height < 130:
        return False
    key = [frame.pixel(mid + dx, y) for dx in (190, 195, 216, 220) for y in (77, 81, 104)]
    beside = [frame.pixel(mid + dx, y) for dx in (230, 236) for y in (77, 104)]
    return sum(min(p) > 215 and max(p) - min(p) < 20 for p in key) > 0.8 * len(key) and \
        all(b - r > 40 for r, _g, b in beside)


_LETTERS = None


def make_honey(frame):
    """Whether the E prompt says "Make Honey", by the shape of its letters, which are always at the same place. The number
    over the hive's balloon shines through the prompt, and then it can't be read as a text: on the own pad, 3 of 10
    places in the row (2026-12-27). There all of the letters' points are white, elsewhere at most a twelfth."""
    global _LETTERS
    if _LETTERS is None:
        d = json.loads(MAKE_HONEY.read_text(encoding="utf-8"))
        (x0, y0), step = d["from"], d["step"]
        _LETTERS = {sign: [(x0 + step * c, y0 + step * r) for r, row in enumerate(d["rows"]) for c, s in enumerate(row)
                           if s == sign] for sign in "#."}
    mid = frame.width // 2
    if mid < 250 or frame.height < 130:
        return False
    inside, beside = ([min(frame.pixel(mid + dx, y)) > 235 for dx, y in _LETTERS[sign]] for sign in "#.")
    return sum(inside) > 0.95 * len(inside) and sum(beside) < 0.05 * len(beside)


_TIME = re.compile(r"\(?\d{1,2}[:;.]\d\d(?:[:;.]\d\d)?\)?")


def prompt_time(ocr, frame):
    """The time in the prompt's second line, as a list of one text, or empty. Windows' reader mostly passes over a
    line of a few digits; put beside the end of the first line, and in more than one size, it reads them."""
    mid = frame.width // 2
    time_line, first = frame.crop(mid - 80, 91, 160, 29), frame.crop(mid + 30, 62, 146, 29)
    rows = [time_line.bgra[y * 640:(y + 1) * 640] + first.bgra[y * 584:(y + 1) * 584] for y in range(29)]
    for size, masks in ((1, [0.5]), (2, []), (3, []), (2, [CLEARER])):
        bgra = b"".join(b"".join(row[i:i + 4] * size for i in range(0, len(row), 4)) * size for row in rows)
        result = ocr(Frame(306 * size, 29 * size, bgra), masks=masks)
        for line in (result or {}).get("lines", []):
            found = _TIME.search(line.get("text", ""))
            if found:
                return [found.group()]
    return []


_SPEND = re.compile("[s5]pend", re.IGNORECASE)


def prompt_price(ocr, frame):
    """The prompt's first line with its price, as a list of one text, or empty. "Spend 25,000,000 Honey to" was mostly read
    without the number, however clear it is on the screen, and larger as well. A little softer it was read whole in 35 of
    36 pictures from two visits, plainly in 3 (2026-12-30); so was only the red in it, where the box is darkest."""
    line = frame.crop(frame.width // 2 - 104, 60, 262, 32)
    for picture, masks in ((softer(line), []), (only_red(line), [0.5])):
        for found in (ocr(picture, masks=masks) or {}).get("lines", []):
            if re.search(r"\d", found.get("text", "")) and "honey" in found["text"].lower():
                return [found["text"]]
    return []


def softer(frame):
    """Every point mixed with the ones around it, 1 2 1 across and down. Its outermost points stay as they are."""
    w, h, b = frame.width, frame.height, frame.bgra
    across = [0] * len(b)
    for i in range(4, len(b) - 4):
        across[i] = b[i - 4] + 2 * b[i] + b[i + 4]
    out, line = bytearray(b), w * 4
    for y in range(1, h - 1):
        for i in range(y * line + 4, (y + 1) * line - 4):
            out[i] = (across[i - line] + 2 * across[i] + across[i + line]) // 16
    return Frame(w, h, bytes(out))


def only_red(frame):
    out = bytearray(frame.bgra)
    out[0::4] = out[1::4] = out[2::4]
    return Frame(frame.width, frame.height, bytes(out))


DOUBT = 3  # tiles a prompt may come up beside where a hive's should, for its number to be sure


def sure_slot(slot, tiles):
    """Whether so many tiles from the ramp's side is where this hive's prompt comes up. On 2026-12-30 the walk to the ramp
    had ended somewhere else: the own hive, the second, came up at 17 tiles (12 to 14 is its place) and was taken for the
    third. Every walk after that was one hive too long."""
    return abs(PAD_SPACING * slot + PAD_OFFSET - PAD_ZONE_EDGE / 2 - tiles) <= DOUBT


def claim_hive(walker, ocr, frame_source, tap, slots=6, facing_hives=True, press=True, log=print,
               mine_only=False, is_mine=None, known=None):
    """Find a hive on the row, claim it if it's free, and return its slot (1 = cannon end) or None.

    Starts where you spawn after joining: in front of the hives, camera facing them. Walks into the
    hive wall and back out SCAN_OUT tiles, runs right into the ramp's side at the cannon end, squares up
    on the hive wall again (the ramp's side pushes the character outward), then steps back along the row one tile at a
    time reading the E prompt (pad k is about 9.6 x k - 5.6 tiles from the ramp). "Claim Hive" is claimed (E pressed only on that text); "Make Honey"
    means the hive is already yours (same server). The slot comes from the distance walked. press=False reads without pressing (for testing).
    mine_only: look for your own hive only (free hives are passed by); is_mine(), when given, is a second
    sign of your own pad (the hive's banner, which shows instead of "Make Honey" when the bag is empty).
    known: the number it had so far, which stays when the distance doesn't surely say another one.
    """
    toward_hives, away, to_ramp, from_ramp = ("w", "s", "d", "a") if facing_hives else ("s", "w", "a", "d")
    def to_the_ramp(out=SCAN_OUT):
        walker.walk(12, toward_hives)
        walker.walk(SCAN_OUT, away)  # never further out here: from 4.5 the push climbs the ramp
        walker.walk(9.6 * slots + 12, to_ramp)
        walker.walk(8, toward_hives)  # pushing along the ramp's side drifts the character outward: square up again
        walker.walk(out, away)

    def mine(text):
        return "make honey" in text or (is_mine is not None and bool(is_mine()))

    to_the_ramp()
    # No pad reaches to the ramp. One there: the character never got there (2026-12-23, just after a respawn it stood
    # still on its pad while the keys were held, and 4 tiles "to the middle" took it off the pad).
    text = prompt_text(ocr, frame_source()).lower()
    if "claim hive" in text or mine(text):
        log("claim_hive: a hive right beside the ramp can't be; walking there again")
        to_the_ramp()

    def to_the_middle(tiles, slot):
        """Onto the middle of the pad, whichever side of it this is: from the edge beside the ramp the camera sits
        half outside the hive; and a prompt that showed late (2026-12-23: slot 1 at 5 tiles, its middle is at 4)
        with 2 more tiles away from the ramp ended between two pads, and the way home was lost for 5 minutes."""
        more = max(-3.0, min(3.0, PAD_SPACING * slot + PAD_OFFSET - tiles))
        if abs(more) >= 0.25:
            there, back = (from_ramp, to_ramp) if more > 0 else (to_ramp, from_ramp)
            walker.walk(round(abs(more), 1), there)
            looks = (prompt_text(ocr, frame_source()).lower() for _ in range(3))
            if not any("claim hive" in text or mine(text) for text in looks):
                log("claim_hive: the hive's prompt is gone; stepping back")
                walker.walk(round(abs(more), 1), back)

    # Your own hive is there: missed (2026-12-27: the character went over its own pad too near the wall and no prompt
    # showed), the row is walked once more, further out
    for again in ((False, True) if mine_only else (False,)):
        if again:
            log("claim_hive: your hive's prompt didn't show; along the row again, further out")
            to_the_ramp(SCAN_OUT + SCAN_FURTHER)
        for tiles in range(int(9.6 * slots + 8)):
            text = prompt_text(ocr, frame_source()).lower()
            slot = max(1, min(slots, round((tiles + PAD_ZONE_EDGE - PAD_OFFSET) / PAD_SPACING)))
            if "claim hive" in text and not mine_only:
                if press:
                    tap("e", 0.08)
                log(f"claim_hive: {'claimed' if press else 'found free'} slot {slot} ({tiles} tiles from the ramp)")
                to_the_middle(tiles, slot)
                return slot
            if mine(text):
                if known and slot != known and not sure_slot(slot, tiles):
                    log(f"claim_hive: your hive at {tiles} tiles is neither surely slot {slot} nor another: still {known}")
                    return known
                log(f"claim_hive: slot {slot} is already yours ({tiles} tiles from the ramp)")
                to_the_middle(tiles, slot)
                return slot
            walker.walk(1, from_ramp)
    log("claim_hive: none of the hives is yours" if mine_only else "claim_hive: no free hive found")
    return None


# The hive wall as seen from the spawn point with the camera all the way out (measured 2026-12-23, by day and by night,
# all eight ways round): between the six hives stand five dark posts, evenly apart. Looking any other way there are
# never three like that. The panels between them tell nothing: each has the colour its player chose. During Beesmas the
# posts are plain grey (80-88 by day, 2026-12-25), and in a haze of snow a little blue: up to (109, 119, 123).
POST_ROWS = (0.055, 0.065, 0.075, 0.085, 0.095, 0.105)
POST_WIDE = (14, 75)     # pixels at 1009 high, as all of these
POST_APART = (185, 240)  # 211 from the spawn point, 195 from 2 tiles behind it
PAD_Y = (372, 420)
# Pixels of the game's red arrow on a pad: 124-540 on free ones, at most 9 on others. In a haze it is paler, but parts of
# it still have less blue than green, unlike the red side of a bag. A hive's own colour can be like that too, so this
# counts only when no arrow is clearly red
ARROW = 60


def hive_wall(frame):
    """{slot: x in the picture} when the camera faces the hives from the spawn point, else None."""
    w, h, b = frame.width, frame.height, frame.bgra
    posts, wide = [], 0
    for x in range(int(w * 0.1), int(w * 0.95), 6):
        dark = 0
        for row in POST_ROWS:
            i = (int(h * row) * w + x) * 4
            blue, green, red = b[i], b[i + 1], b[i + 2]
            dark += (35 < red < 115 and 0.45 * red < green < 0.86 * red and blue < 0.62 * red and blue < green
                     or 35 < red < 125 and red - 6 <= green <= blue + 6 and blue <= 1.22 * red + 4)
        if dark >= 5:
            wide += 6
        elif wide:
            if POST_WIDE[0] <= wide * 1009 / h <= POST_WIDE[1]:
                posts.append(x - 3 - wide / 2)
            wide = 0
    row = []
    for a in posts:
        for c in posts:
            line, apart = [a, c], c - a
            if not POST_APART[0] <= apart * 1009 / h <= POST_APART[1]:
                continue
            while True:
                after = [x for x in posts if abs(x - line[-1] - apart) <= 0.13 * apart]
                if not after:
                    break
                line.append(after[0])
            row = max(row, line, key=len)
    if len(row) < 3:
        return None
    apart = (row[-1] - row[0]) / (len(row) - 1)
    ahead = min(((a + c) / 2 for a, c in zip(row, row[1:])), key=lambda x: abs(x - w / 2))  # slot 3, from the spawn point
    return {slot: round(ahead + (3 - slot) * apart) for slot in range(1, 7)}


def free_slots(frame, wall):
    """The slots of hive_wall() with the tip of the game's red arrow on their pad: hives nobody has. Slot 5's pad is
    mostly hidden behind a board."""
    w, b, k = frame.width, frame.bgra, frame.height / 1009
    clear, pale = [], []
    for slot, x in wall.items():
        tip = hazy = 0
        for y in range(int(PAD_Y[0] * k), int(PAD_Y[1] * k)):
            for i in range((y * w + max(0, int(x - 45 * k))) * 4, (y * w + min(w, int(x + 45 * k))) * 4, 4):
                if b[i + 2] >= 230 and b[i + 1] <= 100:
                    tip += b[i + 1] <= 60 and b[i] <= 40
                    hazy += b[i] <= b[i + 1] - 12
        if tip >= ARROW * k * k:
            clear.append(slot)
        if hazy >= ARROW * k * k:
            pale.append(slot)
    return clear or pale


def face_hives(walker, frame_source, log=print, wait=time.sleep):
    """After joining: the camera all the way out, tilted as the routes want it and turned to the hives. Returns the
    free slots, or None when no way round shows the hives (then it faces as it did)."""
    walker.level()
    walker.zoom_out()
    # It faces them or the other way. Something behind it can stop the camera short at first, and there no zooming gets it
    # past that. Where nothing is behind it, it gets all the way out, and in single steps round from there it stays so
    # (2026-12-25; after half a turn at once it was a sixth too close). The last turn is back to the start
    for turn in (4, 1, 1, 1, 1, 1, 1, 1, 1, 4):
        for _ in range(2):
            wait(0.4)
            frame = frame_source()
            wall = hive_wall(frame) if frame is not None else None
            if wall:
                return free_slots(frame, wall)
        walker.rotate(turn)
        walker.zoom_out()
    log("claim_hive: the hives are nowhere in sight")
    return None


# Natro's nm_claimHiveSlot and slotMove (submacros/natro_macro.ahk, GPL-3.0, NatroTeam/NatroMacro commit 094f9c7).
# Keys are for a camera facing the hives, from where you spawn.
SLOT_WALKS = (
    ((4, "d"), (20, "d", "w")),
    ((13, "w", "d"), (6, "w")),
    ((20, "w"), (4, "s")),
    ((13, "a", "w"), (6, "w")),
    ((4, "a"), (20, "a", "w")),
    ((12, "a", "w"), (13, "a"), (10, "a", "w")),
)


def natro_claim(walker, ocr, frame_source, tap, free, prefer=None, log=print, wait=time.sleep):
    """Claim one of the free slots from the spawn point, the camera facing the hives. Returns its slot, or None if it
    didn't end on "Claim Hive" (E is pressed on nothing else)."""
    if not free:
        log("claim_hive: no free slot seen from the spawn point")
        return None
    slot = prefer if prefer in free else free[0]
    log(f"claim_hive: free slots {free}, going to {slot}")
    for tiles, *keys in SLOT_WALKS[slot - 1]:
        walker.walk(tiles, *keys)
    wait(0.5)
    for tiles, key in ((3, "a"), (6, "d"), (3, "a")):  # the way to slot 5 ended beside its pad (2026-12-22)
        if "claim hive" in prompt_text(ocr, frame_source()).lower():
            tap("e", 0.1)
            log(f"claim_hive: claimed slot {slot}")
            return slot
        walker.walk(tiles, key)
        wait(0.3)
    log(f"claim_hive: no \"Claim Hive\" at slot {slot}")
    return None
