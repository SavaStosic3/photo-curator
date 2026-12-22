"""Turns measurements into recommendations: delete, print, or leave alone ("ignore")."""
from __future__ import annotations

import json
from datetime import datetime

import numpy as np

from . import ai, config, db


def _emb(r) -> np.ndarray | None:
    if r["emb"] is None:
        return None
    return np.frombuffer(r["emb"], dtype=np.float16).astype(np.float32)


def _quality(r, th) -> float:
    """Which shot of a burst is best: aesthetic, then sharpness, minus bad exposure."""
    q = float(r["aes"] or 0)
    q += 0.8 * min(1.0, float(r["sharp"] or 0) / (2 * th["blur_soft"]))
    if (r["mean_lum"] or 0) < 25 or (r["bright_frac"] or 0) > 0.5:
        q -= 1.0
    return q


def _gone(r) -> bool:
    """Deleted already, or you chose to delete it: it can't be the shot that is kept."""
    return bool(r["done"]) or r["user_decision"] == "delete"


def _find_duplicates(rows, th, s) -> dict[str, tuple[str, float]]:
    """Pairs each weaker shot with a better one of the same moment.
    Returns {weaker_key: (keeper_key, similarity)}.

    Every weaker shot is itself similar to its keeper: a slow pan, where only neighbouring shots look
    alike, keeps more than one. A keeper is always a photo you still have."""
    items = [(r, _emb(r), datetime.fromisoformat(r["taken"])) for r in rows
             if r["emb"] is not None and not r["error"]]
    items.sort(key=lambda t: t[2])
    n = len(items)
    alike: list[dict[int, float]] = [{} for _ in range(n)]
    window = s["dup_window_min"] * 60
    for i in range(n):
        for j in range(i + 1, n):
            if (items[j][2] - items[i][2]).total_seconds() > window:
                break
            sim = float(items[i][1] @ items[j][1])
            if sim >= th["dup_sim"]:
                alike[i][j] = alike[j][i] = sim
    best_first = sorted((i for i in range(n) if alike[i]),
                        key=lambda i: (_gone(items[i][0]), -_quality(items[i][0], th)))
    keepers: set[int] = set()
    out = {}
    for i in best_first:
        near = [(sim, j) for j, sim in alike[i].items() if j in keepers]
        if near:
            sim, j = max(near)
            out[items[i][0]["key"]] = (items[j][0]["key"], sim)
        elif not _gone(items[i][0]):
            keepers.add(i)
    return out


def _cats(r) -> dict:
    try:
        return json.loads(r["cats"] or "{}")
    except ValueError:
        return {}


def _rule(r, th, s) -> dict:
    """Decision for one photo on its own. Returns dict(decision, reason, conf, score).
    When in doubt the photo is left alone: a missed delete costs a little storage, a wrong one
    costs a memory."""
    res = {"decision": "ignore", "reason": None, "conf": None, "score": None}
    if r["error"]:
        res["reason"] = "Could not be read"
        return res
    cats = _cats(r)
    aes = float(r["aes"] or 0)
    sharp = float(r["sharp"] or 0)
    p_scenic, p_people = (float(r[k] or 0) for k in ("p_scenic", "p_people"))
    # A photo with camera details can't be a screenshot, whatever CLIP thinks.
    junk_cats = [c for c in ai.JUNK if not (c == "screenshot" and (r["make"] or r["model"]))]
    p_junk = sum(cats.get(c, 0) for c in junk_cats) if cats else float(r["p_junk"] or 0)
    junk_cat = max(junk_cats, key=lambda c: cats.get(c, 0)) if cats else None
    junk_label = ai.LABELS.get(junk_cat, "Not a keeper")
    long_side = max(r["width"] or 0, r["height"] or 0)

    # 1. Obvious junk
    if r["screenshot_hint"]:
        res.update(decision="delete", conf="high", reason="Screenshot or saved graphic")
        return res
    if (r["mean_lum"] or 0) < 14 and (r["std_lum"] or 0) < 10:
        res.update(decision="delete", conf="high", reason="Black or blank frame")
        return res
    if (r["bright_frac"] or 0) > 0.85 and (r["std_lum"] or 0) < 12:
        res.update(decision="delete", conf="high", reason="Washed-out blank frame")
        return res
    if p_junk >= th["junk_sure"]:
        # Looks like junk but is nicely shot (a styled desk, a vintage clock ...): left alone.
        if aes < 4.8:
            res.update(decision="delete", conf="high", reason=f"{junk_label} ({p_junk:.0%} sure)")
        return res
    if sharp < th["blur_hard"]:
        # Blurry, but with people in it or otherwise appealing: may matter to you, left alone.
        if aes < 5.0 and p_people < 0.5:
            res.update(decision="delete", conf="high", reason=f"Very blurry (sharpness {sharp:.0f})")
        return res

    # 2. Wall-art candidates
    score = aes + 0.25 * p_scenic - 0.15 * p_people
    res["score"] = round(score, 2)
    exposure_ok = 18 < (r["mean_lum"] or 0) < 235 and (r["bright_frac"] or 0) < 0.4
    if (long_side >= s["min_print_long_side"] and sharp >= th["blur_soft"]
            and p_junk < 0.25 and exposure_ok):
        top_scenic = max(ai.SCENIC, key=lambda c: cats.get(c, 0)) if cats else "landscape"
        if p_scenic >= 0.5 and score >= th["print_sure"]:
            res.update(decision="print", conf="high",
                       reason=f"{ai.LABELS[top_scenic]} — strong photo (aesthetic {aes:.1f}/10)")
            return res
        # People, pets, food, rooms ...: only when they really stand out.
        if score >= th["print_other"]:
            kind = "People" if p_people >= 0.5 else ai.LABELS.get(r["top_cat"] or "", "Photo")
            res.update(decision="print", conf="medium",
                       reason=f"{kind} — a standout photo (aesthetic {aes:.1f}/10)")
            return res

    # 3. Borderline photos: only the Thorough setting lists them.
    if th.get("maybe_delete"):
        if p_junk >= th["junk_maybe"]:
            res.update(decision="delete", conf="low", reason=f"Possibly {junk_label.lower()} ({p_junk:.0%})")
        elif sharp < th["blur_soft"] and aes < 5.3:
            res.update(decision="delete", conf="low", reason=f"Soft focus (sharpness {sharp:.0f})")
        elif aes < th["low_aes"] and p_people < 0.4 and cats.get("pet", 0) < 0.4:
            res.update(decision="delete", conf="low", reason=f"Dull shot (aesthetic {aes:.1f}/10)")
    return res


def _judge(rows, s: dict) -> dict[str, dict]:
    """Decisions for photos taken around the same time (a month, or one moment). Saves them."""
    th = config.thresholds(s)
    by_key = {r["key"]: r for r in rows}
    results = {k: _rule(r, th, s) for k, r in by_key.items()}
    dup: dict[str, tuple[str, float]] = {}
    if s.get("dup_detection", True):
        # The weaker shots of a moment go, but only if the better one really stays: when that one is
        # junk or a blur itself, each shot is judged on its own.
        dup = {k: (keeper, sim) for k, (keeper, sim) in _find_duplicates(rows, th, s).items()
               if results[keeper]["decision"] != "delete"}
        for k, (keeper, sim) in dup.items():
            results[k] = {"decision": "delete", "conf": "high" if sim >= th["dup_sure"] else "medium",
                          "score": None, "reason": "Near-duplicate: a better shot of the same moment is kept "
                                                   f"({by_key[keeper]['name']})"}
        # One print per scene: of several similar picks (same hour), keep the best.
        # Part of near-duplicate detection, so it is off when that is off. No monthly caps.
        pool = sorted((k for k, v in results.items() if v["decision"] == "print" and not _gone(by_key[k])),
                      key=lambda k: results[k]["score"] or 0, reverse=True)
        chosen: list[tuple[np.ndarray, datetime]] = []
        for k in pool:
            e, t = _emb(by_key[k]), datetime.fromisoformat(by_key[k]["taken"])
            if any(float(e @ ce) >= s["scene_sim"] and abs((t - ct).total_seconds()) < 3600
                   for ce, ct in chosen):
                results[k].update(decision="ignore", reason="Similar to a better print pick", conf=None)
                continue
            chosen.append((e, t))

    updates = []
    for k, v in results.items():
        d, ds = (dup.get(k) or (None, None))
        updates.append((k, {
            "auto_decision": v["decision"], "auto_reason": v["reason"], "auto_conf": v["conf"],
            "print_score": v["score"], "dup_keep": d, "dup_sim": ds,
        }))
    db.update_many(updates)
    # A photo that left the Delete list must be confirmed again if it ever comes back.
    c = db.conn()
    c.executemany(f"UPDATE photos SET delete_ok=0 WHERE key=? AND delete_ok=1 AND done=0 "
                  f"AND COALESCE({db.FINAL_SQL}, '')<>'delete'", [(k,) for k in results])
    c.commit()
    return results


def classify_month(year: int, month: int, s: dict | None = None) -> dict:
    """Sorts a month. Returns {decision: how many}."""
    rows = [r for r in db.month_rows(year, month) if r["analyzed"] == config.ANALYSIS_VERSION]
    counts: dict[str, int] = {}
    for v in _judge(rows, s or config.load_settings()).values():
        counts[v["decision"]] = counts.get(v["decision"], 0) + 1
    return counts


def regroup(r, s: dict | None = None) -> bool:
    """After you delete a photo, or take that back: when it is one of several shots of the same moment,
    works out again which one is kept. Otherwise deleting the best shot would leave the others on the
    Delete list too, and the moment would be gone. True if other photos may have changed."""
    s = s or config.load_settings()
    if not s.get("dup_detection", True):
        return False
    keeper = r["dup_keep"] or r["key"]
    rows = [x for x in db.month_rows(r["year"], r["month"]) if keeper in (x["key"], x["dup_keep"])]
    if len(rows) < 2:
        return False
    _judge(rows, s)
    return True
