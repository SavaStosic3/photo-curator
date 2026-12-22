# Changelog

## 1.1.0

**Safer**

- Deleting the best shot of a burst now keeps the next best one, instead of leaving the whole moment on the Delete list.
- Nothing is moved from drives without a Recycle Bin on Windows (USB sticks, memory cards, network drives), where it would be deleted for good. Files too big for the Recycle Bin are left alone too.
- A file that changed since the scan, or that a photo you keep also uses, is no longer moved.
- Other websites can't read or control the app while it runs.
- The delete helper no longer takes a sign-in or error page as proof that a photo was deleted.
- The aesthetic model is downloaded from a fixed version and checked.

**Fixed**

- Google Takeout: photos with similar or shortened names could get each other's date, place or link. An unclear match now gives no link instead of a wrong one.
- Places found in the photos were forgotten when scanning again.
- 16-bit scans were read as blank white pictures.
- Photos that couldn't be read once (an unplugged drive, for example) are tried again.
- A list left open in Excel no longer stops a run.
- A damaged settings file no longer stops the app from starting.
- The photos and output folders can't be changed in the middle of a run, which could split its results over two folders.
- The Windows desktop shortcut works when the folder's path has an apostrophe in it.
- On a Mac, `setup.command` and `start.command` can be opened with a double-click.
- Shortcuts in the large view no longer react to Ctrl or Cmd (Ctrl+P, Ctrl+D).

**New**

- Undo for decisions, with a button or `Z`.
- The name in the top bar leads back to the start page, to scan again or change the folder.
- Clear messages when the app isn't running, a folder is missing or holds no photos, or a run stops with an error.
- Better keyboard use, contrast and layout in narrow windows.
- Python 3.14.
- An install guide, a user guide, and demo photos to try the app with.

## 1.0.0

First version.
