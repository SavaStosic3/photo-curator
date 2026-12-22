"""Local web UI (http://127.0.0.1:8765). Only listens on this computer."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from flask import Flask, abort, jsonify, request, send_file

from . import __version__, ai, config, db, decide, helper, imaging, library, macphotos, metrics, outputs, \
    pipeline, search, travel, videos

app = Flask(__name__, static_folder=None)
JOB = pipeline.JOB
_KH = re.compile(r"^[0-9a-f]{16}$")
IS_WIN, IS_MAC = config.IS_WIN, config.IS_MAC


# ---------------------------------------------------------------- only for you
_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


@app.before_request
def _only_this_computer():
    """Any website open in your browser can send requests to this address. Only Photo Curator's own
    page may: other sites must not see your photos (a Host that isn't this computer: DNS rebinding)
    or change anything (a foreign Origin, or a form instead of JSON)."""
    host = urlsplit(f"//{request.host}").hostname
    if host not in _LOCAL_HOSTS:
        return jsonify({"error": "Photo Curator only answers on this computer."}), 403
    if request.method not in ("GET", "HEAD"):
        origin = request.headers.get("Origin")
        if (origin and origin != f"http://{request.host}") or not request.is_json:
            return jsonify({"error": "Only Photo Curator's own page may do that."}), 403
        if not isinstance(request.get_json(silent=True), dict):
            return jsonify({"error": "That request couldn't be read."}), 400
    return None


@app.after_request
def _headers(resp):
    resp.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
        "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
    return resp


@app.teardown_request
def _close_db(_exc):
    db.close()


@app.errorhandler(ValueError)
def _bad_value(e):
    return jsonify({"error": f"That doesn't look right: {e}"}), 400


# ---------------------------------------------------------------- helpers
def _row(kh: str):
    if not _KH.match(kh or ""):
        abort(404)
    r = db.by_kh(kh)
    if r is None:
        abort(404)
    return r


def _media(kh: str):
    """A photo or a video row (for opening in Google Photos or showing the file)."""
    if not _KH.match(kh or ""):
        abort(404)
    r = db.by_kh(kh) or videos.by_kh(kh)
    if r is None:
        abort(404)
    return r


def _video(kh: str):
    if not _KH.match(kh or ""):
        abort(404)
    r = videos.by_kh(kh)
    if r is None:
        abort(404)
    return r


def _item(r) -> dict:
    src, why = outputs.source_and_reason(r)
    final = (r["user_decision"]
             or (r["auto_decision"] if r["auto_decision"] in ("delete", "print") else None))
    ps = metrics.print_sizes(r["width"] or 0, r["height"] or 0)
    try:
        when = datetime.fromisoformat(r["taken"]).strftime("%a %d %b, %H:%M").replace(" 0", " ")
    except (TypeError, ValueError):
        when = r["taken"] or ""
    origin = db.source_of(r)
    return {
        "kh": r["kh"], "name": r["name"], "when": when, "place": r["place"],
        "final": final, "source": src, "reason": why if final else (r["auto_reason"] or ""),
        "origin": origin, "files": origin in db.FILE_SOURCES and not library.in_apple_library(r["path"]),
        "done": bool(r["done"]), "gp": bool(r["gp_url"]), "conf": r["auto_conf"],
        "aes": round(r["aes"], 1) if r["aes"] is not None else None,
        "sharp": round(r["sharp"]) if r["sharp"] is not None else None,
        "cat": ai.LABELS.get(r["top_cat"] or "", ""), "user": r["user_decision"],
        "mp": round((r["width"] or 0) * (r["height"] or 0) / 1e6, 1),
        "w": r["width"] or 0, "h": r["height"] or 0, "year": r["year"], "month": r["month"],
        "sizes": {"sharp": ps["sharp"], "wall": ps["wall"], "nocrop": ps["nocrop"]},
        "has_copy": bool(r["print_copy"]),
        "confirmed": bool(r["delete_ok"]), "trash_result": r["trash_result"],
        "in_book": bool(r["in_book"]),
    }


def _dup_counts(year: int, month: int) -> dict:
    """{keeper key: number of other shots in its near-duplicate group} for one month."""
    n: dict = {}
    for r in db.month_rows(year, month, "dup_keep"):
        if r["dup_keep"]:
            n[r["dup_keep"]] = n.get(r["dup_keep"], 0) + 1
    return n


def _items(rows, counts: dict | None = None) -> list[dict]:
    """Photos for the UI, with their near-duplicate group: dup_n photos in the group
    (0 if none), and whether this one is the suggested keeper."""
    out, cache = [], {}
    for r in rows:
        it = _item(r)
        c = counts
        if c is None:
            ym = (r["year"], r["month"])
            if ym not in cache:
                cache[ym] = _dup_counts(*ym)
            c = cache[ym]
        keeper = r["dup_keep"] or (r["key"] if r["key"] in c else None)
        it["dup_n"] = c.get(keeper, 0) + 1 if keeper else 0
        it["dup_keeper"] = bool(keeper) and keeper == r["key"]
        out.append(it)
    return out


_timers: dict[tuple, threading.Timer] = {}
_tlock = threading.Lock()


def _refresh_month_later(year: int, month: int, delay: float = 1.2) -> None:
    """Rewrite a month's folder shortly after edits (many clicks → one rewrite)."""
    def go():
        try:
            outputs.write_month(year, month)
            travel.write_travel(year, log=JOB.log)
            outputs.write_year(year)
        except Exception as e:  # noqa: BLE001
            JOB.log(f"Could not update the {config.MONTH_NAMES[month - 1]} folder: {e}")
    with _tlock:
        t = _timers.get((year, month))
        if t:
            t.cancel()
        t = threading.Timer(delay, go)
        t.daemon = True
        _timers[(year, month)] = t
        t.start()


def _refresh_travel_later(year: int, delay: float = 2.0) -> None:
    """Rewrite the travel pages shortly after book picks change (many clicks → one rewrite)."""
    def go():
        try:
            travel.write_travel(year, log=JOB.log)
        except Exception as e:  # noqa: BLE001
            JOB.log(f"Could not update the Travel folder: {e}")
    with _tlock:
        t = _timers.get(("travel", year))
        if t:
            t.cancel()
        t = threading.Timer(delay, go)
        t.daemon = True
        _timers[("travel", year)] = t
        t.start()


def _open_path(p: str, select: bool = False) -> None:
    """Open a file or folder in its usual app, or show it in Explorer / Finder (select=True)."""
    p = os.path.normpath(p)
    if IS_WIN:
        if select:
            subprocess.Popen(f'explorer /select,"{p}"')
        else:
            os.startfile(p)  # type: ignore[attr-defined]
    elif IS_MAC:
        subprocess.Popen(["open", "-R", p] if select else ["open", p])
    else:
        subprocess.Popen(["xdg-open", os.path.dirname(p) if select else p])


# ---------------------------------------------------------------- pages
@app.get("/")
def index():
    return send_file(config.WEB_DIR / "index.html")


@app.get("/static/<path:name>")
def static_file(name):
    p = (config.WEB_DIR / name).resolve()
    if config.WEB_DIR.resolve() not in p.parents or not p.exists():
        abort(404)
    return send_file(p)


@app.get("/thumb/<kh>")
def thumb(kh):
    if not _KH.match(kh):
        abort(404)
    p = imaging.thumb_path(kh)
    if not p.exists():
        abort(404)
    return send_file(p, max_age=86400)


@app.get("/preview/<kh>")
def preview(kh):
    r = _row(kh)
    try:
        p = imaging.ensure_preview(r["path"], kh)
    except Exception:
        abort(404)
    return send_file(p, max_age=86400)


# ---------------------------------------------------------------- state
@app.get("/api/state")
def state():
    s = config.load_settings()
    info = db.get_meta("scan_info")
    return jsonify({
        "settings": s,
        "delete_presets": list(config.DELETE_PRESETS), "print_presets": list(config.PRINT_PRESETS),
        "thresholds": config.thresholds(s),
        "years": db.year_counts() if db.current_token() else [],
        "scan_root": db.get_meta("scan_root"), "scan_info": info,
        "job": JOB.snapshot(), "last_year": db.get_meta("last_year"),
        "heic": imaging.HEIC_OK, "version": __version__,
        "platform": "windows" if IS_WIN else "mac" if IS_MAC else "linux",
        "trash_name": config.TRASH_NAME, "setup_script": ai.SETUP_SCRIPT,
        "home_detected": travel.home_label({**s, "home_country": "", "home_region": ""})
        if db.current_token() else "",
        "has_google": bool(db.current_token() and db.conn().execute(
            "SELECT 1 FROM photos WHERE seen=? AND gp_url IS NOT NULL LIMIT 1", (db.current_token(),)).fetchone()),
    })


@app.post("/api/settings")
def set_settings():
    new = request.get_json()
    if (JOB.busy() or helper.HELPER.busy()) and config.changes_folders(new):
        return jsonify({"error": "Photo Curator is busy. Wait until it's done, or stop it, before you change folders."}), 409
    return jsonify(config.save_settings(new))


@app.post("/api/browse")
def browse():
    """Shows the system's folder picker and returns the chosen folder ("" if cancelled)."""
    data = request.get_json()
    s = config.load_settings()
    kind = data.get("kind", "library")
    initial = s.get("library_dir" if kind == "library" else "output_dir") or str(Path.home())
    if not os.path.isdir(initial):
        initial = str(Path.home())
    title = ("Choose the folder with your photos" if kind == "library"
             else "Choose where Photo Curator writes its folders")
    try:
        path = _pick_folder(initial, title)
    except Exception as e:  # noqa: BLE001
        return jsonify({"error": f"The folder picker didn't open ({e}). Paste the folder's path instead."}), 400
    return jsonify({"path": os.path.normpath(path) if path else ""})


def _pick_folder(initial: str, title: str) -> str:
    if IS_MAC:   # the native Finder picker
        script = ('on run argv\n'
                  'try\n'
                  'return POSIX path of (choose folder with prompt (item 2 of argv) '
                  'default location ((item 1 of argv) as POSIX file))\n'
                  'on error number -128\nreturn ""\nend try\nend run')
        out = subprocess.run(["osascript", "-e", script, initial, title],
                             capture_output=True, text=True, timeout=900)
        if out.returncode != 0:
            raise RuntimeError(out.stderr.strip() or "osascript failed")
        return out.stdout.strip()
    if not IS_WIN and shutil.which("zenity"):
        out = subprocess.run(["zenity", "--file-selection", "--directory", f"--title={title}",
                              f"--filename={initial.rstrip('/')}/"], capture_output=True, text=True, timeout=900)
        return out.stdout.strip()
    # Windows (and Linux without zenity): Tk's picker, in its own process so it gets focus.
    code = ("import sys, tkinter as tk\nfrom tkinter import filedialog\n"
            "r = tk.Tk(); r.withdraw(); r.attributes('-topmost', True)\n"
            "p = filedialog.askdirectory(initialdir=sys.argv[1] if len(sys.argv) > 1 else None,"
            " title=sys.argv[2], mustexist=False)\nprint(p or '')\n")
    out = subprocess.run([sys.executable, "-c", code, initial, title],
                         capture_output=True, text=True, timeout=900)
    if out.returncode != 0:
        raise RuntimeError((out.stderr.strip().splitlines() or ["tkinter failed"])[-1])
    return out.stdout.strip()


# ---------------------------------------------------------------- jobs
def _start(name, fn, *args):
    if helper.HELPER.busy():
        return jsonify({"error": "The delete helper is running. Stop it first."}), 409
    if not JOB.start(name, fn, *args):
        return jsonify({"error": "Something is already running. Wait for it or stop it first."}), 409
    return jsonify({"ok": True})


@app.post("/api/scan")
def scan():
    return _start("Scanning library", pipeline.do_scan)


@app.post("/api/run")
def run():
    data = request.get_json()
    if data.get("year") == "all":
        return _start("Analysing all years", pipeline.do_run_all)
    year = int(data.get("year") or 0)
    if not year:
        return jsonify({"error": "Pick a year first."}), 400
    db.set_meta("last_year", str(year))
    return _start(f"Analysing {year}", pipeline.do_run_year, year, bool(data.get("rescan", True)))


@app.post("/api/reclassify")
def reclassify():
    year = int(request.get_json().get("year") or 0)
    return _start(f"Re-sorting {year}", pipeline.do_reclassify, year)


@app.post("/api/cancel")
def cancel():
    if JOB.busy():
        JOB.cancel_flag = True
        JOB.log("Stopping after the current photo…")
    return jsonify({"ok": True})


@app.get("/api/progress")
def progress():
    return jsonify(JOB.snapshot())


# ---------------------------------------------------------------- browsing
@app.get("/api/year/<int:year>")
def year_view(year):
    s = config.load_settings()
    months = outputs.month_summary(year)
    best = [_item(r) for r in outputs.best_of_year(year)]
    return jsonify({
        "year": year, "months": months, "best": best,
        "output": str(outputs.year_dir(year, s)),
        "places": len(travel.summary(year, s)),
        "videos": videos.summary(year),
        "has_google": any(m["has_google"] for m in months),
    })


# ---------------------------------------------------------------- videos
_VIDEO_TYPES = {".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/mp4", ".webm": "video/webm",
                ".3gp": "video/3gpp", ".mkv": "video/x-matroska", ".avi": "video/x-msvideo"}


@app.get("/video/<kh>")
def video_file(kh):
    """The original video, streamed (seeking works). Only read."""
    r = _video(kh)
    if not os.path.exists(r["path"]):
        abort(404)
    return send_file(r["path"], mimetype=_VIDEO_TYPES.get(r["ext"], "application/octet-stream"),
                     conditional=True, max_age=0)


@app.get("/api/videos/<int:year>")
def videos_view(year):
    return jsonify({"items": [videos.item(r) for r in videos.year_rows(year)],
                    "summary": videos.summary(year)})


@app.post("/api/videos/read")
def videos_read():
    year = int(request.get_json().get("year") or 0)
    return _start(f"Reading {year} videos", pipeline.do_videos, year)


@app.post("/api/video/decide")
def video_decide():
    data = request.get_json()
    r = _video(data.get("kh"))
    if helper.HELPER.busy():
        return jsonify({"error": "The delete helper is running. Stop it first."}), 409
    videos.decide(r["key"], bool(data.get("delete")))
    return jsonify({"item": videos.item(videos.by_kh(r["kh"])), "summary": videos.summary(r["year"])})


@app.post("/api/video/done")
def video_done():
    data = request.get_json()
    r = _video(data.get("kh"))
    videos.set_done(r["key"], bool(data.get("done")))
    return jsonify({"item": videos.item(videos.by_kh(r["kh"])), "summary": videos.summary(r["year"])})


@app.post("/api/video/confirm")
def video_confirm():
    data = request.get_json()
    if helper.HELPER.busy():
        return jsonify({"error": "The delete helper is running. Stop it before changing confirmations."}), 409
    year = int(data.get("year") or 0)
    n = videos.confirm(year, bool(data.get("confirm", True)))
    return jsonify({"changed": n, "summary": videos.summary(year)})


# ---------------------------------------------------------------- search
def _search_items(res: dict) -> dict:
    items = _items([r for r, _ in res["rows"]])
    for it, (_, sc) in zip(items, res["rows"]):
        it["score"] = round(sc, 3)
    return {"items": items, "more": res["more"], "total": res["total"]}


@app.get("/api/search")
def search_words():
    q = (request.args.get("q") or "").strip()
    year = int(request.args.get("year") or 0) or None
    offset = max(0, int(request.args.get("offset") or 0))
    if not q:
        return jsonify({"items": [], "more": False, "total": 0})
    if not search.ready():
        return jsonify({"items": [], "more": False, "total": 0})
    try:
        br = pipeline.brain(JOB)          # loads the model on the first search (about 15 s)
    except Exception as e:  # noqa: BLE001
        return jsonify({"error": f"The search model couldn't load: {e}"}), 500
    return jsonify(_search_items(search.by_words(q, br, year, offset)))


@app.get("/api/like/<kh>")
def search_like(kh):
    _row(kh)
    year = int(request.args.get("year") or 0) or None
    offset = max(0, int(request.args.get("offset") or 0))
    return jsonify(_search_items(search.like(kh, year, offset)))


# ---------------------------------------------------------------- progress page
@app.get("/api/overview")
def overview():
    """Every year: each month's state and how much storage its Delete list frees."""
    F = db.FINAL_SQL
    rows = db.conn().execute(
        f"SELECT year, month, COUNT(*) n, SUM(analyzed=?) a, SUM({F}='delete') d, "
        f"SUM({F}='delete' AND done=0 AND delete_ok=1) ok, SUM({F}='delete' AND done=0 AND delete_ok=0) nok, "
        f"SUM({F}='delete' AND done=1) dd, "
        f"SUM(CASE WHEN {F}='delete' AND done=0 THEN size END) left_b, "
        f"SUM(CASE WHEN {F}='delete' AND done=0 AND delete_ok=1 THEN size END) ok_b, "
        f"SUM(CASE WHEN done=1 THEN size END) freed_b, SUM(done=1) freed_n, "
        f"SUM({F}='print') p "
        "FROM photos WHERE seen=? AND year IS NOT NULL GROUP BY year, month ORDER BY year DESC, month",
        (config.ANALYSIS_VERSION, db.current_token())).fetchall()
    vrows = {r["year"]: r for r in db.conn().execute(
        "SELECT year, COUNT(*) n, SUM(size) b, SUM(user_decision='delete' AND done=0) marked, "
        "SUM(CASE WHEN user_decision='delete' AND done=0 THEN size END) marked_b, "
        "SUM(user_decision='delete' AND done=0 AND delete_ok=1) ok, "
        "SUM(CASE WHEN user_decision='delete' AND done=0 AND delete_ok=1 THEN size END) ok_b, "
        "SUM(done=1) freed_n, SUM(CASE WHEN done=1 THEN size END) freed_b "
        "FROM videos WHERE seen=? GROUP BY year", (db.current_token(),))}
    years: dict = {}
    for r in rows:
        y = years.setdefault(r["year"], {"year": r["year"], "months": [], "photos": 0})
        y["photos"] += r["n"]
        y["months"].append({
            "month": r["month"], "name": config.MONTH_NAMES[r["month"] - 1], "total": r["n"],
            "analyzed": r["a"] or 0, "delete": r["d"] or 0, "confirmed": r["ok"] or 0,
            "unconfirmed": r["nok"] or 0, "deleted": r["dd"] or 0, "left_bytes": r["left_b"] or 0,
            "ready_bytes": r["ok_b"] or 0, "freed_bytes": r["freed_b"] or 0, "freed": r["freed_n"] or 0,
            "print": r["p"] or 0})
    out = []
    for y, d in years.items():
        v = vrows.get(y)
        d["videos"] = {"count": v["n"] if v else 0, "bytes": (v["b"] or 0) if v else 0,
                       "marked": (v["marked"] or 0) if v else 0, "marked_bytes": (v["marked_b"] or 0) if v else 0,
                       "confirmed": (v["ok"] or 0) if v else 0, "ready_bytes": (v["ok_b"] or 0) if v else 0,
                       "freed": (v["freed_n"] or 0) if v else 0, "freed_bytes": (v["freed_b"] or 0) if v else 0}
        out.append(d)
    return jsonify({"years": out, "videos_scanned": videos.any_scanned()})


@app.get("/api/travel/<int:year>")
def travel_view(year):
    s = config.load_settings()
    return jsonify({"places": travel.summary(year, s), "home": travel.home_label(s)})


@app.get("/api/travel/<int:year>/place")
def travel_place(year):
    d = travel.place_detail(year, request.args.get("name", ""))
    items = []
    for r, visit, day_n in d["items"]:
        it = _item(r)
        it.update(day=r["taken"][:10], day_n=day_n, visit=visit)
        items.append(it)
    return jsonify({"place": d["place"], "visits": d["visits"], "items": items})


@app.post("/api/book")
def book():
    data = request.get_json()
    r = _row(data.get("kh"))
    try:
        res = travel.set_book(r["year"], r["key"], bool(data.get("on")))
    except Exception as e:  # noqa: BLE001
        return jsonify({"error": str(e)}), 400
    _refresh_travel_later(r["year"])
    return jsonify(res)


@app.get("/api/month/<int:year>/<int:month>")
def month_view(year, month):
    view = request.args.get("view", "delete")
    if view in ("delete", "print"):
        rows = outputs.final_rows(year, month, view)
    elif view == "all":
        rows = db.month_rows(year, month)
    else:
        abort(400)
    return jsonify({"items": _items(rows, _dup_counts(year, month))})


@app.get("/api/dupes/<kh>")
def dupes(kh):
    """Every shot in a photo's near-duplicate group, the suggested keeper first."""
    r = _row(kh)
    keeper = r["dup_keep"] or r["key"]
    rows = db.conn().execute(
        "SELECT * FROM photos WHERE seen=? AND year=? AND month=? AND (key=? OR dup_keep=?) "
        "ORDER BY key<>?, taken, name",
        (db.current_token(), r["year"], r["month"], keeper, keeper, keeper)).fetchall()
    return jsonify({"items": _items(rows, _dup_counts(r["year"], r["month"]))})


@app.post("/api/items")
def items_now():
    """The current state of these photos (search results, after a decision changed some of them)."""
    khs = (request.get_json().get("khs") or [])[:500]
    rows = [r for r in (db.by_kh(str(kh)) for kh in khs) if r is not None]
    return jsonify({"items": _items(rows)})


@app.post("/api/decide")
def decide_one():
    data = request.get_json()
    r = _row(data.get("kh"))
    d = data.get("decision")
    if d not in ("delete", "print", "ignore", "auto", "keep"):
        abort(400)
    if d == "keep":
        # Off the Delete list without touching anything else: "leave alone" if the
        # suggestion was to delete, otherwise the suggestion.
        suggested = r["auto_decision"]
        d = "ignore" if suggested == "delete" else "auto"
    # Any change takes the photo off the confirmed list until you confirm the month again.
    new = None if d == "auto" else d
    db.update(r["key"], user_decision=new, delete_ok=0,
              done=r["done"] if d in ("delete", "auto") else 0)
    regrouped = (r["user_decision"] == "delete") != (new == "delete") and decide.regroup(r)
    _refresh_month_later(r["year"], r["month"])
    return jsonify({"item": _items([db.by_kh(r["kh"])])[0], "regrouped": regrouped})


@app.post("/api/confirm")
def confirm_month():
    """Confirm (or un-confirm) a month's Delete list. Only confirmed photos can be trashed by the helper."""
    data = request.get_json()
    year, month = int(data.get("year") or 0), int(data.get("month") or 0)
    if helper.HELPER.busy():
        return jsonify({"error": "The delete helper is running. Stop it before changing confirmations."}), 409
    c = db.conn()
    if data.get("confirm", True):
        n = c.execute(
            f"UPDATE photos SET delete_ok=1, confirmed_at=? WHERE seen=? AND year=? AND month=? "
            f"AND {db.FINAL_SQL}='delete' AND done=0 AND delete_ok=0",
            (datetime.now().isoformat(timespec="seconds"), db.current_token(), year, month)).rowcount
    else:
        n = c.execute("UPDATE photos SET delete_ok=0 WHERE seen=? AND year=? AND month=? AND done=0",
                      (db.current_token(), year, month)).rowcount
    c.commit()
    return jsonify({"changed": n})


@app.post("/api/done")
def done_one():
    data = request.get_json()
    r = _row(data.get("kh"))
    db.update(r["key"], done=1 if data.get("done") else 0, trash_result=None)
    _refresh_month_later(r["year"], r["month"])
    return jsonify({"ok": True})


@app.post("/api/open")
def open_item():
    """Opens photos where they live: their Google Photos page, or the file in its usual app."""
    data = request.get_json()
    khs = data.get("khs") or [data.get("kh") or ""]
    n = 0
    for kh in khs[:25]:
        r = _media(kh)
        if r["gp_url"] or db.source_of(r) == "google":
            url, _ = outputs.gp_link(r)
            webbrowser.open_new_tab(url)
        else:
            if not os.path.exists(r["path"]):
                return jsonify({"error": "The file is no longer at " + r["path"]}), 404
            _open_path(r["path"])
        n += 1
        time.sleep(0.15)
    return jsonify({"opened": n})


@app.post("/api/reveal")
def reveal():
    r = _media(request.get_json().get("kh"))
    if not os.path.exists(r["path"]):
        return jsonify({"error": "The original file is no longer at " + r["path"]}), 404
    _open_path(r["path"], select=True)
    return jsonify({"ok": True})


@app.post("/api/open_folder")
def open_folder():
    data = request.get_json()
    s = config.load_settings()
    year = int(data.get("year") or 0)
    what = data.get("what")
    if what == "month":
        p = outputs.month_dir(year, int(data.get("month") or 1), s)
    elif what == "print":
        p = outputs.month_dir(year, int(data.get("month") or 1), s) / "Print"
    elif what == "travel":
        p = travel.travel_dir(year, s)
        if data.get("place"):
            p = p / travel.folder_name(str(data["place"]))
    elif what == "book":
        p = travel.book_dir(year, str(data.get("place") or ""), s)
        p.mkdir(parents=True, exist_ok=True)
    elif what == "travelpage":
        name = travel.folder_name(str(data.get("place") or ""))
        p = travel.travel_dir(year, s) / name / f"{name} {year}.html"
    elif what == "report":
        m = int(data.get("month") or 1)
        p = outputs.month_dir(year, m, s) / f"{config.MONTH_NAMES[m - 1]} {year}.html"
    else:
        p = outputs.year_dir(year, s)
    if not p.exists():
        return jsonify({"error": f"{p} doesn't exist yet. Run the year first."}), 404
    _open_path(str(p))
    return jsonify({"ok": True})


# ---------------------------------------------------------------- move files to the Trash
@app.post("/api/trash")
def trash_files():
    """Moves the confirmed photos (or videos) that are plain files to the Recycle Bin / Trash."""
    data = request.get_json()
    year = int(data.get("year") or 0)
    scope = data.get("scope")
    scope = "videos" if scope == "videos" else int(scope) if scope else None
    source = data.get("source") if data.get("source") in ("local", "icloud") else None
    if not year:
        return jsonify({"error": "Pick a year first."}), 400
    return _start(f"Moving to the {config.TRASH_NAME}", pipeline.do_trash_files, year, scope, source)


# ---------------------------------------------------------------- delete helper
def _routes(m: dict) -> dict:
    """How a month's (or the videos') confirmed list splits by where the items live."""
    return {"google": m["gp_ready"], "nolink": m["nolink"], "local": m["files_ready"] - m["icloud_ready"],
            "icloud": m["icloud_ready"], "apple": m["apple_ready"], "unconfirmed": m["unconfirmed"]}


@app.get("/api/helper")
def helper_status():
    """The delete helper: the Google Photos browser helper's state, plus what's ready by source."""
    year = int(request.args.get("year") or 0)
    st = helper.HELPER.status()
    st["months"] = [{"month": m["month"], "name": m["name"], **_routes(m)}
                    for m in (outputs.month_summary(year) if year else [])]
    v = videos.summary(year) if year else None
    st["videos"] = _routes(v) if v else {k: 0 for k in ("google", "nolink", "local", "icloud", "apple", "unconfirmed")}
    st["album"] = macphotos.ALBUM
    return jsonify(st)


def _scope_arg(data: dict):
    m = data.get("scope")
    return "videos" if m == "videos" else int(m) if m else None


@app.post("/api/helper/album")
def helper_album():
    """Mac Photos library: put the confirmed photos in an album, ready to delete in Photos."""
    data = request.get_json()
    try:
        return jsonify(macphotos.make_album(int(data.get("year") or 0), _scope_arg(data)))
    except Exception as e:  # noqa: BLE001
        return jsonify({"error": str(e)}), 400


@app.post("/api/helper/photos-done")
def helper_photos_done():
    """Mac Photos library: after you deleted them in Photos, tick them as deleted here."""
    data = request.get_json()
    year = int(data.get("year") or 0)
    res = macphotos.mark_deleted(year, _scope_arg(data))
    for m in res["months"]:
        _refresh_month_later(year, m)
    return jsonify(res)


@app.post("/api/helper/browser")
def helper_browser():
    try:
        return jsonify({"message": helper.HELPER.open_browser()})
    except Exception as e:  # noqa: BLE001
        return jsonify({"error": str(e)}), 400


@app.post("/api/helper/start")
def helper_start():
    data = request.get_json()
    if JOB.busy():
        return jsonify({"error": "Wait for the current task to finish first."}), 409
    m = data.get("month")
    try:
        helper.HELPER.start(int(data.get("year") or 0),
                            "videos" if m == "videos" else int(m) if m else None)
    except Exception as e:  # noqa: BLE001
        return jsonify({"error": str(e)}), 400
    return jsonify({"ok": True})


@app.post("/api/helper/continue")
def helper_continue():
    helper.HELPER.resume()
    return jsonify({"ok": True})


@app.post("/api/helper/stop")
def helper_stop():
    helper.HELPER.stop()
    return jsonify({"ok": True})


@app.post("/api/helper/log")
def helper_log():
    p = helper.HELPER.status().get("log_file")
    if not p or not os.path.exists(p):
        return jsonify({"error": "No log yet."}), 404
    _open_path(p)
    return jsonify({"ok": True})


def _port_free(port: int) -> bool:
    """Try to claim the port (instant). Connecting instead takes ~2 s per closed port on Windows."""
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):  # Windows: also fails if bound on 0.0.0.0
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def _is_photocurator(port: int) -> bool:
    """True if the program on this port is Photo Curator (not some other local server)."""
    import json
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/state", timeout=5) as r:
            d = json.loads(r.read().decode("utf-8"))
        return isinstance(d, dict) and "delete_presets" in d and "scan_root" in d
    except Exception:  # noqa: BLE001
        return False


def _pick_port(start: int, tries: int = 20) -> tuple[int, bool]:
    """(port, already_running). Finds a running Photo Curator in start..start+tries,
    otherwise the first free port there. Other programs on those ports are left alone."""
    first_free = None
    for p in range(start, start + tries):
        if _port_free(p):
            if first_free is None:
                first_free = p
        elif _is_photocurator(p):
            return p, True
    if first_free is None:
        raise SystemExit(f"Ports {start}-{start + tries - 1} are all in use. "
                         f"Start with --port to choose another.")
    return first_free, False


def main(argv=None) -> None:
    import argparse

    from werkzeug.serving import make_server

    ap = argparse.ArgumentParser(prog="photocurator", description="Photo Curator: sort a photo library "
                                 "into what to delete and what to print. Opens in your browser.")
    ap.add_argument("--port", type=int, default=8765, metavar="N", help="port for the local web page (default 8765)")
    ap.add_argument("--no-browser", action="store_true", help="don't open the browser")
    ap.add_argument("--version", action="version", version=f"Photo Curator {__version__}")
    a = ap.parse_args(argv)
    port, running = _pick_port(a.port)
    url = f"http://127.0.0.1:{port}/"
    if running:
        print(f"Photo Curator is already running: {url}")
        if not a.no_browser:
            webbrowser.open(url)
        return
    if port != a.port:
        print(f"Port {a.port} is used by another program, so Photo Curator uses {port}.")
    config.ensure_dirs()
    db.conn()
    threading.Thread(target=pipeline.detect_device, daemon=True).start()
    srv = make_server("127.0.0.1", port, app, threaded=True)
    print(f"Photo Curator {__version__} is running at {url}")
    print("Keep this window open while you use it. Close it (or press Ctrl+C) to stop.")
    if not a.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("Photo Curator has stopped.")
