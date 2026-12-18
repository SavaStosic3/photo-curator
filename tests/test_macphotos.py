"""Mac Photos library: confirmed photos are gathered in an album with AppleScript, never moved out
of the library. osascript is faked here, so these run on any computer."""
import os
import subprocess

import pytest

from photocurator import config, db, macphotos

LIB = "/Users/me/Pictures/Photos Library.photoslibrary"
U1 = "8F2C0000-1A2B-4C5D-9E8F-0123456789AB"
U2 = "11111111-2222-3333-4444-555555555555"
U3 = "AAAAAAAA-BBBB-CCCC-DDDD-EEEEEEEEEEEE"


def add(key, path, *, source="apple", ok=1, table="photos", month=3):
    db.conn().execute(
        f"INSERT INTO {table}(key, kh, path, name, ext, taken, year, month, seen, user_decision, "
        "delete_ok, done, source) VALUES(?,?,?,?,?,?,?,?,?,?,?,0,?)",
        (key, db.key_hash(key), path, os.path.basename(path), os.path.splitext(path)[1].lower(),
         f"2020-{month:02d}-04T05:06:07", 2020, month, db.current_token(), "delete", ok, source))
    db.conn().commit()


@pytest.fixture
def on_a_mac(monkeypatch):
    """Pretend to be on a Mac and record the osascript calls. Photos "finds" every id except
    those in calls.missing."""
    calls = []
    calls_missing: set = set()

    def fake_run(args, **kw):
        calls.append(list(args))
        ids = args[4:]
        found = [i for i in ids if i not in calls_missing]
        missing = [i for i in ids if i in calls_missing]
        return subprocess.CompletedProcess(args, 0, stdout=f"{len(found)};{','.join(missing)}\n", stderr="")

    monkeypatch.setattr(config, "IS_MAC", True)
    monkeypatch.setattr(macphotos.subprocess, "run", fake_run)
    db.set_meta("scan_token", "t1")
    fake_run.calls, fake_run.missing = calls, calls_missing
    return fake_run


def test_photo_id_comes_from_the_original_file_name():
    assert macphotos.photo_id(f"{LIB}/originals/8/{U1}.jpeg") == U1
    assert macphotos.photo_id(f"{LIB}/originals/8/{U1.lower()}.heic") == U1
    assert macphotos.photo_id(f"{LIB}/Masters/2019/01/02/20190102-120000/IMG_1234.JPG") is None


def test_the_album_step_needs_a_mac(monkeypatch):
    monkeypatch.setattr(config, "IS_MAC", False)
    with pytest.raises(RuntimeError, match="Mac"):
        macphotos.make_album(2020)


def test_album_gets_only_confirmed_items_from_the_library(on_a_mac):
    add("a", f"{LIB}/originals/8/{U1}.jpeg")
    add("b", f"{LIB}/originals/1/{U2}.heic", ok=0)                  # not confirmed
    add("c", f"{LIB}/Masters/2019/01/02/x/IMG_9.JPG")               # older library: no id
    add("d", "/Users/me/Phone/IMG_1.JPG", source="local")           # a file: the Recycle Bin's job
    add("v", f"{LIB}/originals/A/{U3}.mov", table="videos")        # a confirmed video
    on_a_mac.missing.add(f"{U3}/L0/001")                            # Photos can't find it

    res = macphotos.make_album(2020)

    (args,) = on_a_mac.calls
    assert args[0] == "osascript" and args[2] == macphotos.ALBUM and args[3] == "new"
    assert args[4:] == [f"{U1}/L0/001", f"{U3}/L0/001"]
    assert not os.path.exists(args[1])                              # the script file is cleaned up
    assert res["added"] == 1 and res["missing"] == [f"{U3}.mov"] and res["no_id"] == ["IMG_9.JPG"]
    assert "1 item was not found" in res["message"] and "older library" in res["message"]


def test_a_big_list_goes_in_chunks_into_one_fresh_album(on_a_mac):
    for i in range(450):
        add(f"k{i}", f"{LIB}/originals/0/{i:08X}-0000-0000-0000-000000000000.jpeg")
    res = macphotos.make_album(2020)
    assert [c[3] for c in on_a_mac.calls] == ["new", "add"]       # emptied once, then added to
    assert res["added"] == 450 and res["message"].startswith("Put 450 photos")


def test_photos_refusing_control_gives_a_clear_message(monkeypatch, on_a_mac):
    add("a", f"{LIB}/originals/8/{U1}.jpeg")
    monkeypatch.setattr(macphotos.subprocess, "run", lambda args, **kw: subprocess.CompletedProcess(
        args, 1, stdout="", stderr="execution error: Not authorized to send Apple events to Photos. (-1743)"))
    with pytest.raises(RuntimeError, match="Automation"):
        macphotos.make_album(2020)


def test_mark_deleted_ticks_only_confirmed_library_items(on_a_mac):
    add("a", f"{LIB}/originals/8/{U1}.jpeg", month=3)
    add("b", f"{LIB}/originals/1/{U2}.heic", ok=0, month=4)          # not confirmed
    add("d", "/Users/me/Phone/IMG_1.JPG", source="local")
    add("v", f"{LIB}/originals/A/{U3}.mov", table="videos")

    assert macphotos.mark_deleted(2020, 3)["marked"] == 1             # March only
    res = macphotos.mark_deleted(2020)
    assert res["marked"] == 1 and res["message"] == "Marked 1 video as deleted in Photos."

    done = {r["key"]: (r["done"], r["trash_result"]) for r in db.conn().execute(
        "SELECT key, done, trash_result FROM photos UNION ALL SELECT key, done, trash_result FROM videos")}
    assert done == {"a": (1, "deleted in Photos"), "b": (0, None), "d": (0, None), "v": (1, "deleted in Photos")}
    assert on_a_mac.calls == []                                       # Photos itself isn't touched
