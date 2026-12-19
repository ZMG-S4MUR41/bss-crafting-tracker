"""Bee Swarm Simulator crafting tracker: Tide Popper and Gummy Boots.

Run:  python bss_tracker.py

Pages (sidebar, Ctrl+1 .. Ctrl+5, or Ctrl+K to jump to any item):
  Goals       honeycomb progress for each goal; click a cell to open that item
  Inventory   type what you own; changes save automatically
  Recipes     all 20 Blender recipes with pictures; click an ingredient to open its recipe
  Craft plan  what to blend, in order, and which raw materials are still missing
  Scan        read your inventory from a screenshot (Windows OCR) with a hotkey you choose

Alt+Left / Alt+Right go back and forward, like a web browser.
Honey accepts shorthand like 2.38T, 150B, 25M or 2,378,764,222,550.
Your numbers are saved to bss_progress.json next to this file.
Item pictures live in bss_icons/ (Name_24.png, Name_40.png, Name_80.png).
Right-click any item picture to choose your own. Items without a picture show a hexagon with initials.
Recipes come from the Bee Swarm Simulator wiki Blender page (December 2026).
Only the Python standard library and Windows' built-in OCR are needed.
"""
import ctypes
import difflib
import hashlib
import json
import math
import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from collections import defaultdict
from ctypes import wintypes
from functools import lru_cache
from pathlib import Path
from tkinter import ttk, messagebox, filedialog

HERE = Path(__file__).resolve().parent
SAVE_FILE = HERE / "bss_progress.json"
ICON_DIR = HERE / "bss_icons"
SCAN_DIR = HERE / "bss_scans"
OCR_SCRIPT = HERE / "bss_ocr.ps1"
ICON_SIZES = (24, 40, 80)
CRAFT_MINUTES = 5  # Blender time per crafted item

# ================================================================ game data

# Blender recipes: item -> ingredients per 1 crafted (wiki order)
RECIPES = {
    "Red Extract": {"Royal Jelly": 10, "Strawberry": 50},
    "Blue Extract": {"Royal Jelly": 10, "Blueberry": 50},
    "Enzymes": {"Royal Jelly": 10, "Pineapple": 50},
    "Oil": {"Royal Jelly": 10, "Sunflower Seed": 50},
    "Glue": {"Royal Jelly": 10, "Gumdrops": 50},
    "Tropical Drink": {"Coconut": 10, "Enzymes": 2, "Oil": 2},
    "Gumdrops": {"Pineapple": 3, "Strawberry": 3, "Blueberry": 3},
    "Moon Charm": {"Royal Jelly": 1, "Pineapple": 5, "Gumdrops": 5},
    "Glitter": {"Moon Charm": 25, "Magic Bean": 1},
    "Star Jelly": {"Royal Jelly": 100, "Glitter": 3},
    "Purple Potion": {"Neonberry": 3, "Red Extract": 3, "Blue Extract": 3, "Glue": 3},
    "Soft Wax": {"Honeysuckle": 5, "Oil": 1, "Enzymes": 1, "Royal Jelly": 10},
    "Hard Wax": {"Soft Wax": 3, "Enzymes": 3, "Bitterberry": 33, "Royal Jelly": 33},
    "Swirled Wax": {"Hard Wax": 3, "Soft Wax": 9, "Purple Potion": 6, "Royal Jelly": 3333},
    "Caustic Wax": {"Hard Wax": 5, "Enzymes": 5, "Neonberry": 25, "Royal Jelly": 5252},
    "Field Dice": {"Soft Wax": 1, "Whirligig": 1, "Red Extract": 1, "Blue Extract": 1},
    "Smooth Dice": {"Field Dice": 3, "Soft Wax": 3, "Whirligig": 3, "Oil": 3},
    "Loaded Dice": {"Smooth Dice": 3, "Hard Wax": 3, "Oil": 3, "Glue": 1},
    "Super Smoothie": {"Neonberry": 3, "Star Jelly": 3, "Purple Potion": 3, "Tropical Drink": 6},
    "Turpentine": {"Super Smoothie": 10, "Caustic Wax": 10, "Star Jelly": 100, "Honeysuckle": 1000},
}

TARGETS = {
    "Gummy Boots": {
        "Honey": 100_000_000_000, "Glue": 500, "Glitter": 250, "Red Extract": 250,
        "Blue Extract": 250, "Satisfying Vial": 1, "Motivating Vial": 1,
    },
    "Tide Popper": {
        "Honey": 2_500_000_000_000, "Blue Extract": 1500, "Stinger": 150,
        "Tropical Drink": 150, "Swirled Wax": 75, "Super Smoothie": 50, "Comforting Vial": 3,
    },
}
GOAL_OPTIONS = ("Gummy Boots", "Tide Popper", "Both")

# Inventory read from the game on 2026-12-18 (the last eight were not read: 0)
DEFAULT_INVENTORY = {
    "Honey": 2_378_764_222_550, "Blue Extract": 363, "Red Extract": 279, "Glitter": 127,
    "Glue": 510, "Stinger": 229, "Tropical Drink": 164, "Swirled Wax": 28,
    "Super Smoothie": 52, "Comforting Vial": 4, "Satisfying Vial": 1, "Motivating Vial": 1,
    "Purple Potion": 114, "Hard Wax": 50, "Soft Wax": 260, "Moon Charm": 1452,
    "Gumdrops": 2953, "Magic Bean": 219, "Oil": 199, "Enzymes": 138, "Royal Jelly": 16059,
    "Blueberry": 36840, "Strawberry": 6665, "Pineapple": 50658, "Sunflower Seed": 33879,
    "Bitterberry": 10468, "Neonberry": 295, "Honeysuckle": 2574,
    "Coconut": 0, "Star Jelly": 0, "Caustic Wax": 0, "Whirligig": 0,
    "Field Dice": 0, "Smooth Dice": 0, "Loaded Dice": 0, "Turpentine": 0,
}
ITEMS = list(DEFAULT_INVENTORY)


def _ordered_unique(seq):
    seen, out = set(), []
    for x in seq:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out


GOAL_ITEMS = _ordered_unique(i for t in TARGETS.values() for i in t)


def _tree(item, acc):
    for ing in RECIPES.get(item, {}):
        if ing not in acc:
            acc.add(ing)
            _tree(ing, acc)
    return acc


_reach = set()
for _g in GOAL_ITEMS:
    _tree(_g, _reach)
TREE_ITEMS = [i for i in ITEMS if i in _reach and i not in GOAL_ITEMS]
OTHER_ITEMS = [i for i in ITEMS if i not in GOAL_ITEMS and i not in TREE_ITEMS]
USED_IN = {i: [r for r, ings in RECIPES.items() if i in ings] for i in ITEMS}
ICON_NAMES = _ordered_unique(list(TARGETS) + ITEMS)

ITEM_COLORS = {
    "Honey": "#f5b700", "Royal Jelly": "#f2c7e8", "Blue Extract": "#3b82f6", "Red Extract": "#ef4444",
    "Glitter": "#d8b4fe", "Glue": "#a3b8cc", "Stinger": "#94a3b8", "Tropical Drink": "#fb923c",
    "Swirled Wax": "#c084fc", "Super Smoothie": "#a855f7", "Comforting Vial": "#60a5fa",
    "Satisfying Vial": "#f472b6", "Motivating Vial": "#f87171", "Purple Potion": "#9333ea",
    "Hard Wax": "#d97706", "Soft Wax": "#fcd34d", "Moon Charm": "#cbd5e1", "Gumdrops": "#f472b6",
    "Magic Bean": "#4ade80", "Oil": "#eab308", "Enzymes": "#2dd4bf", "Blueberry": "#2563eb",
    "Strawberry": "#dc2626", "Pineapple": "#facc15", "Sunflower Seed": "#a16207",
    "Bitterberry": "#7c3aed", "Neonberry": "#22d3ee", "Honeysuckle": "#fde68a", "Coconut": "#92400e",
    "Star Jelly": "#fde047", "Caustic Wax": "#84cc16", "Whirligig": "#38bdf8", "Field Dice": "#e5e7eb",
    "Smooth Dice": "#93c5fd", "Loaded Dice": "#fca5a5", "Turpentine": "#65a30d",
    "Gummy Boots": "#ec4899", "Tide Popper": "#0ea5e9",
}

# ================================================================ crafting logic

SUFFIXES = {"K": 1e3, "M": 1e6, "B": 1e9, "T": 1e12, "Q": 1e15}


def parse_number(text):
    """Turn '2.38T', '150b', '1,500' or '' into an int. Raises ValueError if invalid."""
    t = text.strip().replace(",", "").replace(" ", "").upper()
    if not t:
        return 0
    value = int(round(float(t[:-1]) * SUFFIXES[t[-1]])) if t[-1] in SUFFIXES else int(t)
    if value < 0:
        raise ValueError("negative")
    return value


def short_number(n):
    for suffix, size in (("Q", 1e15), ("T", 1e12), ("B", 1e9), ("M", 1e6)):
        if n >= size:
            return f"{n / size:.2f}{suffix}"
    return f"{n:,}"


def fmt(item, n):
    return short_number(n) if item == "Honey" else f"{n:,}"


def expand(inventory, wants):
    """Use what you own first, craft the rest; return (crafts, raw shortfall)."""
    pool = dict(inventory)
    crafts = defaultdict(int)
    short = defaultdict(int)

    def need(item, amount):
        have = pool.get(item, 0)
        used = min(have, amount)
        pool[item] = have - used
        amount -= used
        if amount <= 0:
            return
        if item in RECIPES:
            crafts[item] += amount
            for ingredient, per in RECIPES[item].items():
                need(ingredient, per * amount)
        else:
            short[item] += amount

    for item, amount in wants:
        need(item, amount)
    return dict(crafts), dict(short)


def goal_names(goal):
    return list(TARGETS) if goal == "Both" else [goal]


def plan(inventory, target_names):
    return expand(inventory, [(i, a) for n in target_names for i, a in TARGETS[n].items()])


def plan_item(inventory, item, qty):
    """Craft qty more of item, using the stock of its ingredients first."""
    crafts, short = expand(inventory, [(ing, per * qty) for ing, per in RECIPES[item].items()])
    crafts[item] = crafts.get(item, 0) + qty
    return crafts, short


@lru_cache(maxsize=None)
def depth(item):
    return 0 if item not in RECIPES else 1 + max(depth(i) for i in RECIPES[item])


def craft_order(crafts):
    order = list(RECIPES)
    return sorted(crafts.items(), key=lambda kv: (depth(kv[0]), order.index(kv[0])))


def max_craftable(inventory, item):
    return min(inventory.get(i, 0) // per for i, per in RECIPES[item].items())


def goal_status(inventory, name, bucko):
    """Return (fraction done, requirements met, requirements total)."""
    parts = [min(inventory.get(i, 0) / a, 1.0) for i, a in TARGETS[name].items()]
    if name == "Tide Popper":
        parts.append(1.0 if bucko else 0.0)
    met = sum(1 for p in parts if p >= 1.0)
    return sum(parts) / len(parts), met, len(parts)


def item_note(inventory, item):
    """One plain sentence about where an item stands."""
    have = inventory.get(item, 0)
    short = [(g, req[item] - have) for g, req in TARGETS.items() if item in req and req[item] > have]
    if short:
        g, n = max(short, key=lambda s: s[1])
        return f"Need {fmt(item, n)} more for {g}", "bad"
    if any(item in req for req in TARGETS.values()):
        return "Enough for your goals", "good"
    if USED_IN.get(item):
        uses = USED_IN[item]
        return ("Used in " + " and ".join(uses) if len(uses) <= 2 else f"Used in {len(uses)} recipes"), "muted"
    return "Not used by other recipes", "muted"


# ================================================================ OCR

def _plural_forms(name):
    forms = {name}
    if name.endswith("y") and not name.endswith("ey"):
        forms.add(name[:-1] + "ies")
    elif name.endswith(("x", "sh", "ch")):
        forms.add(name + "es")
    elif not name.endswith("s"):
        forms.add(name + "s")
    return forms


def _key(text):
    return re.sub(r"[^a-z]", "", text.lower())


ALIASES = {_key(form): name for name in ITEMS for form in _plural_forms(name)}
_NUM_RE = re.compile(r"\d{1,3}(?:[,.]\d{3})+|\d+")


def _ocr_number(text):
    t = text.strip().lstrip("xX\u00d7*:").rstrip(".,:;")
    t = t.translate(str.maketrans({"O": "0", "o": "0", "D": "0", "l": "1", "I": "1", "|": "1", "S": "5"}))
    if _NUM_RE.fullmatch(t):
        return int(re.sub(r"[,.]", "", t))
    return None


def _box(words):
    x0 = min(w["x"] for w in words)
    y0 = min(w["y"] for w in words)
    x1 = max(w["x"] + w["w"] for w in words)
    y1 = max(w["y"] + w["h"] for w in words)
    return {"x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0}


def _center(b):
    return b["x"] + b["w"] / 2, b["y"] + b["h"] / 2


def parse_ocr(ocr):
    """Match item names to the counts printed next to them.

    Returns detections [{item, value, confidence, name_box, num_box}] and the text that was read.
    """
    names, numbers = [], []
    for line in ocr.get("lines", []):
        words = line.get("words", [])
        used = set()
        for size in (3, 2, 1):
            for i in range(len(words) - size + 1):
                if any(j in used for j in range(i, i + size)):
                    continue
                k = _key(" ".join(w["t"] for w in words[i:i + size]))
                if len(k) < 3:
                    continue
                item = ALIASES.get(k)
                score = 1.0
                if item is None and len(k) >= 5:
                    close = difflib.get_close_matches(k, ALIASES, n=1, cutoff=0.84)
                    if close:
                        item = ALIASES[close[0]]
                        score = difflib.SequenceMatcher(None, k, close[0]).ratio()
                if item:
                    used.update(range(i, i + size))
                    names.append({"item": item, "box": _box(words[i:i + size]), "score": score})
        for i, w in enumerate(words):
            if i in used:
                continue
            value = _ocr_number(w["t"])
            if value is not None:
                numbers.append({"value": value, "box": _box([w])})

    def dedupe(entries, same):
        out = []
        for e in entries:
            cx, cy = _center(e["box"])
            dup = False
            for o in out:
                ox, oy = _center(o["box"])
                if same(e, o) and abs(cx - ox) < 14 and abs(cy - oy) < 10:
                    if len(str(e.get("value", ""))) > len(str(o.get("value", ""))):
                        o.update(e)
                    dup = True
                    break
            if not dup:
                out.append(dict(e))
        return out

    names = dedupe(names, lambda a, b: a["item"] == b["item"])
    numbers = dedupe(numbers, lambda a, b: True)

    pairs = []
    for ni, n in enumerate(names):
        ib = n["box"]
        icx, icy = _center(ib)
        lh = max(ib["h"], 10)
        for mi, m in enumerate(numbers):
            nb = m["box"]
            ncx, ncy = _center(nb)
            dx, dy = ncx - icx, ncy - icy
            if abs(dy) < lh * 0.8 and nb["x"] >= ib["x"] + ib["w"] - 6:
                score, conf = (nb["x"] - ib["x"] - ib["w"]) * 0.6, "high"
            elif abs(dx) < max(ib["w"], 70):
                score, conf = (abs(dy) if dy < 0 else dy * 1.3) + abs(dx) * 0.4, "medium"
            else:
                continue
            if score <= lh * 9:
                pairs.append((score, ni, mi, conf))
    pairs.sort()
    taken_n, taken_m, found = set(), set(), {}
    for score, ni, mi, conf in pairs:
        if ni in taken_n or mi in taken_m:
            continue
        item = names[ni]["item"]
        if item in found and found[item]["score"] <= score:
            continue
        taken_n.add(ni)
        taken_m.add(mi)
        if names[ni]["score"] < 0.95 and conf == "high":
            conf = "medium"
        found[item] = {"item": item, "value": numbers[mi]["value"], "confidence": conf, "score": score,
                       "name_box": names[ni]["box"], "num_box": numbers[mi]["box"]}

    if "Honey" not in found:  # the honey counter at the top of the screen has no label
        big = [m for i, m in enumerate(numbers) if i not in taken_m and m["value"] >= 1_000_000]
        if big:
            m = max(big, key=lambda m: m["value"])
            found["Honey"] = {"item": "Honey", "value": m["value"], "confidence": "guess", "score": 0,
                              "name_box": None, "num_box": m["box"]}
    order = {name: i for i, name in enumerate(ITEMS)}
    detections = sorted(found.values(), key=lambda d: order.get(d["item"], 999))
    text = "\n".join(line.get("text", "") for line in ocr.get("lines", []))
    return detections, text


OCR_PS1 = r"""param([string]$Image = "", [string]$Capture = "")
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
if ($Capture) {
    Add-Type -AssemblyName System.Windows.Forms, System.Drawing
    Add-Type -Namespace W -Name Dpi -MemberDefinition '[DllImport("user32.dll")] public static extern bool SetProcessDPIAware();'
    [void][W.Dpi]::SetProcessDPIAware()
    $b = [System.Windows.Forms.SystemInformation]::VirtualScreen
    $shot = New-Object System.Drawing.Bitmap $b.Width, $b.Height
    $g = [System.Drawing.Graphics]::FromImage($shot)
    $g.CopyFromScreen($b.Left, $b.Top, 0, 0, $shot.Size)
    $shot.Save($Capture, [System.Drawing.Imaging.ImageFormat]::Png)
    $g.Dispose(); $shot.Dispose()
    $Image = $Capture
}
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime]
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
function Await($op, [Type]$type) {
    $task = $asTask.MakeGenericMethod($type).Invoke($null, @($op)); [void]$task.Wait(); $task.Result }
function Read-Text([string]$path) {
    $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($path)) ([Windows.Storage.StorageFile])
    $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
    $dec = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $w = $dec.PixelWidth; $h = $dec.PixelHeight
    $scale = [Math]::Min(2.0, [Windows.Media.Ocr.OcrEngine]::MaxImageDimension / [double][Math]::Max($w, $h))
    $t = New-Object Windows.Graphics.Imaging.BitmapTransform
    $t.ScaledWidth = [uint32][Math]::Floor($w * $scale); $t.ScaledHeight = [uint32][Math]::Floor($h * $scale)
    $t.InterpolationMode = [Windows.Graphics.Imaging.BitmapInterpolationMode]::Fant
    $bmp = Await ($dec.GetSoftwareBitmapAsync([Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8,
        [Windows.Graphics.Imaging.BitmapAlphaMode]::Premultiplied, $t,
        [Windows.Graphics.Imaging.ExifOrientationMode]::IgnoreExifOrientation,
        [Windows.Graphics.Imaging.ColorManagementMode]::DoNotColorManage)) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $res = Await ($engine.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
    $stream.Dispose()
    @(foreach ($l in $res.Lines) {
        $words = @(foreach ($wd in $l.Words) { $r = $wd.BoundingRect
            [ordered]@{ t = $wd.Text; x = [int]($r.X / $scale); y = [int]($r.Y / $scale);
                        w = [int]($r.Width / $scale); h = [int]($r.Height / $scale) } })
        [ordered]@{ text = $l.Text; words = $words } })
}
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($null -eq $engine) { throw "Windows has no OCR language installed." }
$Image = (Resolve-Path $Image).Path
# Extra passes: keep only bright pixels (white game text) as black text on white
Add-Type -AssemblyName System.Drawing
function Save-Mask([string]$path, [single]$level, [string]$out) {
    $src = [System.Drawing.Image]::FromFile($path)
    $w = $src.Width; $h = $src.Height
    $mask = New-Object System.Drawing.Bitmap $w, $h
    $g = [System.Drawing.Graphics]::FromImage($mask)
    $attr = New-Object System.Drawing.Imaging.ImageAttributes
    $inv = New-Object System.Drawing.Imaging.ColorMatrix(,[single[][]]@(
        [single[]]@(-0.3,-0.3,-0.3,0,0), [single[]]@(-0.59,-0.59,-0.59,0,0), [single[]]@(-0.11,-0.11,-0.11,0,0),
        [single[]]@(0,0,0,1,0), [single[]]@(1,1,1,0,1)))
    $attr.SetColorMatrix($inv)
    $attr.SetThreshold($level)
    $g.DrawImage($src, (New-Object System.Drawing.Rectangle 0, 0, $w, $h), 0, 0, $w, $h, [System.Drawing.GraphicsUnit]::Pixel, $attr)
    $g.Dispose(); $src.Dispose()
    $mask.Save($out, [System.Drawing.Imaging.ImageFormat]::Png); $mask.Dispose()
    return @($w, $h)
}
$tmp = [System.IO.Path]::GetTempPath()
$size = Save-Mask $Image 0.22 (Join-Path $tmp "bss_ocr_mask1.png")
$null = Save-Mask $Image 0.08 (Join-Path $tmp "bss_ocr_mask2.png")
$w = $size[0]; $h = $size[1]
$lines = @(Read-Text $Image) + @(Read-Text (Join-Path $tmp "bss_ocr_mask1.png")) + @(Read-Text (Join-Path $tmp "bss_ocr_mask2.png"))
[ordered]@{ image = $Image; width = $w; height = $h; lines = $lines } | ConvertTo-Json -Depth 5 -Compress
"""


def run_ocr(image=None, capture=None, timeout=90):
    """Run Windows OCR (through PowerShell) on an image file, or capture the screen first."""
    if not OCR_SCRIPT.exists() or OCR_SCRIPT.read_text(encoding="utf-8") != OCR_PS1:
        OCR_SCRIPT.write_text(OCR_PS1, encoding="utf-8")
    args = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(OCR_SCRIPT)]
    args += ["-Capture", str(capture)] if capture else ["-Image", str(image)]
    flags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
    proc = subprocess.run(args, capture_output=True, timeout=timeout, creationflags=flags)
    out = proc.stdout.decode("utf-8", "replace").strip()
    if proc.returncode != 0 or not out.startswith("{"):
        err = proc.stderr.decode("utf-8", "replace").strip().splitlines()
        raise RuntimeError(next((e for e in err if e.strip()), "Windows OCR didn't return any text."))
    return json.loads(out)


# ================================================================ hotkey

VK_KEYS = {"F6": 0x75, "F7": 0x76, "F8": 0x77, "F10": 0x79, "Insert": 0x2D, "Home": 0x24, "Pause": 0x13}


class HotKey:
    """A system-wide key (works while the game has focus) via RegisterHotKey."""

    WM_HOTKEY, WM_QUIT, MOD_NOREPEAT = 0x0312, 0x0012, 0x4000

    def __init__(self, on_press):
        self.on_press = on_press
        self.thread = None
        self.thread_id = None

    def start(self, key):
        self.stop()
        if os.name != "nt" or key not in VK_KEYS:
            return False
        ready = threading.Event()
        result = {"ok": False}

        def run():
            user32 = ctypes.windll.user32
            self.thread_id = ctypes.windll.kernel32.GetCurrentThreadId()
            result["ok"] = bool(user32.RegisterHotKey(None, 1, self.MOD_NOREPEAT, VK_KEYS[key]))
            ready.set()
            if not result["ok"]:
                return
            msg = wintypes.MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == self.WM_HOTKEY:
                    self.on_press()
            user32.UnregisterHotKey(None, 1)

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()
        ready.wait(2)
        return result["ok"]

    def stop(self):
        if self.thread and self.thread.is_alive() and self.thread_id:
            ctypes.windll.user32.PostThreadMessageW(self.thread_id, self.WM_QUIT, 0, 0)
            self.thread.join(1)
        self.thread = None


# ================================================================ look: the hive palette

COMB = "#21160b"        # sidebar, deepest comb
BG = "#2b1d10"          # page
WAX = "#3b2915"         # raised surfaces
WAX_HI = "#4b351b"      # hover
EDGE = "#5e4524"        # dividers (decorative)
LINE = "#9a7845"        # input borders and empty cell walls: 3:1 or more on every surface
FIELD = "#1a1108"       # text boxes
CREAM = "#fff1d6"       # text
MUTED = "#d0b88f"       # secondary text
FAINT = "#9c8560"       # hints
HONEY = "#ffb81c"
HONEY_HI = "#ffcf5c"
HONEY_DIM = "#5b400f"
POLLEN = "#7cc4ff"      # links and keyboard focus
BERRY = "#ff7a85"       # short
LEAF = "#93dc78"        # done
TONE = {"good": LEAF, "bad": BERRY, "muted": MUTED}

HEAD_FAMILY = "Segoe UI"
BODY_FAMILY = "Segoe UI"


def H(size, weight="bold"):
    return (HEAD_FAMILY, size, weight)


def B(size=10, weight="normal"):
    return (BODY_FAMILY, size, weight)


def _rgb(c):
    return tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))


def shade(color, amount):
    r, g, b = _rgb(color)
    if amount < 0:
        r, g, b = (int(v * (1 + amount)) for v in (r, g, b))
    else:
        r, g, b = (int(v + (255 - v) * amount) for v in (r, g, b))
    return f"#{r:02x}{g:02x}{b:02x}"


def item_color(name):
    if name in ITEM_COLORS:
        return ITEM_COLORS[name]
    palette = ["#60a5fa", "#f472b6", "#34d399", "#fbbf24", "#a78bfa", "#f87171"]
    return palette[int(hashlib.md5(name.encode()).hexdigest(), 16) % len(palette)]


def initials(name):
    words = name.split()
    return (words[0][0] + words[1][0]).upper() if len(words) > 1 else name[:2].title()


def hex_points(cx, cy, r):
    pts = []
    for i in range(6):
        a = math.radians(60 * i - 90)  # pointy top, like a honeycomb row
        pts += [cx + r * math.cos(a), cy + r * math.sin(a)]
    return pts


def clip_below(pts, level):
    """Part of a convex polygon below a horizontal line (screen y >= level)."""
    p = [(pts[i], pts[i + 1]) for i in range(0, len(pts), 2)]
    out = []
    for i, a in enumerate(p):
        b = p[(i + 1) % len(p)]
        a_in, b_in = a[1] >= level, b[1] >= level
        if a_in:
            out.append(a)
        if a_in != b_in:
            t = (level - a[1]) / (b[1] - a[1])
            out.append((a[0] + t * (b[0] - a[0]), level))
    return [c for xy in out for c in xy]


def draw_badge(canvas, cx, cy, r, name, tags=()):
    """Stand-in picture: a coloured hexagon with the item's initials."""
    color = item_color(name)
    canvas.create_polygon(hex_points(cx, cy, r), fill=color, outline=shade(color, -0.35),
                          width=max(1, int(r // 8)), tags=tags)
    red, green, blue = _rgb(color)
    ink = "#1a1a1a" if (0.299 * red + 0.587 * green + 0.114 * blue) > 150 else "#ffffff"
    canvas.create_text(cx, cy, text=initials(name), fill=ink, font=B(max(7, int(r * 0.62)), "bold"), tags=tags)


def walk(widget):
    yield widget
    for child in widget.winfo_children():
        yield from walk(child)


def set_bg(widget, color):
    for w in walk(widget):
        if isinstance(w, (tk.Frame, tk.Label, tk.Canvas)) and not getattr(w, "keep_bg", False):
            w.configure(bg=color)


def _inside(widget, other):
    if other is None:
        return False
    a, b = str(widget), str(other)
    return b == a or b.startswith(a + ".")


def clickable(widget, command, normal, hover):
    """Make a whole row clickable, with a hover colour, and reachable with Tab + Enter."""
    top = widget.winfo_toplevel()
    for w in walk(widget):
        if isinstance(w, (tk.Entry, tk.Spinbox)):
            continue
        w.bind("<Button-1>", lambda e: top.after_idle(command))
        try:
            w.configure(cursor="hand2")
        except tk.TclError:
            pass

    def leave(_e):
        if widget.winfo_exists() and not _inside(widget, widget.winfo_containing(*widget.winfo_pointerxy())):
            set_bg(widget, normal)

    widget.configure(takefocus=1, highlightthickness=2, highlightbackground=normal, highlightcolor=POLLEN)
    widget.bind("<Enter>", lambda e: set_bg(widget, hover))
    widget.bind("<Leave>", leave)
    widget.bind("<Return>", lambda e: top.after_idle(command))
    widget.bind("<space>", lambda e: top.after_idle(command))
    widget.bind("<FocusIn>", lambda e: set_bg(widget, hover))
    widget.bind("<FocusOut>", lambda e: set_bg(widget, normal))


class Btn(tk.Label):
    """Flat button that can be reached with Tab and pressed with Enter or Space."""

    STYLES = {
        "primary": (HONEY, COMB, HONEY_HI),
        "secondary": (WAX, CREAM, WAX_HI),
        "quiet": (None, POLLEN, None),
    }

    def __init__(self, parent, text, command, kind="secondary", bg=BG, font=None, padx=16, pady=8):
        base, fg, hover = self.STYLES[kind]
        base = base or bg
        hover = hover or bg
        if kind == "quiet":
            padx, pady = 2, 2
        super().__init__(parent, text=text, bg=base, fg=fg, font=font or B(10, "bold"), padx=padx, pady=pady,
                         cursor="hand2", takefocus=1, highlightthickness=2, highlightbackground=bg,
                         highlightcolor=POLLEN)
        self.keep_bg = True
        self.base, self.hover, self.command, self.kind = base, hover, command, kind
        self.bind("<Button-1>", lambda e: self.invoke())
        self.bind("<Return>", lambda e: self.invoke())
        self.bind("<space>", lambda e: self.invoke())
        self.bind("<Enter>", lambda e: self._hover(True))
        self.bind("<Leave>", lambda e: self._hover(False))

    def _hover(self, on):
        self.configure(bg=self.hover if on else self.base)
        if self.kind == "quiet":
            self.configure(font=B(10, "bold underline") if on else B(10, "bold"))

    def invoke(self):
        self.winfo_toplevel().after_idle(self.command)


class Bar(tk.Canvas):
    """Thin rounded progress bar that stretches with its container."""

    def __init__(self, parent, height=6, bg=BG, track=EDGE, width=120):
        super().__init__(parent, height=height, width=width, bg=bg, highlightthickness=0, bd=0)
        self.h, self.track, self.frac, self.color = height, track, 0.0, HONEY
        self.bind("<Configure>", lambda e: self.redraw())

    def set(self, frac, color):
        self.frac, self.color = max(0.0, min(1.0, frac)), color
        self.redraw()

    def redraw(self):
        self.delete("all")
        w = max(self.winfo_width(), int(self["width"]))
        r = self.h / 2
        self.create_line(r, r, w - r, r, fill=self.track, width=self.h, capstyle="round")
        if self.frac > 0:
            self.create_line(r, r, r + (w - 2 * r) * self.frac, r, fill=self.color, width=self.h, capstyle="round")


class ScrollFrame(tk.Frame):
    """Vertically scrolling area; put content in .inner."""

    def __init__(self, parent, bg=BG):
        super().__init__(parent, bg=bg)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self.vsb = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview, style="Hive.Vertical.TScrollbar")
        self.inner = tk.Frame(self.canvas, bg=bg)
        self.window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=self.vsb.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.vsb.pack(side="right", fill="y")
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self.window, width=e.width))

    def scroll(self, event):
        if self.inner.winfo_height() > self.canvas.winfo_height():
            self.canvas.yview_scroll(int(-event.delta / 120), "units")

    def scroll_to(self, widget):
        self.update_idletasks()
        total = max(1, self.inner.winfo_height())
        y = widget.winfo_rooty() - self.inner.winfo_rooty()
        self.canvas.yview_moveto(max(0.0, (y - 60) / total))


class Tip:
    """Small hover note."""

    def __init__(self, root):
        self.root, self.win = root, None

    def show(self, text):
        self.hide()
        x, y = self.root.winfo_pointerxy()
        self.win = w = tk.Toplevel(self.root)
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        tk.Label(w, text=text, bg=CREAM, fg=COMB, font=B(9), padx=10, pady=6, justify="left").pack()
        w.geometry(f"+{x + 14}+{y + 18}")

    def hide(self):
        if self.win is not None:
            self.win.destroy()
            self.win = None


class Icons:
    """Item pictures from bss_icons/, loaded once per size."""

    def __init__(self, root):
        self.root, self.cache = root, {}

    @staticmethod
    def path(name, size):
        return ICON_DIR / f"{name.replace(' ', '_')}_{size}.png"

    def get(self, name, size):
        key = (name, size)
        if key not in self.cache:
            img = None
            files = [s for s in ICON_SIZES if self.path(name, s).exists()]
            if files:
                pick = min((s for s in files if s >= size), default=max(files))
                try:
                    img = tk.PhotoImage(master=self.root, file=str(self.path(name, pick)))
                    biggest = max(img.width(), img.height())
                    if biggest > size * 1.25:
                        img = img.subsample(max(1, round(biggest / size)))
                except tk.TclError:
                    img = None
            self.cache[key] = img
        return self.cache[key]

    def available(self):
        return sum(1 for n in ICON_NAMES if any(self.path(n, s).exists() for s in ICON_SIZES))

    def save_picture(self, name, source):
        """Store a PNG/GIF the user picked as this item's picture, in all sizes."""
        src = tk.PhotoImage(master=self.root, file=str(source))
        biggest = max(src.width(), src.height())
        ICON_DIR.mkdir(exist_ok=True)
        for s in ICON_SIZES:
            if biggest > s:
                img = src.subsample(math.ceil(biggest / s))
            elif biggest < s:
                img = src.zoom(max(1, s // biggest))
            else:
                img = src
            img.write(str(self.path(name, s)), format="png")
        self.cache.clear()


# ================================================================ app


class App:
    PAGES = ("Goals", "Inventory", "Recipes", "Craft plan", "Scan")

    def __init__(self, root):
        self.root = root
        root.title("Crafting Tracker for Bee Swarm Simulator")
        root.geometry("1320x860")
        root.minsize(1120, 700)
        root.configure(bg=BG)
        self.setup_fonts()
        self.setup_style()

        self.icons = Icons(root)
        self.tip = Tip(root)
        self.inv, bucko, goal, settings = self.load()
        self.bucko_var = tk.BooleanVar(value=bucko)
        self.goal_var = tk.StringVar(value=goal)
        self.hotkey_var = tk.StringVar(value=settings.get("hotkey", "F8"))
        self.minimize_var = tk.BooleanVar(value=settings.get("minimize", True))
        self.save_job = None
        self.events = queue.Queue()
        self.scanning = False
        self.last_scan = None  # (image path, ocr json, detections, text)
        self.hotkey_ok = False

        self.recipe_item = "Glue"
        self.recipe_qty = 1
        self.recipe_query = ""
        self.back_stack, self.fwd_stack = [], []
        self.state = None
        self.pages = {}
        self.current = None
        self.inv_rows = {}

        self.build_sidebar()
        main = tk.Frame(root, bg=BG)
        main.pack(side="left", fill="both", expand=True)
        self.build_topbar(main)
        self.content = tk.Frame(main, bg=BG)
        self.content.pack(fill="both", expand=True)

        root.bind_all("<MouseWheel>", self.on_wheel)
        for i, page in enumerate(self.PAGES, 1):
            root.bind_all(f"<Control-Key-{i}>", lambda e, p=page: self.navigate(p))
        root.bind_all("<Control-s>", lambda e: self.save())
        root.bind_all("<Control-k>", lambda e: self.open_jump())
        root.bind_all("<Control-f>", lambda e: self.focus_search())
        root.bind_all("<Alt-Left>", lambda e: self.go_back())
        root.bind_all("<Alt-Right>", lambda e: self.go_forward())
        root.protocol("WM_DELETE_WINDOW", self.on_close)

        self.hotkey = HotKey(lambda: self.events.put(("hotkey", None)))
        self.apply_hotkey(quiet=True)
        self.refresh_sidebar()
        self.root.after(150, self.poll_events)
        self.navigate("Goals", record=False)

    # ------------------------------------------------------------ setup

    def setup_fonts(self):
        global HEAD_FAMILY
        families = set(tkfont.families(self.root))
        if "Bahnschrift" in families:
            HEAD_FAMILY = "Bahnschrift"

    def setup_style(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("Hive.Vertical.TScrollbar", troughcolor=BG, background=WAX, bordercolor=BG,
                        arrowcolor=FAINT, lightcolor=WAX, darkcolor=WAX, gripcount=0, arrowsize=12)
        style.map("Hive.Vertical.TScrollbar", background=[("active", WAX_HI)])
        style.configure("Hive.TCombobox", fieldbackground=FIELD, background=WAX, foreground=CREAM,
                        arrowcolor=CREAM, bordercolor=LINE, lightcolor=FIELD, darkcolor=FIELD,
                        selectbackground=FIELD, selectforeground=CREAM, padding=6)
        style.map("Hive.TCombobox", fieldbackground=[("readonly", FIELD)], foreground=[("readonly", CREAM)])
        self.root.option_add("*TCombobox*Listbox.background", WAX)
        self.root.option_add("*TCombobox*Listbox.foreground", CREAM)
        self.root.option_add("*TCombobox*Listbox.selectBackground", HONEY)
        self.root.option_add("*TCombobox*Listbox.selectForeground", COMB)

    # ------------------------------------------------------------ small builders

    def entry(self, parent, width=14, justify="right", font=None):
        return tk.Entry(parent, width=width, bg=FIELD, fg=CREAM, insertbackground=CREAM, relief="flat", bd=7,
                        font=font or B(11), highlightthickness=2, highlightbackground=LINE,
                        highlightcolor=HONEY, justify=justify, selectbackground=HONEY_DIM, selectforeground=CREAM)

    def icon(self, parent, name, size, bg):
        c = tk.Canvas(parent, width=size, height=size, bg=bg, highlightthickness=0, bd=0)
        img = self.icons.get(name, size)
        if img is not None:
            c.create_image(size // 2, size // 2, image=img)
            c.image = img
        else:
            draw_badge(c, size / 2, size / 2, size / 2 - 1, name)
        c.bind("<Button-3>", lambda e: self.picture_menu(e, name))
        return c

    def picture_menu(self, event, name):
        menu = tk.Menu(self.root, tearoff=0, bg=WAX, fg=CREAM, activebackground=HONEY, activeforeground=COMB,
                       font=B(10), bd=0)
        menu.add_command(label=f"Choose a picture for {name}\u2026", command=lambda: self.choose_picture(name))
        menu.tk_popup(event.x_root, event.y_root)

    def label(self, parent, text, font=None, fg=CREAM, bg=BG, **kw):
        return tk.Label(parent, text=text, font=font or B(10), fg=fg, bg=bg, **kw)

    def section(self, parent, title, note=None, bg=BG):
        box = tk.Frame(parent, bg=bg)
        box.pack(fill="x", pady=(34, 12))
        self.label(box, title, H(15), bg=bg).pack(side="left")
        if note:
            self.label(box, note, B(10), MUTED, bg).pack(side="left", padx=(14, 0), pady=(4, 0))
        return box

    def page_title(self, page, title, intro, pad_bottom=8):
        head = tk.Frame(page, bg=BG)
        head.pack(fill="x", padx=44, pady=(18, pad_bottom))
        left = tk.Frame(head, bg=BG)
        left.pack(side="left", fill="x", expand=True)
        self.label(left, title, H(26)).pack(anchor="w")
        self.label(left, intro, B(11), MUTED, justify="left", wraplength=720).pack(anchor="w", pady=(4, 0))
        return head

    def search_box(self, parent, on_change, hint, bg=BG):
        box = tk.Frame(parent, bg=bg)
        e = self.entry(box, width=24, justify="left", font=B(10))
        e.pack(side="left")
        self.placeholder(e, hint)
        e.bind("<KeyRelease>", lambda ev: on_change(self.entry_text(e).lower()))
        e.bind("<Escape>", lambda ev: (e.delete(0, "end"), on_change("")))
        return box, e

    def placeholder(self, e, hint):
        e.hint = hint

        def show_hint(_=None):
            if not e.get():
                e.insert(0, hint)
                e.configure(fg=FAINT)
                e.showing_hint = True

        def clear_hint(_=None):
            if getattr(e, "showing_hint", False):
                e.delete(0, "end")
                e.configure(fg=CREAM)
                e.showing_hint = False

        e.bind("<FocusIn>", clear_hint, add="+")
        e.bind("<FocusOut>", show_hint, add="+")
        show_hint()

    @staticmethod
    def entry_text(e):
        return "" if getattr(e, "showing_hint", False) else e.get().strip()

    # ------------------------------------------------------------ sidebar

    def build_sidebar(self):
        side = tk.Frame(self.root, bg=COMB, width=250)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)

        brand = tk.Frame(side, bg=COMB)
        brand.pack(fill="x", padx=24, pady=(26, 30))
        logo = tk.Canvas(brand, width=40, height=44, bg=COMB, highlightthickness=0)
        for dx, dy in ((12, 12), (28, 12), (20, 26)):
            logo.create_polygon(hex_points(dx, dy + 4, 9), fill=HONEY, outline=COMB, width=2)
        logo.pack(side="left")
        names = tk.Frame(brand, bg=COMB)
        names.pack(side="left", padx=12)
        self.label(names, "Crafting Tracker", H(14), bg=COMB).pack(anchor="w")
        self.label(names, "Bee Swarm Simulator", B(9), MUTED, COMB).pack(anchor="w")

        self.nav = {}
        for i, page in enumerate(self.PAGES, 1):
            row = tk.Frame(side, bg=COMB, cursor="hand2", takefocus=1, highlightthickness=2,
                           highlightbackground=COMB, highlightcolor=POLLEN)
            row.pack(fill="x", padx=14, pady=2)
            mark = tk.Canvas(row, width=14, height=16, bg=COMB, highlightthickness=0)
            mark.pack(side="left", padx=(12, 8))
            label = self.label(row, page, B(11), CREAM, COMB, anchor="w")
            label.pack(side="left", fill="x", expand=True, pady=10)
            hint = self.label(row, f"Ctrl {i}", B(8), FAINT, COMB)
            hint.pack(side="right", padx=12)
            self.nav[page] = (row, mark, label, hint)
            for w in (row, mark, label, hint):
                w.bind("<Button-1>", lambda e, p=page: self.navigate(p))
            row.bind("<Return>", lambda e, p=page: self.navigate(p))
            row.bind("<Enter>", lambda e, p=page: self.nav_paint(p, hover=True))
            row.bind("<Leave>", lambda e, p=page: self.nav_paint(p))

        self.label(side, "Progress", H(11), MUTED, COMB).pack(anchor="w", padx=28, pady=(34, 8))
        self.side_goals = {}
        for name in TARGETS:
            box = tk.Frame(side, bg=COMB, cursor="hand2")
            box.pack(fill="x", padx=28, pady=(2, 12))
            top = tk.Frame(box, bg=COMB)
            top.pack(fill="x")
            self.label(top, name, B(10), CREAM, COMB).pack(side="left")
            pct = self.label(top, "", H(10), HONEY, COMB)
            pct.pack(side="right")
            comb = tk.Canvas(box, height=24, width=190, bg=COMB, highlightthickness=0)
            comb.pack(fill="x", pady=(6, 0))
            self.side_goals[name] = (pct, comb)
            for w in walk(box):
                w.bind("<Button-1>", lambda e: self.navigate("Goals"))

        bottom = tk.Frame(side, bg=COMB)
        bottom.pack(side="bottom", fill="x", padx=24, pady=22)
        self.status = self.label(bottom, "", B(9), MUTED, COMB, anchor="w", justify="left", wraplength=200)
        self.status.pack(fill="x", side="bottom", pady=(10, 0))
        Btn(bottom, "Save now", self.save, "secondary", COMB).pack(fill="x", side="bottom")
        self.hotkey_note = self.label(bottom, "", B(9), FAINT, COMB, anchor="w", justify="left", wraplength=200)
        self.hotkey_note.pack(fill="x", side="bottom", pady=(0, 12))
        self.refresh_sidebar()

    def nav_paint(self, page, hover=False):
        row, mark, label, hint = self.nav[page]
        on = page == self.current
        bg = WAX if on else (WAX_HI if hover else COMB)
        for w in (row, mark, label, hint):
            w.configure(bg=bg)
        row.configure(highlightbackground=bg)
        mark.delete("all")
        if on:
            mark.create_polygon(hex_points(7, 8, 6), fill=HONEY, outline="")
        label.configure(font=B(11, "bold") if on else B(11), fg=CREAM if on else MUTED if not hover else CREAM)

    def refresh_sidebar(self):
        for name, (pct, comb) in self.side_goals.items():
            frac, met, total = goal_status(self.inv, name, self.bucko_var.get())
            pct.configure(text=f"{frac:.0%}", fg=LEAF if met == total else HONEY)
            comb.delete("all")
            reqs = list(TARGETS[name].items())
            fracs = [min(self.inv.get(i, 0) / a, 1.0) for i, a in reqs]
            if name == "Tide Popper":
                fracs.append(1.0 if self.bucko_var.get() else 0.0)
            r = 11
            step = math.sqrt(3) * r
            for k, f in enumerate(fracs):
                cx, cy = r + k * step, 12
                pts = hex_points(cx, cy, r - 1)
                comb.create_polygon(pts, fill=WAX, outline=LINE)
                if f > 0:
                    clip = clip_below(pts, cy + (r - 1) - f * 2 * (r - 1))
                    if len(clip) >= 6:
                        comb.create_polygon(clip, fill=HONEY if f < 1 else LEAF, outline="")
        self.hotkey_note.configure(text=f"Press {self.hotkey_var.get()} in the game to scan your inventory."
                                   if self.hotkey_ok else "Scan key is off. Choose one on the Scan page.")

    def set_status(self, text):
        self.status.configure(text=text)

    # ------------------------------------------------------------ top bar: history, breadcrumb, jump

    def build_topbar(self, parent):
        bar = tk.Frame(parent, bg=BG)
        bar.pack(fill="x", padx=36, pady=(16, 0))
        self.back_btn = Btn(bar, "\u2190", self.go_back, "secondary", BG, H(12), padx=12, pady=4)
        self.back_btn.pack(side="left")
        self.fwd_btn = Btn(bar, "\u2192", self.go_forward, "secondary", BG, H(12), padx=12, pady=4)
        self.fwd_btn.pack(side="left", padx=(6, 16))
        self.crumbs = tk.Frame(bar, bg=BG)
        self.crumbs.pack(side="left")
        jump = tk.Frame(bar, bg=BG)
        jump.pack(side="right")
        self.jump = self.entry(jump, width=30, justify="left", font=B(10))
        self.jump.pack(side="left")
        self.placeholder(self.jump, "Jump to an item or page   Ctrl+K")
        self.jump.bind("<KeyRelease>", self.on_jump_key)
        self.jump.bind("<FocusOut>", lambda e: self.root.after(150, self.hide_jump), add="+")
        self.jump_list = tk.Listbox(self.root, bg=WAX, fg=CREAM, selectbackground=HONEY, selectforeground=COMB,
                                    font=B(10), relief="flat", highlightthickness=1, highlightbackground=EDGE,
                                    activestyle="none", height=9, bd=6)
        self.jump_list.bind("<Return>", lambda e: self.choose_jump())
        self.jump_list.bind("<Double-Button-1>", lambda e: self.choose_jump())
        self.jump_list.bind("<ButtonRelease-1>", lambda e: self.choose_jump())
        self.jump_list.bind("<Escape>", lambda e: self.hide_jump())
        self.jump_choices = []

    def update_topbar(self):
        page, item = self.state
        for w in self.crumbs.winfo_children():
            w.destroy()
        parts = [page] + ([item] if item and page in ("Recipes", "Inventory") else [])
        for k, part in enumerate(parts):
            last = k == len(parts) - 1
            if k:
                self.label(self.crumbs, "/", B(10), FAINT).pack(side="left", padx=8)
            if last:
                self.label(self.crumbs, part, B(10, "bold"), CREAM).pack(side="left")
            else:
                Btn(self.crumbs, part, lambda p=part: self.navigate(p), "quiet", BG).pack(side="left")
        self.back_btn.configure(fg=CREAM if self.back_stack else FAINT)
        self.fwd_btn.configure(fg=CREAM if self.fwd_stack else FAINT)

    def open_jump(self):
        self.jump.focus_set()
        self.jump.select_range(0, "end")

    def on_jump_key(self, event):
        if event.keysym in ("Down", "Tab") and self.jump_choices:
            self.jump_list.focus_set()
            self.jump_list.selection_clear(0, "end")
            self.jump_list.selection_set(0)
            self.jump_list.activate(0)
            return
        if event.keysym == "Escape":
            self.hide_jump()
            self.root.focus_set()
            return
        if event.keysym == "Return" and self.jump_choices:
            self.jump_list.selection_clear(0, "end")
            self.jump_list.selection_set(0)
            self.choose_jump()
            return
        text = self.entry_text(self.jump).lower()
        if not text:
            self.hide_jump()
            return
        choices = [(p, "page") for p in self.PAGES if text in p.lower()]
        choices += [(g, "goal") for g in TARGETS if text in g.lower()]
        choices += [(i, "recipe" if i in RECIPES else "item") for i in ITEMS if text in i.lower()]
        choices.sort(key=lambda c: (not c[0].lower().startswith(text), c[0]))
        self.jump_choices = choices[:9]
        self.jump_list.delete(0, "end")
        for name, kind in self.jump_choices:
            self.jump_list.insert("end", f"  {name}      {kind}")
        if not self.jump_choices:
            self.hide_jump()
            return
        self.root.update_idletasks()
        x = self.jump.winfo_rootx() - self.root.winfo_rootx()
        y = self.jump.winfo_rooty() - self.root.winfo_rooty() + self.jump.winfo_height() + 4
        self.jump_list.configure(height=len(self.jump_choices))
        self.jump_list.place(x=x, y=y, width=self.jump.winfo_width())
        self.jump_list.lift()

    def hide_jump(self):
        if self.root.focus_get() is self.jump_list:
            return
        self.jump_list.place_forget()

    def choose_jump(self):
        sel = self.jump_list.curselection()
        if not sel:
            return
        name, kind = self.jump_choices[sel[0]]
        self.jump_list.place_forget()
        self.jump.delete(0, "end")
        self.root.focus_set()
        self.jump.event_generate("<FocusOut>")
        if kind == "page":
            self.navigate(name)
        elif kind == "goal":
            self.navigate("Goals")
        else:
            self.open_item(name)

    # ------------------------------------------------------------ navigation

    def navigate(self, page, item=None, record=True):
        new = (page, item)
        if record and self.state and self.state != new:
            self.back_stack.append(self.state)
            self.fwd_stack.clear()
        self.apply_state(new)

    def go_back(self):
        if self.back_stack:
            self.fwd_stack.append(self.state)
            self.apply_state(self.back_stack.pop())

    def go_forward(self):
        if self.fwd_stack:
            self.back_stack.append(self.state)
            self.apply_state(self.fwd_stack.pop())

    def apply_state(self, state):
        page, item = state
        self.state = state
        if page == "Recipes" and item:
            if item != self.recipe_item:
                self.recipe_qty = 1
            self.recipe_item = item
        if page == "Recipes" and self.current == "Recipes":
            self.render_recipe_list()
            self.render_recipe_detail()
        else:
            self.show(page)
        if page == "Inventory" and item:
            self.highlight_row(item)
        self.update_topbar()

    def show(self, page):
        self.tip.hide()
        if self.current and self.current in self.pages:
            self.pages[self.current].pack_forget()
            if self.current != "Inventory":
                self.pages.pop(self.current).destroy()
        self.current = page
        for name in self.nav:
            self.nav_paint(name)
        if page not in self.pages:
            frame = tk.Frame(self.content, bg=BG)
            self.pages[page] = frame
            {"Goals": self.build_goals, "Inventory": self.build_inventory, "Recipes": self.build_recipes,
             "Craft plan": self.build_plan, "Scan": self.build_scan}[page](frame)
        self.pages[page].pack(fill="both", expand=True)

    def refresh_page(self):
        """Rebuild the visible page (Inventory keeps its boxes and updates their notes)."""
        if self.current == "Inventory":
            for item in self.inv_rows:
                self.update_row(item)
            return
        page = self.current
        self.pages.pop(page).destroy()
        self.current = None
        self.show(page)

    def rebuild_all(self):
        for page in list(self.pages):
            if page != self.current:
                self.pages.pop(page).destroy()
        page = self.current
        if page in self.pages:
            self.pages.pop(page).destroy()
        self.current = None
        self.show(page)
        self.update_topbar()

    def on_wheel(self, event):
        w = self.root.winfo_containing(event.x_root, event.y_root)
        while w is not None:
            if isinstance(w, ScrollFrame):
                w.scroll(event)
                return
            if isinstance(w, tk.Listbox):
                return
            w = w.master

    def focus_search(self):
        e = getattr(self, f"search_{self.current.replace(' ', '_')}", None)
        if e is not None and e.winfo_exists():
            e.focus_set()
            e.select_range(0, "end")
        else:
            self.open_jump()

    def open_item(self, item):
        if item in RECIPES:
            self.navigate("Recipes", item)
        else:
            self.navigate("Inventory", item)

    # ------------------------------------------------------------ goals page

    def build_goals(self, page):
        self.page_title(page, "Goals", "Each cell is one thing a goal asks for. It fills with honey as you collect it. "
                                       "Click a cell to see its recipe or change how many you have.")
        sf = ScrollFrame(page)
        sf.pack(fill="both", expand=True)
        wrap = tk.Frame(sf.inner, bg=BG)
        wrap.pack(fill="both", expand=True, padx=44, pady=(0, 40))
        for name in TARGETS:
            self.goal_block(wrap, name)
        self.next_block(wrap)

    def goal_block(self, parent, name):
        bucko = self.bucko_var.get()
        frac, met, total = goal_status(self.inv, name, bucko)
        ready = met == total
        block = tk.Frame(parent, bg=BG)
        block.pack(fill="x", pady=(26, 8))
        head = tk.Frame(block, bg=BG)
        head.pack(fill="x")
        self.icon(head, name, 80, BG).pack(side="left")
        titles = tk.Frame(head, bg=BG)
        titles.pack(side="left", padx=18)
        self.label(titles, name, H(22)).pack(anchor="w")
        status = "Ready to craft" if ready else f"{met} of {total} requirements met"
        self.label(titles, status, B(11, "bold" if ready else "normal"), LEAF if ready else MUTED).pack(anchor="w")
        self.label(head, f"{frac:.0%}", H(36), LEAF if ready else HONEY).pack(side="right", padx=(0, 6))

        self.goal_comb(block, name).pack(anchor="w", pady=(18, 4))

        short = [(i, a - self.inv.get(i, 0)) for i, a in TARGETS[name].items() if self.inv.get(i, 0) < a]
        line = tk.Frame(block, bg=BG)
        line.pack(fill="x", pady=(6, 0))
        if short:
            text = "Still needed: " + ", ".join(f"{fmt(i, n)} {i}" for i, n in short)
            if name == "Tide Popper" and not bucko:
                text += ", and the 250 Gifted Bucko Bee quests"
            self.label(line, text, B(10), BERRY, justify="left", wraplength=820).pack(side="left")
        elif name == "Tide Popper" and not bucko:
            self.label(line, "Only the 250 Gifted Bucko Bee quests are left.", B(10), BERRY).pack(side="left")
        if name == "Tide Popper":
            tk.Checkbutton(block, text="I've finished the 250 Gifted Bucko Bee quests", variable=self.bucko_var,
                           command=self.on_bucko, bg=BG, fg=CREAM, selectcolor=FIELD, activebackground=BG,
                           activeforeground=CREAM, font=B(10), bd=0, highlightthickness=2,
                           highlightbackground=BG, highlightcolor=POLLEN, cursor="hand2",
                           takefocus=1).pack(anchor="w", pady=(10, 0))
        tk.Frame(parent, bg=EDGE, height=1).pack(fill="x", pady=(26, 0))

    def goal_comb(self, parent, name, r=46):
        """The honeycomb: one hexagon per requirement, filled with honey by progress."""
        reqs = list(TARGETS[name].items())
        if name == "Tide Popper":
            reqs.append(("Bucko quests", 1))
        step = math.sqrt(3) * r
        top = 4
        width = int(step * len(reqs) + 8)
        height = int(2 * r + top + 62)
        c = tk.Canvas(parent, width=width, height=height, bg=BG, highlightthickness=0, takefocus=1)
        c.images = []
        c.focus_index = 0
        cells = []
        for k, (item, amount) in enumerate(reqs):
            cx, cy = 4 + step / 2 + k * step, top + r
            if item == "Bucko quests":
                have = 1 if self.bucko_var.get() else 0
                count = "done" if have else "to do"
                tip = "250 Gifted Bucko Bee quests: " + ("done." if have else "not done yet.")
            else:
                have = self.inv.get(item, 0)
                count = f"{fmt(item, have)} / {fmt(item, amount)}"
                tip = f"{item}: {fmt(item, have)} of {fmt(item, amount)}."
                tip += " Enough." if have >= amount else f" Need {fmt(item, amount - have)} more."
                tip += "\nClick to open its recipe." if item in RECIPES else "\nClick to change how many you have."
            frac = min(have / amount, 1.0)
            tag = f"cell{k}"
            pts = hex_points(cx, cy, r - 3)
            c.create_polygon(pts, fill=WAX, outline="", tags=tag)
            if frac > 0:
                clip = clip_below(pts, cy + (r - 3) - frac * 2 * (r - 3))
                if len(clip) >= 6:
                    c.create_polygon(clip, fill=HONEY_DIM if frac < 1 else "#6a5114", outline="", tags=tag)
                    level = clip[1::2]
                    if frac < 1:
                        y = min(level)
                        xs = [clip[i] for i in range(0, len(clip), 2) if abs(clip[i + 1] - y) < 0.5]
                        if len(xs) >= 2:
                            c.create_line(min(xs), y, max(xs), y, fill=HONEY, width=3, tags=tag)
            c.create_polygon(pts, fill="", outline=HONEY if frac >= 1 else LINE, width=3, tags=tag)
            if item == "Bucko quests":
                c.create_text(cx, cy - 6, text="250", fill=CREAM, font=H(15), tags=tag)
                c.create_text(cx, cy + 14, text="quests", fill=MUTED, font=B(8), tags=tag)
            else:
                img = self.icons.get(item, 40)
                if img is not None:
                    c.create_image(cx, cy, image=img, tags=tag)
                    c.images.append(img)
                else:
                    draw_badge(c, cx, cy, 18, item, tags=(tag,))
            if frac >= 1:
                c.create_text(cx + r * 0.52, cy - r * 0.56, text="\u2713", fill=LEAF, font=B(12, "bold"), tags=tag)
            c.create_text(cx, top + 2 * r + 10, text=count, fill=CREAM if frac >= 1 else BERRY,
                          font=H(10), anchor="n", tags=tag)
            c.create_text(cx, top + 2 * r + 28, text=item, fill=MUTED, font=B(9), anchor="n",
                          width=step - 8, justify="center", tags=tag)
            target = (lambda: self.on_bucko(toggle=True)) if item == "Bucko quests" else (lambda i=item: self.open_item(i))
            cells.append((pts, target))
            c.tag_bind(tag, "<Enter>", lambda e, t=tip: (c.configure(cursor="hand2"), self.tip.show(t)))
            c.tag_bind(tag, "<Leave>", lambda e: (c.configure(cursor=""), self.tip.hide()))
            c.tag_bind(tag, "<Button-1>", lambda e, t=target: (self.tip.hide(), self.root.after_idle(t)))

        def draw_focus():
            c.delete("focus")
            if self.root.focus_get() is c:
                c.create_polygon(cells[c.focus_index][0], fill="", outline=POLLEN, width=3, tags="focus")

        def move(d):
            c.focus_index = (c.focus_index + d) % len(cells)
            draw_focus()

        c.bind("<FocusIn>", lambda e: draw_focus())
        c.bind("<FocusOut>", lambda e: c.delete("focus"))
        c.bind("<Left>", lambda e: move(-1))
        c.bind("<Right>", lambda e: move(1))
        c.bind("<Return>", lambda e: self.root.after_idle(cells[c.focus_index][1]))
        return c

    def next_block(self, parent):
        goal = self.goal_var.get()
        crafts, short = plan(self.inv, goal_names(goal))
        steps = craft_order(crafts)
        self.section(parent, "Next in the Blender", f"For {goal if goal != 'Both' else 'both goals'}")
        body = tk.Frame(parent, bg=BG)
        body.pack(fill="x")
        if not steps:
            self.label(body, "Nothing to blend. You already own every crafted material.", B(11, "bold"), LEAF).pack(anchor="w")
        for col, (item, n) in enumerate(steps[:5]):
            chip = tk.Frame(body, bg=WAX, padx=14, pady=12)
            chip.grid(row=0, column=col, padx=(0, 12), sticky="w")
            self.icon(chip, item, 40, WAX).pack(side="left")
            txt = tk.Frame(chip, bg=WAX)
            txt.pack(side="left", padx=(12, 4))
            self.label(txt, f"{n:,}", H(14), HONEY, WAX).pack(anchor="w")
            self.label(txt, item, B(9), CREAM, WAX).pack(anchor="w")
            clickable(chip, lambda i=item: self.navigate("Recipes", i), WAX, WAX_HI)
        foot = tk.Frame(parent, bg=BG)
        foot.pack(fill="x", pady=(18, 0))
        if short:
            self.label(foot, f"{len(steps)} items to blend and {len(short)} raw materials still to collect.",
                       B(10), MUTED).pack(side="left")
        Btn(foot, "Open the craft plan", lambda: self.navigate("Craft plan"), "secondary", BG).pack(side="right")

    def on_bucko(self, toggle=False):
        if toggle:
            self.bucko_var.set(not self.bucko_var.get())
        self.schedule_save()
        self.refresh_sidebar()
        self.root.after(10, self.refresh_page)

    # ------------------------------------------------------------ inventory page

    def build_inventory(self, page):
        head = self.page_title(page, "Inventory", "Type how many of each item you have. Shorthand like 2.38T works, "
                                                  "and changes save on their own. The Scan page can fill these in from a screenshot.")
        box, self.search_Inventory = self.search_box(head, self.inv_filter, "Filter items   Ctrl+F")
        box.pack(side="right", anchor="s", pady=(0, 4))
        self.inv_scroll = sf = ScrollFrame(page)
        sf.pack(fill="both", expand=True)
        wrap = tk.Frame(sf.inner, bg=BG)
        wrap.pack(fill="both", expand=True, padx=44, pady=(0, 40))
        self.inv_sections = []
        self.inv_rows = {}
        groups = [
            ("Goal materials", "What Gummy Boots and Tide Popper ask for", GOAL_ITEMS),
            ("Ingredients", "Used somewhere in those recipes", TREE_ITEMS),
            ("Other Blender items", "Not needed for your goals", OTHER_ITEMS),
        ]
        for title, note, items in groups:
            head = tk.Frame(wrap, bg=BG)
            self.label(head, title, H(15)).pack(side="left")
            self.label(head, note, B(10), MUTED).pack(side="left", padx=(14, 0), pady=(4, 0))
            grid = tk.Frame(wrap, bg=BG)
            grid.columnconfigure(0, weight=1, uniform="inv")
            grid.columnconfigure(1, weight=1, uniform="inv")
            rows = [(item, self.inv_row(grid, item)) for item in items]
            self.inv_sections.append((head, grid, rows))
        self.inv_filter("")

    def inv_row(self, parent, item):
        row = tk.Frame(parent, bg=BG, highlightthickness=0)
        inner = tk.Frame(row, bg=BG, padx=8, pady=12)
        inner.pack(fill="x")
        e = self.entry(inner, width=15)
        e.pack(side="right")
        self.icon(inner, item, 40, BG).pack(side="left")
        txt = tk.Frame(inner, bg=BG)
        txt.pack(side="left", fill="x", expand=True, padx=14)
        name = self.label(txt, item, B(11, "bold"), CREAM, anchor="w")
        name.pack(anchor="w")
        note = self.label(txt, "", B(9), MUTED, anchor="w")
        note.pack(anchor="w", pady=(2, 0))
        if item in RECIPES:
            name.configure(cursor="hand2")
            name.bind("<Button-1>", lambda ev: self.navigate("Recipes", item))
            name.bind("<Enter>", lambda ev: name.configure(fg=POLLEN, font=B(11, "bold underline")))
            name.bind("<Leave>", lambda ev: name.configure(fg=CREAM, font=B(11, "bold")))
        tk.Frame(row, bg=EDGE, height=1).pack(fill="x")
        e.insert(0, f"{self.inv.get(item, 0):,}")
        e.bind("<KeyRelease>", lambda ev: self.on_entry(item, e))
        e.bind("<FocusOut>", lambda ev: self.reformat(item, e))
        e.bind("<Return>", lambda ev: self.reformat(item, e))
        self.inv_rows[item] = (row, inner, e, note)
        self.update_row(item)
        return row

    def update_row(self, item):
        _row, _inner, e, note = self.inv_rows[item]
        text, tone = item_note(self.inv, item)
        note.configure(text=text, fg=TONE[tone])

    def set_row_value(self, item):
        _row, _inner, e, _note = self.inv_rows[item]
        e.delete(0, "end")
        e.insert(0, f"{self.inv.get(item, 0):,}")
        self.update_row(item)

    def inv_filter(self, text):
        for head, grid, rows in self.inv_sections:
            head.pack_forget()
            grid.pack_forget()
            shown = [(i, r) for i, r in rows if text in i.lower()]
            for _i, r in rows:
                r.grid_forget()
            if not shown:
                continue
            head.pack(fill="x", pady=(30, 6))
            grid.pack(fill="x")
            for n, (_i, r) in enumerate(shown):
                r.grid(row=n // 2, column=n % 2, sticky="nsew", padx=(0, 36) if n % 2 == 0 else (0, 0))

    def highlight_row(self, item):
        if item not in self.inv_rows:
            return
        if self.entry_text(self.search_Inventory):
            self.search_Inventory.delete(0, "end")
            self.search_Inventory.event_generate("<FocusOut>")
            self.inv_filter("")
        row, inner, e, _note = self.inv_rows[item]
        self.inv_scroll.scroll_to(row)
        e.focus_set()
        e.select_range(0, "end")
        set_bg(inner, HONEY_DIM)
        self.root.after(1200, lambda: inner.winfo_exists() and set_bg(inner, BG))

    def on_entry(self, item, entry):
        try:
            value = parse_number(entry.get())
        except ValueError:
            entry.configure(highlightbackground=BERRY, highlightcolor=BERRY)
            self.set_status(f"{item}: \u201c{entry.get()}\u201d isn't a number. Use digits, or shorthand like 25M.")
            return
        entry.configure(highlightbackground=LINE, highlightcolor=HONEY)
        if self.inv.get(item) != value:
            self.inv[item] = value
            self.update_row(item)
            self.refresh_sidebar()
            self.schedule_save()

    def reformat(self, item, entry):
        try:
            value = parse_number(entry.get())
        except ValueError:
            return
        entry.delete(0, "end")
        entry.insert(0, f"{value:,}")

    # ------------------------------------------------------------ recipes page

    def build_recipes(self, page):
        head = self.page_title(page, "Recipes", f"All {len(RECIPES)} Blender recipes. Click an ingredient to open its "
                                                "recipe; the arrows at the top take you back.")
        box, self.search_Recipes = self.search_box(head, self.recipe_filter, "Filter recipes   Ctrl+F")
        box.pack(side="right", anchor="s", pady=(0, 4))
        body = tk.Frame(page, bg=BG)
        body.pack(fill="both", expand=True, padx=(44, 0), pady=(12, 0))
        left = tk.Frame(body, bg=COMB, width=290)
        left.pack(side="left", fill="y", pady=(0, 28))
        left.pack_propagate(False)
        self.recipe_list = ScrollFrame(left, bg=COMB)
        self.recipe_list.pack(fill="both", expand=True, pady=10)
        self.recipe_detail = ScrollFrame(body)
        self.recipe_detail.pack(side="left", fill="both", expand=True, padx=(36, 0))
        self.render_recipe_list()
        self.render_recipe_detail()

    def recipe_filter(self, text):
        self.recipe_query = text
        self.render_recipe_list()

    def render_recipe_list(self):
        inner = self.recipe_list.inner
        for w in inner.winfo_children():
            w.destroy()
        for item in RECIPES:
            if self.recipe_query and self.recipe_query not in item.lower():
                continue
            on = item == self.recipe_item
            bg = WAX if on else COMB
            row = tk.Frame(inner, bg=bg, padx=14, pady=8)
            row.pack(fill="x", padx=10, pady=1)
            self.icon(row, item, 40, bg).pack(side="left")
            txt = tk.Frame(row, bg=bg)
            txt.pack(side="left", padx=12, fill="x", expand=True)
            self.label(txt, item, B(10, "bold"), HONEY if on else CREAM, bg, anchor="w").pack(anchor="w")
            self.label(txt, f"You have {self.inv.get(item, 0):,}", B(9), MUTED, bg, anchor="w").pack(anchor="w")
            if not on:
                clickable(row, lambda i=item: self.navigate("Recipes", i), COMB, WAX_HI)

    def render_recipe_detail(self):
        inner = self.recipe_detail.inner
        for w in inner.winfo_children():
            w.destroy()
        self.recipe_detail.canvas.yview_moveto(0)
        item = self.recipe_item
        wrap = tk.Frame(inner, bg=BG)
        wrap.pack(fill="both", expand=True, padx=(0, 44), pady=(0, 40))

        head = tk.Frame(wrap, bg=BG)
        head.pack(fill="x")
        self.icon(head, item, 80, BG).pack(side="left")
        t = tk.Frame(head, bg=BG)
        t.pack(side="left", padx=20, fill="x", expand=True)
        self.label(t, item, H(26)).pack(anchor="w")
        self.label(t, f"Made in the Blender, {CRAFT_MINUTES} minutes each", B(10), MUTED).pack(anchor="w")
        goals = [g for g, req in TARGETS.items() if item in req]
        if goals:
            tags = tk.Frame(t, bg=BG)
            tags.pack(anchor="w", pady=(8, 0))
            for g in goals:
                self.label(tags, f"{g} needs {TARGETS[g][item]:,}", B(9, "bold"), HONEY, padx=10, pady=3,
                           bg=HONEY_DIM).pack(side="left", padx=(0, 8))
        stock = tk.Frame(head, bg=BG)
        stock.pack(side="right")
        self.label(stock, f"{self.inv.get(item, 0):,}", H(30)).pack(anchor="e")
        self.label(stock, "in your inventory", B(9), MUTED).pack(anchor="e")

        qrow = tk.Frame(wrap, bg=BG)
        qrow.pack(fill="x", pady=(30, 0))
        self.label(qrow, "How many to make", B(11, "bold")).pack(side="left")
        self.qty_var = tk.StringVar(value=str(self.recipe_qty))
        spin = tk.Spinbox(qrow, from_=1, to=1_000_000, textvariable=self.qty_var, width=9, font=B(11),
                          bg=FIELD, fg=CREAM, insertbackground=CREAM, relief="flat", bd=6, buttonbackground=WAX,
                          highlightthickness=2, highlightbackground=LINE, highlightcolor=HONEY,
                          command=self.on_qty, justify="right")
        spin.pack(side="left", padx=14)
        spin.bind("<KeyRelease>", lambda e: self.on_qty())
        can = max_craftable(self.inv, item)
        if can > 0:
            Btn(qrow, f"As many as I can ({can:,})", lambda: self.set_qty(can), "secondary", BG, B(9, "bold"),
                padx=12, pady=6).pack(side="left")
        for g in goals:
            short = TARGETS[g][item] - self.inv.get(item, 0)
            if short > 0:
                Btn(qrow, f"What {g} still needs ({short:,})", lambda s=short: self.set_qty(s), "secondary", BG,
                    B(9, "bold"), padx=12, pady=6).pack(side="left", padx=(8, 0))

        self.ing_box = tk.Frame(wrap, bg=BG)
        self.ing_box.pack(fill="x")
        self.break_box = tk.Frame(wrap, bg=BG)
        self.break_box.pack(fill="x")
        self.render_ingredients()

        used = USED_IN.get(item, [])
        self.section(wrap, "Used in")
        chips = tk.Frame(wrap, bg=BG)
        chips.pack(fill="x")
        entries = [(r, f"{RECIPES[r][item]} per craft", lambda r=r: self.navigate("Recipes", r)) for r in used]
        entries += [(g, f"needs {TARGETS[g][item]:,}", lambda: self.navigate("Goals")) for g in goals]
        if not entries:
            self.label(chips, "No other recipe uses it.", B(10), MUTED).pack(anchor="w")
        for n, (name, sub, cmd) in enumerate(entries):
            chip = tk.Frame(chips, bg=WAX, padx=12, pady=8)
            chip.grid(row=n // 4, column=n % 4, padx=(0, 12), pady=(0, 12), sticky="w")
            self.icon(chip, name, 24, WAX).pack(side="left")
            txt = tk.Frame(chip, bg=WAX)
            txt.pack(side="left", padx=10)
            self.label(txt, name, B(9, "bold"), CREAM, WAX).pack(anchor="w")
            self.label(txt, sub, B(8), MUTED, WAX).pack(anchor="w")
            clickable(chip, cmd, WAX, WAX_HI)

    def set_qty(self, n):
        self.qty_var.set(str(n))
        self.on_qty()

    def on_qty(self):
        try:
            q = int(self.qty_var.get().replace(",", ""))
        except ValueError:
            return
        if q < 1 or q == self.recipe_qty:
            return
        self.recipe_qty = q
        self.render_ingredients()

    def render_ingredients(self):
        item, qty = self.recipe_item, self.recipe_qty
        box = self.ing_box
        for w in box.winfo_children():
            w.destroy()
        self.section(box, "Ingredients", f"For {qty:,} {item}")
        table = tk.Frame(box, bg=BG)
        table.pack(fill="x")
        table.columnconfigure(1, weight=1)
        heads = ["", "", "Each", "Needed", "You have", ""]
        for c, text in enumerate(heads):
            self.label(table, text, B(9), FAINT).grid(row=0, column=c, sticky="w" if c < 2 else "e",
                                                       padx=(0 if c == 0 else 18, 0), pady=(0, 6))
        r = 1
        for ing, per in RECIPES[item].items():
            tk.Frame(table, bg=EDGE, height=1).grid(row=r, column=0, columnspan=6, sticky="ew")
            r += 1
            need, have = per * qty, self.inv.get(ing, 0)
            ok = have >= need
            ic = self.icon(table, ing, 40, BG)
            ic.grid(row=r, column=0, pady=10)
            link = ing in RECIPES
            name = self.label(table, ing, B(11, "bold"), POLLEN if link else CREAM, anchor="w")
            name.grid(row=r, column=1, sticky="w", padx=18)
            self.label(table, f"{per:,}", B(10), MUTED).grid(row=r, column=2, sticky="e", padx=(18, 0))
            self.label(table, f"{need:,}", H(12), CREAM).grid(row=r, column=3, sticky="e", padx=(18, 0))
            self.label(table, f"{have:,}", B(10), MUTED).grid(row=r, column=4, sticky="e", padx=(18, 0))
            self.label(table, "Enough" if ok else f"Short {need - have:,}", B(10, "bold"), LEAF if ok else BERRY,
                       width=14, anchor="e").grid(row=r, column=5, sticky="e", padx=(18, 0))
            for w in (ic, name):
                w.configure(cursor="hand2")
                w.bind("<Button-1>", lambda e, i=ing: self.open_item(i))
            name.configure(takefocus=1, highlightthickness=2, highlightbackground=BG, highlightcolor=POLLEN)
            name.bind("<Return>", lambda e, i=ing: self.root.after_idle(lambda: self.open_item(i)))
            if link:
                name.bind("<Enter>", lambda e, w=name: w.configure(font=B(11, "bold underline")))
                name.bind("<Leave>", lambda e, w=name: w.configure(font=B(11, "bold")))
            r += 1
        self.render_breakdown()

    def render_breakdown(self):
        item, qty = self.recipe_item, self.recipe_qty
        box = self.break_box
        for w in box.winfo_children():
            w.destroy()
        crafts, short = plan_item(self.inv, item, qty)
        self.section(box, "Making them from what you own", "Your stock is used first")
        cols = tk.Frame(box, bg=BG)
        cols.pack(fill="x")
        cols.columnconfigure(0, weight=1, uniform="b")
        cols.columnconfigure(1, weight=1, uniform="b")
        left = tk.Frame(cols, bg=BG)
        left.grid(row=0, column=0, sticky="nw")
        right = tk.Frame(cols, bg=BG)
        right.grid(row=0, column=1, sticky="nw")
        self.label(left, "Blend in this order", B(10, "bold"), MUTED).pack(anchor="w", pady=(0, 6))
        for n, (c, amount) in enumerate(craft_order(crafts), 1):
            self.mini_row(left, c, f"{n}.  {amount:,} {c}", CREAM, lambda c=c: self.navigate("Recipes", c))
        self.label(right, "Still to collect", B(10, "bold"), MUTED).pack(anchor="w", pady=(0, 6))
        if not short:
            self.label(right, "Nothing. You have everything for this.", B(10, "bold"), LEAF).pack(anchor="w")
        for s, amount in sorted(short.items(), key=lambda kv: -kv[1]):
            self.mini_row(right, s, f"{fmt(s, amount)} {s}", BERRY, lambda s=s: self.navigate("Inventory", s))

    def mini_row(self, parent, item, text, color, command):
        row = tk.Frame(parent, bg=BG, padx=6, pady=4)
        row.pack(fill="x", anchor="w")
        self.icon(row, item, 24, BG).pack(side="left")
        self.label(row, text, B(10), color).pack(side="left", padx=10)
        clickable(row, command, BG, WAX)

    # ------------------------------------------------------------ craft plan page

    def build_plan(self, page):
        head = self.page_title(page, "Craft plan", "Everything left to blend, in an order that works, and the raw "
                                                   "materials the Blender can't make.")
        seg = tk.Frame(head, bg=WAX, padx=4, pady=4)
        seg.pack(side="right", anchor="s", pady=(0, 4))
        for option in GOAL_OPTIONS:
            on = self.goal_var.get() == option
            Btn(seg, option if option != "Both" else "Both goals", lambda o=option: self.set_goal(o),
                "primary" if on else "secondary", WAX, B(10, "bold"), padx=14, pady=6).pack(side="left")

        goal = self.goal_var.get()
        names = goal_names(goal)
        crafts, short = plan(self.inv, names)
        steps = craft_order(crafts)
        total = sum(crafts.values())

        sf = ScrollFrame(page)
        sf.pack(fill="both", expand=True)
        wrap = tk.Frame(sf.inner, bg=BG)
        wrap.pack(fill="both", expand=True, padx=44, pady=(8, 40))

        hours = total * CRAFT_MINUTES / 60
        when = f"about {hours:,.0f} hours" if hours >= 2 else f"about {total * CRAFT_MINUTES} minutes"
        summary = tk.Frame(wrap, bg=BG)
        summary.pack(fill="x", pady=(10, 0))
        if steps:
            self.label(summary, f"{total:,} crafts", H(30), HONEY).pack(side="left")
            self.label(summary, f"across {len(steps)} items, {when} in the Blender", B(12), MUTED).pack(
                side="left", padx=(14, 0), pady=(12, 0))
        else:
            self.label(summary, "Nothing to blend", H(30), LEAF).pack(side="left")

        cols = tk.Frame(wrap, bg=BG)
        cols.pack(fill="both", expand=True)
        cols.columnconfigure(0, weight=3, uniform="c")
        cols.columnconfigure(1, weight=2, uniform="c")
        left = tk.Frame(cols, bg=BG)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 40))
        right = tk.Frame(cols, bg=BG)
        right.grid(row=0, column=1, sticky="nsew")

        self.section(left, "Blender steps", "Top to bottom")
        if not steps:
            self.label(left, "You already own every crafted material.", B(11, "bold"), LEAF).pack(anchor="w")
        for n, (item, amount) in enumerate(steps, 1):
            row = tk.Frame(left, bg=BG, padx=8, pady=10)
            row.pack(fill="x")
            self.label(row, f"{n}", H(14), FAINT, width=3, anchor="w").pack(side="left")
            self.icon(row, item, 40, BG).pack(side="left")
            txt = tk.Frame(row, bg=BG)
            txt.pack(side="left", padx=14, fill="x", expand=True)
            self.label(txt, f"Make {amount:,} {item}", B(11, "bold"), CREAM, anchor="w").pack(anchor="w")
            uses = ", ".join(f"{per * amount:,} {ing}" for ing, per in RECIPES[item].items())
            self.label(txt, "Uses " + uses, B(9), MUTED, anchor="w", justify="left", wraplength=520).pack(anchor="w")
            clickable(row, lambda i=item: self.navigate("Recipes", i), BG, WAX)
            tk.Frame(left, bg=EDGE, height=1).pack(fill="x")

        self.section(right, "Still to collect")
        if not short:
            self.label(right, "Nothing missing. You can craft it now.", B(11, "bold"), LEAF).pack(anchor="w")
        for item, amount in sorted(short.items(), key=lambda kv: -kv[1]):
            row = tk.Frame(right, bg=BG, padx=8, pady=8)
            row.pack(fill="x")
            self.icon(row, item, 40, BG).pack(side="left")
            self.label(row, item, B(11, "bold")).pack(side="left", padx=14)
            self.label(row, fmt(item, amount), H(14), BERRY).pack(side="right")
            clickable(row, lambda i=item: self.navigate("Inventory", i), BG, WAX)

        self.section(right, "Good to know")
        notes = []
        if goal == "Both":
            notes.append("This plan makes the Gummy Boots first, then the Tide Popper.")
        if "Tide Popper" in names and not self.bucko_var.get():
            notes.append("The Tide Popper also needs 250 Gifted Bucko Bee quests. Tick them off on the Goals page.")
        notes.append("Blender honey fees aren't counted.")
        notes.append("Click a step to see its recipe, or a missing item to change how many you have.")
        for note in notes:
            self.label(right, note, B(10), MUTED, anchor="w", justify="left", wraplength=360).pack(anchor="w", pady=4)

    def set_goal(self, option):
        self.goal_var.set(option)
        self.schedule_save()
        self.root.after(10, self.refresh_page)

    # ------------------------------------------------------------ scan page

    def build_scan(self, page):
        self.page_title(page, "Scan your inventory",
                        "Open your inventory in Bee Swarm Simulator and press your scan key. The tracker takes a "
                        "screenshot, reads the item names and counts with Windows' built-in text recognition, "
                        "and shows you what it found before changing anything.")
        sf = ScrollFrame(page)
        sf.pack(fill="both", expand=True)
        wrap = tk.Frame(sf.inner, bg=BG)
        wrap.pack(fill="both", expand=True, padx=44, pady=(0, 40))

        self.section(wrap, "Scan key", "Works while the game is in front")
        keyrow = tk.Frame(wrap, bg=BG)
        keyrow.pack(fill="x")
        self.label(keyrow, "Press", B(11)).pack(side="left")
        combo = ttk.Combobox(keyrow, textvariable=self.hotkey_var, values=list(VK_KEYS), state="readonly",
                             width=8, style="Hive.TCombobox", font=B(11))
        combo.pack(side="left", padx=10)
        combo.bind("<<ComboboxSelected>>", lambda e: self.apply_hotkey())
        self.label(keyrow, "to scan.", B(11)).pack(side="left")
        state = ("Ready: press " + self.hotkey_var.get() + " to scan") if self.hotkey_ok else "This key is taken by another app. Choose a different one."
        self.label(keyrow, state, B(10, "bold"), LEAF if self.hotkey_ok else BERRY).pack(side="left", padx=(24, 0))
        self.label(wrap, "Pick a key the game doesn't use. Roblox uses F9 and F11, so they aren't offered.",
                   B(9), FAINT).pack(anchor="w", pady=(8, 0))

        self.section(wrap, "Scan now")
        actions = tk.Frame(wrap, bg=BG)
        actions.pack(fill="x")
        Btn(actions, "Scan my screen in 3 seconds", self.scan_countdown, "primary", BG).pack(side="left")
        Btn(actions, "Read a screenshot file\u2026", self.scan_file, "secondary", BG).pack(side="left", padx=12)
        tk.Checkbutton(wrap, text="Hide the tracker while it takes the screenshot", variable=self.minimize_var,
                       command=self.schedule_save, bg=BG, fg=CREAM, selectcolor=FIELD, activebackground=BG,
                       activeforeground=CREAM, font=B(10), bd=0, highlightthickness=2, highlightbackground=BG,
                       highlightcolor=POLLEN, takefocus=1).pack(anchor="w", pady=(14, 0))
        self.scan_state = self.label(wrap, "", B(10, "bold"), HONEY)
        self.scan_state.pack(anchor="w", pady=(10, 0))

        self.section(wrap, "Last scan")
        if self.last_scan is None:
            self.label(wrap, "No scan yet. Each scan is saved in the bss_scans folder next to this program.",
                       B(10), MUTED).pack(anchor="w")
        else:
            path, ocr, detections, text = self.last_scan
            row = tk.Frame(wrap, bg=BG)
            row.pack(fill="x")
            self.scan_preview(row, path, ocr, detections, 520).pack(side="left", anchor="n")
            side = tk.Frame(row, bg=BG)
            side.pack(side="left", padx=28, anchor="n", fill="x", expand=True)
            self.label(side, f"Found {len(detections)} item{'s' if len(detections) != 1 else ''}", H(16)).pack(anchor="w")
            self.label(side, Path(path).name, B(9), FAINT).pack(anchor="w", pady=(2, 12))
            Btn(side, "Review and update", lambda: self.review(*self.last_scan), "primary", BG).pack(anchor="w")
            self.label(side, "Text the scan read", B(10, "bold"), MUTED).pack(anchor="w", pady=(18, 4))
            raw = tk.Text(side, height=12, width=40, bg=FIELD, fg=MUTED, font=B(9), relief="flat", bd=8,
                          wrap="word", highlightthickness=0)
            raw.insert("1.0", text or "(no text)")
            raw.configure(state="disabled")
            raw.pack(anchor="w", fill="x")

        self.section(wrap, "Item pictures", f"{self.icons.available()} of {len(ICON_NAMES)} items have one")
        self.label(wrap, "Put PNG files named after items (for example Moon Charm.png) in a folder and import it, "
                         "or right-click any picture to choose one for that item.", B(10), MUTED,
                   justify="left", wraplength=760).pack(anchor="w")
        Btn(wrap, "Import a folder of pictures\u2026", self.import_pictures, "secondary", BG).pack(anchor="w", pady=(12, 0))

    def apply_hotkey(self, quiet=False):
        self.hotkey_ok = self.hotkey.start(self.hotkey_var.get())
        if not quiet:
            self.schedule_save()
            self.refresh_sidebar()
            if self.current == "Scan":
                self.refresh_page()
        return self.hotkey_ok

    def scan_countdown(self, seconds=3):
        if self.scanning:
            return
        if self.minimize_var.get():
            self.root.iconify()
        self._countdown(seconds)

    def _countdown(self, n):
        if n > 0:
            self.set_status(f"Taking a screenshot in {n}\u2026")
            if self.current == "Scan" and self.scan_state.winfo_exists():
                self.scan_state.configure(text=f"Taking a screenshot in {n}\u2026 Switch to the game now.")
            self.root.after(1000, lambda: self._countdown(n - 1))
        else:
            self.start_scan(capture=True)

    def scan_file(self):
        path = filedialog.askopenfilename(parent=self.root, title="Choose a screenshot of your inventory",
                                          filetypes=[("Images", "*.png *.jpg *.jpeg *.bmp"), ("All files", "*.*")])
        if path:
            self.start_scan(image=path)

    def start_scan(self, capture=False, image=None):
        if self.scanning:
            return
        self.scanning = True
        if capture and self.minimize_var.get() and self.root.state() != "iconic":
            self.root.iconify()
            self.root.after(400, lambda: self._scan_thread(capture, image))
        else:
            self._scan_thread(capture, image)

    def _scan_thread(self, capture, image):
        self.set_status("Reading the screenshot\u2026")
        target = None
        if capture:
            SCAN_DIR.mkdir(exist_ok=True)
            target = SCAN_DIR / f"scan_{time.strftime('%Y%m%d_%H%M%S')}.png"

        def work():
            try:
                ocr = run_ocr(image=image, capture=target)
                detections, text = parse_ocr(ocr)
                self.events.put(("scan", (ocr.get("image") or str(target or image), ocr, detections, text)))
            except Exception as err:  # OCR failures are shown to the user
                self.events.put(("scan_error", str(err)))

        threading.Thread(target=work, daemon=True).start()

    def poll_events(self):
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "hotkey":
                    self.root.bell()
                    self.start_scan(capture=True)
                elif kind == "scan":
                    self.scanning = False
                    self.last_scan = value
                    self.bring_to_front()
                    self.set_status(f"Scan finished: found {len(value[2])} items.")
                    if self.current == "Scan":
                        self.refresh_page()
                    self.review(*value)
                elif kind == "scan_error":
                    self.scanning = False
                    self.bring_to_front()
                    self.set_status("The scan didn't work.")
                    messagebox.showerror("Scan didn't work", "Windows couldn't read text from the screenshot. Open your "
                                         "inventory so the item names show, then scan again, or read a saved "
                                         f"screenshot file instead.\n\nDetails: {value}",
                                         parent=self.root)
        except queue.Empty:
            pass
        self.root.after(150, self.poll_events)

    def bring_to_front(self):
        self.root.deiconify()
        self.root.lift()
        self.root.attributes("-topmost", True)
        self.root.after(300, lambda: self.root.attributes("-topmost", False))
        self.root.focus_force()

    def scan_preview(self, parent, path, ocr, detections, width):
        """The screenshot, shrunk, with boxes around each name and count that were matched."""
        holder = tk.Frame(parent, bg=FIELD, padx=6, pady=6)
        try:
            img = tk.PhotoImage(master=self.root, file=str(path))
        except tk.TclError:
            self.label(holder, "The screenshot can't be shown here (only PNG and GIF previews are supported).",
                       B(9), MUTED, FIELD, wraplength=width).pack()
            return holder
        factor = max(1, math.ceil(img.width() / width))
        small = img.subsample(factor)
        c = tk.Canvas(holder, width=small.width(), height=small.height(), bg=FIELD, highlightthickness=0)
        c.pack()
        c.create_image(0, 0, image=small, anchor="nw")
        c.image = small
        for d in detections:
            for box, color in ((d["name_box"], HONEY), (d["num_box"], POLLEN)):
                if box:
                    c.create_rectangle(box["x"] / factor - 2, box["y"] / factor - 2,
                                       (box["x"] + box["w"]) / factor + 2, (box["y"] + box["h"]) / factor + 2,
                                       outline=color, width=2)
            if d["name_box"] and d["num_box"]:
                a, b = _center(d["name_box"]), _center(d["num_box"])
                c.create_line(a[0] / factor, a[1] / factor, b[0] / factor, b[1] / factor, fill=HONEY, dash=(3, 2))
        return holder

    def review(self, path, ocr, detections, text):
        """Show what the scan found; the user picks which numbers to keep."""
        win = tk.Toplevel(self.root, bg=BG)
        win.title("Review the scan")
        win.geometry("1180x760")
        win.transient(self.root)
        win.grab_set()
        head = tk.Frame(win, bg=BG)
        head.pack(fill="x", padx=36, pady=(26, 10))
        self.label(head, "Review the scan", H(22)).pack(anchor="w")
        self.label(head, "Tick the numbers you want to keep. You can correct any value before updating. "
                         "Gold boxes on the screenshot are item names, blue boxes are the counts matched to them.",
                   B(10), MUTED, justify="left", wraplength=1000).pack(anchor="w", pady=(4, 0))
        body = tk.Frame(win, bg=BG)
        body.pack(fill="both", expand=True, padx=36)
        self.scan_preview(body, path, ocr, detections, 480).pack(side="left", anchor="n")
        right = ScrollFrame(body)
        right.pack(side="left", fill="both", expand=True, padx=(28, 0))
        table = right.inner
        table.columnconfigure(2, weight=1)
        for c, t in enumerate(["", "", "Item", "Now", "From scan", ""]):
            self.label(table, t, B(9), FAINT).grid(row=0, column=c, sticky="w", padx=(0, 14), pady=(0, 6))
        rows = []
        if not detections:
            self.label(table, "No item names were recognised. Make sure the inventory is open and the item names "
                              "are visible, then scan again.", B(10), BERRY, wraplength=480, justify="left").grid(
                row=1, column=0, columnspan=6, sticky="w")
        for r, d in enumerate(detections, start=1):
            item, value = d["item"], d["value"]
            now = self.inv.get(item, 0)
            var = tk.BooleanVar(value=d["confidence"] != "guess" and value != now)
            box = tk.Checkbutton(table, variable=var, bg=BG, fg=CREAM, activebackground=BG, activeforeground=CREAM,
                           selectcolor=FIELD, bd=0,
                           highlightthickness=2, highlightbackground=BG, highlightcolor=POLLEN,
                           takefocus=1)
            box.grid(row=r, column=0, padx=(0, 6), pady=6)
            if r == 1:
                box.focus_set()
            self.icon(table, item, 24, BG).grid(row=r, column=1, padx=(0, 12))
            self.label(table, item, B(10, "bold"), anchor="w").grid(row=r, column=2, sticky="w")
            self.label(table, fmt(item, now), B(10), MUTED).grid(row=r, column=3, sticky="e", padx=(0, 14))
            e = self.entry(table, width=16, font=B(10))
            e.insert(0, f"{value:,}")
            e.grid(row=r, column=4, padx=(0, 14))
            note = {"high": "", "medium": "Check this value", "guess": "Guessed from the biggest number"}[d["confidence"]]
            if value == now:
                note = "Same as now"
            elif now and value < now * 0.5:
                var.set(False)  # a big drop is usually a misread digit
                note = "Much lower than now. Check it"
            self.label(table, note, B(9), FAINT if value == now else HONEY).grid(row=r, column=5, sticky="w")
            rows.append((item, var, e))

        foot = tk.Frame(win, bg=BG)
        foot.pack(fill="x", padx=36, pady=22)

        def apply():
            changed = []
            for item, var, e in rows:
                if not var.get():
                    continue
                try:
                    v = parse_number(e.get())
                except ValueError:
                    messagebox.showerror("Check the numbers", f"{item}: \u201c{e.get()}\u201d isn't a number.",
                                         parent=win)
                    return
                if self.inv.get(item) != v:
                    self.inv[item] = v
                    changed.append(item)
            win.destroy()
            for item in changed:
                if item in self.inv_rows:
                    self.set_row_value(item)
            self.refresh_sidebar()
            self.save()
            self.set_status(f"Updated {len(changed)} item{'s' if len(changed) != 1 else ''} from the scan.")
            self.refresh_page()

        Btn(foot, "Update ticked items", apply, "primary", BG).pack(side="right")
        Btn(foot, "Cancel", win.destroy, "secondary", BG).pack(side="right", padx=12)
        win.bind("<Escape>", lambda e: win.destroy())

    # ------------------------------------------------------------ pictures

    def choose_picture(self, name):
        path = filedialog.askopenfilename(parent=self.root, title=f"Choose a picture for {name}",
                                          filetypes=[("PNG or GIF", "*.png *.gif")])
        if not path:
            return
        try:
            self.icons.save_picture(name, path)
        except tk.TclError as err:
            messagebox.showerror("Picture not added", f"That file couldn't be opened as a picture.\n\n{err}",
                                 parent=self.root)
            return
        self.set_status(f"New picture saved for {name}.")
        self.rebuild_all()

    def import_pictures(self):
        folder = filedialog.askdirectory(parent=self.root, title="Choose a folder of item pictures")
        if not folder:
            return
        added, skipped = [], []
        for f in sorted(Path(folder).iterdir()):
            if f.suffix.lower() not in (".png", ".gif"):
                continue
            stem = re.sub(r"[_ ]?\d+$", "", f.stem)  # Moon_Charm_80 -> Moon_Charm
            name = ALIASES.get(_key(stem)) or (stem if stem in TARGETS else None)
            if name is None:
                name = next((g for g in TARGETS if _key(g) == _key(stem)), None)
            if name is None or name in added:
                skipped.append(f.name) if name is None else None
                continue
            try:
                self.icons.save_picture(name, f)
                added.append(name)
            except tk.TclError:
                skipped.append(f.name)
        msg = f"Added pictures for {len(added)} items."
        if skipped:
            msg += f"\n\nThese files didn't match an item name: {', '.join(skipped[:12])}"
        messagebox.showinfo("Pictures imported", msg, parent=self.root)
        self.rebuild_all()

    # ------------------------------------------------------------ save / load

    def load(self):
        inv = dict(DEFAULT_INVENTORY)
        bucko, goal, settings = False, "Both", {}
        if SAVE_FILE.exists():
            try:
                saved = json.loads(SAVE_FILE.read_text(encoding="utf-8"))
                for k, v in saved.get("inventory", {}).items():
                    if k in inv:
                        inv[k] = int(v)
                bucko = bool(saved.get("bucko_done", False))
                if saved.get("goal") in GOAL_OPTIONS:
                    goal = saved["goal"]
                settings = saved.get("settings", {}) or {}
                if settings.get("hotkey") not in VK_KEYS:
                    settings.pop("hotkey", None)
            except (json.JSONDecodeError, OSError, ValueError, TypeError, AttributeError):
                messagebox.showwarning("Saved numbers not loaded",
                                       "bss_progress.json couldn't be read, so the starting numbers are shown.")
        return inv, bucko, goal, settings

    def schedule_save(self):
        if self.save_job:
            self.root.after_cancel(self.save_job)
        self.set_status("Saving\u2026")
        self.save_job = self.root.after(800, self.save)

    def save(self):
        if self.save_job:
            self.root.after_cancel(self.save_job)
            self.save_job = None
        data = {"inventory": self.inv, "bucko_done": self.bucko_var.get(), "goal": self.goal_var.get(),
                "settings": {"hotkey": self.hotkey_var.get(), "minimize": self.minimize_var.get()}}
        try:
            SAVE_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except OSError as err:
            self.set_status(f"Couldn't save: {err}")
            return
        self.set_status(f"Saved at {time.strftime('%H:%M')}")

    def on_close(self):
        if self.save_job:
            self.save()
        self.hotkey.stop()
        self.root.destroy()


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
