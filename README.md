# SlideTag Toolbox

Send photos, QR codes, name tags and text cards to a **KODAK SlideTag** e-paper keychain over Bluetooth,
from Windows, macOS or Linux. No phone app, no account.

![SlideTag Toolbox](docs/screenshot.png)

## Features

- **Photos:** crop by dragging and zooming, brightness, contrast, saturation, three dither styles.
- **Text and frames on photos:** text in a band or outlined; border, polaroid, rounded or circle frames.
- **Made in the app:** QR codes, name tags, and text cards that double as to-do lists.
- **Album and slideshow:** fill the tag's 12 positions, edit and reorder them; shown in order, at random or as a slideshow.
- **Countdown and calendar** over your picture, drawn by the tag itself.
- **Drag and drop** photos onto the window.
- **Exact preview:** what you see is what the tag shows, in its six colours. Resize the window for a bigger one.
- **Command line** for everything, for scripts and automation.

![What you can put on the tag](docs/examples.png)

## Download

Get the latest build from [Releases](https://github.com/innovativefluid/kodak-slidetag-toolbox/releases).

| System | File |
| --- | --- |
| Windows 10/11 | `…-windows-x64-setup.exe` (installer) or `…-windows-x64-portable.zip` |
| macOS, Apple Silicon | `…-macos-arm64.dmg` |
| Linux | `…-linux-x86_64.flatpak`, or `…-linux-x86_64.tar.gz` to run without installing |

The builds are not code-signed, so the first start needs a confirmation: on Windows **More info → Run anyway**,
on macOS **System Settings → Privacy & Security → Open Anyway** (after trying to open it once).
Linux Flatpak: `flatpak install --user SlideTagToolbox-*.flatpak`.

**Verify a download** (optional): `gh attestation verify FILE --repo innovativefluid/kodak-slidetag-toolbox`
proves that the file was built from this repository by its public build workflow.

## Use

1. **Show** a photo, a QR code, a name tag or a text card. Drop a photo onto the window to open it.
2. **Edit** a photo: drag to move, scroll or Zoom to crop, set brightness, contrast and saturation,
   add **text** (dark or light band, or outlined letters) and a **frame** (border, polaroid, rounded, circle).
3. **Send as**: now, album, slideshow, a countdown to a day, or with the calendar.
4. Press the button on the tag to wake it, then send.

The first time, the app picks the closest SlideTag and remembers it. After that it only talks to yours, and asks
before switching to a different one. **Forget** (above the Beep button) or `slidetag --forget-tag` starts over.

A text card turns lines starting with `- ` into bullets and `[ ]` / `[x]` into check boxes, so it also works as a to-do list.

**Album and slideshow.** Choosing either shows the tag's 12 positions. The picture you were making goes into
the first free one; add or drop more photos to fill the rest. Click a position to edit its picture with all
the tools above, and drag positions (or use ◀ ▶) to change the order. The album steps through the pictures
when you press the tag's button, in order or at random; the slideshow moves on at midnight every 1 to 30 days.
Sending uploads only what changed and deletes positions you removed. The tag can't report what it holds, so the
app remembers what it last saved there.

| Album | Text card |
| --- | --- |
| ![Album](docs/album.png) | ![Text card](docs/text-card.png) |

## Command line

Installed from source the command is `slidetag`; in the Windows build it is `slidetag.exe` next to the app.

    slidetag photo.jpg                            # show now
    slidetag --slot 3 photo.jpg                   # save to album position 3
    slidetag a.jpg b.jpg c.jpg                    # album positions 1-3
    slidetag --qr https://example.org --caption "Scan me"
    slidetag --nametag "Sam Rivera" --line "Platform team" --colour blue
    slidetag --card "To do" --body '- Milk\n[ ] Call grandma'
    slidetag photo.jpg --frame polaroid --text "Summer 2026"
    slidetag a.jpg b.jpg c.jpg --slideshow 3       # slideshow, next picture every 3 days
    slidetag --delete 2,5                         # delete album positions
    slidetag photo.jpg --countdown 2027-06-30 --style 2
    slidetag --forget-tag                         # remember a different tag next time
    slidetag --self-test                          # check the installation, no tag needed
    slidetag --help

## From source

Needs Python 3.10+ with Tk.

    pip install .          # then run: slidetag
    ./install.sh           # Linux: per-user install with launcher entry (./uninstall.sh removes it)

Tests: `pip install pytest && pytest`. Release builds are made by the GitHub workflow in
`.github/workflows/build.yml` from the recipes in `packaging/`: set the version in
`src/slidetag/__init__.py`, then run the workflow on `main` with **release** ticked (or push a `v…` tag).
Dependencies are locked by checksum; `packaging/lock.sh` updates them.

## Notes

- Tested on a real tag on Linux. If something fails, please open an issue with the text under **Details**
  at the bottom of the window.
- Countdown and calendar are drawn by the tag itself over your picture, so the preview cannot show them.
- On Linux the tag needs BlueZ. The Flatpak can read (not change) your home folder; photos outside it, such as on
  other drives, can't be opened there. It has no network access and can't see `~/.ssh` or `~/.gnupg`.
- **Privacy:** the app never goes online. Its two links open in your browser. It keeps your tag's Bluetooth address and a copy
  of the pictures on it in your user folder. The Bluetooth link to the tag has no encryption or pairing (that is how the tag
  works), so don't send it anything secret, such as a QR code with your Wi-Fi password, where strangers are in range.
- Unofficial. Not affiliated with Kodak or RETO. The protocol was worked out by
  [Fexiven/kodak-slidetag](https://github.com/Fexiven/kodak-slidetag).

MIT licence.
