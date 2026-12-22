"""The scanner: Google Takeout, iCloud, Mac Photos libraries, phones, cameras and plain folders."""
import json
import os
from datetime import datetime, timezone
from pathlib import Path

import pytest
from PIL import Image

from photocurator import library


def jpeg(path: Path, exif_date: str | None = None, mtime: datetime | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGB", (64, 48), (120, 140, 160))
    exif = Image.Exif()
    if exif_date:
        exif[306] = exif_date            # DateTime
    im.save(path, "JPEG", exif=exif.tobytes())
    if mtime:
        os.utime(path, (mtime.timestamp(), mtime.timestamp()))
    return path


def blob(path: Path, data: bytes = b"\0" * 64) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def sidecar(path: Path, title: str, ts: int, url: str, lat=0.0, lon=0.0) -> None:
    path.write_text(json.dumps({
        "title": title, "photoTakenTime": {"timestamp": str(ts)},
        "geoData": {"latitude": lat, "longitude": lon}, "url": url}), encoding="utf-8")


def by_name(result) -> dict:
    return {it["name"]: it for it in result["items"]}


# ------------------------------------------------------------------ dates
@pytest.mark.parametrize("name, expected", [
    ("PXL_20240131_235959123.jpg", datetime(2024, 1, 31, 23, 59, 59)),
    ("IMG_20190704_101112.jpg", datetime(2019, 7, 4, 10, 11, 12)),
    ("Screenshot 2024-01-31 at 23.59.59.png", datetime(2024, 1, 31, 23, 59, 59)),
    ("2023-05-06 07-08-09.jpg", datetime(2023, 5, 6, 7, 8, 9)),
    ("IMG-20240131-WA0001.jpg", datetime(2024, 1, 31, 12, 0, 0)),
    ("IMG_1234.JPG", None),
    ("DSC_20241399_999999.jpg", None),
])
def test_date_from_name(name, expected):
    assert library.date_from_name(name) == expected


def _local(d: datetime) -> datetime:
    return d.replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None)


def test_parse_icloud_date():
    assert library.parse_icloud_date("Thursday January 2,2020 3:47 PM GMT") == _local(datetime(2020, 1, 2, 15, 47))
    assert library.parse_icloud_date("Monday March 9,2020 12:05 AM GMT") == _local(datetime(2020, 3, 9, 0, 5))
    assert library.parse_icloud_date("January 2, 2020 3:47 PM") == datetime(2020, 1, 2, 15, 47)
    assert library.parse_icloud_date("2020-01-02T15:47:00") == datetime(2020, 1, 2, 15, 47)
    assert library.parse_icloud_date("") is None
    assert library.parse_icloud_date("not a date") is None


# ------------------------------------------------------------------ Google Takeout
def test_takeout_sidecars_albums_and_edits(tmp_path):
    gp = tmp_path / "Takeout" / "Google Photos"
    year = gp / "Photos from 2021"
    album = gp / "Lisbon trip"
    ts = int(datetime(2021, 1, 1, 12, 0).timestamp())
    for d in (year, album):
        jpeg(d / "IMG_1.jpg")
        sidecar(d / "IMG_1.jpg.supplemental-metadata.json", "IMG_1.jpg", ts,
                "https://photos.google.com/photo/AAA", 38.7, -9.14)
    jpeg(album / "IMG_1-edited.jpg")
    # The same file name twice in one folder: Takeout adds counters.
    jpeg(year / "IMG_2.jpg")
    jpeg(year / "IMG_2(1).jpg")
    sidecar(year / "IMG_2.jpg.supplemental-metadata.json", "IMG_2.jpg", ts, "https://photos.google.com/photo/B0")
    sidecar(year / "IMG_2.jpg.supplemental-metadata(1).json", "IMG_2.jpg", ts, "https://photos.google.com/photo/B1")
    # Takeout cuts long sidecar names short.
    jpeg(year / "a-very-long-camera-file-name-0001.jpg")
    sidecar(year / "a-very-long-camera-file-name-0001.jpg.suppl.json",
            "a-very-long-camera-file-name-0001.jpg", ts, "https://photos.google.com/photo/CCC")
    (year / "metadata.json").write_text(json.dumps({"title": "Photos from 2021"}), encoding="utf-8")

    res = library.scan(str(tmp_path))
    items = res["items"]
    urls = sorted(it["gp_url"] for it in items)
    assert urls == ["https://photos.google.com/photo/AAA", "https://photos.google.com/photo/B0",
                    "https://photos.google.com/photo/B1", "https://photos.google.com/photo/CCC"]
    one = next(it for it in items if it["gp_url"].endswith("AAA"))
    assert one["name"] == "IMG_1-edited.jpg"            # the album copy with the edit wins
    assert one["source"] == "google" and one["date_source"] == "google"
    assert one["taken"] == datetime(2021, 1, 1, 12, 0).isoformat(timespec="seconds")
    assert (one["lat"], one["lon"]) == (38.7, -9.14)
    assert json.loads(one["companions"]) == [str(album / "IMG_1.jpg")]
    assert res["sources"] == {"google": 4}


def test_takeout_photo_without_sidecar_is_still_google(tmp_path):
    jpeg(tmp_path / "Takeout" / "Google Photos" / "Photos from 2020" / "lonely.jpg", exif_date="2020:02:03 04:05:06")
    (it,) = library.scan(str(tmp_path))["items"]
    assert it["source"] == "google" and it["gp_url"] is None
    assert it["date_source"] == "exif" and it["taken"] == "2020-02-03T04:05:06"


# ------------------------------------------------------------------ iCloud
def test_icloud_download_dates_and_edits(tmp_path):
    d = tmp_path / "iCloud Photos Part 1 of 2" / "Photos"
    jpeg(d / "IMG_1234.JPG")
    jpeg(d / "IMG_E1234.JPG")
    jpeg(d / "IMG_5678.JPG")
    (d / "Photo Details.csv").write_text(
        "imgName,fileChecksum,favorite,hidden,deleted,originalCreationDate,viewCount,importDate\n"
        'IMG_1234.JPG,x,no,no,no,"Thursday January 2,2020 3:47 PM GMT",0,"Friday January 3,2020 1:00 PM GMT"\n'
        'IMG_5678.JPG,y,no,no,no,"Saturday July 4,2020 9:30 AM GMT",0,"Saturday July 4,2020 9:31 AM GMT"\n',
        encoding="utf-8")
    res = library.scan(str(tmp_path))
    items = by_name(res)
    assert set(items) == {"IMG_E1234.JPG", "IMG_5678.JPG"}
    edited = items["IMG_E1234.JPG"]
    assert edited["source"] == "icloud" and edited["date_source"] == "icloud"
    assert edited["taken"] == _local(datetime(2020, 1, 2, 15, 47)).isoformat(timespec="seconds")
    assert json.loads(edited["companions"]) == [str(d / "IMG_1234.JPG")]
    assert items["IMG_5678.JPG"]["taken"] == _local(datetime(2020, 7, 4, 9, 30)).isoformat(timespec="seconds")


def test_apple_edit_names_are_not_merged_in_takeout(tmp_path):
    d = tmp_path / "Takeout" / "Google Photos" / "Photos from 2020"
    ts = int(datetime(2020, 5, 5, 5, 5).timestamp())
    for n, url in (("IMG_1234.JPG", "https://photos.google.com/photo/one"),
                   ("IMG_E1234.JPG", "https://photos.google.com/photo/two")):
        jpeg(d / n)
        sidecar(d / f"{n}.supplemental-metadata.json", n, ts, url)
    assert len(library.scan(str(tmp_path))["items"]) == 2


# ------------------------------------------------------------------ phones, cameras, folders
def test_live_photo_clips_and_real_videos(tmp_path):
    d = tmp_path / "Phone" / "DCIM"
    jpeg(d / "IMG_0001.JPG", exif_date="2022:08:09 10:11:12")
    blob(d / "IMG_0001.MOV")
    blob(d / "VID_20200101_101010.mp4")
    res = library.scan(str(tmp_path))
    (photo,) = res["items"]
    assert photo["source"] == "local" and photo["date_source"] == "exif"
    assert json.loads(photo["companions"]) == [str(d / "IMG_0001.MOV")]
    assert res["live"] == 1
    (video,) = res["videos"]
    assert video["name"] == "VID_20200101_101010.mp4"
    assert video["date_source"] == "filename" and video["taken"] == "2020-01-01T10:10:10"


def test_raw_and_jpeg_pairs(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "raw_supported", lambda: False)
    d = tmp_path / "Camera"
    jpeg(d / "DSC_0001.JPG")
    blob(d / "DSC_0001.NEF")
    blob(d / "DSC_0002.NEF")           # a RAW with no JPEG: skipped without rawpy
    res = library.scan(str(tmp_path))
    (photo,) = res["items"]
    assert json.loads(photo["companions"]) == [str(d / "DSC_0001.NEF")]
    assert res["raw_paired"] == 1 and res["raw_skipped"] == 1


def test_file_date_is_the_last_resort(tmp_path):
    when = datetime(2018, 3, 4, 5, 6, 7)
    jpeg(tmp_path / "scan.jpg", mtime=when)
    (it,) = library.scan(str(tmp_path))["items"]
    assert it["date_source"] == "file date" and it["taken"] == when.isoformat(timespec="seconds")
    assert (it["year"], it["month"]) == (2018, 3)


def test_skips_mac_resource_forks_hidden_and_output_folders(tmp_path):
    jpeg(tmp_path / "keep.jpg")
    blob(tmp_path / "._keep.jpg", b"not an image")
    jpeg(tmp_path / ".hidden" / "x.jpg")
    jpeg(tmp_path / "$RECYCLE.BIN" / "y.jpg")
    jpeg(tmp_path / "Photo Curator" / "2020" / "copy.jpg")
    res = library.scan(str(tmp_path), skip=[str(tmp_path / "Photo Curator")])
    assert [it["name"] for it in res["items"]] == ["keep.jpg"]


def test_same_file_in_two_plain_folders_counts_once(tmp_path):
    a = jpeg(tmp_path / "A" / "IMG_9.jpg")
    (tmp_path / "B").mkdir()
    (tmp_path / "B" / "IMG_9.jpg").write_bytes(a.read_bytes())
    assert len(library.scan(str(tmp_path))["items"]) == 1


# ------------------------------------------------------------------ Mac Photos library
def test_photos_library_reads_only_originals(tmp_path):
    lib = tmp_path / "Photos Library.photoslibrary"
    jpeg(lib / "originals" / "A" / "ABCD-1234.jpeg", exif_date="2021:06:07 08:09:10")
    blob(lib / "originals" / "A" / "ABCD-1234_3.mov")
    jpeg(lib / "resources" / "derivatives" / "A" / "ABCD-1234_1_105_c.jpeg")
    blob(lib / "database" / "Photos.sqlite")
    res = library.scan(str(tmp_path))
    (photo,) = res["items"]
    assert photo["source"] == "apple" and photo["name"] == "ABCD-1234.jpeg"
    assert json.loads(photo["companions"]) == [str(lib / "originals" / "A" / "ABCD-1234_3.mov")]
    assert res["videos"] == [] and res["live"] == 1
    assert library.in_apple_library(photo["path"])


# ------------------------------------------------------------------ the right link for every photo
G = "https://photos.google.com/photo/"


def takeout(tmp_path, *photos, year=2020) -> Path:
    """A Takeout folder. photos: (file name, sidecar name or None, title, id). Each photo differs."""
    d = tmp_path / "Takeout" / "Google Photos" / f"Photos from {year}"
    ts = int(datetime(year, 5, 5, 5, 5).timestamp())
    for i, (name, js, title, pid) in enumerate(photos):
        if name:
            jpeg(d / name, exif_date=f"{year}:01:02 03:04:{i:02d}")
        if js:
            d.mkdir(parents=True, exist_ok=True)
            sidecar(d / js, title, ts, G + pid)
    return d


def links(tmp_path) -> dict:
    return {it["name"]: (it["gp_url"] or "").removeprefix(G) for it in library.scan(str(tmp_path))["items"]}


def test_numbered_names_keep_their_own_links(tmp_path):
    """Windows calls its screenshots "Screenshot (12).png": every one is a different photo."""
    names = [f"Screenshot ({i}).jpg" for i in (1, 2, 12)]
    takeout(tmp_path, *[(n, f"{n}.supplemental-metadata.json", n, f"id{i}") for i, n in enumerate(names)])
    assert links(tmp_path) == {n: f"id{i}" for i, n in enumerate(names)}


def test_a_photo_never_borrows_another_photos_link(tmp_path):
    takeout(tmp_path,
            ("IMG_1234.jpg", "IMG_1234.jpg.json", "IMG_1234.jpg", "original"),
            ("IMG_1234(1).jpg", None, None, None),                 # its sidecar is in a zip not unzipped here
            ("IMG_1234_COLLAGE.jpg", None, None, None),
            ("IMG-1234.jpg", None, None, None))
    assert links(tmp_path) == {"IMG_1234.jpg": "original", "IMG_1234(1).jpg": "",
                               "IMG_1234_COLLAGE.jpg": "", "IMG-1234.jpg": ""}


def test_names_in_any_script_stay_different(tmp_path):
    names = ["東京.jpg", "大阪.jpg", "Αθήνα.jpg", "Été 1.jpg"]
    takeout(tmp_path, *[(n, f"{n}.supplemental-metadata.json", n, f"id{i}") for i, n in enumerate(names)])
    assert links(tmp_path) == {n: f"id{i}" for i, n in enumerate(names)}


def test_names_takeout_changed_or_shortened_still_match(tmp_path):
    full = "PXL_20240131_235959123.PORTRAIT-01.COVER~2_edited_in_app.jpg"
    short = full[:47] + ".jpg"
    takeout(tmp_path,
            ("Tom _ Jerry.jpg", "Tom _ Jerry.jpg.json", "Tom & Jerry.jpg", "amp"),
            ("a_b.jpg", "a_b-x.json", "a&b.jpg", "title"),         # only the title says which photo
            (short, full[:46] + ".json", full, "long"))
    assert links(tmp_path) == {"Tom _ Jerry.jpg": "amp", "a_b.jpg": "title", short: "long"}


def test_edited_copies(tmp_path):
    d = takeout(tmp_path,
                ("IMG_1.jpg", "IMG_1.jpg.json", "IMG_1.jpg", "one"),
                ("IMG_1(1).jpg", "IMG_1.jpg(1).json", "IMG_1.jpg", "two"),
                ("IMG_1-edited(1).jpg", None, None, None),           # Google's edit of the second one
                ("beach.jpg", "beach.jpg.json", "beach.jpg", "beach"),
                ("beach-edited.jpg", "beach-edited.jpg.json", "beach-edited.jpg", "its own photo"),
                ("IMG_9-edited.jpg", None, None, None))
    blob(d / "IMG_9.HEIC", b"heic")                                 # an edit saved as another file type
    sidecar(d / "IMG_9.HEIC.json", "IMG_9.HEIC", 1588655100, G + "nine")
    assert links(tmp_path) == {"IMG_1.jpg": "one", "IMG_1-edited(1).jpg": "two", "beach.jpg": "beach",
                               "beach-edited.jpg": "its own photo", "IMG_9-edited.jpg": "nine"}


def test_only_google_photos_links_are_used(tmp_path):
    d = takeout(tmp_path, ("a.jpg", None, None, None))
    sidecar(d / "a.jpg.json", "a.jpg", 1588655100, "file:///C:/bad.exe?https://photos.google.com/")
    (it,) = library.scan(str(tmp_path))["items"]
    assert it["gp_url"] is None and it["source"] == "google"


def test_dates_before_1970(tmp_path):
    d = takeout(tmp_path, ("scan.jpg", None, None, None))
    sidecar(d / "scan.jpg.json", "scan.jpg", -473000000, G + "old")     # early 1955
    (it,) = library.scan(str(tmp_path))["items"]
    assert it["year"] == 1955 and it["date_source"] == "google"


# ------------------------------------------------------------------ clips, RAW files, equal names
def test_a_long_video_with_a_photos_name_is_its_own_video(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "LIVE_CLIP_MAX_BYTES", 1000)
    jpeg(tmp_path / "IMG_0001.JPG")
    blob(tmp_path / "IMG_0001.MOV", b"\0" * 5000)
    res = library.scan(str(tmp_path))
    assert res["items"][0]["companions"] is None
    assert [v["name"] for v in res["videos"]] == ["IMG_0001.MOV"]


def test_pixel_motion_photo_clips(tmp_path):
    jpeg(tmp_path / "PXL_20240131_235959123.MP.jpg")
    blob(tmp_path / "PXL_20240131_235959123.MP")
    res = library.scan(str(tmp_path))
    assert res["live"] == 1 and res["videos"] == []
    assert json.loads(res["items"][0]["companions"]) == [str(tmp_path / "PXL_20240131_235959123.MP")]


def test_same_name_and_size_but_a_different_photo(tmp_path, monkeypatch):
    """Uncompressed RAW files are all the same size, and cameras start again at DSC_0001."""
    monkeypatch.setattr(library, "raw_supported", lambda: True)
    blob(tmp_path / "card 1" / "DSC_0001.ARW", b"\1" * 200_000)
    blob(tmp_path / "card 2" / "DSC_0001.ARW", b"\2" * 200_000)
    blob(tmp_path / "copy of card 2" / "DSC_0001.ARW", b"\2" * 200_000)
    assert len(library.scan(str(tmp_path))["items"]) == 2
