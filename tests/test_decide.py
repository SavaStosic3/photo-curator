"""Which photos are suggested for deletion, and above all: at least one shot of every moment stays."""
import json

import numpy as np
import pytest

from photocurator import config, db, decide

S = dict(config.DEFAULT_SETTINGS)


def unit(*xy) -> np.ndarray:
    v = np.zeros(768, np.float32)
    v[:len(xy)] = xy
    return v / np.linalg.norm(v)


def angle(deg: float) -> np.ndarray:
    """Pictures as directions: the smaller the angle between two, the more alike they are."""
    return unit(np.cos(np.radians(deg)), np.sin(np.radians(deg)))


def add(key, *, aes=5.0, look=None, minute=0, user=None, done=0, **cols):
    row = dict(key=key, kh=db.key_hash(key), path=f"/x/{key}.jpg", name=f"{key}.jpg", ext=".jpg",
               taken=f"2020-03-04T05:{minute:02d}:00", year=2020, month=3, seen=db.current_token(), analyzed=1,
               aes=aes, sharp=200, mean_lum=120, std_lum=50, bright_frac=0, p_junk=0, p_scenic=0, p_people=0,
               cats="{}", emb=(angle(0) if look is None else look).astype(np.float16).tobytes(),
               width=4000, height=3000, user_decision=user, done=done) | cols
    c = db.conn()
    c.execute(f"INSERT INTO photos({','.join(row)}) VALUES({','.join('?' * len(row))})", list(row.values()))
    c.commit()


def final() -> dict:
    return {r["key"]: r["f"] for r in db.conn().execute(f"SELECT key, {db.FINAL_SQL} f FROM photos")}


def row(key):
    return db.conn().execute("SELECT * FROM photos WHERE key=?", (key,)).fetchone()


def test_the_best_shot_of_a_moment_is_kept():
    add("good", aes=5.5)
    add("weak", aes=4.9)
    add("another day", look=angle(80))
    decide.classify_month(2020, 3, S)
    assert final() == {"good": None, "weak": "delete", "another day": None}
    assert "good.jpg" in row("weak")["auto_reason"]


@pytest.mark.parametrize("gone", [{"user": "delete"}, {"done": 1}])
def test_a_deleted_photo_is_never_the_one_that_is_kept(gone):
    add("best", aes=6.0, **gone)
    add("second", aes=5.0)
    add("third", aes=4.9)
    decide.classify_month(2020, 3, S)
    assert row("second")["auto_decision"] == "ignore"
    assert row("third")["dup_keep"] == "second"


def test_deleting_the_best_shot_keeps_the_next_best_and_undo_restores_it():
    add("best", aes=6.0)
    add("second", aes=5.0)
    add("third", aes=4.9)
    decide.classify_month(2020, 3, S)
    assert final() == {"best": None, "second": "delete", "third": "delete"}
    db.update("second", delete_ok=1)              # the month was confirmed already

    before = row("best")
    db.update("best", user_decision="delete")
    assert decide.regroup(before, S)
    assert final() == {"best": "delete", "second": None, "third": "delete"}
    assert row("second")["delete_ok"] == 0        # must be confirmed again if it ever comes back

    before = row("best")
    db.update("best", user_decision=None)
    assert decide.regroup(before, S)
    assert final() == {"best": None, "second": "delete", "third": "delete"}


def test_shots_that_only_resemble_their_neighbours_are_not_all_deleted():
    """A slow pan: each shot looks like the next, the first and last look nothing alike."""
    for i in range(6):
        add(f"pan{i}", look=angle(12 * i), minute=i, aes=5.0 + i / 100)
    decide.classify_month(2020, 3, S)
    kept = [k for k, v in final().items() if v != "delete"]
    assert len(kept) == 3
    for r in db.conn().execute("SELECT * FROM photos WHERE dup_keep IS NOT NULL").fetchall():
        a, b = (np.frombuffer(x["emb"], np.float16).astype(float) for x in (r, row(r["dup_keep"])))
        assert a @ b >= config.thresholds(S)["dup_sim"] - 0.01


def test_a_weaker_shot_stays_when_the_better_one_is_junk():
    cats = json.dumps({"receipt": 0.9})
    add("receipt", aes=4.7, cats=cats)
    add("next to it", aes=4.5)
    decide.classify_month(2020, 3, S)
    assert final() == {"receipt": "delete", "next to it": None}


def test_no_duplicates_when_turned_off():
    add("a", aes=6.0)
    add("b", aes=5.0)
    decide.classify_month(2020, 3, dict(S, dup_detection=False))
    assert final() == {"a": None, "b": None}
