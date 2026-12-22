"""Cheap per-photo measurements done on the CPU: sharpness, exposure, screenshot hints,
and how big a photo can be printed."""
from __future__ import annotations

import re

import cv2
import numpy as np

cv2.setNumThreads(1)

_SCREENSHOT_NAME = re.compile(
    r"screenshot|screen[ _-]?shot|screen[ _-]?capture|capture d.?[ée]cran|bildschirmfoto|"
    r"schermata|captura de pantalla|scrnshot|(?<![a-z])snip(?:ping|aste)?(?![a-z])", re.I)


def image_metrics(img) -> dict:
    """img: RGB PIL image, long side ~1024 px."""
    gray = np.asarray(img.convert("L"))
    lap = cv2.Laplacian(gray, cv2.CV_32F)
    h, w = gray.shape
    ty, tx = max(1, h // 8), max(1, w // 8)
    tiles = []
    for y in range(0, h - ty + 1, ty):
        for x in range(0, w - tx + 1, tx):
            tiles.append(float(lap[y:y + ty, x:x + tx].var()))
    # 90th percentile of tile sharpness: a sharp subject on a soft background still counts as sharp.
    sharp = float(np.percentile(tiles, 90)) if tiles else float(lap.var())
    return {
        "sharp": round(sharp, 1),
        "sharp_global": round(float(lap.var()), 1),
        "mean_lum": round(float(gray.mean()), 1),
        "std_lum": round(float(gray.std()), 1),
        "dark_frac": round(float((gray < 20).mean()), 3),
        "bright_frac": round(float((gray > 245).mean()), 3),
    }


def screenshot_hint(name: str, ext: str, w: int, h: int, info: dict) -> bool:
    if _SCREENSHOT_NAME.search(name or ""):
        return True
    if (info.get("user_comment") or "").lower().startswith("screenshot"):
        return True
    if not info.get("make") and not info.get("model"):
        if ext == ".png":
            return True
        lo, hi = sorted((w, h))
        if lo and hi / lo >= 1.95 and lo <= 1600:
            return True  # phone-screen shape with no camera details
    return False


# Common print sizes in inches (short side, long side).
PRINT_SIZES = [(4, 6), (5, 7), (8, 10), (8, 12), (11, 14), (12, 12), (12, 16), (12, 18), (16, 16),
               (16, 20), (18, 24), (20, 30), (24, 36), (30, 40)]


def print_sizes(w: int, h: int) -> dict:
    """Largest sizes that print sharp (300 dpi) and look fine on a wall (150 dpi)."""
    if not w or not h:
        return {"sharp": None, "wall": None, "nocrop": []}
    lo, hi = sorted((w, h))
    ratio = hi / lo

    def dpi(s, l):
        # The photo is cropped to the paper's shape, so the side that runs out first decides.
        return min(lo / s, hi / l)

    sharp = wall = None
    nocrop = []
    for s, l in sorted(PRINT_SIZES, key=lambda t: t[0] * t[1]):
        d = dpi(s, l)
        if d >= 300:
            sharp = (s, l)
        if d >= 150:
            wall = (s, l)
            if abs((l / s) - ratio) < 0.03:
                nocrop.append(f"{s}×{l}")
    fmt = (lambda t: f"{t[0]}×{t[1]} in" if t else None)
    return {"sharp": fmt(sharp), "wall": fmt(wall), "nocrop": nocrop,
            "sharp_in": f"{lo / 300:.0f}×{hi / 300:.0f} in", "wall_in": f"{lo / 150:.0f}×{hi / 150:.0f} in"}
