"""Search photos by words ("sunset over a lake") or find more photos like one you picked.

Every analysed photo already has a CLIP embedding in the database, so a search is one
matrix multiply. Only word searches need the model (loaded once, on the first search).
Photos you have already deleted are left out.
"""
from __future__ import annotations

import threading

import numpy as np

from . import db

DIM = 768
TEXT_MIN = 0.17      # word searches: weaker matches than this aren't shown
MAX_RESULTS = 300

_lock = threading.Lock()
_gen = 0
_cache: dict = {"sig": None, "khs": None, "years": None, "M": None}


def invalidate() -> None:
    """Called when embeddings change (analysis, scan)."""
    global _gen
    _gen += 1


def _matrix():
    sig = (db.current_token(), _gen)
    with _lock:
        if _cache["sig"] != sig:
            rows = db.conn().execute(
                "SELECT kh, year, emb FROM photos WHERE seen=? AND emb IS NOT NULL AND error IS NULL",
                (db.current_token(),)).fetchall()
            rows = [r for r in rows if len(r["emb"]) == DIM * 2]
            if rows:
                M = np.frombuffer(b"".join(r["emb"] for r in rows), dtype=np.float16)
                M = M.reshape(len(rows), DIM).astype(np.float32)
            else:
                M = np.zeros((0, DIM), np.float32)
            _cache.update(sig=sig, M=M, khs=np.array([r["kh"] for r in rows]),
                          years=np.array([r["year"] or 0 for r in rows]))
        return _cache["khs"], _cache["years"], _cache["M"]


def _rank(vec: np.ndarray, year: int | None, min_score: float | None, skip: str | None,
          offset: int, limit: int) -> dict:
    khs, years, M = _matrix()
    if not len(khs):
        return {"rows": [], "more": False, "total": 0}
    scores = M @ vec.astype(np.float32)
    ok = np.ones(len(khs), bool)
    if year:
        ok &= years == year
    if min_score is not None:
        ok &= scores >= min_score
    if skip:
        ok &= khs != skip
    idx = np.nonzero(ok)[0]
    idx = idx[np.argsort(-scores[idx])][:MAX_RESULTS]
    want = offset + limit
    out: list = []
    seen: dict = {}      # (name, size) -> position in out: the same file uploaded twice shows once
    c = db.conn()
    for start in range(0, len(idx), 200):
        chunk = [str(k) for k in khs[idx[start:start + 200]]]
        q = ",".join("?" * len(chunk))
        found = {r["kh"]: r for r in c.execute(
            f"SELECT *, {db.FINAL_SQL} AS final FROM photos WHERE seen=? AND kh IN ({q}) AND done=0",
            [db.current_token()] + chunk)}
        for k, i in zip(chunk, idx[start:start + 200]):
            r = found.get(k)
            if r is None:
                continue
            twin = ((r["name"] or "").lower(), r["size"])
            if twin in seen:
                j = seen[twin]
                if out[j][0]["final"] == "delete" and r["final"] != "delete":
                    out[j] = (r, out[j][1])      # show the copy that isn't on the Delete list
                continue
            seen[twin] = len(out)
            out.append((r, float(scores[i])))
        if len(out) > want:
            break
    return {"rows": out[offset:want], "more": len(out) > want, "total": len(idx)}


def ready() -> bool:
    """True once there is an analysed photo to search."""
    return len(_matrix()[0]) > 0


def by_words(text: str, brain, year: int | None = None, offset: int = 0, limit: int = 60) -> dict:
    return _rank(brain.encode_text(text), year, TEXT_MIN, None, offset, limit)


def like(kh: str, year: int | None = None, offset: int = 0, limit: int = 60) -> dict:
    khs, _, M = _matrix()
    hit = np.nonzero(khs == kh)[0]
    if not len(hit):
        return {"rows": [], "more": False, "total": 0}
    return _rank(M[hit[0]], year, None, kh, offset, limit)
