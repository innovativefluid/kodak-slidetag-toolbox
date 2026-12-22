"""What this app remembers: the user's tag, and what it last saved to the tag's 12 album positions.

The tag cannot report what it holds, so the app keeps its own copy: one small PNG per position
(the exact colour codes as a palette image) in a per-user folder.
"""
import json
import os
import re
import sys
import tempfile

from PIL import Image

from .core import _PREVIEW_PALETTE, SLOTS, VALID_CODES, H, W, printable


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


def _write(path, save):
    """Replace a file in one step. Remembering is a convenience: a full or read-only disk must never fail a send."""
    tmp = None
    try:
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)       # what's in it is nobody else's business
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), suffix=".tmp")
        with os.fdopen(fd, "wb") as f:
            save(f)
        os.replace(tmp, path)
    except OSError:
        if tmp:
            try:
                os.remove(tmp)
            except OSError:
                pass


class TagMemory:
    """address and name of the user's tag, and album: the address of the tag that the AlbumStore describes."""

    def __init__(self, folder=None):
        self.file = os.path.join(folder or default_dir(), "tag.json")
        self.address = self.name = self.album = ""
        try:
            with open(self.file, encoding="utf-8") as f:
                data = json.loads(f.read(4096))
            for key in ("address", "album"):
                if re.fullmatch(r"[0-9A-Fa-f:-]{8,40}", data[key]):
                    setattr(self, key, data[key])
            self.name = printable(data["name"], 40)
        except Exception:                          # missing or damaged: nothing is remembered
            pass

    def _save(self):
        data = json.dumps({"address": self.address, "name": self.name, "album": self.album})
        _write(self.file, lambda f: f.write(data.encode()))

    def is_new(self, device):
        """True if the album memory belongs to a different tag than this one."""
        return bool(device and self.album and self.album != device[0])

    def connected(self, device, own=True):
        """Note the tag that was just connected. own: remember it as the user's tag."""
        before = (self.address, self.name, self.album)
        self.album = device[0]
        if own:
            self.address, self.name = device
        if before != (self.address, self.name, self.album):
            self._save()

    def forget(self):
        self.address = self.name = ""
        self._save()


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
        _write(self._file(slot), lambda f: im.save(f, "PNG"))

    def clear(self, slot):
        self.slots.pop(slot, None)
        try:
            os.remove(self._file(slot))
        except OSError:
            pass

    def clear_all(self):
        for slot in SLOTS:
            self.clear(slot)
