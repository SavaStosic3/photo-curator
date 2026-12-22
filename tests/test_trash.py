"""Moving confirmed photos to the Recycle Bin / Trash: only what you confirmed, only inside the
photos folder, never Google Photos items or files inside a Mac Photos library."""
import csv
import json
from pathlib import Path

import pytest

from photocurator import config, db, trash


class Job:
    def __init__(self):
        self.lines = []

    def set(self, **kw):
        pass

    def log(self, msg):
        self.lines.append(msg)

    def cancelled(self):
        return False


def add_photo(key, path, *, source="local", decision="delete", ok=1, companions=None, gp_url=None):
    c = db.conn()
    c.execute(
        "INSERT INTO photos(key, kh, path, original_path, name, ext, taken, year, month, seen, "
        "user_decision, delete_ok, done, source, companions, gp_url) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,0,?,?,?)",
        (key, db.key_hash(key), str(path), str(path), Path(path).name, Path(path).suffix.lower(),
         "2020-03-04T05:06:07", 2020, 3, db.current_token(), decision, ok, source,
         json.dumps([str(p) for p in companions]) if companions else None, gp_url))
    c.commit()


def touch(p: Path) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x")
    return p


def test_moves_only_confirmed_files_inside_the_photos_folder(tmp_path, monkeypatch):
    root = tmp_path / "photos"
    bin_ = tmp_path / "fake trash"
    bin_.mkdir()
    moved = []

    def fake_send(p):
        moved.append(Path(p).name)
        Path(p).rename(bin_ / Path(p).name)

    monkeypatch.setattr(trash, "_send2trash", lambda: fake_send)
    db.set_meta("scan_token", "t1")
    db.set_meta("scan_root", str(root))

    a = touch(root / "IMG_1.JPG")
    clip = touch(root / "IMG_1.MOV")
    add_photo("a", a, companions=[clip])                                  # moves, with its clip
    add_photo("b", touch(root / "IMG_2.JPG"), ok=0)                       # not confirmed
    add_photo("c", touch(root / "IMG_3.JPG"), decision="print")           # a keeper
    add_photo("d", touch(root / "IMG_4.JPG"), source="google",
              gp_url="https://photos.google.com/photo/x")                 # the helper's job
    add_photo("e", touch(root / "Photos Library.photoslibrary" / "originals" / "0" / "X.jpeg"),
              source="apple")                                             # the Photos app's job
    add_photo("f", touch(tmp_path / "elsewhere" / "IMG_6.JPG"))          # outside the photos folder
    add_photo("g", root / "IMG_7.JPG")                                    # already gone

    s = dict(config.DEFAULT_SETTINGS, output_dir=str(tmp_path / "out"))
    res = trash.move_confirmed(2020, None, s, Job())

    assert sorted(moved) == ["IMG_1.JPG", "IMG_1.MOV"]
    assert res["moved"] == 1 and res["months"] == [3]
    assert "already gone" in res["message"] and "couldn't be moved" in res["message"]
    done = {r["key"]: (r["done"], r["trash_result"])
            for r in db.conn().execute("SELECT key, done, trash_result FROM photos")}
    assert done["a"] == (1, f"moved to {config.TRASH_NAME}")
    assert done["g"] == (1, "already gone")
    assert all(done[k][0] == 0 for k in "bcdef")
    assert (root / "IMG_2.JPG").exists() and (tmp_path / "elsewhere" / "IMG_6.JPG").exists()

    (log,) = (tmp_path / "out" / "2020").glob(f"* Moved to {config.TRASH_NAME} log.csv")
    with open(log, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    assert {r["File"]: r["Result"].split(":")[0] for r in rows} == {
        "IMG_1.JPG": f"moved to {config.TRASH_NAME}", "IMG_6.JPG": "Skipped", "IMG_7.JPG": "already gone"}


def test_source_picks_folder_files_or_icloud_files(tmp_path, monkeypatch):
    root = tmp_path / "photos"
    moved = []
    monkeypatch.setattr(trash, "_send2trash", lambda: lambda p: moved.append(Path(p).name))
    db.set_meta("scan_token", "t1")
    db.set_meta("scan_root", str(root))
    add_photo("phone", touch(root / "Phone" / "IMG_1.JPG"))
    add_photo("old", touch(root / "Phone" / "IMG_2.JPG"), source=None)    # scanned before sources
    add_photo("icl", touch(root / "iCloud Photos" / "IMG_3.HEIC"), source="icloud")

    assert sorted(r["key"] for r in trash.ready_rows(2020, None, "local")) == ["old", "phone"]
    assert [r["key"] for r in trash.ready_rows(2020, None, "icloud")] == ["icl"]
    assert len(trash.ready_rows(2020)) == 3

    s = dict(config.DEFAULT_SETTINGS, output_dir=str(tmp_path / "out"))
    res = trash.move_confirmed(2020, 3, s, Job(), "icloud")
    assert moved == ["IMG_3.HEIC"] and res["moved"] == 1


def _setup(tmp_path, monkeypatch) -> tuple[Path, list, dict]:
    root = tmp_path / "photos"
    root.mkdir()
    moved = []
    monkeypatch.setattr(trash, "_send2trash", lambda: lambda p: (moved.append(Path(p).name), Path(p).unlink()))
    db.set_meta("scan_token", "t1")
    db.set_meta("scan_root", str(root))
    return root, moved, dict(config.DEFAULT_SETTINGS, output_dir=str(tmp_path / "out"))


def test_a_file_that_changed_since_the_scan_stays(tmp_path, monkeypatch):
    root, moved, s = _setup(tmp_path, monkeypatch)
    add_photo("a", touch(root / "IMG_1.JPG"))
    db.update("a", size=1)
    add_photo("b", touch(root / "IMG_2.JPG"))
    db.update("b", size=999)                       # another photo took this name after the scan
    job = Job()
    trash.move_confirmed(2020, None, s, job)
    assert moved == ["IMG_1.JPG"]
    assert (root / "IMG_2.JPG").exists() and "changed since" in job.lines[0]


def test_files_shared_with_a_photo_you_keep_stay(tmp_path, monkeypatch):
    root, moved, s = _setup(tmp_path, monkeypatch)
    clip = touch(root / "IMG_1.MOV")
    add_photo("a", touch(root / "IMG_1.HEIC"), companions=[clip])
    add_photo("b", touch(root / "IMG_1.JPG"), companions=[clip], decision=None, ok=0)
    trash.move_confirmed(2020, None, s, Job())
    assert moved == ["IMG_1.HEIC"] and clip.exists()


@pytest.mark.parametrize("bin_, message", [(("it's on a network drive", None), "Nothing was moved"),
                                           ((None, 0), "couldn't be moved")])
def test_nothing_is_deleted_for_good(tmp_path, monkeypatch, bin_, message):
    """Windows deletes without the Recycle Bin on some drives, and files too big for it."""
    root, moved, s = _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(trash, "_recycle_bin", lambda path: bin_)
    add_photo("a", touch(root / "IMG_1.JPG"))
    try:
        said = trash.move_confirmed(2020, None, s, Job())["message"]
    except RuntimeError as e:
        said = str(e)
    assert message in said
    assert moved == [] and (root / "IMG_1.JPG").exists()
    assert db.conn().execute("SELECT done FROM photos").fetchone()["done"] == 0


def test_this_computers_recycle_bin_can_be_read(tmp_path):
    why, largest = trash._recycle_bin(str(tmp_path))
    assert why is None or isinstance(why, str)
    assert largest is None or largest > 0
