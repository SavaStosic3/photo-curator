# Security

## Report a problem

Please report security problems privately: on the repository's **Security** tab, press **[Report a vulnerability](https://github.com/SavaStosic3/photo-curator/security/advisories/new)**. Don't open a public issue. Fixes are made for the newest version only.

## How Photo Curator protects you

- The web page is served only on `127.0.0.1`. Requests from other websites, or addressed to another host name, are refused.
- Photos are never uploaded. The image model runs on your computer.
- Your photos folder is only read, apart from moving files on a confirmed Delete list to the Recycle Bin or Trash.
- The Google Photos delete helper uses a separate browser profile, stored in the `data` folder. It opens only the photos on your confirmed lists, and never confirms a permanent deletion. **While its window is open, other programs on your computer could control that browser**, so close it when you're done. Delete `data/browser-profile` to sign it out.
- The aesthetic model is downloaded from a fixed version and checked before use.

The `data` folder holds thumbnails, places and decisions about your photos, and possibly the helper's Google sign-in. Don't share it.
