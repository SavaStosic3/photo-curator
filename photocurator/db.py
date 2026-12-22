"""SQLite store: one row per photo (analysis cache + decisions)."""
from __future__ import annotations

import hashlib
import sqlite3
import threading

from . import config

_local = threading.local()
_schema_lock = threading.Lock()
_schema_ready = False

SCHEMA = """
CREATE TABLE IF NOT EXISTS photos(
  key TEXT PRIMARY KEY,
  kh TEXT,                      -- short hash of key, used in URLs and file names
  path TEXT NOT NULL,           -- file that is analysed (edited version if present)
  original_path TEXT,
  name TEXT, ext TEXT, size INTEGER, mtime REAL,
  taken TEXT, year INTEGER, month INTEGER, date_source TEXT,
  gp_url TEXT, lat REAL, lon REAL, place TEXT,
  width INTEGER, height INTEGER, make TEXT, model TEXT,
  seen TEXT,
  analyzed INTEGER DEFAULT 0, error TEXT,
  sharp REAL, sharp_global REAL, mean_lum REAL, std_lum REAL,
  dark_frac REAL, bright_frac REAL, screenshot_hint INTEGER,
  aes REAL, cats TEXT, top_cat TEXT, p_junk REAL, p_scenic REAL, p_people REAL,
  emb BLOB,
  dup_keep TEXT, dup_sim REAL,
  auto_decision TEXT, auto_reason TEXT, auto_conf TEXT, print_score REAL,
  user_decision TEXT, done INTEGER DEFAULT 0,
  print_copy TEXT,
  delete_ok INTEGER DEFAULT 0,  -- you confirmed this photo's month list (delete helper may act)
  confirmed_at TEXT, trash_result TEXT, trashed_at TEXT,
  cc TEXT, admin1 TEXT,         -- country code and province/state from GPS
  travel_copy TEXT,
  in_book INTEGER DEFAULT 0, book_copy TEXT,  -- picked for the place's travel book
  source TEXT,                  -- where the photo lives: google, icloud, apple or local
  companions TEXT               -- JSON list: other files of the same photo (original, Live Photo clip, RAW)
);
CREATE INDEX IF NOT EXISTS idx_photos_ym ON photos(year, month);
CREATE INDEX IF NOT EXISTS idx_photos_kh ON photos(kh);
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
-- Videos are never judged automatically: only you mark one for deletion.
-- Live Photo motion clips are not here; they belong to their photo.
CREATE TABLE IF NOT EXISTS videos(
  key TEXT PRIMARY KEY, kh TEXT, path TEXT NOT NULL, name TEXT, ext TEXT,
  size INTEGER, mtime REAL, taken TEXT, year INTEGER, month INTEGER, date_source TEXT,
  gp_url TEXT, lat REAL, lon REAL, place TEXT, seen TEXT,
  duration REAL, width INTEGER, height INTEGER, probed INTEGER DEFAULT 0, error TEXT,
  user_decision TEXT,           -- 'delete' or NULL
  delete_ok INTEGER DEFAULT 0, confirmed_at TEXT,
  done INTEGER DEFAULT 0, trash_result TEXT, trashed_at TEXT,
  source TEXT, companions TEXT
);
CREATE INDEX IF NOT EXISTS idx_videos_y ON videos(year);
CREATE INDEX IF NOT EXISTS idx_videos_kh ON videos(kh);
"""

# Final decision: yours, else the automatic suggestion.
FINAL_SQL = ("COALESCE(user_decision, "
             "CASE WHEN auto_decision IN ('delete','print') THEN auto_decision END)")

def key_hash(key: str) -> str:
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]


def conn() -> sqlite3.Connection:
    """This thread's connection. The first one in the program also creates or updates the tables."""
    global _schema_ready
    c = getattr(_local, "conn", None)
    if c is None:
        config.ensure_dirs()
        c = sqlite3.connect(str(config.DB_PATH), timeout=30, check_same_thread=False)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA synchronous=NORMAL")
        with _schema_lock:
            if not _schema_ready:
                c.executescript(SCHEMA)
                _migrate(c)
                _schema_ready = True
        _local.conn = c
    return c


def close() -> None:
    """Closes this thread's connection (each web request runs in a thread of its own)."""
    c = getattr(_local, "conn", None)
    if c is not None:
        _local.conn = None
        c.close()


_ADDED_COLUMNS = {
    "photos": {"delete_ok": "INTEGER DEFAULT 0", "confirmed_at": "TEXT",
               "trash_result": "TEXT", "trashed_at": "TEXT", "cc": "TEXT", "admin1": "TEXT",
               "travel_copy": "TEXT", "in_book": "INTEGER DEFAULT 0", "book_copy": "TEXT",
               "source": "TEXT", "companions": "TEXT"},
    "videos": {"source": "TEXT", "companions": "TEXT"},
}


def _migrate(c: sqlite3.Connection) -> None:
    """Adds columns that newer versions need to a database made by an older one."""
    for table, cols in _ADDED_COLUMNS.items():
        have = {r[1] for r in c.execute(f"PRAGMA table_info({table})")}
        for col, typ in cols.items():
            if col not in have:
                c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")
    c.commit()


def get_meta(k: str, default: str | None = None) -> str | None:
    r = conn().execute("SELECT v FROM meta WHERE k=?", (k,)).fetchone()
    return r["v"] if r else default


def set_meta(k: str, v: str) -> None:
    c = conn()
    c.execute("INSERT INTO meta(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, v))
    c.commit()


def current_token() -> str:
    return get_meta("scan_token", "") or ""


SCAN_FIELDS = ["path", "original_path", "name", "ext", "size", "mtime", "taken", "year",
               "month", "date_source", "gp_url", "lat", "lon", "source", "companions"]

# Where a photo or video lives decides how it gets deleted:
#   google  Google Photos (Takeout): the delete helper, or by hand at photos.google.com
#   icloud  a download of iCloud Photos: by hand in Photos (the files can also go to the Trash)
#   apple   inside a Mac Photos library: only by hand in the Photos app, never as files
#   local   any other folder: the files go to the Recycle Bin / Trash when you say so
FILE_SOURCES = ("local", "icloud")
# Rows whose files may go to the Recycle Bin / Trash, and Google rows the helper can't open.
FILES_SQL = "(source IN ('local','icloud') OR (source IS NULL AND gp_url IS NULL))"
GOOGLE_NOLINK_SQL = "(source='google' AND gp_url IS NULL)"


def source_of(r) -> str:
    """The row's source, for rows scanned before sources were recorded too."""
    try:
        src = r["source"]
    except (IndexError, KeyError):
        src = None
    if src:
        return src
    try:
        return "google" if r["gp_url"] else "local"
    except (IndexError, KeyError):
        return "local"


def upsert_scan(items: list[dict], token: str, same_folder: bool = False) -> None:
    """Insert or refresh scanned photos. Analysis is kept when the file is unchanged.
    same_folder: the folder scanned before is scanned again, so deleted photos stay in the counts."""
    c = conn()
    old_token = current_token()
    existing = {r["key"]: r for r in c.execute(
        "SELECT key, size, lat, lon, done, trash_result FROM photos")}
    rows_new, rows_upd, back = [], [], []
    for it in items:
        key = it["key"]
        old = existing.get(key)
        if old is None:
            rows_new.append([key, key_hash(key)] + [it.get(f) for f in SCAN_FIELDS] + [token])
            continue
        reset = 1 if old["size"] != it.get("size") else 0
        if it.get("lat") is None and not reset:
            # The place was read from the photo itself during the analysis, not by the scan.
            it = {**it, "lat": old["lat"], "lon": old["lon"]}
        rows_upd.append([it.get(f) for f in SCAN_FIELDS] + [token, reset, key])
        if put_back(old, it):
            back.append((key,))
    cols = ["key", "kh"] + SCAN_FIELDS + ["seen"]
    c.executemany(f"INSERT INTO photos({','.join(cols)}) VALUES({','.join('?' * len(cols))})", rows_new)
    sets = ",".join(f"{f}=?" for f in SCAN_FIELDS)
    c.executemany(
        f"UPDATE photos SET {sets}, seen=?, "
        "analyzed=CASE WHEN ?=1 THEN 0 ELSE analyzed END WHERE key=?", rows_upd)
    c.executemany(f"UPDATE photos SET {PUT_BACK_SQL} WHERE key=?", back)
    if same_folder:
        c.execute("UPDATE photos SET seen=? WHERE seen=? AND done=1", (token, old_token))
    c.commit()


# A file that was moved to the Recycle Bin / Trash and is in the photos folder again: you put it back
# (or there was a second copy). It isn't deleted any more, and it has to be confirmed again.
PUT_BACK_SQL = "done=0, delete_ok=0, trash_result=NULL, trashed_at=NULL"


def put_back(old, it: dict) -> bool:
    return bool(old["done"] and old["trash_result"] and it.get("source") in FILE_SOURCES)


def year_counts() -> list[dict]:
    tok = current_token()
    rows = conn().execute(
        "SELECT year, COUNT(*) n, SUM(analyzed=?) a FROM photos WHERE seen=? AND year IS NOT NULL "
        "GROUP BY year ORDER BY year DESC", (config.ANALYSIS_VERSION, tok)).fetchall()
    return [{"year": r["year"], "count": r["n"], "analyzed": r["a"] or 0} for r in rows]


def months_for_year(year: int) -> list[int]:
    rows = conn().execute("SELECT DISTINCT month FROM photos WHERE seen=? AND year=? ORDER BY month",
                          (current_token(), year)).fetchall()
    return [r["month"] for r in rows]


def month_rows(year: int, month: int, columns: str = "*") -> list[sqlite3.Row]:
    return conn().execute(
        f"SELECT {columns} FROM photos WHERE seen=? AND year=? AND month=? ORDER BY taken, name",
        (current_token(), year, month)).fetchall()


def rows_to_analyze(year: int, month: int) -> list[sqlite3.Row]:
    return conn().execute(
        # Photos that couldn't be read last time are tried again: the drive may have been unplugged.
        "SELECT * FROM photos WHERE seen=? AND year=? AND month=? AND done=0 "
        "AND (analyzed<>? OR error IS NOT NULL) ORDER BY taken",
        (current_token(), year, month, config.ANALYSIS_VERSION)).fetchall()


def skip_deleted(year: int) -> None:
    """Photos you've deleted don't have to be analysed (their files may be gone)."""
    c = conn()
    c.execute("UPDATE photos SET analyzed=? WHERE seen=? AND year=? AND done=1",
              (config.ANALYSIS_VERSION, current_token(), year))
    c.commit()


def by_kh(kh: str) -> sqlite3.Row | None:
    return conn().execute("SELECT * FROM photos WHERE kh=?", (kh,)).fetchone()


def update(key: str, **fields) -> None:
    if not fields:
        return
    c = conn()
    sets = ",".join(f"{k}=?" for k in fields)
    c.execute(f"UPDATE photos SET {sets} WHERE key=?", list(fields.values()) + [key])
    c.commit()


def update_many(updates: list[tuple[str, dict]]) -> None:
    """updates: [(key, {field: value})] — committed in one transaction."""
    c = conn()
    for key, fields in updates:
        if fields:
            sets = ",".join(f"{k}=?" for k in fields)
            c.execute(f"UPDATE photos SET {sets} WHERE key=?", list(fields.values()) + [key])
    c.commit()
