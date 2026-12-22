"""Get back into the game after a disconnect, and claim a hive.

rejoin() handles Roblox's "Disconnected" dialog (idle kick, lost connection, server shutdown):
it reads the dialog with OCR, clicks its Reconnect button (found by reading the word, so a moved
button still works), and if there is no button, or Roblox isn't open at all, starts Bee Swarm
Simulator with a roblox:// link. Then it waits until the game's top bar (honey count) can be read.

natro_claim() is Natro Macro's way to a hive (nm_claimHiveSlot, GPL-3.0): look at the six slots from where
you spawn, pick a free one by colour and walk Natro's measured path to it. If that doesn't end on a
"Claim Hive" prompt, claim_hive() finds one.

claim_hive() walks along the hive row from the cannon end reading the E prompt at each pad and
claims the first free one ("Claim Hive"). Every other prompt it passes ("Send Trade Request to ..."
on another player's pad) is left alone: E is only ever pressed on a prompt it has just read.
It returns the slot it claimed, counted from the cannon end like the routes' hive_slot.

Both work through small seams (driver, ocr, sleep, launch) so they can be tested without the game.
"""

import os
import re
import time

BSS_PLACE_ID = 1537690962
JOIN_LINK = f"roblox://placeId={BSS_PLACE_ID}"

DIALOG = (0.35, 0.33, 0.30, 0.34)  # where Roblox draws its disconnect dialog (fractions of the window)
PROMPT = (0.35, 0.05, 0.30, 0.08)  # the E prompt band at the top
HUD = (0.33, 0.015, 0.35, 0.045)   # honey and pollen counters

# Hive row, measured 2026-12-20: pad k (1 = cannon end) is centred about 9.6 x k - 5.6 tiles from the
# ramp's side, and its prompt shows from about 2 tiles before the centre.
PAD_SPACING, PAD_OFFSET, PAD_ZONE_EDGE = 9.6, -5.6, 2
SCAN_OUT = 3  # tiles out from the hive wall: "Make Honey" shows 1.5-5.5 out, "Claim Hive" only on the
              # white pads nearer the wall (missed at 4.5 after the ramp drift, 2026-12-21)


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


def rejoin(driver, ocr, log=print, timeout_s=180, sleep=time.sleep, launch=os.startfile, now=time.monotonic):
    """Get back into BSS. Returns True when the game has loaded, False on timeout."""
    start = now()
    clicked = launched = False
    while now() - start < timeout_s:
        win = driver.game_window()
        frame = driver.game_frame() if win else None
        if frame is not None and in_game(ocr, frame) and not disconnected(ocr, frame):
            log("rejoin: in the game")
            return True
        if frame is not None and disconnected(ocr, frame):
            button = None if clicked else reconnect_button(ocr, frame)
            if button is not None:
                _, left, top, _, _ = win
                driver.focus(win[0])
                driver.click(left + button[0], top + button[1])
                log("rejoin: clicked Reconnect")
                clicked = True
                sleep(10)
                continue
        if (frame is None or clicked) and not launched and now() - start > (60 if clicked else 0):
            launch(JOIN_LINK)  # Roblox closed, or Reconnect didn't bring us back: start the game fresh
            log("rejoin: started Bee Swarm Simulator")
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


def prompt_box_text(ocr, frame):
    """What the E prompt says, without what is beside it. Read twice, plain and with only the white letters left;
    both readings are returned when they differ, so a word against pressing E counts in either."""
    dx, y, w, h = PROMPT_BOX
    x = max(0, frame.width // 2 + dx)
    try:
        result = ocr(frame.crop(x, y, min(w, frame.width - x), min(h, frame.height - y)), masks=[CLEARER])
    except Exception:
        return ""
    return " | ".join(dict.fromkeys(line.get("text", "") for line in (result or {}).get("lines", [])))


def claim_hive(walker, ocr, frame_source, tap, slots=6, facing_hives=True, press=True, log=print,
               mine_only=False, is_mine=None):
    """Find a hive on the row, claim it if it's free, and return its slot (1 = cannon end) or None.

    Starts where you spawn after joining: in front of the hives, camera facing them. Walks into the
    hive wall and back out SCAN_OUT tiles, runs right into the ramp's side at the cannon end, squares up
    on the hive wall again (the ramp's side pushes the character outward), then steps back along the row one tile at a
    time reading the E prompt (pad k is about 9.6 x k - 5.6 tiles from the ramp). "Claim Hive" is claimed (E pressed only on that text); "Make Honey"
    means the hive is already yours (same server). The slot comes from the distance walked. press=False reads without pressing (for testing).
    mine_only: look for your own hive only (free hives are passed by); is_mine(), when given, is a second
    sign of your own pad (the hive's banner, which shows instead of "Make Honey" when the bag is empty).
    """
    toward_hives, away, to_ramp, from_ramp = ("w", "s", "d", "a") if facing_hives else ("s", "w", "a", "d")
    walker.walk(12, toward_hives)
    walker.walk(SCAN_OUT, away)
    walker.walk(9.6 * slots + 12, to_ramp)
    walker.walk(8, toward_hives)  # pushing along the ramp's side drifts the character outward: square up again
    walker.walk(SCAN_OUT, away)
    for tiles in range(int(9.6 * slots + 8)):
        text = prompt_text(ocr, frame_source()).lower()
        slot = max(1, min(slots, round((tiles + PAD_ZONE_EDGE - PAD_OFFSET) / PAD_SPACING)))
        if "claim hive" in text and not mine_only:
            if press:
                tap("e", 0.08)
            log(f"claim_hive: {'claimed' if press else 'found free'} slot {slot} ({tiles} tiles from the ramp)")
            return slot
        if "make honey" in text or (is_mine is not None and is_mine()):
            log(f"claim_hive: slot {slot} is already yours ({tiles} tiles from the ramp)")
            return slot
        walker.walk(1, from_ramp)
    log("claim_hive: no free hive found")
    return None


# Natro's nm_claimHiveSlot, nm_detectHiveSlots and slotMove (submacros/natro_macro.ahk, GPL-3.0,
# NatroTeam/NatroMacro commit 094f9c7). Keys are for a camera facing the hives, as you spawn.
SLOT_X = (0.9013, 0.7007, 0.4954, 0.3046, 0.1021, 0.0561)
SLOT_Y = (0, 0, 0, 0, 0, 0.6985)
SLOT_WALKS = (
    ((4, "d"), (20, "d", "w")),
    ((13, "w", "d"), (6, "w")),
    ((20, "w"), (4, "s")),
    ((13, "a", "w"), (6, "w")),
    ((4, "a"), (20, "a", "w")),
    ((12, "a", "w"), (13, "a"), (10, "a", "w")),
)


def free_slots(frame):
    """Slots (1 = cannon end) whose spot has the reddish tint of an unclaimed hive."""
    W, H, b = frame.width, frame.height, frame.bgra
    left, top, w, h = W / 2 - H * 0.4, H * 0.25, H * 0.8, H * 0.1
    out = []
    for slot, (fx, fy) in enumerate(zip(SLOT_X, SLOT_Y), 1):
        x, y = min(W - 1, max(0, int(left + w * fx))), min(H - 1, int(top + h * fy))
        blue, green, red = b[(y * W + x) * 4:(y * W + x) * 4 + 3]
        if red > green + 7 and red > blue + 7:
            out.append(slot)
    return out


def natro_claim(walker, ocr, frame_source, tap, prefer=None, log=print, wait=time.sleep):
    """Claim a free hive from the spawn point. Returns its slot, or None if it didn't end on "Claim Hive"
    (E is pressed on nothing else). The camera ends facing the hives."""
    for _ in range(5):
        walker.tilt(1)
        walker.zoom(-1)
    free = []
    for _ in range(4):
        wait(0.1)
        frame = frame_source()
        free = free_slots(frame) if frame is not None else []
        if free:
            break
        walker.rotate(4)  # looking the other way: turn round (after the fourth look: back to the start)
    walker.tilt(-4)
    walker.zoom(5)
    if not free:
        log("claim_hive: no free slot seen from the spawn point")
        return None
    slot = prefer if prefer in free else free[0]
    log(f"claim_hive: free slots {free}, going to {slot}")
    for tiles, *keys in SLOT_WALKS[slot - 1]:
        walker.walk(tiles, *keys)
    wait(0.5)
    if "claim hive" not in prompt_text(ocr, frame_source()).lower():
        log(f"claim_hive: no \"Claim Hive\" at slot {slot}")
        return None
    tap("e", 0.1)
    log(f"claim_hive: claimed slot {slot}")
    return slot
