"""Where the tracker keeps its files: the project folder, save file, pictures, scans and OCR script.
"""

from pathlib import Path


HERE = Path(__file__).resolve().parent.parent  # the project folder (this file is bss/paths.py)
SAVE_FILE = HERE / "bss_progress.json"
ICON_DIR = HERE / "bss_icons"
SCAN_DIR = HERE / "bss_scans"
OCR_SCRIPT = HERE / "bss_ocr.ps1"
ICON_SIZES = (24, 40, 80)
EXTRA_SIZES = (32, 88)  # of the bees and beequips in the Hive builder, 32 also of quest givers
MAX_SCREENS = 30  # a whole-inventory scan stops after this many screenshots
CRAFT_MINUTES = 5  # Blender time per crafted item
