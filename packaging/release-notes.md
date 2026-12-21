## Downloads

| System | File | How |
| --- | --- | --- |
| Windows 10/11 | `…-windows-x64-setup.exe` | Installer, no administrator rights needed |
| Windows 10/11 | `…-windows-x64-portable.zip` | Unzip anywhere and run `SlideTagToolbox.exe` |
| macOS (Apple Silicon) | `…-macos-arm64.dmg` | Drag to Applications |
| Linux | `…-linux-x86_64.flatpak` | `flatpak install --user SlideTagToolbox-*.flatpak` |
| Linux | `…-linux-x86_64.tar.gz` | Unpack and run `SlideTagToolbox/slidetag-toolbox` |

The programs are not code-signed. Windows SmartScreen shows "Windows protected your PC": choose **More info → Run anyway**.
On macOS, try to open the app once, then choose **Open Anyway** under **System Settings → Privacy & Security**, and allow Bluetooth when asked.
`SHA256SUMS.txt` lists the checksums of all files. `gh attestation verify FILE --repo innovativefluid/kodak-slidetag-toolbox` proves where a file was built.

Unofficial software, not affiliated with Kodak or RETO.
