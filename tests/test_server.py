"""The web page's own rules: only this computer, only Photo Curator's page, and no surprises."""
import json

import pytest

from photocurator import config, db, server
from tests.test_decide import add, final

ORIGIN = {"Origin": "http://localhost"}


@pytest.fixture
def web(monkeypatch):
    monkeypatch.setattr(server, "_refresh_month_later", lambda *a, **k: None)
    config.SETTINGS_PATH.unlink(missing_ok=True)
    yield server.app.test_client()
    config.SETTINGS_PATH.unlink(missing_ok=True)


def test_the_page_and_its_files_load(web):
    for path in ("/", "/static/app.js", "/static/style.css", "/api/state"):
        assert web.get(path).status_code == 200, path
    assert web.get("/static/../server.py").status_code == 404
    assert "default-src 'self'" in web.get("/").headers["Content-Security-Policy"]


@pytest.mark.parametrize("host, ok", [("127.0.0.1:8765", True), ("localhost:8765", True), ("[::1]:8765", True),
                                      ("evil.example", False), ("127.0.0.1.evil.example:8765", False)])
def test_only_answers_as_this_computer(web, host, ok):
    assert web.get("/api/state", headers={"Host": host}).status_code == (200 if ok else 403)


@pytest.mark.parametrize("path", ["/api/settings", "/api/trash", "/api/decide", "/api/helper/start", "/api/cancel"])
def test_other_websites_cannot_change_anything(web, path):
    body = json.dumps({"year": 2020})
    foreign = web.post(path, data=body, content_type="application/json", headers={"Origin": "https://evil.example"})
    form = web.post(path, data=body, content_type="text/plain")
    assert foreign.status_code == form.status_code == 403


def test_settings_keep_only_what_makes_sense(web, tmp_path):
    r = web.post("/api/settings", headers=ORIGIN, json={
        "min_print_long_side": "3000", "travel_min_photos": "many", "delete_strictness": "extreme",
        "advanced": "x", "output_dir": "", "library_dir": f'"{tmp_path}"', "home_country": "us", "other": 1})
    s = r.get_json()
    assert r.status_code == 200
    assert s["min_print_long_side"] == 3000 and s["library_dir"] == str(tmp_path) and s["home_country"] == "US"
    for k in ("travel_min_photos", "delete_strictness", "advanced", "output_dir"):
        assert s[k] == config.DEFAULT_SETTINGS[k]
    assert "other" not in s
    assert web.get("/api/state").status_code == 200


def test_folders_stay_put_while_something_runs(web, monkeypatch, tmp_path):
    before = web.post("/api/settings", headers=ORIGIN, json={"library_dir": str(tmp_path)}).get_json()
    monkeypatch.setattr(server.JOB, "busy", lambda: True)
    for key in ("library_dir", "output_dir"):
        r = web.post("/api/settings", headers=ORIGIN, json={key: str(tmp_path / "other")})
        assert r.status_code == 409 and "busy" in r.get_json()["error"]
    # Other settings can still be saved, along with the same folders.
    r = web.post("/api/settings", headers=ORIGIN, json={"library_dir": before["library_dir"], "home_country": "ca"})
    assert r.status_code == 200 and r.get_json()["home_country"] == "CA"
    assert config.load_settings()["output_dir"] == before["output_dir"]


def test_a_damaged_settings_file_does_not_stop_the_app(web):
    for text in ("{not json", '{"advanced": 5, "output_dir": null}', "[]"):
        config.ensure_dirs()
        config.SETTINGS_PATH.write_text(text, encoding="utf-8")
        assert web.get("/api/state").status_code == 200


def test_bad_requests_get_an_answer(web):
    assert web.post("/api/decide", headers=ORIGIN, json={"kh": "nope", "decision": "delete"}).status_code == 404
    assert web.post("/api/run", headers=ORIGIN, json={"year": "abc"}).status_code == 400
    assert web.post("/api/run", headers=ORIGIN, json=[1]).status_code == 400
    assert web.get("/api/month/2020/3?view=other").status_code == 400


def test_deleting_the_best_shot_updates_the_rest_of_its_moment(web):
    add("best", aes=6.0)
    add("second", aes=5.0)
    from photocurator import decide
    decide.classify_month(2020, 3)
    assert final() == {"best": None, "second": "delete"}
    r = web.post("/api/decide", headers=ORIGIN, json={"kh": db.key_hash("best"), "decision": "delete"})
    assert r.get_json()["regrouped"] is True
    assert final() == {"best": "delete", "second": None}


def test_searching_an_empty_library_does_not_load_the_model(web, monkeypatch):
    monkeypatch.setattr(server.pipeline, "brain", lambda job: pytest.fail("loaded the model"))
    assert web.get("/api/search?q=dog").get_json()["items"] == []
