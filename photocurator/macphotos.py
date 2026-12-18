"""The delete step for photos inside a Mac Photos library.

Photo Curator only reads a Photos library: moving files out of it would damage it. So these
photos are deleted in the Photos app. To make that quick, the helper puts every confirmed photo
into one album ("Photo Curator - to delete"). In Photos you open the album, select all and press
Command-Delete; they go to Recently Deleted for 30 days. Then "Mark them deleted" ticks them here.

Photos is driven with AppleScript (osascript), so the album step only works on a Mac, with the
same library open in Photos. macOS asks once whether Photo Curator may control Photos.
"""
from __future__ import annotations

import os
import re
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path

from . import config, db

ALBUM = "Photo Curator - to delete"

# Photos 5 and later (macOS 10.15+) name each original after the photo's id:
#   Photos Library.photoslibrary/originals/A/A1B2C3D4-....-....-....-............ .heic
_UUID = re.compile(r"^[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}$", re.I)

_SCRIPT = r'''
on run argv
	set albumName to item 1 of argv
	set mode to item 2 of argv
	set found to {}
	set missing to {}
	with timeout of 900 seconds
		tell application "Photos"
			repeat with i from 3 to count of argv
				set mid to item i of argv
				try
					set m to media item id mid
					get id of m
					set end of found to m
				on error
					set end of missing to mid
				end try
			end repeat
			if mode is "new" then
				if (exists album albumName) then delete album albumName
				if (exists album albumName) then error "An older album named " & albumName & " is still there. Delete it in Photos and try again."
				make new album named albumName
			end if
			if (count of found) > 0 then add found to album albumName
		end tell
	end timeout
	set AppleScript's text item delimiters to ","
	return ((count of found) as text) & ";" & (missing as text)
end run
'''


def photo_id(path: str) -> str | None:
    """The Photos id of an original, from its file name (None for libraries older than Photos 5)."""
    stem = Path(path).stem
    return stem.upper() if _UUID.match(stem) else None


def ready_rows(year: int, scope=None) -> list:
    """Confirmed photos (and videos) from a Mac Photos library that aren't deleted yet.
    scope: a month number, "videos", or None for the whole year."""
    rows: list = []
    if scope != "videos":
        sql = (f"SELECT *, 'photo' AS kind FROM photos WHERE seen=? AND year=? AND {db.FINAL_SQL}='delete' "
               "AND delete_ok=1 AND done=0 AND source='apple'")
        args: list = [db.current_token(), year]
        if scope:
            sql += " AND month=?"
            args.append(int(scope))
        rows += db.conn().execute(sql + " ORDER BY month, taken", args).fetchall()
    if scope in (None, "videos"):
        rows += db.conn().execute(
            "SELECT *, 'video' AS kind FROM videos WHERE seen=? AND year=? AND user_decision='delete' "
            "AND delete_ok=1 AND done=0 AND source='apple' ORDER BY taken",
            (db.current_token(), year)).fetchall()
    return rows


def _noun(rows) -> tuple[str, str]:
    kinds = {r["kind"] for r in rows}
    return ("photo", "photos") if kinds == {"photo"} else ("video", "videos") if kinds == {"video"} else ("item", "items")


def _friendly_error(err: str) -> str:
    if "-1743" in err or "Not authorized" in err:
        return ("macOS didn't let Photo Curator control Photos. Open System Settings > Privacy & Security > "
                "Automation, allow Terminal (or the app you started Photo Curator from) to control Photos, "
                "and try again.")
    if "-600" in err or "-609" in err:
        return "Photos closed while the album was being made. Open Photos and try again."
    return f"Photos reported a problem: {err.strip()[:300]}"


def make_album(year: int, scope=None) -> dict:
    """Puts the confirmed photos into the "Photo Curator - to delete" album in Photos.
    The album is made fresh each time, so it holds exactly what is on the list now."""
    if not config.IS_MAC:
        raise RuntimeError("This step needs a Mac: open the library in Photos on the Mac it belongs to.")
    rows = ready_rows(year, scope)
    if not rows:
        return {"added": 0, "missing": [], "no_id": [], "album": ALBUM,
                "message": "Nothing confirmed from the Photos library is waiting."}
    ids, no_id = [], []
    by_id: dict[str, str] = {}
    for r in rows:
        pid = photo_id(r["path"])
        if pid:
            mid = f"{pid}/L0/001"
            if mid not in by_id:
                ids.append(mid)
                by_id[mid] = r["name"]
        else:
            no_id.append(r["name"])
    added, missing = 0, []
    if ids:
        fd, script = tempfile.mkstemp(suffix=".applescript", prefix="photocurator-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(_SCRIPT)
            for i in range(0, len(ids), 400):
                chunk = ids[i:i + 400]
                try:
                    p = subprocess.run(["osascript", script, ALBUM, "new" if i == 0 else "add", *chunk],
                                       capture_output=True, text=True, timeout=1200)
                except subprocess.TimeoutExpired as e:
                    raise RuntimeError("Photos took too long to answer. Try again with one month at a time.") from e
                if p.returncode != 0:
                    raise RuntimeError(_friendly_error(p.stderr or p.stdout))
                got, _, miss = (p.stdout or "").strip().partition(";")
                added += int(got or 0)
                missing += [by_id.get(m, m) for m in miss.split(",") if m]
        finally:
            try:
                os.remove(script)
            except OSError:
                pass
    one, many = _noun(rows)
    if added:
        msg = f'Put {config.plural(added, one, many)} in the album "{ALBUM}" in Photos.'
    else:
        msg = "None of them were found in the library Photos has open."
    if missing:
        msg += (f" {config.plural(len(missing), one + ' was', many + ' were')} not found: is the same library "
                "open in Photos? (Hold Option while opening Photos to choose a library.)")
    if no_id:
        msg += (f" {config.plural(len(no_id), one + ' comes', many + ' come')} from an older library that "
                "can't be searched this way: find them in Photos by date.")
    return {"added": added, "missing": missing[:50], "no_id": no_id[:50], "album": ALBUM, "message": msg}


def mark_deleted(year: int, scope=None) -> dict:
    """After you deleted them in Photos: ticks the confirmed Photos-library items as deleted here."""
    rows = ready_rows(year, scope)
    now = datetime.now().isoformat(timespec="seconds")
    c = db.conn()
    months: set[int] = set()
    for r in rows:
        table = "videos" if r["kind"] == "video" else "photos"
        c.execute(f"UPDATE {table} SET done=1, trash_result='deleted in Photos', trashed_at=? WHERE key=?",
                  (now, r["key"]))
        if r["kind"] == "photo":
            months.add(r["month"])
    c.commit()
    return {"marked": len(rows), "months": sorted(months),
            "message": f"Marked {config.plural(len(rows), *_noun(rows))} as deleted in Photos."}
