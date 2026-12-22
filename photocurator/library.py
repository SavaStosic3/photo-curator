"""Find photos and videos in a folder and work out when (and where) each was taken.

Any folder of photos works. These exports get special care:

  Google Photos (Google Takeout)
    * a JSON "sidecar" per photo holds its date, place and Google Photos link. It is named
      IMG_1.HEIC.json, IMG_1.HEIC.supplemental-metadata.json, or cut short
      (IMG_1.HEIC.supplemental-met.json, IMG_1.HEIC.suppl.json ...)
    * counters: IMG_1(1).HEIC pairs with IMG_1.HEIC(1).json or ...supplemental-metadata(1).json
    * edited copies: IMG_1-edited.jpg shares the sidecar of IMG_1.jpg
    * a photo whose own sidecar can't be told for certain gets no link at all: a wrong link
      would make the delete helper delete a different photo
    * the same photo appears in "Photos from 2024" and in every album it belongs to;
      the Google Photos link in the sidecar identifies it, so it is counted once.
  iCloud Photos (privacy.apple.com, icloud.com, or the iCloud for Windows folder)
    * "Photo Details.csv" files give each photo's original date (used when the photo has none)
    * edited copies: IMG_E1234.HEIC is the edited version of IMG_1234.HEIC
  A Mac Photos library ("Photos Library.photoslibrary")
    * only the originals inside it are read; its previews, edits and database are skipped
  Phones, cameras, and everything else
    * dates come from the photo itself (EXIF), then its file name, then the file's date
    * Live Photo and motion clips: a video named like a photo next to it belongs to that photo
    * RAW + JPEG pairs: the JPEG is analysed and the RAW file goes with it
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import time
import unicodedata
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

IMAGE_EXT = {".jpg", ".jpeg", ".jfif", ".png", ".heic", ".heif", ".avif", ".webp", ".tif", ".tiff",
             ".bmp", ".gif"}
RAW_EXT = {".dng", ".cr2", ".cr3", ".nef", ".nrw", ".arw", ".srf", ".sr2", ".raf", ".orf", ".rw2",
           ".pef", ".srw", ".raw", ".rwl", ".3fr", ".iiq", ".x3f"}
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".avi", ".3gp", ".mkv", ".webm", ".mts", ".m2ts", ".wmv", ".mp", ".mv"}
SKIP_DIRS = {"trash", "bin", "failed videos", "locked folder", "$recycle.bin", "#recycle",
             "system volume information", "@eadir", ".trashes", ".spotlight-v100", ".fseventsd"}
EDITED_SUFFIXES = ["-edited", "-bearbeitet", "-modifié", "-modifie", "-editado", "-modificato",
                   "-bewerkt", "-redigeret", "-muokattu", "-edytowane", "-upravené", "-redigert",
                   "-redigerad", "-編集済み", "-已修改"]
# Inside a Mac Photos library only these folders hold the photos themselves.
APPLE_LIBRARY_ORIGINALS = {"originals", "masters"}
_APPLE_EDITED = re.compile(r"^(IMG)_E(\d{4,})$", re.I)      # iPhone: IMG_E1234 = edited IMG_1234
_COUNTER = re.compile(r"^(.*)\((\d+)\)$")
_MOTION = re.compile(r"\.(mp|mv)$", re.I)                   # Pixel: PXL_1.MP.jpg has its clip in PXL_1.MP
_JSON_COUNTER = re.compile(r"\((\d+)\)\.json$", re.I)
_SUPP = "supplemental-metadata"
_ICLOUD_DIR = re.compile(r"icloud", re.I)
_GOOGLE_DIRS = {"takeout", "google photos", "google fotos"}
# Takeout shortens file names to about 46 characters. Only names this long are matched by their start.
_SHORTENED_LEN = 40
# Live Photo and motion clips last a few seconds. A bigger video that happens to share a photo's
# name is a video of its own, and must never be deleted along with that photo.
LIVE_CLIP_MAX_BYTES = 40_000_000

_NAME_DATES = [
    # IMG_20240131_235959, PXL_20240131_235959123, 20240131_235959, Screenshot_20240131-235959
    (re.compile(r"((?:19|20)\d{2})(\d{2})(\d{2})[_-](\d{2})(\d{2})(\d{2})"), True),
    # Screenshot 2024-01-31 at 23.59.59 / 2024-01-31 23-59-59 / Dropbox 2024-01-31 23.59.59
    (re.compile(r"((?:19|20)\d{2})-(\d{2})-(\d{2})[ _T](?:at )?(\d{2})[.:\-](\d{2})[.:\-](\d{2})"), True),
    # IMG-20240131-WA0001 (WhatsApp) — date only
    (re.compile(r"((?:19|20)\d{2})(\d{2})(\d{2})-WA", re.I), False),
]


def _norm(s: str) -> str:
    """For loose matching: Takeout replaces punctuation in file names with "_". Letters of every
    script are kept, so names in Japanese, Greek or Arabic stay different from each other."""
    return re.sub(r"[\x00-\x2d\x2f\x3a-\x60\x7b-\x7f]+", "_", _exact(s))


def _exact(s: str) -> str:
    """The same name whatever its case, or how the system that zipped it stores accents."""
    return unicodedata.normalize("NFC", s).lower()


def _split_counter(fname: str) -> tuple[str, int]:
    """'IMG_1(2).HEIC' -> ('IMG_1.HEIC', 2)."""
    stem, ext = os.path.splitext(fname)
    m = _COUNTER.match(stem)
    return (m.group(1) + ext, int(m.group(2))) if m else (fname, 0)


def _split_media_name(fname: str, apple_edits: bool = False) -> tuple[str, int, bool]:
    """'IMG_1(1)-edited.HEIC' and 'IMG_1-edited(1).HEIC' -> ('IMG_1.HEIC', 1, True).
    With apple_edits, also 'IMG_E1234.HEIC' -> ('IMG_1234.HEIC', 0, True)."""
    stem, ext = os.path.splitext(fname)

    def cut_suffix(st: str) -> tuple[str, bool]:
        low = st.lower()
        for suf in EDITED_SUFFIXES:
            if low.endswith(suf) and len(st) > len(suf):
                return st[: -len(suf)], True
        return st, False

    stem, edited = cut_suffix(stem)
    counter = 0
    m = _COUNTER.match(stem)
    if m:
        stem, counter = m.group(1), int(m.group(2))
        if not edited:
            stem, edited = cut_suffix(stem)
    if apple_edits and not edited:
        m = _APPLE_EDITED.match(stem)
        if m:
            stem, edited = f"{m.group(1)}_{m.group(2)}", True
    return stem + ext, counter, edited


def _json_stem(jname: str) -> str:
    """'IMG_1.HEIC.supplemental-met(1).json' -> 'IMG_1.HEIC'."""
    s = re.sub(r"(\(\d+\))?\.json$", "", jname, flags=re.I)
    if "." in s:
        head, last = s.rsplit(".", 1)
        if last and _SUPP.startswith(last.lower()):
            s = head
    return s


def _parse_sidecar(path: str) -> dict | None:
    try:
        if os.path.getsize(path) > 2_000_000:
            return None
        with open(path, "r", encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    if not isinstance(d, dict) or "photoTakenTime" not in d and "creationTime" not in d:
        return None  # album metadata.json and other non-photo files
    ts = None
    for k in ("photoTakenTime", "creationTime"):
        try:
            v = int(d.get(k, {}).get("timestamp", 0))
            if v:                # negative: before 1970, for scans you dated in Google Photos
                ts = v
                break
        except (TypeError, ValueError, AttributeError):
            continue
    lat = lon = None
    for k in ("geoData", "geoDataExif"):
        g = d.get(k) or {}
        try:
            la, lo = float(g.get("latitude", 0)), float(g.get("longitude", 0))
        except (TypeError, ValueError):
            continue
        if la or lo:
            lat, lon = la, lo
            break
    url = d.get("url") if isinstance(d.get("url"), str) else None
    if url and not url.startswith("https://photos.google.com/"):
        url = None  # very old exports linked the raw file instead; nothing else is ever opened
    return {"title": str(d.get("title") or ""), "ts": ts, "lat": lat, "lon": lon, "url": url}


class _Sidecars:
    """The Takeout sidecars of one folder, and which photo each one belongs to."""

    def __init__(self) -> None:
        self.all: list[dict] = []
        self.exact: dict[tuple, dict] = {}                       # named after the file itself
        self.loose: dict[tuple, list] = defaultdict(list)        # same name, punctuation aside
        self.titles: set[tuple] = set()
        self.names: set[tuple] = set()                           # the photos and videos in the folder

    def __bool__(self) -> bool:
        return bool(self.all)

    def add(self, jname: str, sc: dict) -> None:
        """'IMG_1.HEIC.supplemental-metadata(1).json' and 'IMG_1(1).HEIC.json' are both about
        IMG_1(1).HEIC."""
        m = _JSON_COUNTER.search(jname)
        stem, counter = _json_stem(jname), int(m.group(1)) if m else 0
        name = stem
        if not counter:
            name, counter = _split_counter(stem)
        sc.update(counter=counter, owner=(_exact(name), counter), stem=_norm(name))
        self.all.append(sc)
        self.exact.setdefault(sc["owner"], sc)
        self.loose[_norm(name), counter].append(sc)
        if sc["title"]:
            title, n = _split_counter(sc["title"])
            self.titles.add((_exact(title), n or counter))
            self.loose[_norm(title), n or counter].append(sc)

    def add_file(self, fname: str) -> None:
        """A photo or video in the folder: its sidecar isn't free for other files."""
        for name, counter in (_split_counter(fname), _split_media_name(fname)[:2]):
            self.names.add((_exact(name), counter))

    def has_own(self, fname: str) -> bool:
        """True if a file that looks like an edited copy has a sidecar of its own, which makes it a
        separate photo in Google Photos (someone uploaded a file called "beach-edited.jpg")."""
        name, counter = _split_counter(fname)
        return (_exact(name), counter) in self.exact or (_exact(name), counter) in self.titles

    def match(self, name: str, counter: int) -> dict | None:
        """The sidecar of a photo, or None when it isn't certain which one it is."""
        if not self.all:
            return None
        sc = self.exact.get((_exact(name), counter))
        if sc:
            return sc
        # A sidecar named after another file that is here belongs to that file.
        def free(lst):
            return [x for x in lst if x["owner"] not in self.names]
        n = _norm(name)
        found = free(self.loose.get((n, counter), []))
        if not found:
            # Takeout shortens long file names (the title keeps the full one) ...
            stem, ext = os.path.splitext(n)
            if len(stem) >= _SHORTENED_LEN:
                found = free(sc for (t, c), lst in self.loose.items()
                             if c == counter and t.endswith(ext) and t.startswith(stem) for sc in lst)
        if not found and len(n) >= _SHORTENED_LEN:
            # ... and the sidecars' own names too.
            found = free(x for x in self.all if x["counter"] == counter
                         and len(x["stem"]) >= _SHORTENED_LEN and n.startswith(x["stem"]))
        one = {id(x) if x["url"] is None else x["url"] for x in found}
        return found[0] if len(one) == 1 else None


def local_time(ts: float) -> datetime:
    """A timestamp as local time. Also copes with dates before 1970 and nonsense values, which
    datetime.fromtimestamp refuses on some systems."""
    try:
        return datetime.fromtimestamp(ts)
    except (OverflowError, OSError, ValueError):
        try:
            return datetime(1970, 1, 1) + timedelta(seconds=ts)
        except (OverflowError, ValueError):
            return datetime(1970, 1, 1)


def date_from_name(name: str) -> datetime | None:
    for rx, has_time in _NAME_DATES:
        m = rx.search(name)
        if not m:
            continue
        try:
            g = [int(x) for x in m.groups()]
            return datetime(*g) if has_time else datetime(g[0], g[1], g[2], 12, 0, 0)
        except ValueError:
            continue
    return None


def _date_from_exif(path: str) -> datetime | None:
    try:
        from . import imaging
        with imaging.open_image(path) as im:
            exif = im.getexif()
            raw = exif.get_ifd(0x8769).get(36867) or exif.get(306)
        if raw:
            d = datetime.strptime(str(raw).strip()[:19], "%Y:%m:%d %H:%M:%S")
            return d if d.year >= 1971 else None   # unset camera clocks say 1970 or 0000
    except Exception:
        return None
    return None


# ------------------------------------------------------------------ iCloud "Photo Details.csv"
_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
_ICLOUD_DATE = re.compile(
    r"([A-Za-z]{3,})\.?\s+(\d{1,2}),?\s*(\d{4})\s+(\d{1,2}):(\d{2})(?::(\d{2}))?\s*([AaPp][Mm])?\s*"
    r"(GMT|UTC|Z)?")


def parse_icloud_date(text: str) -> datetime | None:
    """'Thursday January 2,2020 3:47 PM GMT' -> local datetime. Also takes ISO dates."""
    text = (text or "").strip()
    if not text:
        return None
    m = _ICLOUD_DATE.search(text)
    if m:
        mon = _MONTHS.get(m.group(1)[:3].lower())
        if mon:
            try:
                h = int(m.group(4)) % 12 if m.group(7) else int(m.group(4))
                if m.group(7) and m.group(7).lower() == "pm":
                    h += 12
                d = datetime(int(m.group(3)), mon, int(m.group(2)), h, int(m.group(5)), int(m.group(6) or 0))
            except ValueError:
                return None
            if m.group(8):   # given in GMT: show it in this computer's time zone, like Takeout dates
                d = d.replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None)
            return d
    try:
        d = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return d.astimezone().replace(tzinfo=None) if d.tzinfo else d
    except ValueError:
        return None


def _read_icloud_csv(path: str) -> dict[str, datetime]:
    """{file name (lower case): original date} from an iCloud 'Photo Details.csv'."""
    out: dict[str, datetime] = {}
    try:
        if os.path.getsize(path) > 50_000_000:
            return out
        with open(path, newline="", encoding="utf-8-sig", errors="replace") as f:
            head = f.readline()
            if "imgName" not in head or "originalCreationDate" not in head:
                return out
            f.seek(0)
            for row in csv.DictReader(f):
                name = (row.get("imgName") or "").strip()
                d = parse_icloud_date(row.get("originalCreationDate") or "")
                if name and d:
                    out[name.lower()] = d
    except (OSError, csv.Error):
        pass
    return out


# ------------------------------------------------------------------ helpers
def _stem_key(fname: str, apple_edits: bool = False) -> str:
    """'IMG_1(1)-edited.HEIC' and 'IMG_1(1).MP4' -> 'img_1|1' (a Live Photo's two halves match)."""
    orig, counter, _ = _split_media_name(fname, apple_edits)
    return _pair_key(orig, counter)


def _pair_key(orig: str, counter: int) -> str:
    """What a photo, its clip and its RAW file have in common: 'PXL_1.MP.jpg' and 'PXL_1.MP' match."""
    return f"{_MOTION.sub('', os.path.splitext(orig)[0]).lower()}|{counter}"


def _file_key(path: str, size: int) -> str:
    """Identifies a photo that has no Google Photos link by its name, size and the start and end of
    the file. Name and size aren't enough: uncompressed RAW and TIFF files are all the same size,
    and cameras start again at IMG_0001."""
    h = hashlib.sha1(f"{os.path.basename(path).lower()}|{size}|".encode())
    with open(path, "rb") as f:
        h.update(f.read(65536))
        if size > 65536:
            f.seek(max(65536, size - 65536))
            h.update(f.read(65536))
    return "f:" + h.hexdigest()


def _norm_path(p: str) -> str:
    return os.path.normcase(os.path.abspath(p))


def same_path(a: str, b: str) -> bool:
    return _norm_path(a) == _norm_path(b)


def _inside(path: str, parent: str) -> bool:
    path, parent = _norm_path(path), _norm_path(parent)
    return path == parent or path.startswith(parent.rstrip("\\/") + os.sep)


def in_apple_library(path: str) -> bool:
    return any(part.lower().endswith(".photoslibrary") for part in Path(path).parts)


def _folder_source(dirpath: str, has_icloud_csv: bool) -> str:
    """Where photos in this folder (that have no Google sidecar) come from."""
    parts = [p.lower() for p in Path(dirpath).parts]
    if any(p.endswith(".photoslibrary") for p in parts):
        return "apple"
    if has_icloud_csv or any(_ICLOUD_DIR.search(p) for p in parts):
        return "icloud"
    if any(p in _GOOGLE_DIRS for p in parts):
        return "google"   # a Takeout photo whose sidecar is missing
    return "local"


def raw_supported() -> bool:
    try:
        import rawpy  # noqa: F401
        return True
    except Exception:
        return False


def _video_item(dirpath: str, f: str, sidecars: _Sidecars, source: str,
                apple_edits: bool) -> dict | None:
    """A real video (not a Live Photo clip). Dated from its sidecar, else later from the
    iCloud details or its name, else the file time."""
    path = os.path.join(dirpath, f)
    try:
        st = os.stat(path)
    except OSError:
        return None
    orig, counter, edited = _split_media_name(f, apple_edits)
    if edited and sidecars.has_own(f):
        orig, counter = _split_counter(f)
    sc = sidecars.match(orig, counter)
    url = sc["url"] if sc else None
    key = url or "v:" + hashlib.sha1(f"{f.lower()}|{st.st_size}".encode()).hexdigest()
    taken = local_time(sc["ts"]) if sc and sc["ts"] else None
    return {"key": key, "path": path, "name": f, "ext": os.path.splitext(f)[1].lower(),
            "size": st.st_size, "mtime": st.st_mtime, "_taken": taken,
            "date_source": "google" if taken else None, "gp_url": url,
            "lat": sc["lat"] if sc else None, "lon": sc["lon"] if sc else None,
            "source": "google" if sc else source, "_dir": dirpath}


# ------------------------------------------------------------------ the scan
def scan(root: str, progress=None, cancel=None, skip: list[str] | None = None) -> dict:
    """Walk the library. Returns {'items': [...], 'videos': [...], 'live': n, 'files': n,
    'raw_paired': n, 'raw_skipped': n, 'unreadable': n, 'sources': {source: n}}.

    Live Photo motion clips (a video with the same name as a photo next to it) are not listed
    as videos: they belong to their photo. `skip` lists folders never to read (the output
    folder, if it is inside the photos folder)."""
    root = os.path.abspath(root)
    skip_n = [_norm_path(s) for s in (skip or []) if s and not _inside(root, s)]
    raw_ok = raw_supported()
    items: dict[str, dict] = {}
    vids: dict[str, dict] = {}
    icloud_by_dir: dict[str, dict] = {}
    icloud_all: dict[str, datetime | None] = {}     # None: the same name with different dates
    live = files_seen = raw_paired = raw_skipped = unreadable = 0
    last = time.time()
    for dirpath, dirnames, filenames in os.walk(root):
        if cancel and cancel():
            break
        keep = []
        for d in dirnames:
            if d.lower() in SKIP_DIRS or d.startswith("."):
                continue
            if skip_n and _norm_path(os.path.join(dirpath, d)) in skip_n:
                continue
            keep.append(d)
        dirnames[:] = keep
        if dirpath.lower().endswith(".photoslibrary"):
            # A Mac Photos library: read only its originals, never its previews or edits.
            dirnames[:] = [d for d in dirnames if d.lower() in APPLE_LIBRARY_ORIGINALS]
            continue
        filenames = [f for f in filenames if not f.startswith("._")]   # macOS resource forks

        # Google Takeout sidecars and iCloud details in this folder.
        sidecars = _Sidecars()
        has_icloud_csv = False
        for f in filenames:
            low = f.lower()
            if low.endswith(".json"):
                sc = _parse_sidecar(os.path.join(dirpath, f))
                if sc:
                    sidecars.add(f, sc)
            elif low.endswith(".csv"):
                dates = _read_icloud_csv(os.path.join(dirpath, f))
                if dates:
                    has_icloud_csv = True
                    icloud_by_dir.setdefault(dirpath, {}).update(dates)
                    for n, d in dates.items():
                        icloud_all[n] = d if icloud_all.get(n, d) == d else None
        takeout_folder = bool(sidecars)
        # iPhone-style edited copies (IMG_E1234) belong to their original, except in a Takeout,
        # where Google gave each its own sidecar and link.
        apple_edits = not takeout_folder
        source = _folder_source(dirpath, has_icloud_csv)
        if sidecars:
            for f in filenames:
                if os.path.splitext(f)[1].lower() in IMAGE_EXT | RAW_EXT | VIDEO_EXT:
                    sidecars.add_file(f)

        # Group originals with their edited versions; set Live Photo clips and RAW files aside.
        groups: dict[tuple, dict] = {}
        raws: list[str] = []
        photo_stems = {_stem_key(f, apple_edits) for f in filenames
                       if os.path.splitext(f)[1].lower() in IMAGE_EXT | RAW_EXT}
        photo_bases = {k.split("|")[0] for k in photo_stems}
        clips: dict[str, list[str]] = defaultdict(list)     # stem key -> Live Photo clips
        for f in filenames:
            ext = os.path.splitext(f)[1].lower()
            if ext in VIDEO_EXT:
                sk = _stem_key(f, apple_edits)
                if source == "apple" and sk.split("|")[0].endswith("_3"):
                    # A Photos library keeps a Live Photo's clip as <photo id>_3.mov.
                    sk = sk.split("|")[0][:-2] + "|0"
                try:
                    # A Live Photo's clip is small, and has no sidecar of its own in a Takeout.
                    short = (os.path.getsize(os.path.join(dirpath, f)) <= LIVE_CLIP_MAX_BYTES
                             and not sidecars.has_own(f))
                except OSError:
                    continue
                if short and sk in photo_stems:
                    clips[sk].append(os.path.join(dirpath, f))
                    live += 1          # Live Photo clip: part of the photo next to it
                    continue
                v = _video_item(dirpath, f, sidecars, source, apple_edits)
                if short and v and not v["gp_url"] and sk.split("|")[0] in photo_bases:
                    # A second clip of a Live Photo kept as both HEIC and JPG: IMG_1.MP4 goes with
                    # IMG_1.HEIC, IMG_1(1).MP4 with IMG_1.JPG. It has no link file of its own.
                    clips[sk.split("|")[0] + "|*"].append(os.path.join(dirpath, f))
                    live += 1
                    continue
                if v and v["key"] not in vids:
                    vids[v["key"]] = v
                continue
            if ext in RAW_EXT:
                raws.append(f)
                continue
            if ext not in IMAGE_EXT:
                continue
            files_seen += 1
            orig, counter, edited = _split_media_name(f, apple_edits)
            if edited and sidecars.has_own(f):
                (orig, counter), edited = _split_counter(f), False
            slot = "edited" if edited else "orig"
            g = groups.setdefault((orig.lower(), counter), {"orig_name": orig, "counter": counter})
            if slot in g:         # a second edit, or names that differ only in upper and lower case
                g, slot = groups.setdefault((f, -1), {"orig_name": f, "counter": 0}), "orig"
            g[slot] = f
        # An edit can have another file type than its original: IMG_E1234.JPG goes with IMG_1234.HEIC.
        for gk in [k for k, g in groups.items() if "orig" not in g]:
            base = os.path.splitext(gk[0])[0]
            same = [k for k, g in groups.items() if k != gk and k[1] == gk[1] and "edited" not in g
                    and os.path.splitext(k[0])[0] == base]
            if len(same) == 1:
                groups[same[0]]["edited"] = groups.pop(gk)["edited"]

        # RAW files: with a JPEG (or HEIC) of the same shot they go with it; alone, they are photos.
        by_stem: dict[str, dict] = {}
        for (oname, counter), g in groups.items():
            by_stem.setdefault(_pair_key(oname, counter), g)
        for f in raws:
            orig, counter, edited = _split_media_name(f, apple_edits)
            twin = by_stem.get(_pair_key(orig, counter))
            if twin is not None:
                twin.setdefault("raw", []).append(f)
                raw_paired += 1
            elif raw_ok:
                files_seen += 1
                g = groups.setdefault((orig.lower(), counter), {"orig_name": orig, "counter": counter})
                g["edited" if edited else "orig"] = f
            else:
                raw_skipped += 1

        for g in groups.values():
            main = g.get("edited") or g.get("orig")
            orig_file = g.get("orig") or main
            path = os.path.join(dirpath, main)
            try:
                st = os.stat(path)
            except OSError:
                continue
            sc = sidecars.match(g["orig_name"], g["counter"])
            url = sc["url"] if sc else None
            if url:
                key = url
            else:
                opath = os.path.join(dirpath, orig_file)
                try:
                    key = _file_key(opath, os.path.getsize(opath))
                except OSError:
                    unreadable += 1
                    continue
            prev = items.get(key)
            if prev is not None:
                # Same photo in another album folder: keep the copy that has an edited version.
                if prev["_edited"] or not g.get("edited"):
                    continue
            sk = _pair_key(g["orig_name"], g["counter"])
            companions = []
            if orig_file != main:
                companions.append(os.path.join(dirpath, orig_file))
            companions += clips.get(sk, []) + clips.pop(sk.split("|")[0] + "|*", [])
            companions += [os.path.join(dirpath, r) for r in g.get("raw", [])]
            taken = local_time(sc["ts"]) if sc and sc["ts"] else None
            items[key] = {
                "key": key, "path": path, "original_path": os.path.join(dirpath, orig_file),
                "name": main, "ext": os.path.splitext(main)[1].lower(),
                "size": st.st_size, "mtime": st.st_mtime,
                "_taken": taken, "_edited": bool(g.get("edited")), "_dir": dirpath,
                "date_source": "google" if taken else None,
                "gp_url": url, "lat": sc["lat"] if sc else None, "lon": sc["lon"] if sc else None,
                "source": "google" if sc else source,
                "companions": json.dumps(companions) if companions else None,
            }
        if progress and time.time() - last > 0.3:
            progress(files_seen, dirpath)
            last = time.time()

    def icloud_date(it) -> datetime | None:
        if not icloud_all:
            return None
        names = [it["name"].lower()]
        if it.get("original_path"):
            names.append(os.path.basename(it["original_path"]).lower())   # IMG_E1234 -> IMG_1234
        for n in names:
            for d in (it["_dir"], os.path.dirname(it["_dir"])):
                got = icloud_by_dir.get(d, {}).get(n)
                if got:
                    return got
        for n in names:
            if icloud_all.get(n):
                return icloud_all[n]
        return None

    # Dates for photos without a sidecar: EXIF, then iCloud's details, then the file name,
    # then the file's own date.
    for i, it in enumerate(items.values()):
        if progress and time.time() - last > 0.3:
            progress(files_seen, f"Reading photo dates ({i:,} of {len(items):,})")
            last = time.time()
        if it["_taken"] is None:
            for how, fn in (("exif", lambda: _date_from_exif(it["path"])), ("icloud", lambda: icloud_date(it)),
                            ("filename", lambda: date_from_name(it["name"]))):
                d = fn()
                if d:
                    it["_taken"], it["date_source"] = d, how
                    break
            else:
                it["_taken"], it["date_source"] = local_time(it["mtime"]), "file date"
        _finish(it)
    for v in vids.values():
        if v["_taken"] is None:
            for how, fn in (("icloud", lambda: icloud_date(v)), ("filename", lambda: date_from_name(v["name"]))):
                d = fn()
                if d:
                    v["_taken"], v["date_source"] = d, how
                    break
            else:
                v["_taken"], v["date_source"] = local_time(v["mtime"]), "file date"
        _finish(v)
    sources: dict[str, int] = defaultdict(int)
    for it in items.values():
        sources[it["source"]] += 1
    return {"items": list(items.values()), "videos": list(vids.values()), "live": live,
            "files": files_seen, "raw_paired": raw_paired, "raw_skipped": raw_skipped,
            "unreadable": unreadable,
            "sources": dict(sources)}


def _finish(it: dict) -> None:
    it.pop("_edited", None)
    it.pop("_dir", None)
    t = it.pop("_taken")
    it["taken"] = t.isoformat(timespec="seconds")
    it["year"], it["month"] = t.year, t.month


def new_token() -> str:
    return hashlib.sha1(str(time.time()).encode()).hexdigest()[:12]
