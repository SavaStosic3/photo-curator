"""Writes the month folders: Delete list, Print list, a report page, and print-ready copies.

<Output>/<year>/
    <year> overview.html
    March/
        March 2024.html        thumbnails, reasons, and links to each photo (Google Photos or the file)
        Delete list.csv
        Print list.csv
        Print/                 full-resolution JPEGs, ready to upload to a print lab
        thumbnails/
Nothing outside the output folder is changed. Your photos are only read; the one exception
is when you press "Move to Recycle Bin / Trash" on a confirmed Delete list (trash.py).
"""
from __future__ import annotations

import csv
import html
import io
import os
import re
import shutil
import threading
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from . import config, db, imaging, metrics

_FINAL = db.FINAL_SQL
# One writer at a time: a page can be refreshed after your clicks while a run writes the same folder.
WRITE_LOCK = threading.RLock()


def year_dir(year: int, s: dict) -> Path:
    return Path(s["output_dir"]) / str(year)


def month_dir(year: int, month: int, s: dict) -> Path:
    return year_dir(year, s) / config.MONTH_NAMES[month - 1]


def final_rows(year: int, month: int, decision: str) -> list:
    order = "print_score DESC" if decision == "print" else "taken"
    return db.conn().execute(
        f"SELECT *, {_FINAL} AS final FROM photos WHERE seen=? AND year=? AND month=? "
        f"AND {_FINAL}=? ORDER BY {order}",
        (db.current_token(), year, month, decision)).fetchall()


def source_and_reason(r) -> tuple[str, str]:
    if r["user_decision"]:
        return "You", "Your choice"
    return "Auto", r["auto_reason"] or ""


def nice_date(iso: str) -> str:
    try:
        d = datetime.fromisoformat(iso)
        return d.strftime("%a %d %b %Y, %H:%M").replace(" 0", " ")
    except (TypeError, ValueError):
        return iso or ""


def gp_link(r) -> tuple[str, str]:
    """Where to open the photo: its Google Photos page, a Google Photos search, or the file."""
    if r["gp_url"]:
        return r["gp_url"], "Open in Google Photos"
    if db.source_of(r) == "google":
        return ("https://photos.google.com/search/" + quote(os.path.splitext(r["name"])[0]),
                "Search Google Photos")
    return file_url(r["path"]), "Open file"


def file_url(path: str) -> str:
    return Path(path).resolve().as_uri() if path else "#"


def print_name(r) -> str:
    d = (r["taken"] or "")[:10]
    stem = re.sub(r'[<>:"/\\|?*]', "_", os.path.splitext(r["name"])[0])
    return f"{d} {stem}.jpg".strip()


# ---------------------------------------------------------------------------
CSS = """
:root{--paper:#e6e8e3;--sheet:#f7f7f3;--ink:#1a1d1f;--graphite:#5f676b;--line:#cfd2cb;--marker:#c23a2b;--frame:#20507b;--ok:#2f6b4f;
--display:"Bahnschrift","DIN Alternate","Avenir Next Condensed","Roboto Condensed","Arial Narrow",sans-serif}
*{box-sizing:border-box}body{margin:0;font:14px/1.45 "Segoe UI Variable Text","Segoe UI",system-ui,-apple-system,BlinkMacSystemFont,Roboto,"Helvetica Neue",sans-serif;color:var(--ink);background:var(--paper)}
header{padding:28px 36px 6px}h1{font:600 38px/1.05 var(--display);margin:0 0 6px}
.sub{color:var(--graphite)}main{padding:4px 36px 48px}h2{font:600 22px var(--display);margin:30px 0 2px}
h2 .n{font-weight:400;color:var(--graphite);margin-left:8px}
.hint{color:var(--graphite);font-size:13px;margin:0 0 14px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:16px}
.card{background:var(--sheet);border:1px solid var(--line);border-radius:4px;padding:8px 8px 10px;display:flex;flex-direction:column;gap:4px}
.shot{position:relative;display:block;aspect-ratio:4/3;overflow:hidden;background:#2a2e31;border-radius:2px}
.shot img{width:100%;height:100%;object-fit:cover;display:block}
.shot svg{position:absolute;inset:0;width:100%;height:100%;pointer-events:none}
.shot path{fill:none;stroke-linecap:round;stroke-linejoin:round;vector-effect:non-scaling-stroke}
.del .shot path{stroke:var(--marker);stroke-width:5;opacity:.92}.prt .shot path{stroke:var(--frame);stroke-width:4.5;opacity:.9}
.nm{font-weight:600;font-size:13px;word-break:break-all}.dt{color:var(--graphite);font-size:12px}
.why{font-size:13px}.tag{display:inline-block;font-size:11px;font-weight:600;padding:0 6px;border-radius:9px;border:1px solid currentColor;margin-right:6px}
.tag.Auto{color:var(--graphite)}.tag.You{color:var(--ink)}
.done{opacity:.55}.done img{filter:grayscale(1)}.done .nm::after{content:"  deleted";color:var(--ok)}
.links{margin-top:auto;padding-top:6px;display:flex;gap:12px;flex-wrap:wrap;font-size:13px}
a{color:var(--frame)}.del h2{color:var(--marker)}.prt h2{color:var(--frame)}
.sizes{font-size:12px;color:var(--graphite)}.empty{color:var(--graphite)}
table{border-collapse:collapse;width:100%;max-width:880px;background:var(--sheet);border:1px solid var(--line)}
td,th{padding:8px 12px;border-bottom:1px solid var(--line);text-align:left;font-variant-numeric:tabular-nums}
th{font-size:12px;color:var(--graphite);font-weight:600}
"""
_MARK_DEL = ('<svg viewBox="0 0 400 300" preserveAspectRatio="none" aria-hidden="true">'
             '<path d="M318,24 Q350,52 384,86"/><path d="M386,26 Q352,50 322,88"/></svg>')
_MARK_PRT = ('<svg viewBox="0 0 400 300" preserveAspectRatio="none" aria-hidden="true"><path d="M22,20 C130,9 280,13 384,18 '
             'C391,110 389,200 383,282 C280,291 120,289 17,281 C9,190 12,100 30,10"/></svg>')


def _page(title: str, sub: str, body: str) -> str:
    return (f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><title>{html.escape(title)}</title>"
            f"<meta name='viewport' content='width=device-width,initial-scale=1'><style>{CSS}</style></head>"
            f"<body><header><h1>{html.escape(title)}</h1><div class='sub'>{sub}</div></header>"
            f"<main>{body}</main></body></html>")


def _card(r, kind: str, thumb_rel: str, copy_rel: str | None = None) -> str:
    src, why = source_and_reason(r)
    url, label = gp_link(r)
    e = html.escape
    place = f" · {e(r['place'])}" if r["place"] else ""
    extra = ""
    if kind == "print":
        ps = metrics.print_sizes(r["width"] or 0, r["height"] or 0)
        bits = []
        if ps["sharp"]:
            bits.append(f"sharp to {ps['sharp']}")
        if ps["wall"]:
            bits.append(f"wall OK to {ps['wall']}")
        if ps["nocrop"]:
            bits.append("no crop: " + ", ".join(ps["nocrop"][-3:]))
        extra = f"<div class='sizes'>{e(', '.join(bits))}</div>"
    links = [f"<a href='{e(url)}' target='_blank'>{label}</a>"]
    if r["gp_url"] or db.source_of(r) == "google":
        links.append(f"<a href='{e(file_url(r['path']))}'>Original file</a>")
    if copy_rel:
        links.append(f"<a href='{e(copy_rel)}'>Print file</a>")
    cls = "card done" if (kind == "delete" and r["done"]) else "card"
    mark = _MARK_DEL if kind == "delete" else _MARK_PRT
    return (f"<div class='{cls}'><a class='shot' href='{e(url)}' target='_blank'>"
            f"<img loading='lazy' src='{e(thumb_rel)}' alt=''>{mark}</a>"
            f"<div class='b'><div class='nm'>{e(r['name'])}</div><div class='dt'>{e(nice_date(r['taken']))}{place}</div>"
            f"<div class='why'><span class='tag {src}'>{src}</span>{e(why)}</div>{extra}"
            f"<div class='links'>{''.join(links)}</div></div></div>")


def write_file(path: Path, text: str, log=print) -> None:
    """Writes a page or list in one go. A list that is open in Excel can't be replaced on Windows:
    that is reported, and doesn't stop the run."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(text.encode("utf-8"))
    try:
        os.replace(tmp, path)
    except PermissionError:
        tmp.unlink(missing_ok=True)
        log(f"Couldn't update {path.name}: it's open in another program. Close it there; "
            "it's written again with the next change.")


def _cell(v):
    """Text a spreadsheet would run as a formula (a file called "=1+1.jpg") is written as text."""
    return "'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@") else v


def write_csv(path: Path, header: list, rows: list, log=print) -> None:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    w.writerows([_cell(v) for v in row] for row in rows)
    write_file(path, "\ufeff" + buf.getvalue(), log)


def write_month(year: int, month: int, s: dict | None = None, log=print) -> dict:
    with WRITE_LOCK:
        return _write_month(year, month, s or config.load_settings(), log)


def _write_month(year: int, month: int, s: dict, log) -> dict:
    mname = config.MONTH_NAMES[month - 1]
    mdir = month_dir(year, month, s)
    dels = final_rows(year, month, "delete")
    prints = final_rows(year, month, "print")
    total = len(db.month_rows(year, month, "key"))
    mdir.mkdir(parents=True, exist_ok=True)
    tdir = mdir / "thumbnails"
    tdir.mkdir(exist_ok=True)
    pdir = mdir / "Print"

    # Thumbnails for the report (only for listed photos).
    wanted = set()
    for r in dels + prints:
        src = imaging.thumb_path(r["kh"])
        dst = tdir / f"{r['kh']}.jpg"
        wanted.add(dst.name)
        if src.exists() and not dst.exists():
            shutil.copy2(src, dst)
    for f in tdir.glob("*.jpg"):
        if re.fullmatch(r"[0-9a-f]{16}\.jpg", f.name) and f.name not in wanted:
            f.unlink()

    # Print-ready copies.
    keep = {r["key"] for r in prints}
    for r in db.month_rows(year, month, "key, print_copy"):
        if r["print_copy"] and r["key"] not in keep:
            p = Path(r["print_copy"])
            try:
                if p.exists() and p.parent.resolve() == pdir.resolve():
                    p.unlink()  # our own copy of a photo that is no longer a print pick
            except OSError:
                pass
            db.update(r["key"], print_copy=None)
    copies = {}
    if prints:  # always full-resolution copies
        pdir.mkdir(exist_ok=True)
        used = set()
        for r in prints:
            cur = Path(r["print_copy"]) if r["print_copy"] else None
            if cur and cur.exists() and cur.parent.resolve() == pdir.resolve():
                copies[r["key"]] = cur
                used.add(cur.name.lower())
        for r in prints:
            if r["key"] in copies:
                continue
            name = print_name(r)
            stem, ext = os.path.splitext(name)
            n = 2
            while name.lower() in used or (pdir / name).exists():
                name, n = f"{stem} {n}{ext}", n + 1
            dest = pdir / name
            try:
                imaging.make_print_copy(r["path"], dest)
                copies[r["key"]] = dest
                used.add(name.lower())
                db.update(r["key"], print_copy=str(dest))
            except Exception as e:  # noqa: BLE001
                log(f"Could not make a print copy of {r['name']}: {e}")
    if pdir.exists() and not any(pdir.iterdir()):
        pdir.rmdir()

    # CSV lists
    write_csv(mdir / "Delete list.csv",
               ["File", "Taken", "Reason", "Decided by", "Deleted", "From", "Google Photos link", "Original file"],
               [[r["name"], r["taken"], source_and_reason(r)[1], source_and_reason(r)[0],
                 (r["trash_result"] or "yes") if r["done"] else "", SOURCE_LABEL.get(db.source_of(r), ""),
                 r["gp_url"] or "", r["path"]] for r in dels], log)
    prow = []
    for r in prints:
        ps = metrics.print_sizes(r["width"] or 0, r["height"] or 0)
        prow.append([r["name"], r["taken"], r["place"] or "", source_and_reason(r)[1], source_and_reason(r)[0],
                     f"{r['aes']:.1f}" if r["aes"] else "", ps["sharp"] or "", ps["wall"] or "",
                     ", ".join(ps["nocrop"]),
                     str(copies.get(r["key"], "")), r["gp_url"] or "", r["path"]])
    write_csv(mdir / "Print list.csv",
               ["File", "Taken", "Place", "Reason", "Decided by", "Aesthetic (1-10)", "Sharp up to",
                "Wall OK up to", "No-crop sizes", "Print file", "Google Photos link", "Original file"],
               prow, log)

    # Report page
    e = html.escape
    dcards = "".join(_card(r, "delete", f"thumbnails/{r['kh']}.jpg") for r in dels)
    pcards = "".join(_card(r, "print", f"thumbnails/{r['kh']}.jpg",
                           f"Print/{quote(copies[r['key']].name)}" if r["key"] in copies else None)
                     for r in prints)
    srcs = {db.source_of(r) for r in dels}
    hint = ("" if any(r["done"] for r in dels) else "Nothing has been deleted yet. ") + (
        "Click a photo to open it in Google Photos and delete it there." if srcs == {"google"} else
        "Click a photo to open it. Delete the photos in the app they came from, or confirm the list "
        "in Photo Curator to move the files to the " + config.TRASH_NAME + ".")
    body = (f"<section class='del'><h2>Delete<span class='n'>{len(dels)}</span></h2>"
            f"<p class='hint'>{e(hint)}</p>"
            f"<div class='grid'>{dcards or '<p class=empty>Nothing to delete this month.</p>'}</div></section>"
            f"<section class='prt'><h2>Print<span class='n'>{len(prints)}</span></h2>"
            "<p class='hint'>Full-resolution copies are in the Print folder, ready for a print lab.</p>"
            f"<div class='grid'>{pcards or '<p class=empty>No print picks this month.</p>'}</div></section>")
    sub = e(f"{config.plural(total, 'photo')}. {len(dels)} to delete, {len(prints)} to print.")
    write_file(mdir / f"{mname} {year}.html", _page(f"{mname} {year}", sub, body), log)
    return {"delete": len(dels), "print": len(prints), "total": total}


SOURCE_LABEL = {"google": "Google Photos", "icloud": "iCloud", "apple": "Photos library", "local": "Folder"}


def month_summary(year: int) -> list[dict]:
    """Per month: counts, and of the confirmed Delete list how many can go which way
    (gp_ready: the Google delete helper, files_ready: the Recycle Bin / Trash, apple_ready and
    nolink: by hand in the Photos app or Google Photos)."""
    ok = f"{_FINAL}='delete' AND done=0 AND delete_ok=1"
    rows = db.conn().execute(
        f"SELECT month, COUNT(*) n, SUM({_FINAL}='delete') d, SUM({_FINAL}='print') p, "
        f"SUM({_FINAL}='delete' AND done=1) dd, "
        f"SUM({ok}) ok, SUM({_FINAL}='delete' AND done=0 AND delete_ok=0) nok, "
        f"SUM({ok} AND {db.GOOGLE_NOLINK_SQL}) nolink, SUM({ok} AND gp_url IS NOT NULL) gp_ready, "
        f"SUM({ok} AND {db.FILES_SQL}) files_ready, SUM({ok} AND source='apple') apple_ready, "
        f"SUM({ok} AND source='icloud') icloud_ready, "
        f"SUM({_FINAL}='delete' AND gp_url IS NOT NULL) gp_any, "
        f"SUM(analyzed=?) a FROM photos WHERE seen=? AND year=? GROUP BY month ORDER BY month",
        (config.ANALYSIS_VERSION, db.current_token(), year)).fetchall()
    return [{"month": r["month"], "name": config.MONTH_NAMES[r["month"] - 1], "total": r["n"],
             "delete": r["d"] or 0, "print": r["p"] or 0,
             "deleted": r["dd"] or 0, "analyzed": r["a"] or 0,
             "confirmed": r["ok"] or 0, "unconfirmed": r["nok"] or 0, "nolink": r["nolink"] or 0,
             "gp_ready": r["gp_ready"] or 0, "files_ready": r["files_ready"] or 0,
             "apple_ready": r["apple_ready"] or 0, "icloud_ready": r["icloud_ready"] or 0,
             "has_google": bool(r["gp_any"])}
            for r in rows]


def best_of_year(year: int, n: int = 12) -> list:
    return db.conn().execute(
        f"SELECT * FROM photos WHERE seen=? AND year=? AND {_FINAL}='print' "
        "ORDER BY print_score DESC LIMIT ?",
        (db.current_token(), year, n)).fetchall()


def write_year(year: int, s: dict | None = None, log=print) -> None:
    with WRITE_LOCK:
        _write_year(year, s or config.load_settings(), log)


def _write_year(year: int, s: dict, log) -> None:
    ydir = year_dir(year, s)
    ydir.mkdir(parents=True, exist_ok=True)
    e = html.escape
    months = month_summary(year)
    rows = "".join(
        f"<tr><td><a href='{quote(m['name'])}/{quote(m['name'] + ' ' + str(year))}.html'>{m['name']}</a></td>"
        f"<td>{m['total']:,}</td><td>{m['delete']}</td><td>{m['deleted']}</td><td>{m['print']}</td></tr>"
        for m in months if m["analyzed"] >= m["total"])
    best = best_of_year(year)
    cards = "".join(
        _card(r, "print", f"{quote(config.MONTH_NAMES[r['month'] - 1])}/thumbnails/{r['kh']}.jpg",
              (f"{quote(config.MONTH_NAMES[r['month'] - 1])}/Print/{quote(Path(r['print_copy']).name)}"
               if r["print_copy"] else None))
        for r in best)
    from . import travel  # local import: travel uses this module
    places = travel.summary(year, s)
    trows = "".join(
        f"<tr><td><a href='Travel/{quote(travel.folder_name(p['place']))}/"
        f"{quote(travel.folder_name(p['place']) + ' ' + str(year))}.html'>{e(p['place'])}</a></td>"
        f"<td>{e(p['first'])} to {e(p['last'])}</td><td>{p['days']}</td><td>{p['count']}</td>"
        f"<td>{e(', '.join(p['cities'][:4]))}</td></tr>" for p in places)
    travel_html = ("<h2>Travel</h2><p class='hint'>One folder per place in the Travel folder, "
                   "with full-size copies for a photo book.</p><table><tr><th>Place</th><th>Dates</th><th>Days</th>"
                   f"<th>Photos</th><th>Cities</th></tr>{trows}</table>") if places else ""
    body = ("<section class='prt'><h2>Months</h2><table><tr><th>Month</th><th>Photos</th><th>To delete</th><th>Deleted</th>"
            f"<th>To print</th></tr>{rows}</table>"
            f"<h2>Best of {year}</h2><p class='hint'>The strongest print picks of the year.</p>"
            f"<div class='grid'>{cards or '<p class=empty>No print picks yet.</p>'}</div>{travel_html}</section>")
    sub = e(f"{config.plural(sum(m['total'] for m in months), 'photo')}. "
            f"{sum(m['delete'] for m in months)} to delete, {sum(m['print'] for m in months)} to print.")
    write_file(ydir / f"{year} overview.html", _page(f"{year} overview", sub, body), log)
