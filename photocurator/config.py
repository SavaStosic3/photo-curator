"""Paths, settings and the threshold presets that drive every decision."""
from __future__ import annotations

import copy
import json
import os
import sys
import threading
from pathlib import Path

IS_WIN = sys.platform.startswith("win")
IS_MAC = sys.platform == "darwin"
# What the system's recycle bin is called, for messages and buttons.
TRASH_NAME = "Recycle Bin" if IS_WIN else "Trash"

APP_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("PHOTOCURATOR_DATA", APP_DIR / "data"))
MODELS_DIR = APP_DIR / "models"
THUMBS_DIR = DATA_DIR / "thumbs"
PREVIEWS_DIR = DATA_DIR / "previews"
DB_PATH = DATA_DIR / "photocurator.db"
SETTINGS_PATH = DATA_DIR / "settings.json"
WEB_DIR = Path(__file__).resolve().parent / "web"

# Bump when the analysis itself changes, so cached results are recomputed.
ANALYSIS_VERSION = 1


def plural(n: int, word: str, many: str | None = None) -> str:
    """plural(1, "photo") -> '1 photo'; plural(2000, "photo") -> '2,000 photos'."""
    return f"{n:,} {word if n == 1 else (many or word + 's')}"


MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July",
               "August", "September", "October", "November", "December"]

# ---------------------------------------------------------------------------
# Presets. "sharp" numbers are the 90th-percentile tile Laplacian variance of
# the photo resized to 1024 px; "aes" is the LAION aesthetic score (1-10);
# junk / dup values are probabilities and cosine similarities from CLIP.
# "maybe_delete": also list borderline photos (possible junk, soft focus, dull
# shots) for deletion. Only Thorough does; the others leave them alone.
# ---------------------------------------------------------------------------
DELETE_PRESETS = {
    "gentle": {
        "junk_sure": 0.85, "junk_maybe": 0.60,
        "blur_hard": 20, "blur_soft": 45,
        "low_aes": 3.4,
        "dup_sim": 0.965, "dup_sure": 0.98, "maybe_delete": 0,
    },
    "balanced": {
        "junk_sure": 0.75, "junk_maybe": 0.50,
        "blur_hard": 30, "blur_soft": 60,
        "low_aes": 3.8,
        "dup_sim": 0.955, "dup_sure": 0.975, "maybe_delete": 0,
    },
    "thorough": {
        "junk_sure": 0.62, "junk_maybe": 0.40,
        "blur_hard": 45, "blur_soft": 80,
        "low_aes": 4.2,
        "dup_sim": 0.94, "dup_sure": 0.97, "maybe_delete": 1,
    },
}

# print_sure: the bar for scenery; print_other: the higher bar for everything else
# (people, pets, food ...), which makes a print pick only when it really stands out.
PRINT_PRESETS = {
    "picky": {"print_sure": 6.6, "print_other": 6.9},
    "balanced": {"print_sure": 6.3, "print_other": 6.6},
    "generous": {"print_sure": 6.0, "print_other": 6.3},
}

DEFAULT_SETTINGS = {
    "library_dir": "",
    "output_dir": str(Path.home() / "Pictures" / "Photo Curator"),
    "delete_strictness": "balanced",
    "print_pickiness": "balanced",
    # Near-duplicates: weaker shots of the same moment go on the Delete list, and of
    # several similar print picks only the best is kept. Off: neither happens.
    "dup_detection": True,
    # A photo needs at least this many pixels on its long side to be a print
    # candidate (2400 px = 8x12 in at 200 dpi).
    "min_print_long_side": 2400,
    # Photos of the same moment: compared only within this many minutes.
    "dup_window_min": 10,
    # Two print picks this similar (and within an hour) count as one scene.
    "scene_sim": 0.92,
    "helper_browser": "auto",   # delete helper: "auto", "chrome" or "edge"
    # Travel folders: photos outside your home region (or country) get a folder per place.
    # Empty = worked out from your photos (the country and region where most were taken).
    "home_country": "",
    "home_region": "",
    "travel_min_photos": 5,
    "workers": 0,          # 0 = automatic
    "batch_size": 32,
    "advanced": {},        # per-threshold overrides, e.g. {"blur_hard": 25}
}

_lock = threading.Lock()


def ensure_dirs() -> None:
    for d in (DATA_DIR, THUMBS_DIR, PREVIEWS_DIR):
        d.mkdir(parents=True, exist_ok=True)


def load_settings() -> dict:
    ensure_dirs()
    s = copy.deepcopy(DEFAULT_SETTINGS)
    if SETTINGS_PATH.exists():
        try:
            saved = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            saved = None
        for k, v in (saved.items() if isinstance(saved, dict) else ()):
            if k in DEFAULT_SETTINGS:
                try:
                    s[k] = _clean(k, v)
                except (TypeError, ValueError):
                    pass             # edited by hand and wrong: keep the default
    return s


def changes_folders(new: dict) -> bool:
    """Whether saving these settings would switch to another photos or output folder."""
    s = load_settings()
    return any(k in new and _clean(k, new[k]) != s[k] for k in ("library_dir", "output_dir"))


def _clean(k: str, v):
    """A setting in the form the rest of the program expects. Raises ValueError if it makes no sense."""
    if k == "delete_strictness" and v not in DELETE_PRESETS:
        raise ValueError(k)
    if k == "print_pickiness" and v not in PRINT_PRESETS:
        raise ValueError(k)
    if k == "helper_browser" and v not in ("auto", "chrome", "edge"):
        raise ValueError(k)
    if k == "dup_detection":
        return bool(v)
    if k == "home_country":
        return str(v or "").strip().upper()[:2]
    if k == "home_region":
        return str(v or "").strip()
    if k in ("library_dir", "output_dir"):
        # "Copy as path" in Windows puts quotation marks around the path.
        v = str(v or "").strip().strip('"').strip()
        if v:
            v = os.path.abspath(os.path.expanduser(v))
        return v or DEFAULT_SETTINGS[k]
    if k in ("min_print_long_side", "dup_window_min", "travel_min_photos", "workers", "batch_size"):
        return max(1 if k in ("batch_size", "travel_min_photos") else 0, int(v))
    if k == "scene_sim":
        return float(v)
    if k == "advanced":
        return {str(n): float(x) for n, x in dict(v or {}).items()}
    return v


def save_settings(new: dict) -> dict:
    """Saves the settings that make sense and leaves the rest as they were."""
    with _lock:
        s = load_settings()
        for k, v in new.items():
            if k not in DEFAULT_SETTINGS:
                continue
            try:
                s[k] = _clean(k, v)
            except (TypeError, ValueError):
                continue
        tmp = SETTINGS_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(s, indent=2), encoding="utf-8")
        os.replace(tmp, SETTINGS_PATH)
        return s


def thresholds(s: dict | None = None) -> dict:
    s = s or load_settings()
    th = {}
    th.update(DELETE_PRESETS.get(s.get("delete_strictness"), DELETE_PRESETS["balanced"]))
    th.update(PRINT_PRESETS.get(s.get("print_pickiness"), PRINT_PRESETS["balanced"]))
    for k, v in (s.get("advanced") or {}).items():
        if k in th and isinstance(v, (int, float)):
            th[k] = float(v)
    return th
