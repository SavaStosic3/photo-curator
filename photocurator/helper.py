"""Delete helper: moves photos from your *confirmed* Delete lists to Google Photos Trash.

How it works
  * It opens its own Chrome (or Edge) window with a separate profile in data/browser-profile.
    You sign in to Google Photos there once; your normal browser is not touched.
  * You start it by hand. For each confirmed photo it opens the photo's own Google Photos
    link (from Takeout), checks the right photo is on screen, presses # (Google Photos'
    "move to Trash" shortcut), confirms "Move to trash" if asked, and waits for proof
    that the photo left. Only then is it marked deleted here.
  * It never chooses "Delete permanently". If Google asks for that, it stops.
  * After the first 3 photos it pauses so you can check Google Photos Trash, and again
    after the first 3 videos (confirmed on the Videos page; they go through the same steps).
  * It stops by itself when something looks wrong: signed out, unusual-traffic page,
    3 photos in a row it couldn't confirm.
Everything it does is written to "<date> Delete helper log.csv" in the year folder.
"""
from __future__ import annotations

import csv
import os
import random
import re
import shutil
import socket
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path

from . import config, db, outputs

PORT = int(os.environ.get("PHOTOCURATOR_HELPER_PORT", "9333"))
PROFILE_DIR = config.DATA_DIR / "browser-profile"
TRIAL = 3
MAX_FAILS_IN_A_ROW = 3
ALLOWED_PREFIXES = ["https://photos.google.com/"] + [
    p for p in os.environ.get("PHOTOCURATOR_ALLOW_PREFIX", "").split(";") if p]

_MOVE_BTN = re.compile(r"^\s*move to (the )?(trash|bin)\s*$", re.I)
# For a photo Google has stacked with others, Google asks "All 2 photos" or "Current photo only".
# The helper only ever picks the current one: the others in the stack weren't confirmed by you.
_STACK_ONE = re.compile(r"^\s*current (photo|video|item) only\s*$", re.I)
STACK_DETAIL = "moved to Trash (only this photo; the rest of its stack stays)"
_SNACK = re.compile(r"moved to (the )?(trash|bin)", re.I)
_PERMANENT = re.compile(r"permanent|forever", re.I)
# Google's wording when a photo no longer exists (already deleted, or Trash emptied).
_GONE = re.compile(r"(isn.t|is not|no longer|not) available|can.t (find|load|open)|couldn.t (find|load|open)|"
                   r"(was|has been) deleted|doesn.t exist|does not exist|not found|no longer exists", re.I)
# Buttons that only exist when the open photo is already in Trash.
_TRASH_BTN = re.compile(r"^\s*(restore|delete (forever|permanently))\s*$", re.I)
MAX_GONE_IN_A_ROW = 15
MAX_PERMANENT_IN_A_ROW = 3
# The open photo: a large, loaded, visible image from Google's photo servers. Google serves them from
# lh3.googleusercontent.com and (since 2026) photos.fife.usercontent.google.com. The viewer also keeps
# the next and previous photos loaded but hidden, so only a visible one counts.
_PHOTO_VISIBLE_JS = """() => [...document.images].some(i => i.complete && i.naturalWidth >= 200
    && i.getBoundingClientRect().width >= 200 && getComputedStyle(i).visibility !== 'hidden'
    && /googleusercontent\\.com|usercontent\\.google\\.com/.test(i.currentSrc || i.src))
    || [...document.querySelectorAll('video')].some(v => v.getBoundingClientRect().width >= 200
    && getComputedStyle(v).visibility !== 'hidden')"""


def find_browser(pref: str = "auto") -> tuple[str, str] | None:
    """(name, path) of Chrome or Edge on this computer, or None."""
    def which(*names):
        return [Path(w) for w in (shutil.which(n) for n in names) if w]

    if config.IS_WIN:
        pf = os.environ.get("ProgramFiles", r"C:\Program Files")
        pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
        la = os.environ.get("LOCALAPPDATA", "")
        chrome = [Path(pf) / "Google/Chrome/Application/chrome.exe",
                  Path(pf86) / "Google/Chrome/Application/chrome.exe",
                  Path(la) / "Google/Chrome/Application/chrome.exe" if la else None]
        edge = [Path(pf86) / "Microsoft/Edge/Application/msedge.exe",
                Path(pf) / "Microsoft/Edge/Application/msedge.exe"]
    elif config.IS_MAC:
        apps = [Path("/Applications"), Path.home() / "Applications"]
        chrome = [a / "Google Chrome.app/Contents/MacOS/Google Chrome" for a in apps]
        edge = [a / "Microsoft Edge.app/Contents/MacOS/Microsoft Edge" for a in apps]
    else:
        chrome = which("google-chrome", "google-chrome-stable", "chromium", "chromium-browser")
        edge = which("microsoft-edge", "microsoft-edge-stable")
    order = {"chrome": [("Chrome", chrome)], "edge": [("Edge", edge)]}.get(
        pref, [("Chrome", chrome), ("Edge", edge)])
    for name, paths in order:
        for p in paths:
            if p and p.is_file():
                return name, str(p)
    return None


def _port_open() -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", PORT)) == 0


def ready_rows(year: int, month: int | str | None = None) -> list:
    """Confirmed photos (and videos) to move to Trash. month: a month number, "videos", or None for all."""
    rows: list = []
    if month != "videos":
        sql = (f"SELECT *, 'photo' AS kind FROM photos WHERE seen=? AND year=? AND {db.FINAL_SQL}='delete' "
               "AND delete_ok=1 AND done=0 AND gp_url IS NOT NULL")
        args: list = [db.current_token(), year]
        if month:
            sql += " AND month=?"
            args.append(month)
        rows += db.conn().execute(sql + " ORDER BY month, taken", args).fetchall()
    if month in (None, "videos"):
        rows += db.conn().execute(
            "SELECT *, 'video' AS kind FROM videos WHERE seen=? AND year=? AND user_decision='delete' "
            "AND delete_ok=1 AND done=0 AND gp_url IS NOT NULL ORDER BY taken",
            (db.current_token(), year)).fetchall()
    return rows


def _still_eligible(r) -> bool:
    if r["kind"] == "video":
        x = db.conn().execute("SELECT user_decision AS f, delete_ok, done, gp_url FROM videos WHERE key=?",
                              (r["key"],)).fetchone()
    else:
        x = db.conn().execute(f"SELECT {db.FINAL_SQL} AS f, delete_ok, done, gp_url FROM photos WHERE key=?",
                              (r["key"],)).fetchone()
    return bool(x and x["f"] == "delete" and x["delete_ok"] == 1 and x["done"] == 0 and x["gp_url"])


def _upd(r, **fields) -> None:
    """Record the result on the photo or video row."""
    table = "videos" if r["kind"] == "video" else "photos"
    c = db.conn()
    c.execute(f"UPDATE {table} SET {','.join(f'{k}=?' for k in fields)} WHERE key=?",
              list(fields.values()) + [r["key"]])
    c.commit()


class Helper:
    def __init__(self):
        self.lock = threading.Lock()
        self.start_lock = threading.Lock()
        self.thread: threading.Thread | None = None
        self.stop_flag = threading.Event()
        self.go_on = threading.Event()
        self.browser_name: str | None = None
        self.s = self._blank()

    @staticmethod
    def _blank() -> dict:
        return {"state": "idle", "message": "", "year": None, "month": None, "total": 0, "done": 0,
                "trashed": 0, "already": 0, "not_found": 0, "skipped": 0, "failed": 0, "current": "", "log": [],
                "paused_kind": "photo",
                "log_file": None}

    # ------------------------------------------------------------------ status
    def busy(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    def status(self) -> dict:
        with self.lock:
            d = dict(self.s)
            d["log"] = list(self.s["log"][-40:])
        d["browser_open"] = _port_open()
        d["browser"] = self.browser_name or (find_browser(config.load_settings().get("helper_browser", "auto"))
                                             or ("", ""))[0]
        return d

    def _set(self, **kw):
        with self.lock:
            self.s.update(kw)

    def _log(self, msg: str):
        with self.lock:
            self.s["log"].append(time.strftime("%H:%M:%S ") + msg)
            self.s["log"] = self.s["log"][-300:]
            self.s["message"] = msg

    # ------------------------------------------------------------------ browser
    def open_browser(self) -> str:
        if _port_open():
            return "The helper's browser window is already open."
        found = find_browser(config.load_settings().get("helper_browser", "auto"))
        if not found:
            raise RuntimeError("Couldn't find Chrome or Edge on this computer. Install one of them "
                               "to use the delete helper.")
        self.browser_name, exe = found
        PROFILE_DIR.mkdir(parents=True, exist_ok=True)
        args = [exe, f"--remote-debugging-port={PORT}", f"--user-data-dir={PROFILE_DIR}",
                "--no-first-run", "--no-default-browser-check"]
        args += [a for a in os.environ.get("PHOTOCURATOR_BROWSER_ARGS", "").split() if a]
        args.append("https://photos.google.com/")
        subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(40):
            if _port_open():
                break
            time.sleep(0.25)
        return (f"Opened a separate {self.browser_name} window. Sign in to Google Photos there if it asks "
                "(only needed the first time).")

    # ------------------------------------------------------------------ run control
    def start(self, year: int, month: int | str | None) -> None:
        with self.start_lock:
            self._start(year, month)

    def _start(self, year: int, month: int | str | None) -> None:
        if self.busy():
            raise RuntimeError("The delete helper is already running.")
        if not _port_open():
            raise RuntimeError("Open the helper's browser window first.")
        rows = ready_rows(year, month)
        if not rows:
            raise RuntimeError("Nothing confirmed is waiting. Confirm a month's Delete list "
                               "(or the Videos list) first.")
        self.stop_flag.clear()
        self.go_on.clear()
        with self.lock:
            self.s = self._blank()
            self.s.update(state="running", year=year, month=month, total=len(rows))
        self.thread = threading.Thread(target=self._run, args=(year, month), daemon=True)
        self.thread.start()

    def resume(self) -> None:
        self.go_on.set()

    def stop(self) -> None:
        self.stop_flag.set()
        self.go_on.set()

    # ------------------------------------------------------------------ the work
    def _run(self, year: int, month: int | str | None) -> None:
        touched_months: set[int] = set()
        trial_done: set[str] = set()   # "photo" / "video" / "stack": the pause after the first 3 happened
        kind_trashed = {"photo": 0, "video": 0, "stack": 0}
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self._set(state="error")
            from .ai import SETUP_SCRIPT
            self._log(f"Playwright isn't installed. Run {SETUP_SCRIPT} again.")
            return
        log_path = outputs.year_dir(year, config.load_settings()) / \
            f"{datetime.now():%Y-%m-%d} Delete helper log.csv"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        new_file = not log_path.exists()
        self._set(log_file=str(log_path))
        fails = gone_run = perm_run = 0
        early = False  # stopped by a safety check (the state and log say why)
        try:
            with open(log_path, "a", newline="", encoding="utf-8-sig") as lf, sync_playwright() as pw:
                w = csv.writer(lf)
                if new_file:
                    w.writerow(["Time", "Month", "File", "Taken", "Result", "Detail", "Google Photos link"])
                browser = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{PORT}")
                ctx = browser.contexts[0] if browser.contexts else browser.new_context()
                page = ctx.new_page()
                page.set_default_timeout(15000)
                rows = ready_rows(year, month)
                self._set(total=len(rows))
                nv = sum(1 for r in rows if r["kind"] == "video")
                self._log(f"Starting: {config.plural(len(rows) - nv, 'confirmed photo')}" + (f" and {config.plural(nv, 'video')}." if nv else "."))
                for i, r in enumerate(rows):
                    if self.stop_flag.is_set():
                        self._log("Stopped by you.")
                        break
                    if not _still_eligible(r):
                        self._bump("skipped", r, "no longer on a confirmed Delete list", w)
                        continue
                    self._set(current=r["name"], done=i)
                    try:
                        result, detail = self._trash_one(page, r["gp_url"])
                    except Exception as e:  # noqa: BLE001
                        result, detail = "unverified", f"{e.__class__.__name__}: {str(e)[:120]}"
                    now = datetime.now().isoformat(timespec="seconds")
                    if result != "already_gone":
                        gone_run = 0
                    if result != "permanent":
                        perm_run = 0
                    if result == "trashed":
                        _upd(r, done=1, trash_result="trashed", trashed_at=now)
                        if r["kind"] == "photo":
                            touched_months.add(r["month"])
                        kind_trashed[r["kind"]] += 1
                        if detail == STACK_DETAIL:
                            kind_trashed["stack"] += 1
                        fails = 0
                        self._bump("trashed", r, detail or "moved to Trash", w)
                    elif result == "already_gone":
                        # You deleted it yourself already: count it as done and carry on.
                        _upd(r, done=1, trash_result="already gone", trashed_at=now)
                        if r["kind"] == "photo":
                            touched_months.add(r["month"])
                        fails = 0
                        gone_run += 1
                        self._bump("already", r, detail, w)
                        # Stricter before anything has been trashed: a run that starts with only
                        # "gone" photos more likely means the page isn't what we expect.
                        limit = MAX_GONE_IN_A_ROW if self.s["trashed"] else 5
                        if gone_run >= limit:
                            self._log(f"Stopped: {gone_run} photos in a row were already gone, which is unusual. "
                                      "Check the browser window shows your Google Photos, then start again.")
                            self._set(state="stopped")
                            early = True
                            break
                    elif result == "permanent":
                        # Never confirmed. Skip this photo; several in a row usually means Trash is full.
                        _upd(r, trash_result="asked to delete permanently")
                        perm_run += 1
                        self._bump("skipped", r, detail, w)
                        if perm_run >= MAX_PERMANENT_IN_A_ROW:
                            self._log("Stopped: Google kept asking to delete permanently (your Trash may be full). "
                                      "Nothing was deleted permanently.")
                            self._set(state="stopped")
                            early = True
                            break
                    elif result in ("signed_out", "blocked"):
                        self._bump("failed", r, detail, w)
                        self._log({"signed_out": "Stopped: the window isn't signed in to Google Photos. "
                                                 "Sign in there and start again.",
                                   "blocked": "Stopped: Google showed an unusual-traffic or error page. "
                                              "Wait a while before trying again."}[result])
                        self._set(state="stopped")
                        early = True
                        break
                    elif result == "not_found":
                        _upd(r, trash_result="not found")
                        self._bump("not_found", r, detail, w)
                    else:
                        fails += 1
                        _upd(r, trash_result="unverified")
                        self._bump("failed", r, detail, w)
                        if fails >= MAX_FAILS_IN_A_ROW:
                            self._log(f"Stopped after {fails} photos in a row couldn't be confirmed. "
                                      "Check the browser window; Google may have changed its page.")
                            self._set(state="stopped")
                            early = True
                            break
                    lf.flush()
                    self._set(done=i + 1)
                    # Pause after the first 3 photos, again after the first 3 videos, and again after the
                    # first 3 photos taken out of a stack.
                    k = "stack" if detail == STACK_DETAIL else r["kind"]
                    if (result == "trashed" and kind_trashed[k] == TRIAL and k not in trial_done
                            and i + 1 < len(rows)):
                        trial_done.add(k)
                        self.go_on.clear()
                        self._set(state="paused", paused_kind=k)
                        self._log(f"Paused after the first {TRIAL} stacked photos. Check that Trash holds only "
                                  "photos from your list (the photos they were stacked with stay unless they "
                                  "were on your list too), then press Continue."
                                  if k == "stack" else
                                  f"Paused after the first {TRIAL} {k}s. Check them in Google Photos Trash "
                                  "(photos.google.com/trash), then press Continue.")
                        self.go_on.wait()
                        if self.stop_flag.is_set():
                            self._log("Stopped by you.")
                            break
                        self._set(state="running")
                        self._log("Continuing.")
                    time.sleep(random.uniform(1.2, 2.4))  # a human-ish pace
                try:
                    page.close()  # also when it stopped early, so no half-done tab is left open
                except Exception:
                    pass
                if early:
                    return
            st = self.s
            self._log(f"Finished: {st['trashed']} moved to Trash, {st['already']} already gone, "
                      f"{st['not_found']} not found, {st['failed']} not confirmed, {st['skipped']} skipped.")
            self._set(state="done" if not self.stop_flag.is_set() else "stopped", current="")
        except Exception as e:  # noqa: BLE001
            self._log(f"Stopped with an error: {e.__class__.__name__}: {str(e)[:200]}")
            self._set(state="error")
        finally:
            s = config.load_settings()
            for m in touched_months:
                try:
                    outputs.write_month(year, m, s)
                except Exception:
                    pass
            try:
                outputs.write_year(year, s)
            except Exception:
                pass

    def _bump(self, field: str, r, detail: str, w) -> None:
        with self.lock:
            self.s[field] += 1
        label = {"trashed": "Moved to Trash", "already": "Already gone", "not_found": "Not found",
                 "failed": "Not confirmed", "skipped": "Skipped"}[field]
        w.writerow([datetime.now().isoformat(timespec="seconds"), config.MONTH_NAMES[r["month"] - 1],
                    r["name"], r["taken"], label, detail, r["gp_url"] or ""])
        self._log(f"{label}: {r['name']}" + (f" ({detail})" if detail and field != "trashed" else ""))

    # ------------------------------------------------------------------ one photo
    def _trash_one(self, page, url: str) -> tuple[str, str]:
        if not url or not any(url.startswith(p) for p in ALLOWED_PREFIXES):
            return "not_found", "no Google Photos link"
        pid = url.rstrip("/").rsplit("/", 1)[-1]
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=45000)
        except Exception as e:  # noqa: BLE001
            return "unverified", f"page didn't load ({e.__class__.__name__})"
        state = self._open_state(page, pid, 20.0)
        if state == "signed_out":
            return "signed_out", "not signed in"
        if state == "blocked":
            return "blocked", "unusual-traffic page"
        if state == "trash":
            return "already_gone", "already in Google Photos Trash"
        if state == "gone":
            return "already_gone", "no longer in Google Photos"
        if state != "photo":
            return "unverified", "photo didn't open"
        page.wait_for_timeout(500)
        if self._in_trash(page):  # last check: never press delete on a photo that's already in Trash
            return "already_gone", "already in Google Photos Trash"
        page.keyboard.press("#")  # Google Photos shortcut: move the open photo to Trash
        outcome = self._outcome(page, pid, 4.0)
        if outcome == "none":
            # Fallback: the Delete button in the photo's toolbar.
            for loc in page.locator('[aria-label="Delete"], [aria-label^="Move to trash" i], '
                                    '[aria-label^="Move to bin" i]').all():
                try:
                    if loc.is_visible():
                        loc.click()
                        outcome = self._outcome(page, pid, 4.0)
                        break
                except Exception:
                    continue
        stacked = False
        if outcome == "stack":
            # Google grouped this photo with others and asks "All N photos" or "Current photo only".
            # Only the photo you confirmed goes, so always "Current photo only".
            choice = self._stack_choice(page)
            if choice is None:
                return "unverified", "Google's stack question closed before an answer"
            if _PERMANENT.search(self._popup_text(choice)):
                page.keyboard.press("Escape")  # never confirm a permanent delete
                return "permanent", "Google offered only permanent deletion; left alone"
            try:
                choice.click(timeout=5000)
            except Exception:  # noqa: BLE001
                page.keyboard.press("Escape")  # close the question without answering it
                return "unverified", "couldn't click Current photo only"
            stacked = True
            outcome = self._outcome(page, pid, 8.0, allow_stack=False)
        if outcome == "dialog":
            dlg = self._dialog(page)
            text = dlg.inner_text() if dlg else ""
            if _PERMANENT.search(text):
                page.keyboard.press("Escape")  # never confirm a permanent delete
                return "permanent", "Google offered only permanent deletion; left alone"
            btn = dlg.get_by_role("button", name=_MOVE_BTN).first if dlg else None
            if not btn or not btn.count():
                page.keyboard.press("Escape")
                return "unverified", "unexpected dialog"
            btn.click()
            outcome = self._outcome(page, pid, 8.0, allow_dialog=False, allow_stack=False)
        if outcome in ("snackbar", "left"):
            return "trashed", STACK_DETAIL if stacked else ""
        if self._stack_choice(page) is not None:
            page.keyboard.press("Escape")  # the stack question is still open: answer nothing
            return "unverified", "Google's stack question didn't close"
        return "unverified", "no sign the photo moved to Trash"

    @staticmethod
    def _stack_choice(page):
        """The visible "Current photo only" choice Google shows for a stacked photo, or None.
        It's a menu item (<li role="menuitem" aria-label="Current photo only">); the label text inside
        it ignores the mouse, so the item itself is what gets found and clicked."""
        try:
            for role in ("menuitem", "menuitemradio", "option", "button"):
                for loc in page.get_by_role(role, name=_STACK_ONE).all():
                    if loc.is_visible():
                        return loc
        except Exception:
            pass
        return None

    @staticmethod
    def _popup_text(loc) -> str:
        """The text of the question box around a choice (to check it isn't a permanent delete).
        The nearest box that holds the question (ends in "?"); if none is found, the whole page, so
        any "permanent" wording anywhere means the helper answers nothing."""
        try:
            return loc.evaluate("""e => { let p = e;
                for (let i = 0; i < 12 && p.parentElement; i++) {
                    p = p.parentElement;
                    if ((p.innerText || '').includes('?')) return p.innerText;
                }
                return document.body.innerText || ''; }""")
        except Exception:
            return "permanent?"  # couldn't read it: treat as unsafe

    @staticmethod
    def _in_trash(page) -> bool:
        if "/trash" in page.url:
            return True
        try:
            for b in page.get_by_role("button", name=_TRASH_BTN).all():
                if b.is_visible():
                    return True
        except Exception:
            pass
        return False

    def _open_state(self, page, pid: str, seconds: float) -> str:
        """What the photo's link opened: photo | trash | gone | signed_out | blocked | timeout."""
        end = time.time() + seconds
        while time.time() < end:
            try:
                u = page.url
                if "accounts.google." in u or "/about" in u:
                    return "signed_out"
                if "/sorry/" in u:
                    return "blocked"
                if "/trash" in u:
                    return "trash"
                if pid not in u:
                    return "gone"          # Google sent us somewhere else: the photo doesn't exist
                if page.evaluate(_PHOTO_VISIBLE_JS):
                    return "trash" if self._in_trash(page) else "photo"
                msg = page.get_by_text(_GONE).first
                if msg.count() and msg.is_visible():
                    return "gone"
            except Exception:
                pass                       # page still loading or navigating
            time.sleep(0.25)
        return "timeout"

    @staticmethod
    def _dialog(page):
        for role in ("dialog", "alertdialog"):
            for d in page.get_by_role(role).all():
                try:
                    if d.is_visible():
                        return d
                except Exception:
                    continue
        return None

    def _outcome(self, page, pid: str, seconds: float, allow_dialog: bool = True, allow_stack: bool = True) -> str:
        end = time.time() + seconds
        while time.time() < end:
            try:
                u = page.url
                if pid not in u:
                    # Google Photos moved on to the next photo. A sign-in or error page is no proof.
                    if not any(u.startswith(p) for p in ALLOWED_PREFIXES) or "/about" in u:
                        return "none"
                    return "left"
                snack = page.get_by_text(_SNACK).first
                if snack.count() and snack.is_visible():
                    return "snackbar"
                if allow_stack and self._stack_choice(page) is not None:
                    return "stack"
                if allow_dialog:
                    d = self._dialog(page)
                    if d is not None and (d.get_by_role("button", name=_MOVE_BTN).count()
                                          or _PERMANENT.search(d.inner_text())):
                        return "dialog"
            except Exception:
                pass
            time.sleep(0.15)
        return "none"


HELPER = Helper()
