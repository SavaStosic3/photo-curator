# Photo Curator

Photo Curator goes through your photo library a year at a time, month by month, and suggests:

- **Delete:** screenshots, receipts and paperwork, black or blank frames, very blurry shots, and the weaker shots of a burst.
- **Print:** strong scenery (landscapes, cities, architecture, still life) and the occasional great photo of people, checked against how large it can be printed.

Everything else is left alone. **Nothing is deleted until you check a list, confirm it, and start the deleting yourself.**

It works with photos from anywhere: a **Google Photos** export (Google Takeout), **iCloud Photos**, a **Mac Photos library**, and any folder of photos from a phone, camera or backup drive, including RAW files.

It runs entirely on your computer. Your photos are never uploaded anywhere.

**Also included**

- **Delete helper:** deletes your confirmed photos the right way for where each one lives: Google Photos Trash, the Recycle Bin (Trash on a Mac), or an album ready to delete in the Mac Photos app.
- **Travel folders:** one folder per country you visited, and one per province or state away from home, holding full-size copies for a travel photo book.
- **Videos page:** every video of the year, biggest first, so you can find what uses the most storage. Only you decide which videos go; the app never suggests deleting one.
- **Search by words:** type *sunset over water* or *dog on a beach* to find photos across every year.
- **Crop preview and print sizes:** see what a 4:5 or 2:3 print cuts off and how big each photo can be printed.

---

## Contents

1. [What you need](#what-you-need)
2. [Install](#install)
3. [Get your photos ready](#get-your-photos-ready)
4. [Use it](#use-it)
5. [Deleting photos](#deleting-photos)
6. [Travel folders](#travel-folders)
7. [Settings](#settings)
8. [How it decides](#how-it-decides)
9. [How long it takes](#how-long-it-takes)
10. [Troubleshooting](#troubleshooting)
11. [Privacy](#privacy), [starting over and uninstalling](#starting-over-and-uninstalling), [credits](#credits)

---

## What you need

- **Windows 10 or 11**, or **macOS 12 or later**. Linux works too.
- **Python 3.10 to 3.13**. Python 3.12 is recommended. The setup script tells you if it can't find Python.
- **Disk space:** about 3 GB for the program and its image model, or about 5 GB with NVIDIA graphics card support. Your photos are not copied, except the ones picked for printing and the travel folders.
- **A graphics card is optional, but makes it much faster:**
  - On Windows and Linux, an **NVIDIA** graphics card is used automatically.
  - On a Mac with **Apple Silicon** (M1 or later), the built-in GPU is used automatically.
  - Without either, the processor (CPU) does the work. Everything still works; analysis is just slower (see [How long it takes](#how-long-it-takes)). The app tells you when this is the case.

## Install

### 1. Install Python (if you don't have it)

- **Windows:** install Python 3.12 from [python.org/downloads/windows](https://www.python.org/downloads/windows/). On the first screen of the installer, tick **Add python.exe to PATH**. Or, in a terminal, run `winget install Python.Python.3.12`.
- **Mac:** install Python 3.12 from [python.org/downloads/macos](https://www.python.org/downloads/macos/), or with Homebrew: `brew install python@3.12`.
- **Linux:** install `python3` and `python3-venv` with your package manager.

### 2. Download Photo Curator

Either:

- On this page, press **Code → Download ZIP**, then unzip it somewhere permanent, for example your Documents folder; or
- With git: `git clone https://github.com/SavaStosic3/photo-curator.git`

Keep the folder after setup: the program runs from it.

### 3. Run the setup script (once)

It creates a private Python environment in a `.venv` folder inside the Photo Curator folder, so nothing else on your computer changes. It detects your graphics card, installs the right version of PyTorch, installs the other packages, and downloads the image model (about 1.7 GB). Allow 5 to 20 minutes, depending on your connection.

**Windows:** double-click **`setup.bat`**.
If Windows warns that the file came from the internet, choose **Run** (or **More info → Run anyway**). At the end, setup offers to put a Photo Curator shortcut on your desktop.

**Mac:** open **Terminal** (in Applications → Utilities), type `bash ` (with a space after it), drag **`setup.command`** from Finder into the Terminal window, and press **Return**.
You can also double-click `setup.command`. If macOS says it *cannot be opened because it is from an unidentified developer*, use the Terminal method above instead.

**Linux:** in a terminal, in the Photo Curator folder, run `bash setup.command`.

The setup script reports which processor will be used: `GPU ready: …`, or a note that the CPU will be used. You can run setup again at any time; for example, after updating your graphics driver.

### 4. Start it

- **Windows:** double-click **`start.bat`** (or the desktop shortcut).
- **Mac:** double-click **`start.command`** (or run `bash start.command` in Terminal). To keep it handy, drag it to the right-hand side of your Dock.
- **Linux:** `./start.command`

A small window opens (keep it open while you use the app), and Photo Curator opens in your web browser at `http://127.0.0.1:8765`. That address only works on your own computer. If another program already uses that port, Photo Curator takes the next free one and the window shows which. To stop Photo Curator, close that window.

## Get your photos ready

Point Photo Curator at **one folder** that holds your photos. It can contain folders inside folders, and it can mix sources: Photo Curator recognises each one and handles it correctly.

### Google Photos (Google Takeout)

1. Go to [takeout.google.com](https://takeout.google.com), press **Deselect all**, then tick **Google Photos**.
2. Optional: press **All photo albums included** and keep only the years you want (for example *Photos from 2024*).
3. Choose **.zip** and a file size of 50 GB, then create the export. Google emails you when it's ready.
4. Download **all** the zip files and unzip them **into the same folder**. Takeout spreads photos and their `.json` files across the zips, and they have to end up together.

The `.json` files hold each photo's original date, location and Google Photos link. With them, Photo Curator can open each photo straight in Google Photos, and its [delete helper](#google-photos) can delete confirmed photos for you. A photo that appears in several albums is counted once.

### iCloud Photos

Any of these works:

- **iCloud for Windows:** install it from the Microsoft Store and turn on **Photos**. In File Explorer, right-click the **iCloud Photos** folder and choose **Always keep on this device**, so the photos are actually downloaded. Then choose that folder in Photo Curator.
- **A full copy of your iCloud Photos:** at [privacy.apple.com](https://privacy.apple.com), choose **Request a copy of your data**, then **iCloud Photos**. Apple sends a link to a set of zips; unzip them all into one folder. The `Photo Details.csv` files in it give each photo's original date, and Photo Curator reads them.
- **A selection:** at [icloud.com/photos](https://www.icloud.com/photos), select photos and press the download button.

Edited copies (`IMG_E1234.JPG` next to `IMG_1234.JPG`) and Live Photo videos are kept together with their photo.

### Mac Photos

Either:

- **Choose the Photos library itself.** It's in your Pictures folder, called *Photos Library.photoslibrary*. Photo Curator only reads the original photos inside it and never changes the library. If you use iCloud Photos on that Mac, open **Photos → Settings → iCloud** and choose **Download Originals to this Mac** first, so the full-size photos are there. macOS may ask whether Terminal can access your Pictures folder: allow it. If the library still can't be read, give Terminal **Full Disk Access** in **System Settings → Privacy & Security**.
- **Or export first.** In Photos, select the photos, choose **File → Export → Export Unmodified Originals**, and choose a folder.

### Phones, cameras and other folders

Copy the photos onto your computer (for example a phone's `DCIM` folder, or a camera's memory card) or use a backup folder or external drive, and choose that folder. Dates come from the photo itself, then from its file name (`IMG_20240131_235959`, `PXL_…`, WhatsApp and screenshot names), then from the file's date.

- **Formats:** JPEG, HEIC/HEIF, PNG, WebP, AVIF, TIFF, BMP, GIF.
- **RAW files** (`.dng .cr2 .cr3 .nef .arw .raf .orf .rw2` and more): a RAW file next to a JPEG of the same shot goes together with it. A RAW file on its own is analysed too.
- **Videos** (`.mp4 .mov .m4v .avi .mkv .3gp` and more) appear on the Videos page. Short clips that belong to a Live Photo or motion photo stay with their photo instead.
- **Skipped:** system folders such as `$RECYCLE.BIN`, Synology `@eaDir` and the macOS `.Trashes`, hidden folders, and macOS `._` files. Photo Curator's own output folder is also skipped if it lies inside the photos folder.

## Use it

1. **Choose your photos folder** on the start page (type or paste the path, or press **Browse…**), and press **Scan folder**. Scanning only reads dates, so it's quick. The start page then shows your years and where the photos came from.
2. **Pick a year** at the top and press **Run**, or press **Run all years** to do the whole library, oldest year first. You can stop at any point, and the next run carries on where it stopped. Photos already analysed are not analysed again.
3. **Go through each month** (left column):
   - **Delete** tab: the photos suggested for deletion, each with a reason (*Screenshot*, *Very blurry*, *Weaker shot of the same moment* …). Press **Keep** on anything you want to keep.
   - **Print** tab: the print picks. The **Print** folder of each month holds full-resolution JPEG copies (HEIC converted), ready for a print lab. Each card shows how big it prints well (*Prints well up to 24×36 in*).
   - Click any photo for a large view. Keys: `←` `→` move, `D` delete, `P` print, `L` leave alone, `X` mark deleted, `O` open the photo, `Esc` close.
   - The **Change…** menu changes any decision. Your choices always win, also when you change the settings and re-sort.
   - **Crop preview** (large view): pick a paper shape (2:3, 4:5, 3:4, 5:7, 11:14, 1:1) to see what a print of that shape cuts off.
   - **See all** on a near-duplicate compares the whole group, with the suggested keeper marked.
4. **Videos** (left column): every video of the year with its length and size. Nothing is suggested. Click one to watch it, and press **Delete** to put it on the list. The **Biggest first** and **Under 5 seconds** tabs find the big wins and accidental clips.
5. **Best of the year** (left column): the strongest print picks of the year, side by side.
6. **Search** (top bar): words such as *mountains at sunset*, *birthday cake* or *dog*. It searches every year you've run, closest match first. **More like this** on a photo finds similar ones.
7. **Progress** (top bar): every year, month by month, with what's left to check, what's confirmed, and how much storage has been freed.

Photo Curator also writes everything to an output folder (default: `Pictures/Photo Curator`), so you can browse the results without the app:

```
Photo Curator/2024/
    2024 overview.html       every month, plus the best print picks of the year
    March/
        March 2024.html      thumbnails, reasons and links
        Delete list.csv
        Print list.csv       with the largest sharp and wall print sizes
        Print/               full-resolution copies of the print picks
    Travel/                  one folder per place (see below)
```

Month folders are named by month only, so your file manager sorts them alphabetically; the overview page lists them in calendar order.

## Deleting photos

Nothing is deleted in one step. First you **confirm** a month's Delete list (**Confirm March's list**), then you start the deleting in the **delete helper**. If anything changes after you confirm (you move a photo, or you change the settings and re-sort), the new photos show *not confirmed* and are left alone until you confirm them too.

Press **Open the delete helper** on a confirmed month, on the Videos page, or at the bottom of the left column. At the top, choose everything confirmed in the year, one month, or the videos. The helper then sorts what's ready by where it lives, and each kind gets its own section with the right way to delete it:

| Where the photos came from | What the helper does |
|---|---|
| Google Photos (Takeout) | Moves them to Google Photos Trash in a separate browser window, one at a time |
| Folders on this computer: phones, cameras, backups | Moves the files to the Recycle Bin (on a Mac: Trash) |
| iCloud | Moves the files to the Recycle Bin or Trash, and tells you what that means for iCloud |
| A Mac Photos library | Puts them in an album, ready to delete in the Photos app |

Videos you confirm on the Videos page are deleted the same way as photos from the same place.

### Files on this computer

Press **Move N photos to the Recycle Bin…** (on a Mac: **Trash**), then **Yes, move them**. Each photo goes to the Recycle Bin or Trash together with the files that belong to it: its unedited original, Live Photo clip and RAW file. Nothing is deleted outright, so you can put anything back from there. Only files inside your photos folder are touched, and every move is listed in `<date> Moved to Recycle Bin log.csv` (or `… Trash log.csv`) in the year folder.

### iCloud

iCloud photos have their own section with the same button, because what it means depends on the folder:

- In the *iCloud Photos* folder that **iCloud for Windows** keeps in sync, deleting a file deletes the photo from iCloud and your other devices too. iCloud keeps it in *Recently Deleted* for 30 days.
- In a **download** from iCloud (privacy.apple.com or icloud.com), moving the files only removes the copy on your computer. To free iCloud storage, also delete the photos in Photos on your iPhone, iPad or Mac, or at [icloud.com/photos](https://www.icloud.com/photos). The Delete list shows when each one was taken, which is how iCloud sorts them.

### Mac Photos library

Photo Curator never deletes files from inside a Photos library, because that would damage it. Instead, the helper gathers the photos for you in Photos:

1. **Make the album** puts every confirmed photo into an album called *Photo Curator - to delete*. The album is made fresh each time, so it holds exactly what's on your list. The first time, macOS asks whether Terminal may control Photos: allow it. The library you scanned must be the one open in Photos (hold **Option** while opening Photos to choose a library).
2. In Photos, open the album, press **⌘A** to select everything, then **⌘Delete**. Command-Delete deletes them from the library; Delete alone only takes them out of the album. Photos keeps them in *Recently Deleted* for 30 days.
3. Back in Photo Curator, press **Mark N photos deleted…**, then **Yes**.

The album step works with libraries from macOS Catalina (Photos 5) onwards; photos from older libraries have to be found by date. If you scanned a copy of a library on Windows, delete the photos in Photos on the Mac, then mark them deleted.

### Google Photos

Deleting the files of a Takeout does nothing to Google Photos, so for Google Photos there are two ways:

- **By hand:** **Open next 10 in Google Photos** on a month's Delete list opens them as browser tabs. Delete them there, then press **Mark those 10 deleted** (or mark them one by one, `X` in the large view).
- **With the delete helper.** Its Google Photos section controls a separate Chrome or Edge window, so you can watch it work:
  1. **Open browser window** starts Chrome (or Edge) with its own profile. Sign in to Google Photos there the first time. Your normal browser isn't touched.
  2. Press **Start**, then **Yes, start**.
  3. For each confirmed photo it opens the photo's own Google Photos page, checks it's the right photo, and moves it to Google Photos Trash. It waits for proof the photo went before marking it deleted. Photos you already deleted are marked **Already gone**.
  4. It never chooses *Delete permanently*. After the first 3 photos it **pauses** so you can check them at [photos.google.com/trash](https://photos.google.com/trash). Press **Continue** to go on.
  5. It stops by itself if it gets signed out, sees an unusual page, or can't confirm several photos in a row. **Stop** works at any time. Everything it did is logged in `<date> Delete helper log.csv` in the year folder.

Google Photos keeps deleted photos in Trash for 60 days. Google doesn't officially support automating its website, so the helper goes slowly (about one photo every 2 to 3 seconds), and if Google changes its pages, the helper stops rather than guesses. Photos without a Google Photos link (no `.json` file was found for them) can't be opened by the helper: open each with **Search Google Photos** and delete it there.

## Travel folders

Each year gets a `Travel` folder with one folder per country you visited, plus one per province or state of your home country away from your home region:

```
Photo Curator/2024/Travel/Portugal/
    Portugal 2024.html      visits and days, with cities and print picks marked
    Photo list.csv
    Photos/                 full-resolution JPEGs named "2024-05-14 IMG_1234.jpg", in date order
    Book/                   only the photos you picked for a travel book
```

- **Home** is worked out from your photos: the country and region where you took photos in the most different months. The Travel page shows what it found. If it's wrong, set your home country and region in **Settings**.
- **Location** comes from each photo's GPS (from the photo itself, or Google's `.json` file). Photos without GPS take the place of the photos taken just before and after them. Place names are worked out offline.
- Photos on the Delete list and screenshots are left out. Places with fewer than 5 photos (an airport layover, say) are skipped; change that in **Settings**.
- **Picking photos for a book:** open **Travel** in the left column and press **Choose book photos** on a place. Press **Add to book** on a photo (or `B` in the large view). Each pick is copied to that place's `Book` folder straight away. Upload the `Book` folder to your photo book service.

## Settings

- **Photos folder** and **Output folder.**
- **Deleting:** *Gentle* (clear junk only), *Balanced* (recommended) or *Thorough* (stricter, and also lists borderline photos: possible junk, soft focus and dull shots).
- **Printing:** *Picky*, *Balanced* (recommended) or *Generous*. Scenery needs a lower score to become a print pick than other photos (people, pets, food), which need to really stand out.
- **Near-duplicates** on or off. On: weaker shots of the same moment go on the Delete list, and of several similar print picks only the best is kept.
- **Shortest long side for prints:** photos smaller than this aren't print picks (default 2400 px, which is 8×12 in at 200 dpi).
- **Home country and region** for travel folders (empty: worked out from your photos).
- **Delete helper browser:** Chrome or Edge.
- **Fine-tune thresholds** for exact numbers. Each photo's sharpness and aesthetic score are shown in its large view, so you can see where the lines fall.

**Save and re-sort year** applies new settings in seconds. It reuses the analysis rather than running it again.

## How it decides

| Check | How |
|---|---|
| Blur, exposure, blank frames | OpenCV: sharpness of the sharpest parts of the photo, brightness and contrast |
| Screenshots | File name, missing camera details, phone-screen shape |
| What's in the photo | [CLIP](https://github.com/mlfoundations/open_clip) ViT-L/14, matched against descriptions such as "a receipt", "a mountain landscape", "a group of friends" |
| How good it looks | LAION aesthetic predictor (a 1 to 10 score) on top of CLIP |
| Bursts and repeats | CLIP similarity between photos taken within 10 minutes of each other: the best shot is kept, and the rest are suggested for deletion |
| One print per scene | Similar print picks from the same hour count as one, and the best is kept |
| Print size | Pixels at 300 dpi (sharp up close) and 150 dpi (fine on a wall) |

Photos the checks can't call either way are left alone rather than guessed. The *Thorough* setting lists them for deletion instead, with reasons such as *Possibly a screenshot* or *Soft focus*, so you can decide. Videos are never judged.

## How long it takes

Rough figures:

| | With an NVIDIA graphics card | Processor (CPU) only |
|---|---|---|
| Analysis | about 20 to 40 photos a second: 10,000 photos in 5 to 10 minutes | about 1 to 5 photos a second: 10,000 photos in 40 minutes to 3 hours |

Apple Silicon Macs fall in between. Reading HEIC files and slow external drives can halve these speeds.

The top bar shows what's being used: the graphics card's name, or **CPU · slow**. When no usable graphics card is found, the app also shows a notice before you start a run, saying why and what to try.

Other steps:

- **Scanning:** seconds to a few minutes; it reads only dates.
- **Videos:** 3 to 4 a second (length and one still frame each).
- **Re-sorting after changing settings:** seconds.
- **Google Photos delete helper:** about 25 photos a minute.

## Troubleshooting

- **The top bar says "CPU · slow", but I have a graphics card.** Hover over it to see why. For an NVIDIA card: update the driver from [nvidia.com/drivers](https://www.nvidia.com/drivers), then run the setup script again. AMD and Intel graphics cards aren't supported; Photo Curator uses the processor on those computers.
- **"Python 3.10 to 3.13 was not found."** Install Python 3.12 (see [Install](#install)) and run the setup script again. On Windows, make sure *Add python.exe to PATH* was ticked.
- **Intel Mac:** the last PyTorch release for Intel Macs needs Python 3.12 or older; the setup script tells you if you need a different version.
- **The Browse… button doesn't open a folder picker.** Paste the path instead. Windows: in File Explorer, Shift + right-click the folder and choose *Copy as path*. Mac: select the folder in Finder and press Option + Command + C.
- **Mac: "Operation not permitted" when scanning.** Give Terminal access in **System Settings → Privacy & Security → Files and Folders** (or **Full Disk Access** for a Photos library).
- **A Google photo shows "Search Google Photos" instead of a direct link.** Its `.json` file wasn't found next to it. Unzip all the Takeout zips into the same folder and scan again.
- **Mac: "Make the album" says it isn't allowed to control Photos.** Open **System Settings → Privacy & Security → Automation** and allow Terminal to control Photos, then try again.
- **Google won't let you sign in in the delete helper's window** ("This browser may not be secure"): in **Settings**, switch the delete helper's browser to Edge (or Chrome), close the helper's window and open it again.
- **Photos have the wrong date.** Photo Curator uses, in order: Google's `.json` file, the date in the photo, iCloud's `Photo Details.csv`, the file name, and finally the file's date. Photos copied without any of these get the date they were copied.

Advanced options:

- `start.bat --port 9000` (or `start.command --port 9000`) uses another port; `--no-browser` doesn't open the browser.
- Set `PHOTOCURATOR_DEVICE=cpu` to force the processor, and `PHOTOCURATOR_DATA` to keep the database somewhere else.

## Privacy

Photo Curator runs on your own computer. Your photos and the results stay there. The web page it opens is served only to your own computer (`127.0.0.1`). It goes online only to download the image models once, and, when you use them, to open Google Photos links and run the delete helper in your own browser window. There are no accounts, no analytics and no tracking.

## Starting over and uninstalling

- **Start over:** close Photo Curator and delete the `data` folder inside the Photo Curator folder. That removes the analysis and your decisions. The output folders stay.
- **Uninstall:** delete the Photo Curator folder and, if you want, the output folder. The CLIP image model is cached in your user folder under `.cache/huggingface`; delete that too to free about 1.7 GB.

## Credits

- Image model: CLIP ViT-L/14 by OpenAI, via [OpenCLIP](https://github.com/mlfoundations/open_clip).
- Aesthetic score: [improved-aesthetic-predictor](https://github.com/christophschuhmann/improved-aesthetic-predictor) by Christoph Schuhmann (Apache-2.0), downloaded on first use.
- Place names: [reverse_geocoder](https://github.com/thampiman/reverse-geocoder), using GeoNames data, offline.
- Built with PyTorch, Pillow, pillow-heif, OpenCV, Flask, Playwright and Send2Trash.

## License

[MIT](LICENSE)
