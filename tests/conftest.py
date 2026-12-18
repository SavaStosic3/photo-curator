import os
import sys
import tempfile
from pathlib import Path

# Keep test databases and settings away from your real data folder.
os.environ["PHOTOCURATOR_DATA"] = tempfile.mkdtemp(prefix="photocurator-test-")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def empty_database():
    """Each test starts with no photos or videos in the test database."""
    from photocurator import db
    c = db.conn()
    c.execute("DELETE FROM photos")
    c.execute("DELETE FROM videos")
    c.commit()
    yield
