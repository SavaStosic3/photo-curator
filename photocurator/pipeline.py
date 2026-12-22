"""Runs a whole year, month by month: scan → analyse (CPU + GPU) → decide → write folders."""
from __future__ import annotations

import json
import os
import threading
import time
import traceback
from collections import deque
from concurrent.futures import ThreadPoolExecutor

from . import ai, config, db, decide, imaging, library, metrics, outputs, search, travel, videos


class Job:
    """One background task at a time, with progress the UI can poll."""

    def __init__(self):
        self.lock = threading.Lock()
        self.thread: threading.Thread | None = None
        self.cancel_flag = False
        self.p = {"state": "idle", "task": "", "message": "", "done": 0, "total": 0,
                  "month": None, "year": None, "eta_s": None, "log": [], "device": None}

    def snapshot(self) -> dict:
        with self.lock:
            d = dict(self.p)
            d["log"] = list(self.p["log"][-60:])
            return d

    def set(self, **kw):
        with self.lock:
            self.p.update(kw)

    def log(self, msg: str):
        with self.lock:
            self.p["log"].append(time.strftime("%H:%M:%S ") + msg)
            self.p["log"] = self.p["log"][-200:]
            self.p["message"] = msg

    def busy(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    def start(self, name: str, fn, *args) -> bool:
        def wrap():
            try:
                fn(self, *args)
                self.set(state="cancelled" if self.cancel_flag else "done")
            except Exception as e:  # noqa: BLE001
                # Our own messages are RuntimeErrors in plain words; anything else keeps its type.
                plain = str(e) if type(e) is RuntimeError else ""
                self.log("Error: " + (plain or "".join(traceback.format_exception_only(type(e), e)).strip()))
                self.set(state="error", error=str(e))
                traceback.print_exc()

        with self.lock:      # two quick clicks must not start two tasks
            if self.busy():
                return False
            self.cancel_flag = False
            self.p.update(state="running", task=name, message="", done=0, total=0, eta_s=None,
                          month=None, error=None)
            self.thread = threading.Thread(target=wrap, daemon=True)
            self.thread.start()
        return True

    def cancelled(self) -> bool:
        return self.cancel_flag


JOB = Job()
_BRAIN = None


def detect_device() -> None:
    """Quick check at start-up so the UI can show which GPU will be used."""
    try:
        import torch
        _, name, note = ai.Brain._pick_device(torch)
    except Exception as e:  # noqa: BLE001
        name, note = "CPU", f"PyTorch isn't working ({e.__class__.__name__}); run {ai.SETUP_SCRIPT} again"
    if JOB.snapshot().get("device") is None:
        JOB.set(device=name, device_note=note, device_cpu=name == "CPU")


_BRAIN_LOCK = threading.Lock()


def brain(job: Job):
    global _BRAIN
    with _BRAIN_LOCK:
        if _BRAIN is None:
            _BRAIN = ai.Brain(log=job.log)
        job.set(device=_BRAIN.device_name, device_note=_BRAIN.note, device_cpu=_BRAIN.device == "cpu")
        return _BRAIN


# ---------------------------------------------------------------------------
def do_scan(job: Job, s: dict | None = None) -> dict:
    s = s or config.load_settings()
    root = s.get("library_dir") or ""
    if not root:
        raise RuntimeError("Choose the folder that holds your photos first (Settings, or the start page).")
    if not os.path.isdir(root):
        raise RuntimeError(f"The folder {root} can't be found. Check the path, or connect the drive it's on.")
    job.set(task="Scanning library")
    job.log(f"Scanning {root}")

    def prog(n, where):
        job.set(done=n, message=f"Found {n:,} photos… {where[-70:]}")

    res = library.scan(root, progress=prog, cancel=job.cancelled,
                       skip=[s.get("output_dir") or "", str(config.DATA_DIR)])
    if job.cancelled():
        return res
    if not res["items"] and not res["videos"]:
        raise RuntimeError(f"No photos or videos were found in {root}. Choose the folder that holds them "
                           "(unzip a Google Takeout first).")
    tok = library.new_token()
    before = db.get_meta("scan_root")
    same = bool(before) and library.same_path(before, root)
    db.upsert_scan(res["items"], tok, same)
    videos.upsert(res["videos"], tok, same)
    db.set_meta("scan_token", tok)
    db.set_meta("videos_scanned", tok)
    db.set_meta("scan_root", root)
    db.set_meta("scan_info", json.dumps({"photos": len(res["items"]), "videos": len(res["videos"]),
                                         "live": res["live"], "sources": res["sources"],
                                         "raw_skipped": res["raw_skipped"],
                                         "time": time.strftime("%Y-%m-%d %H:%M")}))
    search.invalidate()
    extra = []
    if res["live"]:
        extra.append(f"{config.plural(res['live'], 'Live Photo clip')} kept with " + ("its photo" if res["live"] == 1 else "their photos"))
    if res["raw_paired"]:
        extra.append(f"{config.plural(res['raw_paired'], 'RAW file')} paired with a JPEG of the same shot")
    job.log(f"Found {config.plural(len(res['items']), 'photo')} and {config.plural(len(res['videos']), 'video')}"
            + (f" (plus {'; '.join(extra)})." if extra else "."))
    if res["sources"]:
        job.log("Where they come from: " + ", ".join(
            f"{SOURCE_NAMES.get(k, k)} {v:,}" for k, v in sorted(res["sources"].items(), key=lambda kv: -kv[1])))
    if res["raw_skipped"]:
        job.log(f"Skipped {config.plural(res['raw_skipped'], 'RAW file')} without a JPEG twin: install rawpy "
                f"(run {ai.SETUP_SCRIPT} again) to include them.")
    if res["unreadable"]:
        job.log(f"Skipped {config.plural(res['unreadable'], 'file')} that couldn't be opened.")
    return res


SOURCE_NAMES = {"google": "Google Photos", "icloud": "iCloud", "apple": "Mac Photos library",
                "local": "folders"}


def _prepare_one(row, preprocess):
    """CPU work for one photo (runs in a worker thread)."""
    try:
        img, w, h, info = imaging.load_for_analysis(row["path"])
        m = metrics.image_metrics(img)
        imaging.save_thumb(img, row["kh"])
        imaging.preview_path(row["kh"]).unlink(missing_ok=True)     # made from an older version
        tensor = preprocess(img)
        m.update(width=w, height=h, make=info["make"], model=info["model"],
                 screenshot_hint=int(metrics.screenshot_hint(row["name"], row["ext"], w, h, info)))
        if row["lat"] is None and info["lat"] is not None:
            m.update(lat=info["lat"], lon=info["lon"])
        return row, tensor, m, None
    except Exception as e:  # noqa: BLE001
        return row, None, None, f"{e.__class__.__name__}: {e}"


def analyze_month(job: Job, year: int, month: int, br, s: dict, counters: dict) -> None:
    rows = db.rows_to_analyze(year, month)
    if not rows:
        return
    workers = s.get("workers") or min(16, max(2, (os.cpu_count() or 4) - 1))
    bs = int(s.get("batch_size") or 32)
    pending_rows, pending_t, pending_m = [], [], []

    def flush():
        if not pending_t:
            return
        emb, aes, probs = br.run(pending_t)
        ups = []
        for i, (r, m) in enumerate(zip(pending_rows, pending_m)):
            cats = {c: round(float(probs[i][j]), 4) for j, c in enumerate(ai.CAT_NAMES)}
            top = max(cats, key=cats.get)
            m.update(aes=round(float(aes[i]), 3), cats=json.dumps(cats), top_cat=top,
                     p_junk=round(sum(cats[c] for c in ai.JUNK), 4),
                     p_scenic=round(sum(cats[c] for c in ai.SCENIC), 4),
                     p_people=round(sum(cats[c] for c in ai.PEOPLE), 4),
                     emb=emb[i].tobytes(), analyzed=config.ANALYSIS_VERSION, error=None)
            ups.append((r["key"], m))
        db.update_many(ups)
        search.invalidate()
        pending_rows.clear(); pending_t.clear(); pending_m.clear()

    with ThreadPoolExecutor(max_workers=workers) as ex:
        it = iter(rows)
        inflight = deque()
        for _ in range(workers * 4):
            r = next(it, None)
            if r is None:
                break
            inflight.append(ex.submit(_prepare_one, r, br.preprocess))
        while inflight:
            if job.cancelled():
                for f in inflight:
                    f.cancel()
                break
            row, tensor, m, err = inflight.popleft().result()
            nxt = next(it, None)
            if nxt is not None:
                inflight.append(ex.submit(_prepare_one, nxt, br.preprocess))
            if err:
                if not os.path.isdir(s.get("library_dir") or ""):
                    raise RuntimeError("The photos folder isn't available any more. Is the drive still "
                                       "connected? What was done so far is saved.")
                db.update(row["key"], analyzed=config.ANALYSIS_VERSION, error=err[:300])
                job.log(f"Skipped {row['name']}: {err[:120]}")
            else:
                pending_rows.append(row); pending_t.append(tensor); pending_m.append(m)
                if len(pending_t) >= bs:
                    flush()
            counters["done"] += 1
            el = time.time() - counters["t0"]
            rate = counters["done"] / el if el > 0 else 0
            left = counters["total"] - counters["done"]
            job.set(done=counters["done"], total=counters["total"],
                    eta_s=int(left / rate) if rate > 0 else None,
                    message=f"{config.MONTH_NAMES[month - 1]}: {row['name']}  ({rate:.0f} photos/s)")
        if not job.cancelled():
            flush()  # (when stopping, unscored photos are simply picked up next run)


def _add_places(year: int, month: int, job: Job) -> None:
    try:
        import reverse_geocoder as rg
    except Exception:
        return
    rows = [r for r in db.month_rows(year, month, "key, lat, lon, place, cc")
            if r["lat"] is not None and not r["cc"]]
    if not rows:
        return
    try:
        res = rg.search([(r["lat"], r["lon"]) for r in rows], mode=1, verbose=False)
    except TypeError:
        res = rg.search([(r["lat"], r["lon"]) for r in rows], mode=1)
    except Exception:
        return
    ups = []
    for r, g in zip(rows, res):
        name = ", ".join(x for x in (g.get("name"), g.get("cc")) if x)
        ups.append((r["key"], {"place": name, "cc": g.get("cc") or None, "admin1": g.get("admin1") or None}))
    db.update_many(ups)


def do_run_year(job: Job, year: int, rescan: bool = True) -> None:
    s = config.load_settings()
    if rescan or not db.current_token():
        do_scan(job, s)
        if job.cancelled():
            return
    months = db.months_for_year(year)
    if not months:
        raise RuntimeError(f"No photos dated {year} were found in the photos folder.")
    db.skip_deleted(year)
    br = brain(job)
    total = sum(len(db.rows_to_analyze(year, m)) for m in months)
    counters = {"done": 0, "total": total, "t0": time.time()}
    job.set(task=f"Analysing {year}", total=total, year=year)
    job.log(f"{year}: {config.plural(total, 'photo')} to analyse across {config.plural(len(months), 'month')} "
            f"(already-analysed photos are reused).")
    for m in months:
        if job.cancelled():
            job.log("Stopped. Finished months are saved; run again to continue.")
            return
        job.set(month=m)
        analyze_month(job, year, m, br, s, counters)
        if job.cancelled():
            job.log("Stopped. Finished months are saved; run again to continue.")
            return
        _add_places(year, m, job)
        c = decide.classify_month(year, m, s)
        outputs.write_month(year, m, s, log=job.log)
        job.log(f"{config.MONTH_NAMES[m - 1]}: {c.get('delete', 0)} to delete, "
                f"{c.get('print', 0)} to print")
    t = travel.write_travel(year, s, log=job.log)
    if t["places"]:
        job.log(f"Travel: {config.plural(t['photos'], 'photo')} in {config.plural(t['places'], 'place folder')}.")
    outputs.write_year(year, s)
    videos.probe_year(job, year)
    job.log("Stopped. Run again to read the rest of the videos." if job.cancelled() else f"{year} done.")


def do_videos(job: Job, year: int) -> None:
    """Find the year's videos (scans first if this version hasn't looked for videos yet)."""
    if not videos.any_scanned():
        do_scan(job)
        if job.cancelled():
            return
    n = videos.probe_year(job, year)
    s = videos.summary(year)
    job.log(f"{year}: {config.plural(s['count'], 'video')} ({videos.nice_size(s['bytes'])})" + (f", {n} read now." if n else "."))


def do_run_all(job: Job) -> None:
    """Every year in the library, oldest first. Scans once."""
    do_scan(job)
    if job.cancelled():
        return
    years = sorted(y["year"] for y in db.year_counts())
    if not years:
        raise RuntimeError("No photos were found in the photos folder.")
    job.set(task="Analysing all years", done=0, total=0)
    job.log(f"Running {config.plural(len(years), 'year')}, oldest first.")
    for y in years:
        if job.cancelled():
            job.log("Stopped. Finished years and months are saved; run again to continue.")
            return
        db.set_meta("last_year", str(y))
        do_run_year(job, y, rescan=False)


def do_reclassify(job: Job, year: int) -> None:
    s = config.load_settings()
    job.set(task=f"Re-sorting {year}", year=year)
    months = db.months_for_year(year)
    job.set(total=len(months))
    for i, m in enumerate(months):
        decide.classify_month(year, m, s)
        outputs.write_month(year, m, s, log=job.log)
        job.set(done=i + 1, month=m)
    travel.write_travel(year, s, log=job.log)
    outputs.write_year(year, s)
    job.log(f"Re-sorted {year} with the new settings.")


def do_trash_files(job: Job, year: int, scope, source: str | None = None) -> None:
    """Moves the confirmed photos (or videos) that are plain files to the Recycle Bin / Trash.
    scope: a month number, "videos", or None for the whole year. source: "local", "icloud" or None
    for both. Google Photos items and photos inside a Mac Photos library are never touched here."""
    from . import trash
    s = config.load_settings()
    job.set(task=f"Moving to the {config.TRASH_NAME}", year=year)
    res = trash.move_confirmed(year, scope, s, job, source)
    job.log(res["message"])
    for m in res["months"]:
        outputs.write_month(year, m, s, log=job.log)
    if res["months"]:
        travel.write_travel(year, s, log=job.log)
    outputs.write_year(year, s)
