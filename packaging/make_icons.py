"""Write the app icon in the formats the installers need: build/icon.ico, icon.icns, icon.png."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
from slidetag.content import app_icon  # noqa: E402

out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "build")
os.makedirs(out, exist_ok=True)
big = app_icon(1024)
big.resize((256, 256)).save(os.path.join(out, "icon.png"))
big.resize((256, 256)).save(os.path.join(out, "icon.ico"), sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
try:
    big.save(os.path.join(out, "icon.icns"))
except Exception as e:                      # only needed on macOS
    print(f"icns skipped: {e}")
print("icons written to", out)
