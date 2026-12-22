"""Videos: listed per year so you can delete them by hand. Nothing here suggests a deletion.

The scan finds them (library.py, Live Photo clips left out). probe_year() reads each video's
length and size and saves a still frame as its thumbnail. You mark videos to delete on the
Videos page and confirm the list. Then, exactly as for photos, the delete helper moves Google
Photos videos to Google's Trash, and videos from folders go to the Recycle Bin / Trash
(trash.py), each only when you start it.
"""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from . import config, db, imaging

SCAN_FIELDS = ["path", "name", "ext", "size", "mtime", "taken", "year", "month",
               "date_source", "gp_url", "lat", "lon", "source"]


def upsert(items: list[dict], token: str, same_folder: bool = False) -> None:
    """Insert or refresh scanned videos. Length and still frame are kept when the file is unchanged.
    same_folder: see db.upsert_scan."""
    c = db.conn()
    old_token = db.current_token()
    existing = {r["key"]: r for r in c.execute("SELECT key, size, done, trash_result FROM videos")}
    new, upd, back = [], [], []
    for it in items:
        vals = [it.get(f) for f in SCAN_FIELDS]
        old = existing.get(it["key"])
        if old is None:
            new.append([it["key"], db.key_hash(it["key"])] + vals + [token])
            continue
        upd.append(vals + [token, 1 if old["size"] != it.get("size") else 0, it["key"]])
        if db.put_back(old, it):
            back.append((it["key"],))
    cols = ["key", "kh"] + SCAN_FIELDS + ["seen"]
    c.executemany(f"INSERT INTO videos({','.join(cols)}) VALUES({','.join('?' * len(cols))})", new)
    sets = ",".join(f"{f}=?" for f in SCAN_FIELDS)
    c.executemany(f"UPDATE videos SET {sets}, seen=?, probed=CASE WHEN ?=1 THEN 0 ELSE probed END "
                  "WHERE key=?", upd)
    c.executemany(f"UPDATE videos SET {db.PUT_BACK_SQL} WHERE key=?", back)
    if same_folder:
        c.execute("UPDATE videos SET seen=? WHERE seen=? AND done=1", (token, old_token))
    c.commit()


def any_scanned() -> bool:
    """True once a scan has looked for videos (older versions only counted them)."""
    return db.get_meta("videos_scanned") == db.current_token()


def _probe_one(row) -> tuple[str, dict]:
    import cv2
    from PIL import Image
    fields = {"probed": 1, "error": None}
    cap = cv2.VideoCapture(row["path"])
    try:
        if not cap.isOpened():
            fields["error"] = "couldn't open the video"
            return row["key"], fields
        fps = cap.get(cv2.CAP_PROP_FPS) or 0
        n = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0
        dur = n / fps if fps > 0 and n > 0 else None
        fields.update(duration=round(dur, 2) if dur else None,
                      width=int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0) or None,
                      height=int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0) or None)
        # A frame a little way in: the very first one is often black or blurred.
        cap.set(cv2.CAP_PROP_POS_MSEC, min(1000.0, (dur or 0) * 300.0))
        ok, frame = cap.read()
        if not ok:
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ok, frame = cap.read()
        if ok and frame is not None:
            h, w = frame.shape[:2]
            fields["width"], fields["height"] = w, h     # as shown (rotation applied)
            imaging.save_thumb(Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)), row["kh"])
        else:
            fields["error"] = "couldn't read a frame"
    except Exception as e:  # noqa: BLE001
        fields["error"] = f"{e.__class__.__name__}: {e}"[:300]
    finally:
        cap.release()
    return row["key"], fields


def _add_places(year: int) -> None:
    try:
        import reverse_geocoder as rg
    except Exception:
        return
    rows = db.conn().execute("SELECT key, lat, lon FROM videos WHERE seen=? AND year=? AND lat IS NOT NULL "
                             "AND place IS NULL", (db.current_token(), year)).fetchall()
    if not rows:
        return
    try:
        res = rg.search([(r["lat"], r["lon"]) for r in rows], mode=1, verbose=False)
    except TypeError:
        res = rg.search([(r["lat"], r["lon"]) for r in rows], mode=1)
    except Exception:
        return
    c = db.conn()
    c.executemany("UPDATE videos SET place=? WHERE key=?",
                  [(", ".join(x for x in (g.get("name"), g.get("cc")) if x), r["key"]) for r, g in zip(rows, res)])
    c.commit()


def probe_year(job, year: int) -> int:
    """Length, size and a still frame for each of the year's videos not read yet."""
    rows = db.conn().execute("SELECT key, kh, path, name FROM videos WHERE seen=? AND year=? AND probed=0 "
                             "ORDER BY taken", (db.current_token(), year)).fetchall()
    if not rows:
        _add_places(year)
        return 0
    job.set(task=f"Reading {year} videos", total=len(rows), done=0, eta_s=None)
    job.log(f"{year}: reading {config.plural(len(rows), 'video')} (length and a still frame each).")
    t0, done = time.time(), 0
    c = db.conn()
    with ThreadPoolExecutor(max_workers=4) as ex:
        for key, fields in ex.map(_probe_one, rows):
            sets = ",".join(f"{k}=?" for k in fields)
            c.execute(f"UPDATE videos SET {sets} WHERE key=?", list(fields.values()) + [key])
            c.commit()      # at once: an open write would make your clicks in the app wait
            done += 1
            if done % 10 == 0 or done == len(rows):
                rate = done / max(0.001, time.time() - t0)
                job.set(done=done, eta_s=int((len(rows) - done) / rate) if rate else None,
                        message=f"Videos: {done} of {len(rows)}")
            if job.cancelled():
                break
    _add_places(year)
    return done


def year_rows(year: int) -> list:
    return db.conn().execute("SELECT * FROM videos WHERE seen=? AND year=? ORDER BY taken, name",
                             (db.current_token(), year)).fetchall()


def by_kh(kh: str):
    return db.conn().execute("SELECT * FROM videos WHERE kh=?", (kh,)).fetchone()


def summary(year: int) -> dict:
    r = db.conn().execute(
        "SELECT COUNT(*) n, SUM(size) b, SUM(probed=0) unread, "
        "SUM(user_decision='delete' AND done=0) marked, SUM(CASE WHEN user_decision='delete' AND done=0 THEN size END) mb, "
        "SUM(user_decision='delete' AND done=0 AND delete_ok=1) ok, "
        "SUM(user_decision='delete' AND done=0 AND delete_ok=0) nok, "
        f"SUM(user_decision='delete' AND done=0 AND delete_ok=1 AND {db.GOOGLE_NOLINK_SQL}) nolink, "
        "SUM(user_decision='delete' AND done=0 AND delete_ok=1 AND gp_url IS NOT NULL) gp_ready, "
        f"SUM(user_decision='delete' AND done=0 AND delete_ok=1 AND {db.FILES_SQL}) files_ready, "
        "SUM(user_decision='delete' AND done=0 AND delete_ok=1 AND source='apple') apple_ready, "
        "SUM(user_decision='delete' AND done=0 AND delete_ok=1 AND source='icloud') icloud_ready, "
        "SUM(done=1) dd, SUM(CASE WHEN done=1 THEN size END) db "
        "FROM videos WHERE seen=? AND year=?", (db.current_token(), year)).fetchone()
    return {"count": r["n"] or 0, "bytes": r["b"] or 0, "unread": r["unread"] or 0,
            "marked": r["marked"] or 0, "marked_bytes": r["mb"] or 0,
            "confirmed": r["ok"] or 0, "unconfirmed": r["nok"] or 0, "nolink": r["nolink"] or 0,
            "gp_ready": r["gp_ready"] or 0, "files_ready": r["files_ready"] or 0,
            "apple_ready": r["apple_ready"] or 0, "icloud_ready": r["icloud_ready"] or 0,
            "deleted": r["dd"] or 0, "deleted_bytes": r["db"] or 0, "scanned": any_scanned()}


def decide(key: str, delete: bool) -> None:
    """Mark or unmark a video for deletion. Any change takes it off the confirmed list."""
    db.conn().execute("UPDATE videos SET user_decision=?, delete_ok=0 WHERE key=?",
                      ("delete" if delete else None, key))
    db.conn().commit()


def confirm(year: int, on: bool) -> int:
    c = db.conn()
    if on:
        n = c.execute("UPDATE videos SET delete_ok=1, confirmed_at=? WHERE seen=? AND year=? "
                      "AND user_decision='delete' AND done=0 AND delete_ok=0",
                      (datetime.now().isoformat(timespec="seconds"), db.current_token(), year)).rowcount
    else:
        n = c.execute("UPDATE videos SET delete_ok=0 WHERE seen=? AND year=? AND done=0 AND delete_ok=1",
                      (db.current_token(), year)).rowcount
    c.commit()
    return n


def set_done(key: str, done: bool) -> None:
    db.conn().execute("UPDATE videos SET done=?, trash_result=NULL WHERE key=?", (1 if done else 0, key))
    db.conn().commit()


def nice_size(b: int | None) -> str:
    b = b or 0
    if b >= 1e9:
        return f"{b / 1e9:.1f} GB"
    if b >= 1e6:
        return f"{b / 1e6:.0f} MB"
    return f"{b / 1e3:.0f} KB"


def item(r) -> dict:
    try:
        when = datetime.fromisoformat(r["taken"]).strftime("%a %d %b, %H:%M").replace(" 0", " ")
    except (TypeError, ValueError):
        when = r["taken"] or ""
    return {"kh": r["kh"], "kind": "video", "name": r["name"], "when": when, "place": r["place"],
            "month": r["month"], "size": r["size"] or 0, "size_txt": nice_size(r["size"]),
            "duration": r["duration"], "width": r["width"], "height": r["height"],
            "marked": r["user_decision"] == "delete", "confirmed": bool(r["delete_ok"]),
            "done": bool(r["done"]), "trash_result": r["trash_result"], "gp": bool(r["gp_url"]),
            "source": db.source_of(r),
            "error": r["error"], "probed": bool(r["probed"]), "ext": r["ext"]}
