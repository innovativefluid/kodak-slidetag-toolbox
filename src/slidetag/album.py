"""What this app last saved to each of the tag's 12 album positions.

The tag cannot report what it holds, so the app keeps its own copy: one small PNG per position
(the exact colour codes as a palette image) in a per-user folder.
"""
import os
import sys
import tempfile

from PIL import Image

from .core import _PREVIEW_PALETTE, SLOTS, VALID_CODES, H, W


def default_dir():
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser(r"~\AppData\Local")
        return os.path.join(base, "SlideTag Toolbox", "album")
    if sys.platform == "darwin":
        return os.path.expanduser("~/Library/Application Support/SlideTag Toolbox/album")
    base = os.environ.get("XDG_STATE_HOME", "")
    if not os.path.isabs(base):                    # unset, or invalid according to the XDG rules
        base = os.path.expanduser("~/.local/state")
    return os.path.join(base, "slidetag-toolbox", "album")


class AlbumStore:
    def __init__(self, path=None):
        self.path = path or default_dir()
        self.slots = {}
        for slot in SLOTS:
            try:
                with Image.open(self._file(slot), formats=["PNG"]) as im:
                    if im.mode == "P" and im.size == (W, H):
                        idx = im.tobytes()
                        if not idx.translate(None, VALID_CODES):
                            self.slots[slot] = bytearray(idx)
            except Exception:                      # missing, damaged or foreign file: treat as unknown
                pass

    def _file(self, slot):
        return os.path.join(self.path, f"position-{slot:02d}.png")

    def get(self, slot):
        return self.slots.get(slot)

    def set(self, slot, idx):
        if slot not in SLOTS or len(idx) != W * H:
            raise ValueError("bad album position or picture")
        self.slots[slot] = bytearray(idx)
        im = Image.frombytes("P", (W, H), bytes(idx))
        im.putpalette(_PREVIEW_PALETTE)
        tmp = None
        try:
            os.makedirs(self.path, mode=0o700, exist_ok=True)       # the pictures are nobody else's business
            fd, tmp = tempfile.mkstemp(dir=self.path, suffix=".tmp")
            with os.fdopen(fd, "wb") as f:
                im.save(f, "PNG")
            os.replace(tmp, self._file(slot))
        except OSError:                            # remembering is a convenience; never fail a send over it
            if tmp:
                try:
                    os.remove(tmp)
                except OSError:
                    pass

    def clear(self, slot):
        self.slots.pop(slot, None)
        try:
            os.remove(self._file(slot))
        except OSError:
            pass

    def clear_all(self):
        for slot in SLOTS:
            self.clear(slot)
