"""Reading photos (JPEG, HEIC, PNG, camera RAW ...), EXIF details, thumbnails, previews, print copies."""
from __future__ import annotations

import io
import os
import shutil
import threading
from pathlib import Path

from PIL import Image, ImageOps

try:
    import pillow_heif

    pillow_heif.register_heif_opener()
    HEIC_OK = True
except Exception:  # pragma: no cover
    HEIC_OK = False

from . import config

Image.MAX_IMAGE_PIXELS = 400_000_000

# Camera RAW files are read with rawpy (optional; installed by the setup script).
RAW_EXT = {".dng", ".cr2", ".cr3", ".nef", ".nrw", ".arw", ".srf", ".sr2", ".raf", ".orf", ".rw2",
           ".pef", ".srw", ".raw", ".rwl", ".3fr", ".iiq", ".x3f"}
_FLIP = {3: Image.Transpose.ROTATE_180, 5: Image.Transpose.ROTATE_90, 6: Image.Transpose.ROTATE_270}


def open_image(path: str, full: bool = False) -> Image.Image:
    """Opens any supported photo. Use it as a context manager, like Image.open.
    For a RAW file this is its embedded preview (fast), or with full=True the developed photo."""
    if os.path.splitext(path)[1].lower() in RAW_EXT:
        return _open_raw(path, full)
    return Image.open(path)


def _open_raw(path: str, full: bool) -> Image.Image:
    try:
        import rawpy
    except ImportError as e:
        raise RuntimeError("RAW files need the rawpy package (run the setup script again)") from e
    with rawpy.imread(path) as raw:
        w, h, flip = raw.sizes.width, raw.sizes.height, raw.sizes.flip
        turned = (h, w) if flip in (5, 6) else (w, h)
        if not full:
            try:
                th = raw.extract_thumb()
                if th.format == rawpy.ThumbFormat.JPEG:
                    im = Image.open(io.BytesIO(th.data))
                    if int(im.getexif().get(274) or 1) in (5, 6, 7, 8):
                        im.info["full_size"] = (w, h)    # the preview turns itself upright later
                    else:
                        im.load()
                        if flip in _FLIP:
                            im = im.transpose(_FLIP[flip])
                        im.info["full_size"] = turned
                    return im
                if th.format == rawpy.ThumbFormat.BITMAP:
                    im = Image.fromarray(th.data)
                    if flip in _FLIP:
                        im = im.transpose(_FLIP[flip])
                    im.info["full_size"] = turned
                    return im
            except (rawpy.LibRawNoThumbnailError, rawpy.LibRawUnsupportedThumbnailError):
                pass
        rgb = raw.postprocess(use_camera_wb=True, half_size=not full, output_bps=8)
    im = Image.fromarray(rgb)       # already turned upright by LibRaw
    im.info["full_size"] = turned
    return im


def _gps_to_deg(vals, ref) -> float | None:
    try:
        d, m, s = (float(v) for v in vals)
        deg = d + m / 60 + s / 3600
        return -deg if str(ref).upper() in ("S", "W") else deg
    except Exception:
        return None


def exif_info(exif) -> dict:
    info = {"make": None, "model": None, "user_comment": "", "lat": None, "lon": None, "orientation": 1}
    if not exif:
        return info
    try:
        info["make"] = (str(exif.get(271) or "").strip("\x00 ") or None)
        info["model"] = (str(exif.get(272) or "").strip("\x00 ") or None)
        info["orientation"] = int(exif.get(274) or 1)
        sub = exif.get_ifd(0x8769)
        uc = sub.get(37510)
        if isinstance(uc, bytes):
            uc = uc.decode("utf-8", "ignore")
        info["user_comment"] = str(uc or "").strip("\x00 ")
        gps = exif.get_ifd(0x8825)
        if gps and 2 in gps and 4 in gps:
            lat = _gps_to_deg(gps[2], gps.get(1, "N"))
            lon = _gps_to_deg(gps[4], gps.get(3, "E"))
            if lat is not None and lon is not None and (lat or lon):
                info["lat"], info["lon"] = lat, lon
    except Exception:
        pass
    return info


def _is_jpeg(im: Image.Image) -> bool:
    """MPO is a JPEG with extra pictures inside: what many phones save (HDR and depth photos)."""
    return im.format in ("JPEG", "MPO")


def _to_rgb(img: Image.Image) -> Image.Image:
    """Any kind of picture as plain RGB, see-through parts on white."""
    if img.mode == "RGB":
        return img
    if img.mode[0] in "IF":
        # 16-bit scans: scale the values that are used to 0-255 (convert() would turn them all white).
        lo, hi = img.convert("F").getextrema()
        k = 255.0 / (hi - lo) if hi > lo else 0
        return img.convert("F").point(lambda v: v * k - lo * k).convert("L").convert("RGB")
    if img.mode in ("RGBA", "LA", "PA", "P"):
        img = img.convert("RGBA")
        bg = Image.new("RGB", img.size, (255, 255, 255))
        bg.paste(img, mask=img.split()[-1])
        return bg
    return img.convert("RGB")


def load_for_analysis(path: str, long_side: int = 1024):
    """Returns (RGB image no larger than long_side, full width, full height, exif info)."""
    with open_image(path) as im:
        info = exif_info(im.getexif())
        w0, h0 = im.info.get("full_size") or im.size
        if _is_jpeg(im):
            # Let the JPEG decoder skip detail we don't need (much faster).
            im.draft("RGB", (long_side * 2, long_side * 2))
        img = _to_rgb(ImageOps.exif_transpose(im))
        img.thumbnail((long_side, long_side), Image.LANCZOS)
        img.load()
    if info["orientation"] in (5, 6, 7, 8):
        w0, h0 = h0, w0
    return img, w0, h0, info


def thumb_path(kh: str) -> Path:
    return config.THUMBS_DIR / f"{kh}.jpg"


def preview_path(kh: str) -> Path:
    return config.PREVIEWS_DIR / f"{kh}.jpg"


def save_thumb(img: Image.Image, kh: str, size: int = 480) -> None:
    t = img.copy()
    t.thumbnail((size, size), Image.LANCZOS)
    t.save(thumb_path(kh), "JPEG", quality=82)


def ensure_preview(path: str, kh: str, size: int = 1600) -> Path:
    p = preview_path(kh)
    if not p.exists():
        img, _, _, _ = load_for_analysis(path, long_side=size)
        tmp = p.with_suffix(f".{threading.get_ident()}.tmp")    # two requests can want it at once
        img.save(tmp, "JPEG", quality=88)
        os.replace(tmp, p)
    return p


def make_print_copy(src: str, dest: Path) -> None:
    """Full-resolution JPEG for a print lab. JPEGs that need no rotation are copied as-is."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    with open_image(src, full=True) as im:
        exif = im.getexif()
        orient = int(exif.get(274) or 1)
        if _is_jpeg(im) and orient == 1:
            shutil.copy2(src, dest)
            return
        icc = im.info.get("icc_profile")
        img = _to_rgb(ImageOps.exif_transpose(im))
        exif[274] = 1
        kw = {"quality": 95, "subsampling": 0}
        if icc:
            kw["icc_profile"] = icc
        try:
            kw["exif"] = exif.tobytes()
        except Exception:
            pass
        tmp = dest.with_suffix(".tmp")
        img.save(tmp, "JPEG", **kw)
        os.replace(tmp, dest)
