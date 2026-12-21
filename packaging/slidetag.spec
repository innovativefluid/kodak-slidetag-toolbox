# PyInstaller recipe for all three systems:  pyinstaller --noconfirm packaging/slidetag.spec
import os
import re
import sys

root = os.path.abspath(os.path.join(SPECPATH, ".."))
version = re.search(r'__version__ = "([^"]+)"', open(os.path.join(root, "src", "slidetag", "__init__.py")).read()).group(1)
build = os.path.join(SPECPATH, "build")
backend = {"win32": "winrt", "darwin": "corebluetooth"}.get(sys.platform, "bluezdbus")

a = Analysis(
    [os.path.join(SPECPATH, "entry.py")],
    pathex=[os.path.join(root, "src")],
    hiddenimports=[f"bleak.backends.{backend}.client", f"bleak.backends.{backend}.scanner", "PIL._tkinter_finder"],
    # The app has no network code, so OpenSSL stays out; the EPS reader would start Ghostscript.
    excludes=["ssl", "_ssl", "_hashlib", "PIL.EpsImagePlugin", "gi", "unittest", "doctest", "pydoc", "pdb", "numpy", "pytest", "PyQt5", "PyQt6", "PySide2", "PySide6", "IPython", "matplotlib"],
    noarchive=False,
)
pyz = PYZ(a.pure)

icon = {"win32": os.path.join(build, "icon.ico"), "darwin": os.path.join(build, "icon.icns")}.get(sys.platform)
if icon and not os.path.exists(icon):
    icon = None
gui_name = "slidetag-toolbox" if sys.platform.startswith("linux") else "SlideTagToolbox"
exes = [EXE(pyz, a.scripts, [], exclude_binaries=True, name=gui_name, console=False, icon=icon, upx=False)]
if sys.platform == "win32":      # a second, console program so the command line prints its output
    exes.append(EXE(pyz, a.scripts, [], exclude_binaries=True, name="slidetag", console=True, icon=icon, upx=False))
coll = COLLECT(*exes, a.binaries, a.datas, name="SlideTagToolbox", upx=False)

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="SlideTag Toolbox.app",
        icon=icon,
        bundle_identifier="io.github.innovativefluid.SlideTagToolbox",
        version=version,
        info_plist={
            "CFBundleDisplayName": "SlideTag Toolbox",
            "CFBundleShortVersionString": version,
            "NSHighResolutionCapable": True,
            "NSBluetoothAlwaysUsageDescription": "SlideTag Toolbox uses Bluetooth to send pictures to your SlideTag.",
            "NSBluetoothPeripheralUsageDescription": "SlideTag Toolbox uses Bluetooth to send pictures to your SlideTag.",
        },
    )
