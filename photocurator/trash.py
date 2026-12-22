"""Moves confirmed photos and videos that are plain files to the Recycle Bin (Windows) or Trash (Mac).

This is the delete step for photos from folders on this computer, including iCloud downloads.
Google Photos items go through the delete helper (helper.py) instead, and photos inside a Mac
Photos library are deleted in the Photos app: moving files out of a library would damage it.

Safety:
  * only photos on a Delete list you confirmed, and only when you press the button
  * only files inside the photos folder that was scanned
  * to the Recycle Bin / Trash, never deleted outright, so everything can be put back. Windows has no
    Recycle Bin on USB sticks, memory cards and network drives: nothing is moved from there
  * only the file that was looked at: if another photo has taken its place since, it stays
  * a photo's other files go with it: its unedited original, Live Photo clip and RAW file, unless
    a photo you keep uses the same file
  * every move is written to "<date> Moved to <Recycle Bin|Trash> log.csv" in the year folder
"""
from __future__ import annotations

import csv
import json
import os
from datetime import datetime

from . import config, db, library, outputs

FILES_SQL = db.FILES_SQL   # photos and videos from a folder or an iCloud download


def _source_sql(source: str | None) -> str:
    """source: "icloud" for iCloud photos only, "local" for everything else, None for both."""
    if source == "icloud":
        return f"{FILES_SQL} AND source='icloud'"
    if source == "local":
        return f"{FILES_SQL} AND COALESCE(source,'')<>'icloud'"
    return FILES_SQL


def ready_rows(year: int, scope=None, source: str | None = None) -> list:
    """Confirmed photos (and videos) whose files can go to the Trash.
    scope: a month number, "videos", or None for the whole year. source: see _source_sql."""
    where = _source_sql(source)
    rows: list = []
    if scope != "videos":
        sql = (f"SELECT *, 'photo' AS kind FROM photos WHERE seen=? AND year=? AND {db.FINAL_SQL}='delete' "
               f"AND delete_ok=1 AND done=0 AND {where}")
        args: list = [db.current_token(), year]
        if scope:
            sql += " AND month=?"
            args.append(int(scope))
        rows += db.conn().execute(sql + " ORDER BY month, taken", args).fetchall()
    if scope in (None, "videos"):
        rows += db.conn().execute(
            f"SELECT *, 'video' AS kind FROM videos WHERE seen=? AND year=? AND user_decision='delete' "
            f"AND delete_ok=1 AND done=0 AND {where} ORDER BY taken",
            (db.current_token(), year)).fetchall()
    return [r for r in rows if not library.in_apple_library(r["path"])]


def _files_of(r) -> list[str]:
    """The photo's own file first, then the files that belong to it."""
    out = [r["path"]]
    try:
        extra = json.loads(r["companions"] or "[]")
    except (ValueError, TypeError):
        extra = []
    if r["kind"] == "photo" and r["original_path"]:
        extra.append(r["original_path"])
    for p in extra:
        if p and p not in out:
            out.append(p)
    return out


def _send2trash():
    try:
        from send2trash import send2trash
    except ImportError as e:
        raise RuntimeError("Moving files to the Trash needs the send2trash package. "
                           "Run the setup script again.") from e
    return send2trash


def _recycle_bin(path: str) -> tuple[str | None, int | None]:
    """(why Windows would delete files on this drive for good or None, the largest file that fits in bytes).
    Windows does that without asking. macOS and Linux report an error instead."""
    if not config.IS_WIN:
        return None, None
    import ctypes
    from ctypes import wintypes
    k = ctypes.windll.kernel32
    mount = ctypes.create_unicode_buffer(1024)
    if not k.GetVolumePathNameW(ctypes.c_wchar_p(os.path.abspath(path)), mount, wintypes.DWORD(1024)):
        return None, None
    kind = k.GetDriveTypeW(mount)
    if kind == 4:
        return "it's on a network drive", None
    if kind == 2:
        return "it's on a USB stick or memory card", None
    # Each drive's Recycle Bin can be made smaller or turned off (Recycle Bin > Properties).
    vol = ctypes.create_unicode_buffer(64)
    if not k.GetVolumeNameForVolumeMountPointW(mount, vol, wintypes.DWORD(64)):
        return None, None
    import winreg
    guid = vol.value[vol.value.find("{"):vol.value.find("}") + 1]
    largest = None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion"
                            rf"\Explorer\BitBucket\Volume\{guid}") as key:
            if winreg.QueryValueEx(key, "NukeOnDelete")[0] == 1:
                return f"the Recycle Bin is turned off for drive {mount.value.rstrip(chr(92))}", None
            largest = int(winreg.QueryValueEx(key, "MaxCapacity")[0]) * 1024 * 1024
    except (OSError, TypeError, ValueError):
        pass
    return None, largest


def _files_to_keep() -> set[str]:
    """Every file that belongs to a photo or video you are not deleting."""
    out: set[str] = set()
    tok = db.current_token()
    for sql in (f"SELECT path, original_path, companions FROM photos WHERE seen=? AND done=0 "
                f"AND NOT (COALESCE({db.FINAL_SQL}, '')='delete' AND delete_ok=1)",
                "SELECT path, NULL AS original_path, companions FROM videos WHERE seen=? AND done=0 "
                "AND NOT (COALESCE(user_decision, '')='delete' AND delete_ok=1)"):
        for r in db.conn().execute(sql, (tok,)):
            files = [r["path"], r["original_path"]]
            if r["companions"]:
                try:
                    files += json.loads(r["companions"])
                except ValueError:
                    pass
            out.update(library._norm_path(p) for p in files if p)
    return out


def move_confirmed(year: int, scope, s: dict, job, source: str | None = None) -> dict:
    send = _send2trash()
    root = db.get_meta("scan_root") or s.get("library_dir") or ""
    if not root or not os.path.isdir(root):
        raise RuntimeError("The photos folder isn't available. Is the drive connected?")
    rows = ready_rows(year, scope, source)
    if not rows:
        return {"moved": 0, "months": [], "message": "Nothing confirmed is waiting to be moved."}
    bins = {d: _recycle_bin(d) for d in {os.path.dirname(r["path"]) for r in rows} | {root}}
    why = next((w for w, _ in bins.values() if w), None)
    if why:
        raise RuntimeError(f"Nothing was moved. Windows can't recycle files from {root}: {why}, so they would "
                           "be deleted for good. Copy the photos to this computer and scan that folder, or delete "
                           "them yourself with the Delete list.")
    keep = _files_to_keep()
    log_path = outputs.year_dir(year, s) / f"{datetime.now():%Y-%m-%d} Moved to {config.TRASH_NAME} log.csv"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    new_file = not log_path.exists()
    moved = gone = failed = 0
    months: set[int] = set()
    job.set(total=len(rows), done=0)
    with open(log_path, "a", newline="", encoding="utf-8-sig") as lf:
        w = csv.writer(lf)
        if new_file:
            w.writerow(["Time", "Month", "File", "Taken", "Result", "Files moved"])
        for i, r in enumerate(rows):
            if job.cancelled():
                job.log("Stopped by you. The rest are still on the list.")
                break
            table = "videos" if r["kind"] == "video" else "photos"
            now = datetime.now().isoformat(timespec="seconds")
            files = [p for p in _files_of(r) if library._inside(p, root)]
            if not files or files[0] != r["path"]:
                failed += 1
                w.writerow([now, config.MONTH_NAMES[r["month"] - 1], r["name"], r["taken"],
                            "Skipped: not inside the photos folder", ""])
                continue
            try:
                size = os.path.getsize(r["path"])
            except OSError:
                size = None                 # already gone, handled below
            largest = bins[os.path.dirname(r["path"])][1]
            skip = None
            if size is not None and r["size"] is not None and size != r["size"]:
                skip = "the file has changed since it was scanned. Run the year again"
            elif size is not None and largest is not None and size > largest:
                skip = "it is too big for the Recycle Bin, so Windows would delete it for good"
            if skip:
                failed += 1
                job.log(f"Left {r['name']} alone: {skip}.")
                w.writerow([now, config.MONTH_NAMES[r["month"] - 1], r["name"], r["taken"], f"Skipped: {skip}", ""])
                continue
            files = files[:1] + [p for p in files[1:] if library._norm_path(p) not in keep]
            if not os.path.exists(r["path"]):
                result, done_files = "already gone", []
            else:
                done_files, err = [], None
                for p in files:
                    if not os.path.exists(p):
                        continue
                    try:
                        send(os.path.normpath(p))
                        done_files.append(p)
                    except Exception as e:  # noqa: BLE001
                        err = f"{e.__class__.__name__}: {e}"
                        if p == r["path"]:
                            break
                result = f"moved to {config.TRASH_NAME}" if r["path"] in done_files else None
                if result is None:
                    failed += 1
                    job.log(f"Couldn't move {r['name']}: {err}")
                    w.writerow([now, config.MONTH_NAMES[r["month"] - 1], r["name"], r["taken"],
                                f"Failed: {err}", "; ".join(done_files)])
                    continue
            c = db.conn()
            c.execute(f"UPDATE {table} SET done=1, trash_result=?, trashed_at=? WHERE key=?",
                      (result, now, r["key"]))
            c.commit()
            if r["kind"] == "photo":
                months.add(r["month"])
            if result == "already gone":
                gone += 1
            else:
                moved += 1
            w.writerow([now, config.MONTH_NAMES[r["month"] - 1], r["name"], r["taken"],
                        result, "; ".join(done_files)])
            lf.flush()
            job.set(done=i + 1, message=f"{r['name']} ({i + 1} of {len(rows)})")
    msg = f"Moved {moved} to the {config.TRASH_NAME}"
    if gone:
        msg += f", {gone} were already gone"
    if failed:
        msg += f", {failed} couldn't be moved (see the log)"
    return {"moved": moved, "months": sorted(months), "message": msg + "."}
