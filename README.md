# SlideTag Toolbox

Send photos, QR codes and name tags to a **KODAK SlideTag** e-paper keychain over Bluetooth,
from Windows, macOS or Linux. No phone app, no account.

![SlideTag Toolbox](docs/screenshot.png)

## Download

Get the latest build from [Releases](https://github.com/innovativefluid/kodak-slidetag-toolbox/releases).

| System | File |
| --- | --- |
| Windows 10/11 | `…-windows-x64-setup.exe` (installer) or `…-windows-x64-portable.zip` |
| macOS, Apple Silicon | `…-macos-arm64.dmg` |
| Linux | `…-linux-x86_64.flatpak`, or `…-linux-x86_64.tar.gz` to run without installing |

The builds are not code-signed: on Windows choose **More info → Run anyway**, on macOS right-click the
app and choose **Open** the first time. Linux Flatpak: `flatpak install --user SlideTagToolbox-*.flatpak`.

## Use

1. **Show** a photo, a QR code (link or text) or a name tag.
2. **Edit** a photo: drag to move, scroll or Zoom to crop, set brightness, contrast and saturation.
3. **Send as**: now, to one of the 12 album positions, as a countdown to a day, or with the calendar.
4. Press the button on the tag to wake it, then send.

| QR code | Name tag |
| --- | --- |
| ![QR code](docs/qr-code.png) | ![Name tag](docs/name-tag.png) |

## Command line

Installed from source the command is `slidetag`; in the Windows build it is `slidetag.exe` next to the app.

    slidetag photo.jpg                            # show now
    slidetag --slot 3 photo.jpg                   # save to album position 3
    slidetag a.jpg b.jpg c.jpg                    # album positions 1-3
    slidetag --qr https://example.org --caption "Scan me"
    slidetag --nametag "Sam Rivera" --line "Platform team" --colour blue
    slidetag photo.jpg --countdown 2027-06-30 --style 2
    slidetag --self-test                          # check the installation, no tag needed
    slidetag --help

## From source

Needs Python 3.10+ with Tk.

    pip install .          # then run: slidetag
    ./install.sh           # Linux: per-user install with launcher entry (./uninstall.sh removes it)

Tests: `pip install pytest && pytest`. Release builds are made by the GitHub workflow in
`.github/workflows/build.yml` from the recipes in `packaging/`: set the version in
`src/slidetag/__init__.py`, then run the workflow on `main` with **release** ticked (or push a `v…` tag).

## Notes

- Early version. The data sent to the tag is checked byte for byte against the web tool below, but it has
  seen little testing on real tags. Please open an issue with the text under **Details** if something fails.
- Countdown and calendar are drawn by the tag itself over your picture, so the preview cannot show them.
- On Linux the tag needs BlueZ; the Flatpak may only read your Pictures, Downloads, Documents and Desktop folders.
- Unofficial. Not affiliated with Kodak or RETO. The protocol was worked out by
  [Fexiven/kodak-slidetag](https://github.com/Fexiven/kodak-slidetag).

MIT licence.
