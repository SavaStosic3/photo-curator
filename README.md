# Photo Curator

[![tests](https://github.com/SavaStosic3/photo-curator/actions/workflows/tests.yml/badge.svg)](https://github.com/SavaStosic3/photo-curator/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Tidy up years of photos, one month at a time. Photo Curator goes through your library and suggests what to **delete** (screenshots, receipts, blurry shots, the weaker shots of a burst) and what is good enough to **print**. You check each list and decide.

It works with **Google Photos**, **iCloud Photos**, a **Mac Photos library** and **any folder of photos**, on Windows, Mac and Linux.

![A month's Delete list, with the reason for each suggestion](docs/images/month.jpg)

- **Private.** It runs on your computer. Your photos are never uploaded.
- **Careful.** Nothing is deleted until you confirm a list and start the deleting yourself. Even then photos go to the Recycle Bin or Trash, never straight to permanent deletion. When it isn't sure about a photo, it leaves it alone.
- **Free and open source.** No account, no subscription, no tracking.

## Install

You need about 5 GB of free disk space and 5 to 20 minutes, mostly for downloads. A graphics card makes it faster but isn't required.

1. **Install Python 3.13** from [python.org](https://www.python.org/downloads/) if you don't have it (3.10 to 3.14 all work). On Windows, tick **Add python.exe to PATH** in the installer.
2. **[Download Photo Curator](https://github.com/SavaStosic3/photo-curator/archive/refs/heads/main.zip)** and unzip it somewhere permanent, such as your Documents folder.
3. **Run setup once, then start it:**

| | Set up (once) | Start |
|---|---|---|
| **Windows** | Double-click `setup.bat` | Double-click `start.bat` |
| **Mac** | In Terminal, type `bash `, drag `setup.command` into the window, press Return | Double-click `start.command` |
| **Linux** | `bash setup.command` | `./start.command` |

Photo Curator opens in your web browser. Choose your photos folder, press **Scan folder**, pick a year and press **Run**.

Stuck, or want every step spelled out? See the **[install guide](docs/install.md)**. It also covers updating, uninstalling and troubleshooting.

## What it does

| | |
|---|---|
| ![Three shots of the same moment side by side, the best one marked](docs/images/compare.jpg) | ![The large view with a 4:5 crop preview and print sizes](docs/images/large-view.jpg) |
| **Bursts, side by side.** The best shot of a moment is kept, the rest are suggested for deletion. | **Prints.** See how large a photo prints well, and what a 4:5 or 2:3 print cuts off. |

- **Delete helper:** deletes confirmed photos the right way for where they live: Google Photos Trash, the Recycle Bin or Trash, or an album ready to delete in the Mac Photos app.
- **Search by words:** type *sunset over water* or *dog on a beach* to search every year.
- **Videos:** every video by size or length, to find what uses the most storage. The app never suggests deleting a video; you choose.
- **Travel folders:** full-size copies of the photos from each place you visited, ready for a photo book.
- **Plain files:** lists and print copies are written to ordinary folders you can browse without the app.

The **[user guide](docs/guide.md)** explains how to get your photos ready (Google Takeout, iCloud, Mac Photos, phones and cameras), each page of the app, deleting, settings, and how it decides.

## Try it without your own photos

```
python tools/make_demo_photos.py demo-photos
```

This draws a small library of made-up photos, the ones in the pictures above. Run it with the Python that setup installed: `.venv\Scripts\python` on Windows, `.venv/bin/python` on Mac and Linux.

## Privacy

The page it opens is served only to your own computer (`127.0.0.1`), and other websites can't read or control it. It goes online only to download the program parts and image models during setup, and, when you use them, to open Google Photos and iCloud links and run the delete helper in your own browser window. There is no analytics or tracking.

## Contributing

Bug reports, ideas and pull requests are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md). For security problems, see [SECURITY.md](SECURITY.md). Changes are listed in [CHANGELOG.md](CHANGELOG.md).

## Credits

- Image model: CLIP ViT-L/14 by OpenAI, via [OpenCLIP](https://github.com/mlfoundations/open_clip).
- Aesthetic score: [improved-aesthetic-predictor](https://github.com/christophschuhmann/improved-aesthetic-predictor) by Christoph Schuhmann (Apache-2.0), downloaded during setup.
- Place names: [reverse_geocoder](https://github.com/thampiman/reverse-geocoder), using GeoNames data, offline.
- Built with PyTorch, Pillow, pillow-heif, OpenCV, Flask, Playwright and Send2Trash.

Photo Curator is not made or endorsed by Google or Apple.

## License

[MIT](LICENSE)
