"""Travel folders: one per country, and one per province/state of your home country
other than your home region, for each year. Made for laying out printed travel books.

<Output>/<year>/Travel/
    Portugal/
        Portugal 2024.html   day by day: date, cities, thumbnails, print picks and book picks marked
        Photo list.csv
        Photos/              full-resolution JPEGs named "2024-08-14 IMG_1234.jpg" (sorted by date)
        Book/                only the photos you picked for the travel book (in the app)
        thumbnails/
    California/ ...

Home is set in Settings; left empty, it is where most of your photos were taken.

Which photos: everything taken there except photos on the Delete list and screenshots.
Where a photo was taken comes from its GPS. Photos without GPS are placed by the photos
taken just before and after them (same place on both sides within 36 hours, or one side
within 3 hours). Places with fewer than "travel_min_photos" photos are skipped.
"""
from __future__ import annotations

import csv
import html
import os
import re
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from . import config, countries, db, imaging, outputs

HOME = "\x00home"
BOOK = "Book"
_BOOK_LOCK = threading.Lock()
_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def folder_name(label: str) -> str:
    return _BAD.sub("_", label).strip(" .") or "Unknown"


def travel_dir(year: int, s: dict) -> Path:
    return outputs.year_dir(year, s) / "Travel"


def home(s: dict) -> tuple[str, str]:
    """(country code, region) of home: from Settings, or else worked out from the photos.

    Home is where photos were taken in the most different months: a trip can produce more
    photos than a whole year at home, but it only covers a week or two."""
    cc = (s.get("home_country") or "").strip().upper()
    region = (s.get("home_region") or "").strip()
    c, tok = db.conn(), db.current_token()
    spread = ("COUNT(DISTINCT substr(taken, 1, 7)) DESC, COUNT(DISTINCT substr(taken, 1, 10)) DESC, "
              "COUNT(*) DESC")
    if not cc:
        r = c.execute(f"SELECT cc FROM photos WHERE seen=? AND cc IS NOT NULL AND cc<>'' "
                      f"GROUP BY cc ORDER BY {spread} LIMIT 1", (tok,)).fetchone()
        cc = r["cc"] if r else ""
    if cc and not region:
        r = c.execute(f"SELECT admin1 FROM photos WHERE seen=? AND cc=? AND admin1 IS NOT NULL "
                      f"AND admin1<>'' GROUP BY admin1 ORDER BY {spread} LIMIT 1", (tok, cc)).fetchone()
        region = r["admin1"] if r else ""
    return cc, region


def home_label(s: dict) -> str:
    cc, region = home(s)
    if not cc:
        return ""
    return ", ".join(x for x in (region, countries.name(cc)) if x)


def _label(cc: str | None, admin1: str | None, hm: tuple[str, str]) -> str | None:
    if not cc:
        return None
    if cc.upper() == hm[0]:
        region = (admin1 or "").strip()
        if not region or region.lower() == hm[1].lower():
            return HOME
        return region
    return countries.name(cc)


def groups(year: int, s: dict | None = None) -> dict[str, list]:
    """{place label: [rows in time order]} for the year's travel places."""
    s = s or config.load_settings()
    rows = db.conn().execute(
        f"SELECT *, {db.FINAL_SQL} AS final FROM photos WHERE seen=? AND year=? AND analyzed=? "
        "AND error IS NULL ORDER BY taken", (db.current_token(), year, config.ANALYSIS_VERSION)).fetchall()
    times = [datetime.fromisoformat(r["taken"]) for r in rows]
    hm = home(s)
    labels = [_label(r["cc"], r["admin1"], hm) for r in rows]
    known = [i for i, lab in enumerate(labels) if lab is not None]
    # Fill photos without GPS from their neighbours in time.
    filled = list(labels)
    k = 0
    for i, lab in enumerate(labels):
        if lab is not None:
            continue
        while k < len(known) and known[k] < i:
            k += 1
        prev_i = known[k - 1] if k > 0 else None
        next_i = known[k] if k < len(known) else None
        dp = (times[i] - times[prev_i]).total_seconds() / 3600 if prev_i is not None else None
        dn = (times[next_i] - times[i]).total_seconds() / 3600 if next_i is not None else None
        if prev_i is not None and next_i is not None and labels[prev_i] == labels[next_i] and dp + dn <= 36:
            filled[i] = labels[prev_i]
        elif dp is not None and dp <= 3 and (dn is None or dn > 3):
            filled[i] = labels[prev_i]
        elif dn is not None and dn <= 3 and (dp is None or dp > 3):
            filled[i] = labels[next_i]
    out: dict[str, list] = {}
    for r, lab in zip(rows, filled):
        if not lab or lab == HOME:
            continue
        if r["final"] == "delete" or r["screenshot_hint"]:
            continue
        out.setdefault(lab, []).append(r)
    minimum = int(s.get("travel_min_photos") or 1)
    return {k: v for k, v in sorted(out.items(), key=lambda kv: kv[1][0]["taken"]) if len(v) >= minimum}


def summary(year: int, s: dict | None = None) -> list[dict]:
    s = s or config.load_settings()
    res = []
    for label, rows in groups(year, s).items():
        cities = _cities(rows)
        cover = max(rows, key=lambda r: (r["final"] == "print", r["aes"] or 0))
        res.append({"place": label, "count": len(rows), "first": rows[0]["taken"][:10],
                    "last": rows[-1]["taken"][:10], "days": len({r["taken"][:10] for r in rows}),
                    "cities": cities[:6], "cover": cover["kh"],
                    "prints": sum(1 for r in rows if r["final"] == "print"), "trips": len(trips(rows)),
                    "book": sum(1 for r in rows if r["in_book"]),
                    "folder": str(travel_dir(year, s) / folder_name(label))})
    return res


def place_detail(year: int, label: str, s: dict | None = None) -> dict:
    """The place's photos in order, each with its visit and day number."""
    rows = groups(year, s).get(label, [])
    out = []
    visits = trips(rows)
    for v_i, visit in enumerate(visits, 1):
        start = datetime.fromisoformat(visit[0]["taken"][:10])
        for r in visit:
            out.append((r, v_i, (datetime.fromisoformat(r["taken"][:10]) - start).days + 1))
    return {"place": label, "visits": len(visits), "items": out}


# ---------------------------------------------------------------- travel book
def book_dir(year: int, label: str, s: dict) -> Path:
    return travel_dir(year, s) / folder_name(label) / BOOK


def _unique(dest_dir: Path, name: str) -> Path:
    stem, ext = os.path.splitext(name)
    p, n = dest_dir / name, 2
    while p.exists():
        p, n = dest_dir / f"{stem} {n}{ext}", n + 1
    return p


def _copy_to_book(r, dest_dir: Path) -> Path:
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = _unique(dest_dir, outputs.print_name(r))
    src = Path(r["travel_copy"]) if r["travel_copy"] else None
    if src and src.exists():
        shutil.copy2(src, dest)            # already a full-size JPEG
    else:
        imaging.make_print_copy(r["path"], dest)
    return dest


def _remove_ours(path: str | None, base: Path) -> None:
    """Delete a copy we made in a Book folder (never anything else)."""
    if not path:
        return
    p = Path(path)
    try:
        if p.exists() and p.parent.name == BOOK and base.resolve() in p.resolve().parents:
            p.unlink()
    except OSError:
        pass


def set_book(year: int, key: str, on: bool, s: dict | None = None) -> dict:
    """Add a photo to (or take it out of) its place's Book folder."""
    s = s or config.load_settings()
    with _BOOK_LOCK:
        gs = groups(year, s)
        label, row = None, None
        for lab, rows in gs.items():
            for r in rows:
                if r["key"] == key:
                    label, row = lab, r
                    break
            if row is not None:
                break
        if row is None:
            raise ValueError("This photo isn't in a travel folder.")
        bdir = book_dir(year, label, s)
        if on:
            cur = Path(row["book_copy"]) if row["book_copy"] else None
            if not (cur and cur.exists() and cur.parent.resolve() == bdir.resolve()):
                dest = _copy_to_book(row, bdir)
                db.update(key, in_book=1, book_copy=str(dest))
            else:
                db.update(key, in_book=1)
        else:
            _remove_ours(row["book_copy"], travel_dir(year, s))
            db.update(key, in_book=0, book_copy=None)
        count = sum(1 for r in gs[label] if (r["in_book"] if r["key"] != key else on))
    return {"place": label, "in_book": bool(on), "book": count}


def _sync_books(year: int, gs: dict, s: dict, log=print) -> None:
    base = travel_dir(year, s)
    with _BOOK_LOCK:
        in_group = {r["key"]: (lab, r) for lab, rows in gs.items() for r in rows}
        for r in db.conn().execute("SELECT key, in_book, book_copy FROM photos WHERE year=? AND book_copy IS NOT NULL",
                                   (year,)).fetchall():
            ok = (r["in_book"] and r["key"] in in_group and Path(r["book_copy"]).exists()
                  and Path(r["book_copy"]).parent.resolve()
                  == book_dir(year, in_group[r["key"]][0], s).resolve())
            if not ok:
                _remove_ours(r["book_copy"], base)
                db.update(r["key"], book_copy=None)
        for lab, rows in gs.items():
            for r in rows:
                if not r["in_book"]:
                    continue
                cur = db.conn().execute("SELECT book_copy FROM photos WHERE key=?", (r["key"],)).fetchone()
                if cur["book_copy"] and Path(cur["book_copy"]).exists():
                    continue
                try:
                    dest = _copy_to_book(r, book_dir(year, lab, s))
                    db.update(r["key"], book_copy=str(dest))
                except Exception as e:  # noqa: BLE001
                    log(f"Book copy failed: {r['name']}: {e}")


TRIP_GAP_DAYS = 4


def trips(rows) -> list[list]:
    """Splits a place's photos into separate visits (a gap of more than 4 days starts a new one)."""
    out: list[list] = []
    for r in rows:
        if out and (datetime.fromisoformat(r["taken"]) - datetime.fromisoformat(out[-1][-1]["taken"])).days > TRIP_GAP_DAYS:
            out.append([r])
        elif out:
            out[-1].append(r)
        else:
            out.append([r])
    return out


def _cities(rows) -> list[str]:
    seen: dict[str, int] = {}
    for r in rows:
        if r["place"]:
            c = r["place"].rsplit(",", 1)[0].strip()
            seen[c] = seen.get(c, 0) + 1
    return [c for c, _ in sorted(seen.items(), key=lambda kv: -kv[1])]


def _fmt_range(a: str, b: str) -> str:
    da, db_ = datetime.fromisoformat(a), datetime.fromisoformat(b)
    if da.date() == db_.date():
        return da.strftime("%d %B %Y").lstrip("0")
    if da.year == db_.year and da.month == db_.month:
        return f"{da.day}–{db_.day} {da:%B %Y}"
    return f"{da.day} {da:%B} – {db_.day} {db_:%B %Y}"


def write_travel(year: int, s: dict | None = None, log=print) -> dict:
    s = s or config.load_settings()
    base = travel_dir(year, s)
    gs = groups(year, s)
    wanted_keys = {r["key"] for rows in gs.values() for r in rows}

    # Remove our own copies of photos that no longer belong to a travel folder.
    for r in db.conn().execute("SELECT key, travel_copy FROM photos WHERE year=? AND travel_copy IS NOT NULL",
                               (year,)).fetchall():
        p = Path(r["travel_copy"])
        if r["key"] in wanted_keys and p.exists():
            continue
        try:
            if p.exists() and base.resolve() in p.resolve().parents and p.parent.name == "Photos":
                p.unlink()
        except OSError:
            pass
        db.update(r["key"], travel_copy=None)

    todo = []
    for label, rows in gs.items():
        pdir = base / folder_name(label) / "Photos"
        pdir.mkdir(parents=True, exist_ok=True)
        used = {p.name.lower() for p in pdir.iterdir()}
        for r in rows:
            cur = Path(r["travel_copy"]) if r["travel_copy"] else None
            if cur and cur.exists() and cur.parent.resolve() == pdir.resolve():
                continue
            name = outputs.print_name(r)
            stem, ext = os.path.splitext(name)
            n = 2
            while name.lower() in used:
                name, n = f"{stem} {n}{ext}", n + 1
            used.add(name.lower())
            todo.append((r, pdir / name))

    if todo:  # always full-resolution copies
        log(f"Travel: copying {config.plural(len(todo), 'photo')} into {config.plural(len(gs), 'place folder')}…")

        def one(item):
            r, dest = item
            try:
                imaging.make_print_copy(r["path"], dest)
                return r["key"], str(dest), None
            except Exception as e:  # noqa: BLE001
                return r["key"], None, f"{r['name']}: {e}"

        with ThreadPoolExecutor(max_workers=min(6, os.cpu_count() or 2)) as ex:
            results = list(ex.map(one, todo))
        db.update_many([(k, {"travel_copy": p}) for k, p, err in results if p])
        for _, _, err in results:
            if err:
                log("Travel copy failed: " + err)

    # Book folders, then pages, lists and thumbnails (re-read so the new copies are linked).
    _sync_books(year, groups(year, s), s, log)
    gs = groups(year, s)
    for label, rows in gs.items():
        _write_place(year, label, base / folder_name(label), rows)

    # Folders for places that no longer qualify: remove only what we made.
    if base.exists():
        names = {folder_name(lab) for lab in gs}
        for d in base.iterdir():
            if not d.is_dir() or d.name in names:
                continue
            if any((d / sub).exists() and any((d / sub).iterdir()) for sub in ("Photos", BOOK)):
                continue
            ours = all(c.name in ("Photos", BOOK, "thumbnails", "Photo list.csv") or c.suffix == ".html"
                       for c in d.iterdir())
            if ours:
                shutil.rmtree(d, ignore_errors=True)
    return {"places": len(gs), "photos": len(wanted_keys)}


def _write_place(year: int, label: str, pdir: Path, rows: list) -> None:
    tdir = pdir / "thumbnails"
    tdir.mkdir(parents=True, exist_ok=True)
    keep = set()
    for r in rows:
        src, dst = imaging.thumb_path(r["kh"]), tdir / f"{r['kh']}.jpg"
        keep.add(dst.name)
        if src.exists() and not dst.exists():
            shutil.copy2(src, dst)
    for f in tdir.glob("*.jpg"):
        if re.fullmatch(r"[0-9a-f]{16}\.jpg", f.name) and f.name not in keep:
            f.unlink()

    e = html.escape
    visits = trips(rows)
    sections = []
    csv_rows = []
    days_total = 0
    for v_i, visit in enumerate(visits, 1):
        days: dict[str, list] = {}
        for r in visit:
            days.setdefault(r["taken"][:10], []).append(r)
        days_total += len(days)
        start = datetime.fromisoformat(visit[0]["taken"][:10])
        if len(visits) > 1:
            sections.append(f"<h2 style='margin-top:40px'>Visit {v_i}<span class='n'>"
                            f"{e(_fmt_range(visit[0]['taken'], visit[-1]['taken']))}</span></h2>")
        sections.extend(_day_sections(days, start, csv_rows, v_i if len(visits) > 1 else None))
    cities = _cities(rows)
    picks = sum(1 for r in rows if r["final"] == "print")
    in_book = sum(1 for r in rows if r["in_book"])
    sub = e(f"{_fmt_range(rows[0]['taken'], rows[-1]['taken'])}. {config.plural(len(rows), 'photo')} over {config.plural(days_total, 'day')}"
            + (f" in {len(visits)} visits" if len(visits) > 1 else "")
            + (f", {picks} print picks" if picks else "")
            + (f", {in_book} in the book" if in_book else "") + ".")
    if cities:
        sub += "<br>" + e(", ".join(cities[:12]))
    _finish_page(year, label, pdir, sub, sections, csv_rows)


def _day_sections(days: dict, start: datetime, csv_rows: list, visit: int | None) -> list[str]:
    e = html.escape
    out = []
    for day, drows in days.items():
        d = datetime.fromisoformat(day)
        n = (d - start).days + 1
        cities = _cities(drows)
        cards = []
        for r in drows:
            copy = Path(r["travel_copy"]).name if r["travel_copy"] else None
            tags = (["<span class='tag bk'>In the book</span>"] if r["in_book"] else []) + \
                   (["<span class='tag pk'>Print pick</span>"] if r["final"] == "print" else [])
            star = f"<div class='why'>{''.join(tags)}</div>" if tags else ""
            link = (f"<a href='Photos/{quote(copy)}'>Full-size copy</a>" if copy
                    else f"<a href='{e(outputs.file_url(r['path']))}'>Original file</a>")
            gp, gpl = outputs.gp_link(r)
            cards.append(
                f"<div class='card{' book' if r['in_book'] else ''}'><a class='shot' href='Photos/{quote(copy) if copy else ''}'>"
                f"<img loading='lazy' src='thumbnails/{r['kh']}.jpg' alt=''></a>"
                f"<div class='nm'>{e(r['name'])}</div><div class='dt'>{datetime.fromisoformat(r['taken']):%H:%M}"
                f"{', ' + e(r['place'].rsplit(',', 1)[0]) if r['place'] else ''}</div>{star}"
                f"<div class='links'>{link}<a href='{e(gp)}' target='_blank'>{gpl}</a></div></div>")
            csv_rows.append([visit or 1, n, day, r["taken"][11:16], r["name"], r["place"] or "",
                             "yes" if r["in_book"] else "",
                             "yes" if r["final"] == "print" else "", f"{r['aes']:.1f}" if r["aes"] else "",
                             r["travel_copy"] or "", r["gp_url"] or ""])
        out.append(
            f"<section><h2>Day {n}<span class='n'>{d:%A} {d.day} {d:%B}</span></h2>"
            f"<p class='hint'>{e(', '.join(cities)) if cities else '&nbsp;'}</p>"
            f"<div class='grid'>{''.join(cards)}</div></section>")
    return out


def _finish_page(year: int, label: str, pdir: Path, sub: str, sections: list, csv_rows: list) -> None:
    page = outputs._page(f"{label} {year}", sub, "".join(sections))
    page = page.replace("</style>", ".card.book{border-color:var(--ok);box-shadow:inset 0 0 0 1px var(--ok)}"
                        ".tag.pk{color:var(--frame)}.tag.bk{color:var(--ok)}</style>")
    tmp = pdir / f"{folder_name(label)} {year}.tmp"
    tmp.write_text(page, encoding="utf-8")
    os.replace(tmp, pdir / f"{folder_name(label)} {year}.html")
    with open(pdir / "Photo list.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["Visit", "Day", "Date", "Time", "File", "Place", "In the book", "Print pick", "Aesthetic (1-10)",
                    "Full-size copy", "Google Photos link"])
        w.writerows(csv_rows)
