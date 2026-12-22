# Install guide

[Windows](#windows) · [Mac](#mac) · [Linux](#linux) · [Update](#update) · [Uninstall](#uninstall) · [Troubleshooting](#troubleshooting)

**What you need**

- Windows 10 or 11, macOS 12 or later, or Linux.
- About 3 GB of free disk space, or 5 GB with an NVIDIA graphics card. Your photos aren't copied, except print picks and travel folders.
- A graphics card is optional. An **NVIDIA** card (Windows, Linux) or **Apple Silicon** (M1 or later) is used automatically and is 5 to 20 times faster. Without one, the processor does the work.

Setup keeps everything in the Photo Curator folder, except the image model, which is stored in your user folder. It needs no administrator rights.

## Windows

1. **Install Python.** Open [python.org/downloads/windows](https://www.python.org/downloads/windows/), and download the **Windows installer (64-bit)** of the newest Python **3.13**. On the installer's first screen, tick **Add python.exe to PATH**, then press **Install Now**.
   *Prefer a terminal? `winget install Python.Python.3.13` does the same.*
2. **Download Photo Curator:** [photo-curator-main.zip](https://github.com/SavaStosic3/photo-curator/archive/refs/heads/main.zip). Right-click the file, choose **Extract All…**, and pick a permanent place such as Documents. Don't run it from inside the zip.
3. **Set up.** Open the extracted folder and double-click **`setup.bat`**. If Windows says it protected your PC, press **More info → Run anyway** (Windows says this about any script from the internet). Leave the window open until it says **All set**. At the end it offers a desktop shortcut.
4. **Start.** Double-click **`start.bat`** or the desktop shortcut.

Continue with [First run](#first-run).

## Mac

1. **Install Python.** Open [python.org/downloads/macos](https://www.python.org/downloads/macos/), download the **macOS installer** of the newest Python **3.13** and run it. **Intel Macs need Python 3.12** ([3.12.10](https://www.python.org/downloads/release/python-31210/) has an installer).
   *With Homebrew: `brew install python@3.13`.*
2. **Download Photo Curator:** [photo-curator-main.zip](https://github.com/SavaStosic3/photo-curator/archive/refs/heads/main.zip). Double-click it to unzip, and move the folder somewhere permanent, such as Documents.
3. **Set up.** Open **Terminal** (Applications → Utilities). Type `bash` and a space, drag **`setup.command`** from the folder into the Terminal window, and press **Return**. Wait until it says **All set**.
4. **Start.** Double-click **`start.command`**. If macOS refuses to open it, start it the same way as setup: `bash`, a space, drag `start.command` in, Return.

The first time, macOS may ask whether Terminal can access your Documents, Pictures or an external drive. Allow it, or Photo Curator can't read your photos.

Continue with [First run](#first-run).

## Linux

```
# Debian and Ubuntu; use your own package manager elsewhere
sudo apt install python3 python3-venv python3-tk git

git clone https://github.com/SavaStosic3/photo-curator.git
cd photo-curator
bash setup.command
./start.command
```

`python3-tk` is only for the **Browse…** button. The delete helper needs Chrome, Chromium or Edge.

## First run

A small window opens; keep it open while you use the app. Photo Curator opens in your browser at `http://127.0.0.1:8765`, an address that works only on your own computer.

1. Choose the folder that holds your photos and press **Scan folder**. (Photos still in Google Photos or iCloud? See [Get your photos ready](guide.md#get-your-photos-ready).)
2. Pick a year and press **Run**.
3. Check each month's lists. Nothing is deleted until you confirm a list and start the deleting.

To stop, close the small window. Your work is saved.

## Update

Your analysis and decisions live in the `data` folder inside the Photo Curator folder. Keep that folder and you keep everything.

- **Downloaded as a zip:** close Photo Curator, download and unzip the new version, and copy its contents over your existing folder, replacing the files. Then run setup again.
- **With git:** `git pull`, then run setup again.

Running setup again is quick: it only downloads what changed.

## Uninstall

1. Delete the Photo Curator folder. That removes the program, its analysis and your decisions.
2. If you want, delete the output folder (`Pictures/Photo Curator` unless you changed it), which holds your lists and print copies.
3. To free another 1.7 GB, delete the image model: the folder `models--timm--vit_large_patch14_clip_224.openai` in `.cache/huggingface/hub` in your user folder.

To **start over** without uninstalling, delete only the `data` folder.

## Troubleshooting

### Setup

- **"Python 3.10 to 3.14 was not found."** Install Python as described above and run setup again. On Windows, *Add python.exe to PATH* must be ticked; run the installer again and choose **Modify** if you missed it.
- **"Installing the packages failed."** Usually a dropped connection. Run setup again; it carries on where it stopped.
- **The setup window closes at once on Windows.** Make sure you extracted the zip first.
- **Intel Mac: "need Python 3.12 or older".** PyTorch no longer makes Intel Mac versions. Install Python 3.12, delete the `.venv` folder in the Photo Curator folder, and run setup again.

### Speed

- **The top bar says "CPU · slow", but I have a graphics card.** Hover over it to see why. For an NVIDIA card, update the driver from [nvidia.com/drivers](https://www.nvidia.com/drivers) and run setup again. AMD and Intel graphics cards aren't supported.

### Photos

- **Browse… doesn't open a folder picker.** Paste the path instead. Windows: Shift + right-click the folder and choose **Copy as path**. Mac: select the folder and press Option + Command + C.
- **Mac: "Operation not permitted".** Allow Terminal in **System Settings → Privacy & Security → Files and Folders**, or **Full Disk Access** for a Photos library.
- **A Google photo shows "Search Google Photos" instead of a direct link.** Its `.json` file wasn't found, or it wasn't clear which photo it belongs to. Unzip *all* the Takeout zips into the same folder and scan again.
- **Photos have the wrong date.** Photo Curator uses, in order: Google's `.json` file, the date in the photo, iCloud's `Photo Details.csv`, the file name, then the file's own date.

### Deleting

- **"Windows can't recycle files from…"** USB sticks, memory cards and network drives have no Recycle Bin, so Windows would delete the files for good. Photo Curator refuses to do that. Copy the photos to your computer and scan that folder.
- **Google won't let you sign in in the helper's window** ("This browser may not be secure"). In **Settings**, switch the helper's browser to Edge (or Chrome), close the helper's window and open it again.
- **Mac: "Make the album" isn't allowed to control Photos.** Allow Terminal in **System Settings → Privacy & Security → Automation**.

### Still stuck?

Press **Log** under the progress bar, and [open an issue](https://github.com/SavaStosic3/photo-curator/issues) with the last lines. Leave out anything private, such as file or folder names.

## Advanced options

- `start.bat --port 9000` (or `./start.command --port 9000`) uses another port. If the usual one is taken, Photo Curator picks the next free one by itself.
- `--no-browser` starts without opening the browser.
- The environment variable `PHOTOCURATOR_DATA` keeps the analysis in another folder, and `PHOTOCURATOR_DEVICE=cpu` forces the processor.
