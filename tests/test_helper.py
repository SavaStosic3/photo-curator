"""The delete helper against a pretend Google Photos on this computer, in a real browser.
Above all: it never deletes permanently, never takes the rest of a stack, and never says a photo is
deleted without proof."""
import random
import socket
import subprocess
import threading
import time

import pytest

from photocurator import config, db, helper
from tests.test_decide import add

BROWSER = helper.find_browser()
pytest.importorskip("playwright")
pytestmark = pytest.mark.skipif(not BROWSER, reason="needs Chrome or Edge")

PAGE = """<!doctype html><title>Pretend Photos</title><body>
<img src="/lh3.googleusercontent.com/x.svg" width="600" height="400" id="im">
<div id="say"></div><script>
const kind = %r, go = (u) => history.pushState({}, "", u), say = (h) => document.getElementById("say").innerHTML = h;
const tell = (what) => fetch("/log?" + kind + "=" + what);
const ask = (text, button) => say(`<div role="dialog"><p>${text}</p><button onclick="tell('${button}'); after()">${button}</button></div>`);
function after() { say("<p>Moved to trash</p>"); setTimeout(() => go("/photo/next"), 300); }
if (kind.startsWith("gone")) { document.getElementById("im").remove(); say("<p>This photo isn't available</p>"); }
if (kind.startsWith("intrash")) say("<button>Restore</button><button>Delete permanently</button>");
document.addEventListener("keydown", (e) => {
  if (e.key !== "#") return;
  tell("key");
  if (kind.startsWith("ok")) ask("Move to trash?", "Move to trash");
  if (kind.startsWith("permanent")) ask("Delete permanently? This can't be undone", "Delete permanently");
  if (kind.startsWith("stack")) say(`<ul role="menu"><p>Delete which photos?</p><li role="menuitem" onclick="tell('all')">All 3 photos</li>
    <li role="menuitem" onclick="tell('one'); after()">Current photo only</li></ul>`);
  if (kind.startsWith("signout")) location.href = "/about";
});
</script>"""


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def browser(tmp_path_factory):
    """A hidden browser, started the way the helper starts its own."""
    port = free_port()
    p = subprocess.Popen([BROWSER[1], f"--remote-debugging-port={port}", "--headless=new", "--no-sandbox",
                          f"--user-data-dir={tmp_path_factory.mktemp('profile')}", "--no-first-run", "about:blank"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(100):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                break
        time.sleep(0.2)
    yield port
    p.terminate()
    p.wait(15)


@pytest.fixture
def photos(browser, monkeypatch, tmp_path):
    """Starts the pretend site; run(kinds) puts one photo of each kind on a confirmed list and deletes them."""
    from flask import Flask, Response, request
    from werkzeug.serving import make_server
    site, clicks = Flask("pretend"), []
    site.add_url_rule("/photo/<kind>", "photo", lambda kind: PAGE % kind)
    site.add_url_rule("/about", "about", lambda: "<p>Sign in</p>")
    site.add_url_rule("/lh3.googleusercontent.com/x.svg", "img", lambda: Response(
        '<svg xmlns="http://www.w3.org/2000/svg" width="600" height="400"><rect width="600" height="400"/></svg>',
        mimetype="image/svg+xml"))
    site.add_url_rule("/log", "log", lambda: (clicks.append(request.query_string.decode()), "")[1])
    srv = make_server("127.0.0.1", 0, site, threaded=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}/"
    monkeypatch.setattr(helper, "PORT", browser)
    monkeypatch.setattr(helper, "ALLOWED_PREFIXES", [base])
    monkeypatch.setattr(random, "uniform", lambda a, b: 0)
    monkeypatch.setattr(config, "load_settings", lambda: dict(config.DEFAULT_SETTINGS, output_dir=str(tmp_path)))

    def run(*kinds, during=None):
        for i, k in enumerate(kinds):
            add(k, minute=i, user="delete", delete_ok=1, gp_url=f"{base}photo/{k}", source="google")
        h = helper.Helper()
        h.start(2020, 3)
        end = time.time() + 60
        while h.busy() and time.time() < end:
            if h.s["state"] == "paused":
                during and during()
                h.resume()
            time.sleep(0.05)
        assert not h.busy()
        rows = {r["key"]: (r["done"], r["trash_result"]) for r in db.conn().execute("SELECT * FROM photos")}
        return h.status(), rows, [c.replace("%20", " ") for c in clicks]
    yield run
    srv.shutdown()


def test_each_kind_of_photo_is_handled_safely(photos):
    status, rows, clicks = photos("ok1", "stack1", "permanent1", "gone1", "intrash1")
    assert status["state"] == "done", status["log"]
    assert rows["ok1"] == rows["stack1"] == (1, "trashed")
    assert rows["gone1"] == rows["intrash1"] == (1, "already gone")
    assert rows["permanent1"] == (0, "asked to delete permanently")
    assert clicks == ["ok1=key", "ok1=Move to trash", "stack1=key", "stack1=one", "permanent1=key"]


def test_a_sign_in_page_is_no_proof_of_deletion(photos):
    status, rows, _ = photos("signout1")
    assert rows["signout1"] == (0, "unverified") and status["trashed"] == 0


def test_pauses_after_three_and_leaves_what_you_took_off_the_list(photos):
    def change_your_mind():
        db.update("ok5", user_decision="ignore", delete_ok=0)
    status, rows, clicks = photos("ok1", "ok2", "ok3", "ok4", "ok5", during=change_your_mind)
    assert (status["trashed"], status["skipped"]) == (4, 1)
    assert rows["ok5"][0] == 0 and not any(c.startswith("ok5") for c in clicks)
