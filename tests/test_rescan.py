"""Scanning the same photos again: decisions, places and the counts stay right."""
from photocurator import db, pipeline


def item(key="a", size=10, **kw):
    return dict(key=key, path=f"/x/{key}.jpg", original_path=f"/x/{key}.jpg", name=f"{key}.jpg", ext=".jpg", size=size,
                mtime=1.0, taken="2020-03-04T05:06:07", year=2020, month=3, date_source="exif", source="local") | kw


def scan(token, *items, same_folder=True):
    db.upsert_scan(list(items), token, same_folder)
    db.set_meta("scan_token", token)


def row(key="a"):
    return db.conn().execute("SELECT * FROM photos WHERE key=?", (key,)).fetchone()


def test_analysis_place_and_decision_are_kept():
    scan("t1", item())
    db.update("a", analyzed=1, lat=45.0, lon=7.0, user_decision="print")
    scan("t2", item())
    r = row()
    assert (r["analyzed"], r["lat"], r["user_decision"], r["seen"]) == (1, 45.0, "print", "t2")


def test_a_changed_file_is_looked_at_again():
    scan("t1", item())
    db.update("a", analyzed=1, lat=45.0, lon=7.0)
    scan("t2", item(size=11))
    assert row()["analyzed"] == 0 and row()["lat"] is None


def test_deleted_photos_stay_in_the_counts_only_for_the_same_folder():
    scan("t1", item(), item("b"))
    db.update("a", done=1, trash_result="moved")
    scan("t2", item("b"))
    assert db.year_counts()[0]["count"] == 2
    scan("t3", item("c"), same_folder=False)
    assert db.year_counts()[0]["count"] == 1


def test_a_photo_you_put_back_must_be_confirmed_again():
    scan("t1", item())
    db.update("a", done=1, delete_ok=1, user_decision="delete", trash_result="moved")
    scan("t2", item())
    r = row()
    assert (r["done"], r["delete_ok"], r["trash_result"]) == (0, 0, None)


def test_photos_that_could_not_be_read_are_tried_again():
    scan("t1", item(), item("b"), item("c"))
    db.update("a", analyzed=1)
    db.update("b", analyzed=1, error="OSError")
    assert {r["key"] for r in db.rows_to_analyze(2020, 3)} == {"b", "c"}


def test_a_missing_or_empty_folder_is_explained_and_changes_nothing(tmp_path):
    before = db.current_token()
    for folder, words in ((tmp_path / "gone", "can't be found"), (tmp_path, "No photos or videos were found")):
        job = pipeline.Job()
        assert job.start("Scanning library", pipeline.do_scan, {"library_dir": str(folder), "output_dir": ""})
        job.thread.join(20)
        p = job.snapshot()
        assert p["state"] == "error" and words in p["error"] and str(folder) in p["error"]
        assert "RuntimeError" not in p["message"]
    assert db.current_token() == before
