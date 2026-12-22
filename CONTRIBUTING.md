# Contributing

Thanks for helping! Bug reports, ideas, documentation fixes and code are all welcome. Please be kind to each other.

**Issues and pull requests are public.** Leave out private photos, file names, places and paths. To show a problem, use the demo photos below.

## Set up

1. Fork and clone the repository, and run the setup script as in the [install guide](docs/install.md).
2. Install the test runner: `.venv/bin/python -m pip install pytest` (on Windows: `.venv\Scripts\python`; the same goes for every command below).
3. Run the tests: `.venv/bin/python -m pytest -q tests`. They take a few seconds and never touch your own library.

Only want to run the tests? They don't need PyTorch or the image model:

```
pip install pillow pillow-heif numpy opencv-python-headless flask send2trash playwright pytest
python -m pytest -q tests
```

## Try your changes safely

Use made-up photos and a separate data folder, so your own library and decisions stay out of it:

```
# Mac and Linux
.venv/bin/python tools/make_demo_photos.py demo-photos
PHOTOCURATOR_DATA=demo-data .venv/bin/python -m photocurator --port 9000

# Windows (PowerShell)
.venv\Scripts\python tools\make_demo_photos.py demo-photos
$env:PHOTOCURATOR_DATA = "demo-data"; .venv\Scripts\python -m photocurator --port 9000
```

Then set the output folder in **Settings** to a test folder too. `demo-photos` and `demo-data` are ignored by git.

## Where things are

| | |
|---|---|
| `photocurator/library.py`, `macphotos.py` | Finds photos, their dates and the files that belong together |
| `imaging.py`, `metrics.py`, `ai.py` | Reads pictures, measures sharpness and exposure, runs the image model |
| `decide.py`, `config.py` | Turns measurements into suggestions; settings and thresholds |
| `trash.py`, `helper.py` | Deletes confirmed photos: files, and Google Photos |
| `outputs.py`, `travel.py` | Writes the month, print and travel folders |
| `server.py`, `web/` | The local web server and the page (plain JavaScript, no build step) |
| `db.py`, `pipeline.py`, `search.py`, `videos.py` | Storage, runs, search and videos |

## Rules that don't bend

People trust this program with their memories, so changes must keep these promises:

1. **Nothing is deleted without a confirmed list and a press of a button.** Deletions go to a Recycle Bin or Trash, never straight to permanent deletion.
2. **When in doubt, a photo is left alone.** At least one shot of every moment stays.
3. **Videos are never suggested for deletion.** Only the person decides.
4. **Photos stay on the computer.** No uploads, analytics or tracking.
5. **Your photos folder is only read**, apart from moving confirmed files to the Recycle Bin or Trash.

Changes to deleting, duplicates or the scanner need a test.

## Style

Follow the code around you. Write messages in plain words, saying what happened and what to do next. Please discuss large changes or new dependencies in an issue first.
