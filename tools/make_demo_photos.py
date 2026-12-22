"""Draws a small photo library to try Photo Curator with, so you don't need your own photos.

    python tools/make_demo_photos.py demo-photos

Everything is computed: landscapes, bursts, blurry shots, receipts, screenshots and a few short
videos, spread over two years and three places. Then start Photo Curator, choose that folder and
scan it. (Set PHOTOCURATOR_DATA to an empty folder first to keep it apart from your own library.)
"""
from __future__ import annotations

import os
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageFont

W, H = 1500, 1000        # scenes are computed at this size and saved twice as large
# sky top, sky at the horizon, sun, far hills, near hills
PALETTES = {
    "sunset": ((38, 44, 92), (252, 158, 92), (255, 236, 190), (150, 92, 120), (28, 24, 46)),
    "morning": ((86, 142, 196), (250, 222, 190), (255, 250, 230), (140, 164, 184), (34, 58, 62)),
    "noon": ((46, 112, 190), (188, 220, 240), (255, 255, 250), (112, 146, 160), (40, 78, 48)),
    "dusk": ((20, 22, 56), (196, 104, 142), (255, 214, 200), (84, 66, 118), (14, 14, 30)),
    "autumn": ((96, 130, 168), (246, 214, 160), (255, 246, 214), (176, 128, 92), (92, 44, 22)),
}
HOME, FLORENCE, ZERMATT = (47.61, -122.33), (43.77, 11.25), (46.02, 7.75)    # home is Seattle


def _ridge(rng, width: int, rough: float) -> np.ndarray:
    """A mountain line: sums of ever finer random waves, from -1 to 1."""
    x, y = np.linspace(0, 1, width), np.zeros(width)
    for octave in range(1, 10):
        f = 2 ** octave * 0.7
        y += np.sin(2 * np.pi * (f * x + rng.random())) * rng.uniform(0.6, 1) * rough ** octave
    return y / np.abs(y).max()


def landscape(seed: int, palette: str, water: bool = False, shift: int = 0) -> Image.Image:
    rng = np.random.default_rng(seed)
    top, low, sun, far, near = (np.array(c, np.float32) for c in PALETTES[palette])
    big = W + 200
    yy = np.linspace(0, 1, H, dtype=np.float32)[:, None, None]
    horizon = rng.uniform(0.52, 0.64)
    t = np.clip(yy / horizon, 0, 1) ** 1.4
    img = np.repeat(top * (1 - t) + low * t, big, axis=1)
    sx, sy = rng.uniform(0.25, 0.75) * big, rng.uniform(0.5, 0.85) * horizon * H
    d = np.hypot(np.arange(big)[None, :] - sx, np.arange(H)[:, None] - sy).astype(np.float32)[..., None]
    img += (sun - img) * (0.75 * np.exp(-(d / 260) ** 1.2) + (d < 37) * 0.25)
    for i in range(3):                                   # soft cloud bands
        band = np.exp(-((yy * H - rng.uniform(0.1, 0.8) * horizon * H) / rng.uniform(7, 25)) ** 2).astype(np.float32)
        streak = np.clip(_ridge(rng, big, 0.62)[None, :, None] + 0.2, 0, 1).astype(np.float32)
        img += (sun - img) * band * streak * 0.45
    layers = 5
    rows = np.arange(H)[:, None]
    for i in range(layers):
        k = i / (layers - 1)
        base = horizon + (0.02 if water else 0.42) * k ** 1.3
        line = (base - (0.17 - 0.09 * k) * (_ridge(rng, big, 0.55) * 0.5 + 0.5)) * H
        colour = far * (1 - k) + near * k
        depth = np.clip((rows - line[None, :]) / 210, 0, 1).astype(np.float32)[..., None]
        fill = colour + (low - colour) * depth * 0.28 * (1 - k)
        img = np.where((rows > line[None, :])[..., None], fill, img)
    if water:
        h0 = int((horizon + 0.02) * H)
        mirror = img[h0 - 1::-1][:H - h0]
        ripple = (np.sin(np.arange(H - h0) ** 1.25 / 2.5) * 8 * np.linspace(0.2, 1.6, H - h0)).astype(int)
        for j in range(H - h0):
            img[h0 + j] = np.roll(mirror[min(j, len(mirror) - 1)], ripple[j], axis=0) * 0.78 + top * 0.12
    img = img[:, shift:shift + W]
    im = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8)).resize((W * 2, H * 2), Image.Resampling.BICUBIC)
    return grain(im, 6)


def _font(size: int):
    return ImageFont.load_default(size)


def receipt(seed: int) -> Image.Image:
    rng = np.random.default_rng(seed)
    im = Image.new("RGB", (1500, 2000), (112, 92, 74))
    d = ImageDraw.Draw(im)
    d.rectangle((330, 90, 1170, 1910), fill=(247, 246, 240))
    d.text((750, 190), "CORNER GROCERY", font=_font(62), fill=(30, 30, 30), anchor="mm")
    d.text((750, 270), "Receipt - thank you!", font=_font(34), fill=(60, 60, 60), anchor="mm")
    total = 0.0
    for i, item in enumerate(rng.permutation(["Bread", "Milk 1 L", "Apples", "Coffee", "Butter", "Pasta", "Tomatoes",
                                              "Cheese", "Rice", "Olive oil", "Eggs x12", "Yoghurt"])):
        price = float(rng.integers(99, 1299)) / 100
        total += price
        d.text((390, 380 + i * 92), str(item), font=_font(46), fill=(35, 35, 35))
        d.text((1110, 380 + i * 92), f"{price:.2f}", font=_font(46), fill=(35, 35, 35), anchor="ra")
    d.line((390, 1520, 1110, 1520), fill=(40, 40, 40), width=4)
    d.text((390, 1560), "TOTAL", font=_font(66), fill=(20, 20, 20))
    d.text((1110, 1560), f"{total:.2f}", font=_font(66), fill=(20, 20, 20), anchor="ra")
    x = 420
    while x < 1080:
        w = int(rng.integers(3, 12))
        d.rectangle((x, 1720, x + w, 1840), fill=(20, 20, 20))
        x += w + int(rng.integers(4, 12))
    im = im.rotate(float(rng.uniform(-4, 4)), Image.Resampling.BICUBIC, fillcolor=(112, 92, 74))
    im = im.crop((250, 60, 1250, 1000)).resize((2000, 1880))          # close up, in bad light
    return grain(ImageEnhance.Brightness(im).enhance(0.52), 30)


def grain(im: Image.Image, amount: float) -> Image.Image:
    """Camera noise."""
    return ImageChops.add(im, Image.effect_noise(im.size, amount).convert("RGB"), 1, -128)


def blurry(seed: int) -> Image.Image:
    im = landscape(seed, "noon").filter(ImageFilter.GaussianBlur(70))
    return ImageEnhance.Color(ImageEnhance.Contrast(im).enhance(0.5)).enhance(0.3)


def screenshot(seed: int) -> Image.Image:
    rng = np.random.default_rng(seed)
    im = Image.new("RGB", (1080, 2340), (245, 246, 248))
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, 1080, 240), fill=(38, 99, 170))
    d.text((40, 22), "9:41", font=_font(40), fill="white")
    d.text((140, 150), "Weekend plans", font=_font(58), fill="white", anchor="lm")
    says = ["Are we still on for Saturday?", "Yes! Train leaves at 9:12", "Great, see you there", "Bring the map",
            "Which platform?", "Platform 4", "Got it, thanks", "I'll bring sandwiches", "Perfect"]
    y = 320
    for i, text in enumerate(rng.permutation(says)):
        mine = i % 2 == 1
        w = int(d.textlength(str(text), font=_font(44))) + 80
        x = 1080 - w - 40 if mine else 40
        d.rounded_rectangle((x, y, x + w, y + 120), 40, fill=(200, 226, 255) if mine else "white")
        d.text((x + 40, y + 60), str(text), font=_font(44), fill=(25, 25, 25), anchor="lm")
        y += 170
    d.rounded_rectangle((40, 2180, 1040, 2290), 55, fill="white")
    d.text((90, 2235), "Message", font=_font(44), fill=(150, 150, 150), anchor="lm")
    return im


def save(im: Image.Image, folder: Path, when: datetime, gps=None, name: str | None = None) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    exif = Image.Exif()
    stamp = when.strftime("%Y:%m:%d %H:%M:%S")
    exif[306] = stamp
    if name is None:                                     # a camera photo; screenshots carry no camera
        exif[271], exif[272] = "Demo", "Demo camera"
    exif.get_ifd(0x8769)[36867] = stamp
    if gps:
        def dms(v):
            v = abs(v)
            return (int(v), int(v * 60 % 60), round(v * 3600 % 60, 2))
        exif.get_ifd(0x8825).update({1: "N" if gps[0] >= 0 else "S", 2: dms(gps[0]),
                                     3: "E" if gps[1] >= 0 else "W", 4: dms(gps[1])})
    path = folder / (name or f"IMG_{when:%Y%m%d_%H%M%S}.jpg")
    im.save(path, quality=90, exif=exif.tobytes())
    return path


def video(folder: Path, when: datetime, seed: int, seconds: int) -> None:
    import cv2
    folder.mkdir(parents=True, exist_ok=True)
    wide = np.asarray(landscape(seed, "sunset", water=True).resize((1500, 1000)))[140:860]
    out = cv2.VideoWriter(str(folder / f"VID_{when:%Y%m%d_%H%M%S}.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 25, (1280, 720))
    for i in range(seconds * 25):
        x = int(220 * i / (seconds * 25))
        out.write(cv2.cvtColor(wide[:, x:x + 1280].copy(), cv2.COLOR_RGB2BGR))
    out.release()


def make(root: Path) -> int:
    jobs = []                                            # drawn side by side below

    def add(folder, when, draw, *args, gps=None, name=None, blur=0.0, **kw):
        def job():
            im = draw(*args, **kw)
            save(im.filter(ImageFilter.GaussianBlur(blur)) if blur else im, root / folder, when, gps, name)
        jobs.append(job)

    def burst(folder, when, seed, palette, shots, **kw):
        """The same view a few seconds apart; the later shots are a little softer."""
        for i in range(shots):
            add(folder, when + timedelta(seconds=4 * i), landscape, seed, palette, shift=i * 7, blur=i * 2.2, **kw)

    for year in (2023, 2024):
        s, phone = (year - 2020) * 100, f"Phone/{year}"
        add(phone, datetime(year, 3, 2, 8, 14), landscape, s + 1, "morning", gps=HOME)
        burst(phone, datetime(year, 3, 9, 13, 5), s + 2, "noon", 3, gps=HOME)
        add(phone, datetime(year, 3, 9, 20, 41), blurry, s + 3, gps=HOME)
        add(phone, datetime(year, 3, 12, 17, 30), receipt, s, gps=HOME)
        add(phone, datetime(year, 3, 15, 9, 41), screenshot, s, name=f"Screenshot_{year}0315-094100.png")
        add(phone, datetime(year, 3, 21, 19, 2), landscape, s + 4, "sunset", water=True, gps=HOME)
        add(phone, datetime(year, 3, 28, 16, 20), landscape, s + 5, "autumn", gps=HOME)
        trip, place = ("Italy", FLORENCE) if year == 2023 else ("Switzerland", ZERMATT)
        camera = f"Camera/{trip} {year}"
        for i, (pal, water) in enumerate([("morning", False), ("noon", False), ("sunset", True), ("dusk", True), ("autumn", False)]):
            add(camera, datetime(year, 7, 10 + i, 9 + 2 * i, 12), landscape, s + 20 + i, pal, water=water, gps=place)
        burst(camera, datetime(year, 7, 16, 20, 30), s + 30, "sunset", 4, water=True, gps=place)
        add(camera, datetime(year, 7, 16, 22, 2), Image.new, "RGB", (W * 2, H * 2), (4, 4, 5), gps=place)
        add(phone, datetime(year, 7, 12, 13, 10), receipt, s + 7, gps=place)
        for i, pal in enumerate(("autumn", "morning", "dusk")):
            add(phone, datetime(year, 10, 4 + 6 * i, 15, 30), landscape, s + 40 + i, pal, water=i == 2, gps=HOME)
        jobs.append(lambda phone=phone, year=year, s=s: video(root / phone, datetime(year, 7, 14, 18, 0), s + 50, 3))
        jobs.append(lambda phone=phone, year=year, s=s: video(root / phone, datetime(year, 10, 5, 12, 0), s + 51, 8))
    with ThreadPoolExecutor(min(6, os.cpu_count() or 1)) as pool:
        list(pool.map(lambda job: job(), jobs))
    return len(jobs)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    folder = Path(sys.argv[1])
    if folder.exists() and any(folder.iterdir()):
        sys.exit(f"{folder} isn't empty. Choose a new folder.")
    print(f"Drew {make(folder)} photos and videos in {folder.resolve()}")
