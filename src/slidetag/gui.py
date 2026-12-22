"""SlideTag Toolbox window.

Left: a slide mount showing exactly what the tag will show, with photo tools (adjust, text, frame) under it.
Right: what to show and how to send it. For an album or slideshow, the 12 positions appear there and the editor
works on the selected one.
"""
import asyncio
import os
import platform
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
import traceback
import webbrowser
from datetime import date, timedelta
from tkinter import filedialog
from tkinter import font as tkfont
from urllib.parse import unquote, urlsplit

from PIL import Image, ImageTk

from . import __version__
from .album import AlbumStore, TagMemory
from .content import (COLOURS, FRAME_COLOURS, app_icon, demo_image, photo_box, photo_picture, render_card,
                      render_nametag, render_qr, system_env)
from .core import SLOTS, OtherTag, Tag, clamp_pan, dither, open_image, preview, printable

APP_NAME = "SlideTag Toolbox"
MAC, WINDOWS = sys.platform == "darwin", sys.platform == "win32"
BG, PANEL, RAISED, HOVER, LINE = "#1b1917", "#24201d", "#322d29", "#3e3833", "#3a342f"
TEXT, MUTED, DIM = "#f1ebe0", "#a0978b", "#6a6259"
ACCENT, ACCENT_HI, ON_ACCENT = "#f2a71b", "#ffc04a", "#1b1917"
MOUNT, MOUNT_EDGE, INK, WINDOW = "#ece5d6", "#cfc5ae", "#7a705f", "#191715"
GOOD, BAD = "#86c67f", "#ec7462"
REPO_URL = "https://github.com/innovativefluid/kodak-slidetag-toolbox"
SITE_URL = "https://innovativefluid.net"
IMAGE_TYPES = ("jpg", "jpeg", "png", "webp", "avif", "gif", "bmp", "tif", "tiff")
DESIGN_BESIDE = (1000, 975)       # window size at 96 dpi with the controls beside the preview
DESIGN_BELOW = (560, 1700)       # ... and with the controls below it (narrow screens)

_scale = 1.0                     # UI scale for high-DPI screens, set once the window exists


def px(v):
    """Design pixels (at 96 dpi) -> screen pixels."""
    return round(v * _scale)


class Button(tk.Label):
    """Flat, touch-sized button. kind: plain | primary | toggle."""

    def __init__(self, parent, text, command, kind="plain", padx=12, pady=10, **kw):
        super().__init__(parent, text=text, padx=px(padx), pady=px(pady), **kw)
        self.kind, self.command, self.enabled, self.selected, self.hover = kind, command, True, False, False
        self.bind("<Enter>", lambda e: self._set(hover=True))
        self.bind("<Leave>", lambda e: self._set(hover=False))
        self.bind("<ButtonRelease-1>", self._click)
        self.paint()

    def _set(self, **kw):
        if any(getattr(self, k) != v for k, v in kw.items()):       # repaint only when something changed
            self.__dict__.update(kw)
            self.paint()

    def _click(self, e):
        if self.enabled and 0 <= e.x <= self.winfo_width() and 0 <= e.y <= self.winfo_height():
            self.command()

    def enable(self, on):
        self._set(enabled=bool(on))

    def select(self, on):
        self._set(selected=bool(on))

    def paint(self):
        if not self.enabled:
            bg, fg = PANEL, DIM
        elif self.kind == "primary":
            bg, fg = (ACCENT_HI if self.hover else ACCENT), ON_ACCENT
        elif self.selected:
            bg, fg = ACCENT, ON_ACCENT
        else:
            bg, fg = (HOVER if self.hover else RAISED), TEXT
        self.config(bg=bg, fg=fg, cursor="hand2" if self.enabled else "arrow")


class Choice(tk.Frame):
    """A row (or grid) of toggle buttons where exactly one is selected."""

    def __init__(self, parent, options, on_change, columns=None, **btn):
        super().__init__(parent, bg=BG)
        self.value, self.on_change, self.buttons = options[0][1], on_change, {}
        columns = columns or len(options)
        for i, (label, value) in enumerate(options):
            b = Button(self, label, lambda v=value: self.pick(v), kind="toggle", **btn)
            b.grid(row=i // columns, column=i % columns, sticky="ew", padx=(0, px(2)), pady=(0, px(2)))
            self.buttons[value] = b
        for c in range(columns):
            self.columnconfigure(c, weight=1, uniform="choice")
        self._mark()

    def _mark(self):
        for v, b in self.buttons.items():
            b.select(v == self.value)

    def set(self, value):
        """Select without calling on_change."""
        self.value = value
        self._mark()

    def pick(self, value):
        if value != self.value:
            self.value = value
            self._mark()
            self.on_change()

    def enable(self, on):
        for b in self.buttons.values():
            b.enable(on)


class Slider(tk.Frame):
    """Labelled slider drawn on a canvas (same look on every system). Double-click to reset."""

    def __init__(self, parent, label, lo, hi, default, on_change, fmt, fonts):
        super().__init__(parent, bg=BG)
        self.lo, self.hi, self.default, self.value = lo, hi, default, default
        self.on_change, self.fmt, self.enabled = on_change, fmt, True
        top = tk.Frame(self, bg=BG)
        top.pack(fill="x")
        tk.Label(top, text=label, bg=BG, fg=MUTED, font=fonts["caps"], anchor="w").pack(side="left")
        self.readout = tk.Label(top, text=fmt(default), bg=BG, fg=TEXT, font=fonts["small"], anchor="e")
        self.readout.pack(side="right")
        self.knob = px(22)
        self.track = tk.Canvas(self, width=1, height=px(20), bg=BG, highlightthickness=0, cursor="hand2")
        self.track.pack(fill="x", pady=(px(4), 0))
        self.track.bind("<Configure>", lambda e: self.draw())
        self.track.bind("<Button-1>", self._drag)
        self.track.bind("<B1-Motion>", self._drag)
        self.track.bind("<Double-Button-1>", lambda e: self.set(self.default))

    def _x(self, value):
        span = max(1, self.track.winfo_width() - self.knob)
        return self.knob / 2 + (value - self.lo) / (self.hi - self.lo) * span

    def _drag(self, e):
        if self.enabled:
            span = max(1, self.track.winfo_width() - self.knob)
            frac = min(1.0, max(0.0, (e.x - self.knob / 2) / span))
            self.set(round(self.lo + frac * (self.hi - self.lo)))

    def draw(self):
        c, w, h = self.track, self.track.winfo_width(), self.track.winfo_height()
        c.delete("all")
        mid, x = h / 2, self._x(self.value)
        c.create_rectangle(0, mid - px(3), w, mid + px(3), fill=RAISED, outline="")
        if self.enabled:
            origin = self._x(self.default)
            c.create_rectangle(min(origin, x), mid - px(3), max(origin, x), mid + px(3), fill=ACCENT, outline="")
        c.create_rectangle(x - self.knob / 2, 0, x + self.knob / 2, h, fill=ACCENT if self.enabled else DIM, outline="")

    def set(self, value, notify=True):
        value = min(self.hi, max(self.lo, value))
        changed, self.value = value != self.value, value
        self.readout.config(text=self.fmt(value))
        self.draw()
        if notify and changed:
            self.on_change()

    def enable(self, on):
        if self.enabled == bool(on):
            return
        self.enabled = bool(on)
        self.track.config(cursor="hand2" if on else "arrow")
        self.readout.config(fg=TEXT if on else DIM)
        self.draw()


class Stack(tk.Frame):
    """Pages on top of each other; the tallest sets the height so the window never jumps."""

    def __init__(self, parent):
        super().__init__(parent, bg=BG)
        self.columnconfigure(0, weight=1)
        self.pages = {}

    def page(self, key):
        f = tk.Frame(self, bg=BG)
        f.grid(row=0, column=0, sticky="nsew")
        self.pages[key] = f
        return f

    def show(self, key):
        self.pages[key].tkraise()


def _round_pts(x0, y0, x1, y1, r):
    return [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1,
            x0 + r, y1, x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]


def open_link(url):
    """Open a web page in the default browser. -> False if there is none"""
    if not (sys.platform.startswith("linux") and getattr(sys, "frozen", False)):
        return webbrowser.open(url)
    try:
        subprocess.Popen(["xdg-open", url], env=system_env(), start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except OSError:
        return False


def _platform_setup():
    """Things that must happen before the window exists."""
    if WINDOWS:
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("innovativefluid.SlideTagToolbox")
            ctypes.windll.shcore.SetProcessDpiAwareness(1)      # crisp text on scaled displays
        except Exception:
            pass


FLATPAK = os.path.exists("/.flatpak-info")


def _dropped_paths(root, data):
    """The file paths in a drop event's data (a Tcl list; some systems send file:// URIs) -> (files, unreadable)."""
    try:
        items = root.tk.splitlist(data)
    except tk.TclError:
        return [], 1
    out, missing = [], 0
    for item in items:
        if item.startswith("file:"):
            try:
                url = urlsplit(item)
            except ValueError:
                missing += 1
                continue
            if url.netloc not in ("", "localhost", platform.node()):       # a file on some other computer
                missing += 1
                continue
            item = unquote(url.path)
            if WINDOWS and len(item) > 2 and item[0] == "/" and item[2] == ":":
                item = item[1:]
        if os.path.isfile(item):
            out.append(item)
        elif not os.path.isdir(item):
            missing += 1
    return out, missing


def _name(path):
    return printable(os.path.basename(path), 120)


def gui(address=None, self_test=False, store_dir=None):
    """Open the window. With self_test, exercise the interface without a tag and return 0 if all went well."""
    global _scale
    _platform_setup()
    loop = asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever, daemon=True).start()
    events = queue.Queue()
    test_dir = tempfile.mkdtemp(prefix="slidetag-selftest-") if self_test else None
    if self_test and store_dir is None:
        store_dir = os.path.join(test_dir, "album")
    store, memory = AlbumStore(store_dir), TagMemory(store_dir)
    tag = Tag(log=lambda m: events.put(("log", m)), address=address,
              progress=lambda d, t: events.put(("prog", d / t)), known=memory.address)
    # The editor always works on one picture: the loose one ("scratch", for Now / Countdown / Calendar) or, when
    # sending an album or slideshow, the one in the selected position of the plan. The plan holds up to 12 items:
    # {"editor": settings or None (only the pixels are known), "idx": colour codes or None, "dirty": not on the tag yet}
    state = {"img": None, "name": "", "rot": 0, "pan": (0.0, 0.0), "idx": None, "busy": False, "photo": None,
             "log": False, "pending": None, "drag": None, "failure": None, "dnd": False, "bound": None,
             "scratch": {"editor": None, "idx": None, "placed": True}, "plan": {}, "selected": 1, "thumbs": {},
             "restoring": False, "cell_drag": None, "shown": None, "relayout": None, "poll": None}
    for s in SLOTS:
        if store.get(s) is not None:
            state["plan"][s] = {"editor": None, "idx": store.get(s), "dirty": False, "name": ""}

    try:                                               # drag and drop needs the tkdnd mix-in on the root window
        from tkinterdnd2 import TkinterDnD
        extras = (TkinterDnD.DnDWrapper,)
    except Exception:
        extras = ()

    class Root(tk.Tk, *extras):
        def readprofile(self, baseName, className):
            """Tk would run ~/.slidetag-toolbox.py and similar files here. This app has no use for that."""

    root = Root(className="slidetag-toolbox")
    if root.tk.call("info", "commands", "send"):       # X11: lets any other program run commands inside this one
        root.tk.call("rename", "send", "")
    root.title(APP_NAME)
    root.configure(bg=BG)
    # 96 dpi is the design size. macOS draws in points and scales by itself, so only text needs help there.
    dpi = 1.0 if MAC else min(3.0, max(1.0, float(root.tk.call("tk", "scaling")) / (96 / 72)))
    screen_w, screen_h = root.winfo_screenwidth(), root.winfo_screenheight()

    def room(w, h):
        """How much of the design size (w x h at 96 dpi) fits on this screen, at most 1."""
        return min(1.0, screen_w / (w * dpi), (screen_h - 90 * dpi) / (h * dpi))

    beside, below = room(DESIGN_BESIDE[0], DESIGN_BESIDE[1]), room(DESIGN_BELOW[0], DESIGN_BELOW[1])
    stacked = below > beside + 0.05                       # narrow / portrait screens: controls below
    shrink = max(0.55, below if stacked else beside)      # small screens get a smaller window, not a cut-off one
    _scale = dpi * shrink

    def pt(n):
        return max(6, round(n * shrink * (1.3 if MAC else 1)))

    view, border = px(360), px(52)          # preview (1.5x the tag's 240 px at 96 dpi) and mount border
    size, side_w = view + 2 * border, px(352)
    base = tkfont.nametofont("TkDefaultFont")
    base.configure(size=pt(11))
    tkfont.nametofont("TkTextFont").configure(size=pt(11))
    family = base.actual("family")
    fonts = {"small": tkfont.Font(family=family, size=pt(9)),
             "caps": tkfont.Font(family=family, size=pt(8), weight="bold"),
             "title": tkfont.Font(family=family, size=pt(20), weight="bold"),
             "bold": tkfont.Font(family=family, size=pt(11), weight="bold")}
    small, caps, bold = fonts["small"], fonts["caps"], fonts["bold"]
    try:
        state["icon"] = ImageTk.PhotoImage(app_icon(128))
        root.iconphoto(True, state["icon"])
    except tk.TclError:
        pass
    mod, mod_label = ("Command", "⌘") if MAC else ("Control", "Ctrl+")

    def heading(parent, text, pady=(14, 6)):
        tk.Label(parent, text=text, bg=BG, fg=MUTED, font=caps, anchor="w").pack(fill="x", pady=(px(pady[0]), px(pady[1])))

    notes = []

    def note(parent, text, pady=(8, 0), width=None):
        lab = tk.Label(parent, text=text, bg=BG, fg=MUTED, font=small, anchor="w", justify="left",
                       wraplength=width or side_w)
        if parent is not tools:
            notes.append(lab)
        lab.pack(fill="x", pady=(px(pady[0]), px(pady[1])))
        return lab

    def field_style():
        return dict(bg=RAISED, fg=TEXT, insertbackground=TEXT, relief="flat", highlightthickness=1,
                    highlightbackground=LINE, highlightcolor=ACCENT, selectbackground=ACCENT, selectforeground=ON_ACCENT)

    def entry(parent, label, value="", pady=(0, 6)):
        heading(parent, label, pady=pady)
        var = tk.StringVar(value=value)
        e = tk.Entry(parent, textvariable=var, width=1, disabledbackground=PANEL, disabledforeground=DIM, **field_style())
        e.pack(fill="x", ipady=px(7))
        var.trace_add("write", lambda *_: later())
        return var, e

    def columns(parent, *weights, pady=(0, 0)):
        """A row of frames sharing the width by weight."""
        r = tk.Frame(parent, bg=BG)
        r.pack(fill="x", pady=(px(pady[0]), px(pady[1])))
        cells = []
        for i, w in enumerate(weights):
            r.columnconfigure(i, weight=w, uniform=f"cols{id(r)}")
            c = tk.Frame(r, bg=BG)
            c.grid(row=0, column=i, sticky="new", padx=(0 if i == 0 else px(5), 0 if i == len(weights) - 1 else px(5)))
            cells.append(c)
        return cells

    # ================= left: slide mount + tools =================
    left = tk.Frame(root, bg=BG)
    left.grid(row=0, column=0, padx=(px(24), px(12)), pady=(px(24), px(12)), sticky="nw")
    mount = tk.Canvas(left, width=size, height=size, bg=BG, highlightthickness=0)
    mount.pack(anchor="nw")
    shapes = {"shadow": mount.create_polygon(0, 0, 0, 0, smooth=True, fill="#100f0e"),
              "card": mount.create_polygon(0, 0, 0, 0, smooth=True, fill=MOUNT, outline=MOUNT_EDGE),
              "edge": mount.create_rectangle(0, 0, 0, 0, fill=MOUNT_EDGE, outline=""),
              "window": mount.create_rectangle(0, 0, 0, 0, fill=WINDOW, outline=""),
              "accent": mount.create_rectangle(0, 0, 0, 0, fill=ACCENT, outline=""),
              "brand": mount.create_text(0, 0, text="S L I D E T A G", anchor="w", fill=INK, font=caps),
              "spec": mount.create_text(0, 0, text="240 × 240  ·  6 COLOURS", anchor="e", fill=INK, font=caps)}
    mount_note = mount.create_text(0, 0, text="", anchor="w", fill=INK, font=caps)
    mount_pos = mount.create_text(0, 0, text="", anchor="e", fill=INK, font=caps)
    picture = mount.create_image(0, 0, anchor="nw")
    hint1 = mount.create_text(0, 0, text="", fill=TEXT, font=bold, justify="center")
    hint2 = mount.create_text(0, 0, text="", fill=MUTED, font=small, justify="center", anchor="n")

    def layout_mount(sz):
        """Draw the slide mount at sz pixels; the preview window inside keeps the same proportions."""
        b = round(sz * 52 / 464)
        v = sz - 2 * b
        state["mount"], state["view"] = sz, v
        mount.config(width=sz, height=sz)
        mount.coords(shapes["shadow"], *_round_pts(px(4), px(6), sz - px(2), sz, px(30)))
        mount.coords(shapes["card"], *_round_pts(px(2), px(2), sz - px(4), sz - px(4), px(30)))
        mount.coords(shapes["edge"], b - px(3), b - px(3), b + v + px(3), b + v + px(3))
        mount.coords(shapes["window"], b, b, b + v, b + v)
        top, bottom = round(b * 0.48), sz - round(b * 0.52)
        mount.coords(shapes["accent"], b, top - px(3), b + px(54), top + px(2))
        mount.coords(shapes["brand"], b + px(64), top)
        mount.coords(shapes["spec"], sz - b, top)
        mount.coords(mount_note, b, bottom)
        mount.coords(mount_pos, sz - b, bottom)
        mount.coords(picture, b, b)
        mount.coords(hint1, sz / 2, sz / 2 - px(12))
        mount.coords(hint2, sz / 2, sz / 2 + px(4))
        mount.itemconfig(hint1, width=v - px(40))
        mount.itemconfig(hint2, width=v - px(40))

    layout_mount(size)
    tools = tk.Frame(left, bg=BG)
    tools.pack(fill="x", pady=(px(14), 0))

    # ================= right: content, sending =================
    side = tk.Frame(root, bg=BG)
    if stacked:
        side.grid(row=1, column=0, padx=px(24), pady=(0, px(12)), sticky="ew")
    else:
        side.grid(row=0, column=1, padx=(px(12), px(24)), pady=(px(24), px(12)), sticky="new")
    tk.Frame(side, bg=BG, width=side_w, height=0).pack()
    tk.Label(side, text=APP_NAME, bg=BG, fg=TEXT, font=fonts["title"], anchor="w").pack(fill="x")
    tk.Label(side, text="Photos for your keychain, straight over Bluetooth.", bg=BG, fg=MUTED,
             font=small, anchor="w").pack(fill="x")

    # ================= the editor's settings, saved per picture =================
    def blank():
        return {"kind": "photo", "img": None, "name": "", "rot": 0, "pan": (0.0, 0.0), "zoom": 100, "bright": 0,
                "contr": 0, "satur": 0, "fit": "cover", "style": "fs", "text": "", "text_pos": "bottom",
                "text_style": "dark", "frame": "none", "frame_colour": "white", "qr": "", "caption": "",
                "tag_name": "", "tag_top": "HELLO, MY NAME IS", "tag_line": "", "tag_colour": "red",
                "card_title": "", "card_body": "", "card_colour": "blue"}

    def capture():
        return {"kind": show_kind.value, "img": state["img"], "name": state["name"], "rot": state["rot"],
                "pan": state["pan"], "zoom": zoom.value, "bright": bright.value, "contr": contr.value,
                "satur": satur.value, "fit": fit.value, "style": style.value, "text": photo_text.get(),
                "text_pos": text_pos.value, "text_style": text_style.value, "frame": frame.value,
                "frame_colour": frame_colour.value, "qr": qr_text.get(), "caption": qr_caption.get(),
                "tag_name": tag_name.get(), "tag_top": tag_top.get(), "tag_line": tag_line.get(),
                "tag_colour": tag_colour.value, "card_title": card_title.get(), "card_body": card_body(),
                "card_colour": card_colour.value}

    def restore(snap):
        """Load settings into the editor without anything being sent or marked as changed."""
        snap = snap or blank()
        state["restoring"] = True
        try:
            state["img"], state["name"], state["rot"], state["pan"] = snap["img"], snap["name"], snap["rot"], snap["pan"]
            for slider, key in ((zoom, "zoom"), (bright, "bright"), (contr, "contr"), (satur, "satur")):
                slider.set(snap[key], notify=False)
            for choice, key in ((show_kind, "kind"), (fit, "fit"), (style, "style"), (text_pos, "text_pos"),
                                (text_style, "text_style"), (frame, "frame"), (frame_colour, "frame_colour"),
                                (tag_colour, "tag_colour"), (card_colour, "card_colour")):
                choice.set(snap[key])
            for var, key in ((photo_text, "text"), (qr_text, "qr"), (qr_caption, "caption"), (tag_name, "tag_name"),
                             (tag_top, "tag_top"), (tag_line, "tag_line"), (card_title, "card_title")):
                var.set(snap[key])
            card_text.delete("1.0", "end")
            card_text.insert("1.0", snap["card_body"])
            card_text.edit_modified(False)
            pages.show(snap["kind"])
        finally:
            state["restoring"] = False
        render()

    # ================= drawing the preview =================
    def edits():
        return dict(zoom=zoom.value / 100, pan=state["pan"], brightness=bright.value,
                    contrast=contr.value, saturation=satur.value)

    def look():
        return dict(frame=frame.value, colour=frame_colour.value, text=photo_text.get().strip(),
                    position=text_pos.value, style=text_style.value)

    def card_body():
        return card_text.get("1.0", "end-1c")

    def compose(fast):
        """-> ('rgb' | 'idx', picture), or (None, (headline, detail)) when there is nothing to show."""
        kind = show_kind.value
        if kind == "photo":
            if state["img"] is None:
                return None, ("Choose a photo", f"tap here, drop one, or press {mod_label}O")
            pic = photo_picture(state["img"], fit.value, state["rot"], style.value, fast=fast, **look(), **edits())
            return ("rgb" if fast else "idx"), pic
        if kind == "qr":
            text = qr_text.get().strip()
            if not text:
                return None, ("QR code", "type a link or some text")
            return "idx", dither(render_qr(text, qr_caption.get().strip()), "none")
        if kind == "card":
            if not card_title.get().strip() and not card_body().strip():
                return None, ("Text card", "type a title or some text.\n'- ' makes a bullet, '[ ]' a check box, '[x]' a ticked one")
            return "idx", dither(render_card(card_title.get(), card_body(), card_colour.value), "none")
        name = tag_name.get().strip()
        if not name:
            return None, ("Name tag", "type a name")
        return "idx", dither(render_nametag(name, tag_top.get().strip(), tag_line.get().strip(), tag_colour.value), "none")

    def show_picture(shown, fast=False):
        state["shown"] = (shown, fast)
        v = state["view"]
        big = shown.resize((v, v), Image.BILINEAR if fast else Image.NEAREST)
        if state["photo"] and state["photo"].width() == v:
            state["photo"].paste(big)
        else:
            state["photo"] = ImageTk.PhotoImage(big)
        mount.itemconfig(picture, image=state["photo"])
        mount.itemconfig(hint1, text="")
        mount.itemconfig(hint2, text="")

    def show_hint(title, detail):
        state["shown"] = None
        mount.itemconfig(picture, image="")
        mount.itemconfig(hint1, text=title)
        mount.itemconfig(hint2, text=detail)

    def label_for(snap):
        if not snap:
            return ""
        return {"photo": snap["name"] or "photo", "qr": "QR code", "nametag": "name tag",
                "card": "text card"}[snap["kind"]]

    def render(fast=False):
        if state["restoring"]:
            return
        if state["pending"]:
            root.after_cancel(state["pending"])
            state["pending"] = None
        try:
            kind, pic = compose(fast)
        except Exception as e:                         # (nearly always a ValueError with a friendly text)
            kind, pic = None, ("Can't draw that", printable(e))
        if kind == "rgb":                              # cheap look while dragging; exact colours follow
            show_picture(pic, fast=True)
            state["pending"] = root.after(160, render)
            refresh()
            return
        idx = pic if kind == "idx" else None
        state["idx"] = idx
        snap = capture()
        s = state["bound"]
        if s is None:                                  # the loose picture
            scratch = state["scratch"]
            if idx is not None and (scratch["idx"] is None or bytes(scratch["idx"]) != bytes(idx)):
                scratch["placed"] = False
            scratch.update(editor=snap, idx=idx)
        else:                                          # a picture in the plan
            item = state["plan"].get(s)
            if idx is not None:
                if item is None or item["idx"] is None or bytes(item["idx"]) != bytes(idx):
                    item = state["plan"][s] = {"editor": snap, "idx": idx, "dirty": True, "name": label_for(snap)}
                else:
                    item.update(editor=snap, name=label_for(snap))
            elif item is not None and item["editor"] is not None:
                item.update(editor=snap, idx=None, dirty=True)     # emptied for now; its settings are kept
            draw_cell(s)
        if idx is not None:
            show_picture(preview(idx))
        elif s is not None and state["plan"].get(s) and state["plan"][s]["idx"] is not None:
            show_picture(preview(state["plan"][s]["idx"]))          # only the pixels are known
        else:
            show_hint(*pic)
        update_labels()
        refresh()

    def update_labels():
        s = state["bound"]
        if s is None:
            note_text = {"photo": state["name"] or "NO PHOTO", "qr": "QR CODE", "nametag": "NAME TAG",
                         "card": "TEXT CARD"}[show_kind.value]
            pos_text = {"now": "SHOW NOW", "countdown": "COUNTDOWN", "calendar": "CALENDAR"}.get(how.value, "")
        else:
            item = state["plan"].get(s)
            has = item is not None and item["idx"] is not None
            note_text = (item["name"] if has and item["name"] else "") or ("ON THE TAG" if has else "EMPTY")
            pos_text = f"POSITION {s:02d}" + (" · NEW" if has and item["dirty"] else "")
        note_text = note_text.upper()
        mount.itemconfig(mount_note, text=note_text if len(note_text) <= 30 else note_text[:27] + "…")
        mount.itemconfig(mount_pos, text=pos_text)

    def later(ms=250):
        """Redraw once typing pauses."""
        if state["restoring"]:
            return
        if state["pending"]:
            root.after_cancel(state["pending"])
        state["pending"] = root.after(ms, render)

    def flush():
        """Finish a pending redraw so the current picture is saved where it belongs."""
        if state["pending"]:
            render()

    def photo_area():
        return photo_box(frame.value)[2:]

    def adjusted():
        state["pan"] = (clamp_pan(state["img"], fit.value, state["rot"], zoom.value / 100, state["pan"], photo_area())
                        if state["img"] else (0.0, 0.0))
        render(fast=True)

    # ================= photo actions =================
    def image_patterns():
        return tuple(f"*.{e}" for e in IMAGE_TYPES) + tuple(f"*.{e.upper()}" for e in IMAGE_TYPES)

    def set_photo(img, name):
        state["img"], state["name"], state["rot"] = img, name, 0
        reset(redraw=False)
        if show_kind.value != "photo":
            show_kind.pick("photo")
        else:
            render()

    def load_photo(path):
        try:
            img = open_image(path)
        except Exception as e:
            return say(f"Could not read {_name(path)}: {e}", BAD)
        set_photo(img, _name(path))
        say("Drag the picture to move it, scroll or use Zoom to crop.", MUTED)

    def open_photo(*_):
        if state["busy"]:
            return
        path = filedialog.askopenfilename(title="Choose a photo", filetypes=[("Images", image_patterns()),
                                                                              ("All files", "*")])
        if path:
            load_photo(path)

    def rotate(*_):
        if editable():
            state["rot"], state["pan"] = (state["rot"] + 90) % 360, (0.0, 0.0)
            render()

    def reset(redraw=True):
        state["pan"] = (0.0, 0.0)
        for s in (zoom, bright, contr, satur):
            s.set(s.default, notify=False)
        if redraw:
            render()

    def editable():
        return show_kind.value == "photo" and state["img"] is not None and not state["busy"]

    def press(e):
        state["drag"] = (e.x, e.y, state["pan"], False)

    def drag(e):
        if not state["drag"] or not editable():
            return
        x, y, pan, moved = state["drag"]
        if moved or abs(e.x - x) + abs(e.y - y) > px(4):
            ratio = state["view"] / 240
            state["drag"] = (x, y, pan, True)
            state["pan"] = (pan[0] + (e.x - x) / ratio, pan[1] + (e.y - y) / ratio)
            adjusted()

    def release(e):
        moved = state["drag"] and state["drag"][3]
        state["drag"] = None
        if not moved and not state["busy"] and show_kind.value == "photo" and state["img"] is None:
            open_photo()

    def wheel(e):
        if editable():
            up = e.num == 4 or getattr(e, "delta", 0) > 0
            zoom.set(zoom.value + (15 if up else -15))

    # ================= left tools: adjust / text / frame =================
    tab = Choice(tools, [("Adjust", "adjust"), ("Text", "text"), ("Frame", "frame")], lambda: tabs.show(tab.value),
                 pady=7)
    tab.pack(fill="x")
    tabs = Stack(tools)
    tabs.pack(fill="x", pady=(px(12), 0))

    t = tabs.page("adjust")
    adjust = tk.Frame(t, bg=BG)
    adjust.pack(fill="x")
    adjust.columnconfigure(0, weight=1, uniform="adj")
    adjust.columnconfigure(1, weight=1, uniform="adj")

    def signed(v):
        return f"{int(v):+d}" if int(v) else "0"

    zoom = Slider(adjust, "ZOOM / CROP", 100, 400, 100, adjusted, lambda v: f"{int(v) / 100:.1f}×", fonts)
    bright = Slider(adjust, "BRIGHTNESS", -100, 100, 0, adjusted, signed, fonts)
    contr = Slider(adjust, "CONTRAST", -100, 100, 0, adjusted, signed, fonts)
    satur = Slider(adjust, "SATURATION", -100, 100, 0, adjusted, signed, fonts)
    for i, s in enumerate((zoom, bright, contr, satur)):
        s.grid(row=i // 2, column=i % 2, sticky="ew", padx=(0, px(10)) if i % 2 == 0 else (px(10), 0), pady=(0, px(12)))

    t = tabs.page("text")
    photo_text, e_photo_text = entry(t, "TEXT ON THE PHOTO")
    c1, c2 = columns(t, 2, 3, pady=(4, 0))
    heading(c1, "WHERE")
    text_pos = Choice(c1, [("Top", "top"), ("Bottom", "bottom")], lambda: render(), padx=0)
    text_pos.set("bottom")
    text_pos.pack(fill="x")
    heading(c2, "STYLE")
    text_style = Choice(c2, [("Dark", "dark"), ("Light", "light"), ("Outline", "outline")], lambda: render(), padx=0)
    text_style.pack(fill="x")

    t = tabs.page("frame")
    heading(t, "FRAME", pady=(0, 6))
    frame = Choice(t, [("None", "none"), ("Border", "border"), ("Polaroid", "polaroid"), ("Rounded", "rounded"),
                       ("Circle", "circle")], adjusted, padx=0)
    frame.pack(fill="x")
    heading(t, "FRAME COLOUR")
    frame_colour = Choice(t, [(k.capitalize(), k) for k in FRAME_COLOURS], lambda: render(), padx=0)
    frame_colour.pack(fill="x")
    tabs.show("adjust")

    # ================= right: what to show =================
    def content_changed():
        pages.show(show_kind.value)
        render()

    heading(side, "SHOW")
    show_kind = Choice(side, [("Photo", "photo"), ("QR code", "qr"), ("Name tag", "nametag"), ("Text card", "card")],
                       content_changed, padx=0)
    show_kind.pack(fill="x")
    pages = Stack(side)
    pages.pack(fill="x", pady=(px(10), 0))

    pg = pages.page("photo")
    r = tk.Frame(pg, bg=BG)
    r.pack(fill="x")
    b_open = Button(r, "Choose photo…", open_photo)
    b_open.pack(side="left", fill="x", expand=True, padx=(0, px(2)))
    b_rot = Button(r, "Rotate ⟳", rotate)
    b_rot.pack(side="left", fill="x", expand=True, padx=(0, px(2)))
    b_reset = Button(r, "Reset", reset)
    b_reset.pack(side="left", fill="x", expand=True)
    heading(pg, "FRAMING")
    fit = Choice(pg, [("Fill", "cover"), ("Fit with bars", "contain")], adjusted)
    fit.pack(fill="x")
    heading(pg, "COLOUR")
    style = Choice(pg, [("Natural", "fs"), ("Contrast", "atk"), ("Flat", "none")], lambda: render())
    style.pack(fill="x")

    pg = pages.page("qr")
    qr_text, _ = entry(pg, "LINK OR TEXT")
    qr_caption, _ = entry(pg, "CAPTION (OPTIONAL)", pady=(14, 6))
    note(pg, "Short links scan best. The code is drawn in pure black and white.")

    pg = pages.page("nametag")
    tag_name, _ = entry(pg, "NAME")
    c1, c2 = columns(pg, 1, 1, pady=(10, 0))
    tag_top, _ = entry(c1, "TOP LINE", "HELLO, MY NAME IS")
    tag_line, _ = entry(c2, "BOTTOM LINE")
    heading(pg, "COLOUR")
    tag_colour = Choice(pg, [(k.capitalize(), k) for k in COLOURS], lambda: render(), padx=0)
    tag_colour.pack(fill="x")

    pg = pages.page("card")
    card_title, _ = entry(pg, "TITLE (OPTIONAL)")
    heading(pg, "TEXT", pady=(10, 6))
    card_text = tk.Text(pg, height=3, width=1, wrap="word", font=base, padx=px(6), pady=px(5), undo=True,
                        **field_style())
    card_text.pack(fill="x")

    def card_edited(_=None):
        if card_text.edit_modified():
            card_text.edit_modified(False)
            later()

    card_text.bind("<<Modified>>", card_edited)
    for key, act in (("Return", lambda: send()), ("o", lambda: open_photo())):     # not also a new line in the text
        card_text.bind(f"<{mod}-{key}>", lambda e, act=act: (act(), "break")[1])
    heading(pg, "COLOUR")
    card_colour = Choice(pg, [(k.capitalize(), k) for k in COLOURS], lambda: render(), padx=0)
    card_colour.set("blue")
    card_colour.pack(fill="x")

    # ================= right: how to send =================
    SET_MODES = ("album", "slideshow")

    def how_changed():
        way = how.value
        ways.show("set" if way in SET_MODES else way)
        if way in SET_MODES:
            set_opts.show(way)
            bind_slot(state["selected"], place_scratch=True)
        else:
            bind_scratch()
        update_labels()
        refresh()

    def target_day():
        try:
            return date.fromisoformat(cd_date.get().strip())
        except ValueError:
            return None

    def date_changed(*_):
        day = target_day()
        if day is None:
            cd_hint.config(text="Use the form YYYY-MM-DD, for example 2027-06-30.", fg=BAD)
        elif day <= date.today():
            cd_hint.config(text="Pick a day in the future.", fg=BAD)
        else:
            n = (day - date.today()).days
            cd_hint.config(text=f"{day:%A, %d %B %Y}: {n} day{'s' if n != 1 else ''} to go.", fg=MUTED)

    heading(side, "SEND AS")
    how = Choice(side, [("Now", "now"), ("Album", "album"), ("Slideshow", "slideshow"), ("Countdown", "countdown"),
                        ("Calendar", "calendar")], how_changed, padx=0)
    how.pack(fill="x")
    ways = Stack(side)
    ways.pack(fill="x", pady=(px(10), 0))
    note(ways.page("now"), "Shows it straight away. It is not kept in the tag's album.", pady=(0, 0))
    w = ways.page("countdown")
    c1, c2 = columns(w, 2, 3)
    cd_date, _ = entry(c1, "DAY")
    heading(c2, "NUMBER STYLE", pady=(0, 6))
    cd_style = Choice(c2, [(str(i), i) for i in range(1, 7)], lambda: None, padx=0, pady=9)
    cd_style.pack(fill="x")
    cd_hint = note(w, "")
    cd_date.trace_add("write", date_changed)
    cd_date.set((date.today() + timedelta(days=30)).isoformat())
    w = ways.page("calendar")
    heading(w, "DATE STYLE", pady=(0, 6))
    cal_style = Choice(w, [(str(i), i) for i in range(1, 7)], lambda: None, padx=0, pady=9)
    cal_style.pack(fill="x")
    note(w, "The tag draws today's date over your picture.")

    # ----- album and slideshow: the 12 positions -----
    w = ways.page("set")
    grid = tk.Frame(w, bg=BG)
    grid.pack(fill="x")
    gap = px(4)
    cell = (side_w - 5 * gap) // 6               # resized to the column's real width once it is laid out
    cells = {}
    for i, s in enumerate(SLOTS):
        cv = tk.Canvas(grid, width=cell, height=cell, bg=RAISED, highlightthickness=0, cursor="hand2")
        cv.grid(row=i // 6, column=i % 6, padx=(0 if i % 6 == 0 else gap, 0), pady=(0, gap))
        cv.bind("<ButtonPress-1>", lambda e, s=s: cell_press(s, e))
        cv.bind("<B1-Motion>", lambda e: cell_motion(e))
        cv.bind("<ButtonRelease-1>", lambda e: cell_release(e))
        cv.slot = s
        cells[s] = cv
    c1, c2, c3, c4 = columns(w, 5, 2, 2, 4, pady=(2, 0))
    b_add = Button(c1, "Add photos…", lambda: add_photos_dialog(), pady=8)
    b_add.pack(fill="x")
    b_left = Button(c2, "◀", lambda: move_selected(-1), pady=8)
    b_left.pack(fill="x")
    b_right = Button(c3, "▶", lambda: move_selected(1), pady=8)
    b_right.pack(fill="x")
    b_remove = Button(c4, "Remove", lambda: remove_selected(), pady=8)
    b_remove.pack(fill="x")
    set_opts = Stack(w)
    set_opts.pack(fill="x", pady=(px(10), 0))
    o = set_opts.page("album")
    order = Choice(o, [("In order", "order"), ("Random", "random")], lambda: refresh(), pady=7)
    order.pack(fill="x")
    note(o, "Each press of the tag's button shows the next picture. Drag pictures to reorder.", pady=(6, 0))
    o = set_opts.page("slideshow")
    days = Choice(o, [(f"{d}", d) for d in (1, 2, 3, 5, 7, 14, 30)], lambda: (days_text(), refresh()), padx=0, pady=7)
    days.pack(fill="x")
    days_note = note(o, "", pady=(6, 0))

    def days_text():
        d = days.value
        days_note.config(text=f"Next picture at midnight every {'day' if d == 1 else f'{d} days'}, "
                              "in position order. Drag pictures to reorder.")

    days_text()
    wipe = Button(w, "Clear the tag first", lambda: (wipe.select(not wipe.selected), refresh()), kind="toggle", pady=7)
    wipe.pack(fill="x", pady=(px(8), 0))

    # ----- send + tag tools -----
    b_send = Button(side, "Show on tag", lambda: send(), kind="primary", font=bold, pady=14)
    b_send.pack(fill="x", pady=(px(14), 0))
    r = tk.Frame(tools, bg=BG)
    r.pack(fill="x", pady=(px(16), px(6)))
    tk.Label(r, text="TAG", bg=BG, fg=MUTED, font=caps).pack(side="left")
    b_forget = tk.Label(r, text="", bg=BG, fg=MUTED, font=small, cursor="hand2")
    b_forget.pack(side="right")
    b_forget.bind("<ButtonRelease-1>", lambda e: forget_tag())
    tag_name_label = tk.Label(r, text="", bg=BG, fg=MUTED, font=small)
    tag_name_label.pack(side="right")
    r = tk.Frame(tools, bg=BG)
    r.pack(fill="x")
    b_beep = Button(r, "Beep", lambda: run("Beep", tag.beep))
    b_beep.pack(side="left", fill="x", expand=True, padx=(0, px(2)))
    b_clear = Button(r, "Clear screen", lambda: run("Clearing screen", tag.clear))
    b_clear.pack(side="left", fill="x", expand=True, padx=(0, px(2)))
    b_wipe_all = Button(r, "Delete all…", lambda: delete_all())
    b_wipe_all.pack(side="left", fill="x", expand=True)

    # ================= binding the editor =================
    def bind_scratch():
        if state["bound"] is None:
            return
        flush()
        state["bound"] = None
        restore(state["scratch"]["editor"])

    def bind_slot(s, place_scratch=False):
        """Edit the picture in position s (with place_scratch, first put the loose picture in a free position)."""
        flush()
        if place_scratch and state["bound"] is None:
            sc = state["scratch"]
            free = [p for p in SLOTS if not has_picture(p)]
            if sc["idx"] is not None and not sc["placed"] and free:
                p = free[0]
                state["plan"][p] = {"editor": dict(sc["editor"]), "idx": bytearray(sc["idx"]), "dirty": True,
                                    "name": label_for(sc["editor"])}
                sc["placed"] = True
                s = p
                say(f"Your picture is in position {p}. Add more photos, or pick a position to change it.", MUTED)
        state["selected"] = s
        state["bound"] = s
        item = state["plan"].get(s)
        restore(item["editor"] if item and item["editor"] else None)
        draw_grid()

    def has_picture(s):
        item = state["plan"].get(s)
        return item is not None and item["idx"] is not None

    # ================= the plan: positions, order, sending =================
    def draw_cell(s):
        c = cells[s]
        c.delete("all")
        item = state["plan"].get(s)
        if has_picture(s):
            thumb = state["thumbs"].get(s)
            if not thumb or thumb[0] is not item["idx"] or thumb[1] != cell:
                photo = ImageTk.PhotoImage(preview(item["idx"]).resize((cell, cell), Image.LANCZOS))
                thumb = state["thumbs"][s] = (item["idx"], cell, photo)
            c.create_image(0, 0, image=thumb[2], anchor="nw")
        else:
            state["thumbs"].pop(s, None)
            if store.get(s) is not None and not wipe.selected:          # will be deleted from the tag
                c.create_text(cell / 2, cell / 2 + px(6), text="DELETE", fill=BAD, font=caps)
        new = has_picture(s) and item["dirty"]
        badge = px(16)
        c.create_rectangle(0, 0, badge, badge, fill=ACCENT if new else PANEL, outline="")
        c.create_text(badge / 2, badge / 2, text=str(s), fill=ON_ACCENT if new else TEXT, font=caps)
        drag = state["cell_drag"]
        if drag and drag[2] and drag[3] == s and drag[0] != s:
            c.create_rectangle(1, 1, cell - 1, cell - 1, outline=TEXT, width=px(2), dash=(4, 3))
        if s == state["selected"]:
            t = px(3)
            c.create_rectangle(t / 2, t / 2, cell - t / 2, cell - t / 2, outline=ACCENT, width=t)

    def draw_grid():
        for s in SLOTS:
            draw_cell(s)

    def move(a, b):
        """Move the picture in position a to position b; the ones in between shift by one."""
        if a == b or state["busy"]:
            return
        flush()
        row = [state["plan"].get(s) for s in SLOTS]
        row.insert(b - 1, row.pop(a - 1))
        plan = {}
        for i, item in enumerate(row):
            s = i + 1
            if item is not None:
                if state["plan"].get(s) is not item:
                    item["dirty"] = True                # it has to be sent to its new position
                plan[s] = item
        state["plan"] = plan
        state["selected"] = state["bound"] = b
        draw_grid()
        update_labels()
        refresh()

    def move_selected(step):
        s = state["selected"]
        if 1 <= s + step <= 12:
            move(s, s + step)

    def cell_press(s, e):
        if not state["busy"]:
            state["cell_drag"] = [s, (e.x_root, e.y_root), False, s]

    def cell_motion(e):
        drag = state["cell_drag"]
        if not drag:
            return
        if not drag[2] and abs(e.x_root - drag[1][0]) + abs(e.y_root - drag[1][1]) > px(6) and has_picture(drag[0]):
            drag[2] = True
            for c in cells.values():
                c.config(cursor="fleur")
        if drag[2]:
            over = root.winfo_containing(e.x_root, e.y_root)
            target = getattr(over, "slot", drag[3])
            if target != drag[3]:
                drag[3] = target
                draw_grid()

    def cell_release(e):
        drag, state["cell_drag"] = state["cell_drag"], None
        for c in cells.values():
            c.config(cursor="hand2")
        if not drag:
            return
        if drag[2]:
            move(drag[0], drag[3])
        else:
            bind_slot(drag[0])

    def remove_selected():
        s = state["selected"]
        state["plan"].pop(s, None)
        restore(None)
        draw_grid()

    def add_photos(paths):
        if how.value not in SET_MODES:
            how.pick("album")
        flush()
        free = [s for s in SLOTS if s >= state["selected"] and not has_picture(s)]
        free += [s for s in SLOTS if s < state["selected"] and not has_picture(s)]
        placed = []
        for path in paths:
            if len(placed) == len(free):
                break
            status.config(text=f"Preparing {len(placed) + 1} of {min(len(paths), len(free))}…")
            root.update_idletasks()
            try:
                img = open_image(path)
            except Exception as e:
                say(f"Could not read {_name(path)}: {e}", BAD)
                continue
            snap = dict(blank(), img=img, name=_name(path), fit=fit.value, style=style.value)
            s = free[len(placed)]
            state["plan"][s] = {"editor": snap, "idx": photo_picture(img, snap["fit"], 0, snap["style"]),
                                "dirty": True, "name": snap["name"]}
            placed.append(s)
        if placed:
            bind_slot(placed[0])
        left_over = len(paths) - len(placed)
        if left_over and len(placed) == len(free):
            say(f"{len(placed)} added. {left_over} did not fit: all 12 positions are in use.", BAD)
        elif placed:
            say(f"{len(placed)} photo{'s' if len(placed) != 1 else ''} added. Drag to reorder, then send.", MUTED)

    def add_photos_dialog():
        if state["busy"]:
            return
        paths = filedialog.askopenfilenames(title="Add photos", filetypes=[("Images", image_patterns()),
                                                                           ("All files", "*")])
        if paths:
            add_photos(list(root.tk.splitlist(paths)) if isinstance(paths, str) else list(paths))

    def plan_changes():
        """-> (positions to send, positions to delete on the tag)"""
        present = [s for s in SLOTS if has_picture(s)]
        if not present or wipe.selected:
            return present, []
        # the lowest is always sent: it carries the mode and ends on screen
        send = [s for s in present if state["plan"][s]["dirty"] or s == present[0]]
        return send, [s for s in SLOTS if store.get(s) is not None and not has_picture(s)]

    def confirm(question):
        if self_test:
            return False
        from tkinter import messagebox
        return messagebox.askyesno(APP_NAME, question, parent=root)

    def delete_all():
        if not confirm("Delete every saved picture from the tag?"):
            return

        def after():
            store.clear_all()
            for s, item in list(state["plan"].items()):
                if item["editor"] is None:
                    del state["plan"][s]               # only known as pixels on the tag: gone now
                else:
                    item["dirty"] = True
            draw_grid()
            render()
        run("Deleting all saved pictures", tag.delete_all, after=after)

    # What is on the tag is recorded as it happens, so a connection lost half-way loses nothing: the rest stays
    # marked as new and the next attempt carries on from there.
    def on_saved(s, idx):
        store.set(s, idx)
        item = state["plan"].get(s)
        if item and item["idx"] is not None and bytes(item["idx"]) == bytes(idx):      # not edited meanwhile
            item["dirty"] = False
        draw_cell(s)

    def on_deleted(s):
        store.clear(s)
        draw_cell(s)

    def on_wiped():
        store.clear_all()
        for item in state["plan"].values():
            item["dirty"] = True
        draw_grid()

    # ----- the user's own tag -----
    def show_tag():
        tag_name_label.config(text=f"{memory.name}  ·  " if memory.address else "The first one you connect is remembered")
        b_forget.config(text="Forget" if memory.address else "")

    def on_connected(device):
        if memory.is_new(device):                       # the album memory describes another tag
            on_wiped()
        memory.connected(device, own=not address)
        tag.known = memory.address
        show_tag()

    def forget_tag(ask=True):
        if state["busy"] or not memory.address:
            return
        if ask and not confirm(f"Forget {memory.name}? The next time, the closest SlideTag is used and remembered."):
            return
        memory.forget()
        tag.known = ""
        show_tag()
        asyncio.run_coroutine_threadsafe(tag.disconnect(), loop).add_done_callback(lambda _: events.put(
            ("call", lambda: say("Forgotten. Hold your tag close the next time you send something.", MUTED))))

    def send_set():
        flush()
        slots, gone = plan_changes()
        if not slots:
            return
        items = [(s, bytes(state["plan"][s]["idx"])) for s in slots]
        mode, wiping, random, n_days = how.value, wipe.selected, order.value == "random", days.value
        report = dict(saved=lambda s, idx: events.put(("call", lambda: on_saved(s, idx))),
                      wiped=lambda: events.put(("call", on_wiped)))

        async def make():
            for s in gone:
                await tag.delete(s, missing_ok=True)
                events.put(("call", lambda s=s: on_deleted(s)))
            if mode == "slideshow":
                await tag.slideshow(items, n_days, wiping, **report)
            else:
                await tag.album(items, wiping, random=random, **report)

        n = len([s for s in SLOTS if has_picture(s)])
        what = f"slideshow of {n}" if mode == "slideshow" else f"album of {n}"
        run(f"Sending {what}", make, uses_plan=True)

    # ================= sending =================
    def run(name, make, after=None, uses_plan=False):
        """Connect and do something. uses_plan: make() sends only what is new compared to the album memory."""
        if state["busy"]:
            return
        state["busy"] = True
        refresh()
        set_progress(0)
        say(f"{name}…", ACCENT)

        async def job():
            try:
                await tag.connect()
                device = tag.device
                if device:
                    different = memory.is_new(device)
                    events.put(("call", lambda: on_connected(device)))
                    if different and uses_plan:
                        raise RuntimeError("This is a different tag than before, so it needs all pictures. Send again.")
                await make()
                events.put(("done", (f"{name}: done", GOOD, after)))
            except OtherTag as e:
                events.put(("done", (f"{name} failed. {e}", BAD, lambda e=e: offer_other(e))))
            except Exception as e:
                events.put(("done", (f"{name} failed. {e}", BAD, None)))
        asyncio.run_coroutine_threadsafe(job(), loop)
        root.after_cancel(state["poll"])
        poll()

    def offer_other(e):
        if confirm(f"Your tag {memory.name} did not answer, but a different one is nearby: {e.name} ({e.address}).\n\n"
                   "Use that one from now on?"):
            on_connected((e.address, e.name))
            root.after_idle(lambda: say(f"Now using {e.name}. Press its button and send again.", MUTED))

    def send(*_):
        if state["busy"]:
            return
        if how.value in SET_MODES:
            return send_set()
        if state["pending"]:
            render()                                   # make sure the exact picture is what goes out
        idx, way = state["idx"], how.value
        if idx is None:
            return
        if way == "now":
            run("Showing on tag", lambda: tag.show(idx))
        elif way == "countdown":
            day, layout = target_day(), cd_style.value
            if day is None or day <= date.today():
                return say("Enter a future day for the countdown, like 2027-06-30.", BAD)
            run(f"Starting countdown to {day.isoformat()}", lambda: tag.countdown(idx, day, layout))
        else:
            layout = cal_style.value
            run("Showing calendar", lambda: tag.calendar(idx, layout))

    def send_label():
        way = how.value
        if way in SET_MODES:
            slots, gone = plan_changes()
            changes = len([s for s in slots if state["plan"][s]["dirty"]]) + len(gone)
            base_label = "Send slideshow" if way == "slideshow" else "Send album"
            if not slots:
                return "Add pictures to send"
            return base_label + (f"  ·  {changes} change{'s' if changes != 1 else ''}" if changes else "")
        return {"now": "Show on tag", "countdown": "Start countdown", "calendar": "Show calendar"}[way]

    # ================= drag and drop =================
    def on_drop(event):
        paths, missing = _dropped_paths(root, event.data)
        if state["busy"]:
            return getattr(event, "action", "copy")
        if not paths:
            if missing and FLATPAK:
                say("This version can only open photos inside your home folder. Copy them there first.", BAD)
            else:
                say("Nothing to open there. Drop picture files.", BAD)
            return getattr(event, "action", "copy")
        if missing:
            say(f"{missing} of the dropped files could not be opened.", BAD)
        if how.value in SET_MODES or len(paths) > 1:
            add_photos(paths)
        else:
            load_photo(paths[0])
        return getattr(event, "action", "copy")

    def enable_drop():
        try:
            from tkinterdnd2 import DND_FILES, TkinterDnD
            TkinterDnD._require(root)
            root.drop_target_register(DND_FILES)
            root.dnd_bind("<<Drop>>", on_drop)
            state["dnd"] = True
        except Exception as e:                         # the app works without it
            state["dnd_error"] = repr(e)

    # ================= status bar =================
    foot = tk.Frame(root, bg=PANEL)
    foot.grid(row=2, column=0, columnspan=1 if stacked else 2, sticky="sew")
    root.columnconfigure(0 if stacked else 1, weight=1)
    root.rowconfigure(0, weight=1)
    bar = tk.Canvas(foot, height=px(3), bg=LINE, highlightthickness=0)
    bar.pack(fill="x")
    fill = bar.create_rectangle(0, 0, 0, px(3), fill=ACCENT, outline="")
    line = tk.Frame(foot, bg=PANEL)
    line.pack(fill="x", padx=px(24), pady=px(10))
    dot = tk.Canvas(line, width=px(10), height=px(10), bg=PANEL, highlightthickness=0)
    dot.pack(side="left", padx=(0, px(10)))
    lamp = dot.create_oval(px(1), px(1), px(9), px(9), fill=MUTED, outline="")
    status = tk.Label(line, text="Choose a photo, or make a QR code, name tag or text card.", bg=PANEL, fg=TEXT,
                      anchor="w", justify="left", wraplength=px(620))
    status.pack(side="left", fill="x", expand=True)
    details = tk.Label(line, text="Details ▸", bg=PANEL, fg=MUTED, font=small, cursor="hand2")
    details.pack(side="right")
    logbox = tk.Text(foot, height=7, bg=BG, fg=MUTED, font=small, relief="flat", highlightthickness=0,
                     padx=px(24), pady=px(8), wrap="word", state="disabled")
    links = tk.Frame(foot, bg=PANEL)
    links.pack(fill="x", padx=px(24), pady=(0, px(8)))
    link_font = tkfont.Font(family=family, size=pt(9), underline=True)

    def link(text, url, side_):
        lab = tk.Label(links, text=text, bg=PANEL, fg=DIM, font=small, cursor="hand2")
        lab.pack(side=side_)
        lab.bind("<Enter>", lambda e: lab.config(fg=MUTED, font=link_font))
        lab.bind("<Leave>", lambda e: lab.config(fg=DIM, font=small))
        lab.bind("<ButtonRelease-1>", lambda e: open_link(url) or say(f"No browser found. The address is {url}", BAD))
        return lab

    link("github.com/innovativefluid/kodak-slidetag-toolbox", REPO_URL, "left")
    tk.Label(links, text=f"   v{__version__}", bg=PANEL, fg=DIM, font=small).pack(side="left")
    link("innovativefluid.net", SITE_URL, "right")

    def toggle_log(_=None):
        state["log"] = not state["log"]
        details.config(text="Details ▾" if state["log"] else "Details ▸")
        if state["log"]:
            logbox.pack(fill="x", before=links)
        else:
            logbox.pack_forget()

    def say(msg, colour):
        msg = printable(msg, 500)
        status.config(text=msg)
        dot.itemconfig(lamp, fill=colour)
        logbox.config(state="normal")
        logbox.insert("end", msg + "\n")
        if int(logbox.index("end-1c").split(".")[0]) > 500:      # keep the log from growing without bound
            logbox.delete("1.0", "100.0")
        logbox.see("end")
        logbox.config(state="disabled")

    def set_progress(frac):
        bar.coords(fill, 0, 0, bar.winfo_width() * frac, px(3))

    def refresh():
        idle, can_edit = not state["busy"], editable()
        in_set = how.value in SET_MODES
        b_send.config(text=send_label())
        if in_set:
            b_send.enable(idle and any(has_picture(s) for s in SLOTS))
        else:
            b_send.enable(idle and (state["idx"] is not None or state["pending"] is not None))
        for b in (b_open, b_beep, b_clear, b_wipe_all, b_add, wipe):
            b.enable(idle)
        s = state["selected"]
        b_left.enable(idle and has_picture(s) and s > 1)
        b_right.enable(idle and has_picture(s) and s < 12)
        b_remove.enable(idle and s in state["plan"])
        for b in (b_rot, b_reset):
            b.enable(can_edit)
        for sl in (zoom, bright, contr, satur):
            sl.enable(can_edit)
        photo_tools = idle and show_kind.value == "photo" and state["img"] is not None
        for ch in (tab, text_pos, text_style, frame, frame_colour):
            ch.enable(photo_tools)
        e_photo_text.config(state="normal" if photo_tools else "disabled")
        for ch in (show_kind, fit, style, tag_colour, card_colour, how, cd_style, cal_style, order, days):
            ch.enable(idle)
        mount.config(cursor="fleur" if can_edit else "hand2" if show_kind.value == "photo" and idle else "arrow")

    def poll():
        """Handle what the Bluetooth thread reports. Runs often only while something is being sent."""
        try:
            while True:
                kind, val = events.get_nowait()
                if kind == "prog":
                    set_progress(val)
                elif kind == "log":
                    say(val, ACCENT)
                elif kind == "call":
                    val()
                else:
                    msg, colour, after = val
                    state["busy"] = False
                    if after:
                        after()
                    update_labels()
                    say(msg, colour)
                    if colour == BAD:
                        set_progress(0)
                    refresh()
        except queue.Empty:
            pass
        finally:                                       # whatever happens, keep listening
            state["poll"] = root.after(80 if state["busy"] else 400, poll)

    def crashed(kind, value, tb):
        """An error nobody expected: show it instead of failing silently."""
        if sys.stderr:
            traceback.print_exception(kind, value, tb)
        say(f"Something went wrong: {kind.__name__}: {value}", BAD)

    root.report_callback_exception = crashed

    def close():
        try:
            asyncio.run_coroutine_threadsafe(tag.disconnect(), loop).result(3)
        except Exception:
            pass
        root.destroy()

    mount.bind("<ButtonPress-1>", press)
    mount.bind("<B1-Motion>", drag)
    mount.bind("<ButtonRelease-1>", release)
    for ev in ("<MouseWheel>",) if (MAC or WINDOWS) else ("<Button-4>", "<Button-5>"):
        mount.bind(ev, wheel)
    details.bind("<ButtonRelease-1>", toggle_log)
    root.bind(f"<{mod}-o>", open_photo)
    root.bind(f"<{mod}-r>", rotate)
    root.bind(f"<{mod}-Return>", send)
    root.protocol("WM_DELETE_WINDOW", close)
    if MAC:
        root.createcommand("tk::mac::Quit", close)
    show_tag()
    pages.show("photo")
    ways.show("now")
    set_opts.show("album")
    enable_drop()
    root.update_idletasks()                          # buttons may make the column wider than planned: fill it
    width = max(side_w, side.winfo_reqwidth())
    base_cell = cell = (width - 5 * gap) // 6

    def set_cells(c, col_w):
        nonlocal cell
        if c != cell:
            cell = c
            for cv in cells.values():
                cv.config(width=c, height=c)
            draw_grid()
        for lab in notes + [cd_hint]:
            lab.config(wraplength=col_w)

    cell = None
    set_cells(base_cell, width)
    render()

    # ----- resizing: the preview grows first, then the position grid -----
    root.update_idletasks()
    natural = (root.winfo_reqwidth(), root.winfo_reqheight())
    side_natural = (side.winfo_reqwidth(), side.winfo_reqheight())
    smallest = round(size * 0.75)

    def relayout():
        state["relayout"] = None
        W, H = root.winfo_width(), root.winfo_height()
        if W < 100 or H < 100:
            return
        foot_h = foot.winfo_reqheight()
        room_w = W - px(72) - side_natural[0]
        room_h = H - foot_h - px(36) - px(14) - tools.winfo_reqheight()
        sz = max(smallest, min(room_w, room_h))
        if abs(sz - state["mount"]) >= 2:
            layout_mount(sz)
            if state["shown"]:
                show_picture(*state["shown"])
            else:
                mount.itemconfig(picture, image="")
        col_w = max(side_natural[0], W - px(72) - max(state["mount"], tools.winfo_reqwidth()))
        spare_h = H - foot_h - px(36) - side_natural[1]
        set_cells(max(base_cell, min((col_w - 5 * gap) // 6, base_cell + max(0, spare_h) // 2)), col_w)
        status.config(wraplength=max(px(300), W - px(200)))

    def on_configure(e):
        if e.widget is root and not state.get("relayout"):
            state["relayout"] = root.after(30, relayout)

    if stacked:
        root.resizable(False, False)
    else:
        shrink_by = size - smallest
        root.minsize(natural[0] - shrink_by, max(natural[1] - shrink_by, side_natural[1] + foot.winfo_reqheight() + px(36)))
        grow = round(size * 0.16)
        w = min(natural[0] + grow, screen_w - round(40 * dpi))
        h = min(natural[1] + max(0, left.winfo_reqheight() + grow - side_natural[1]), screen_h - round(90 * dpi))
        root.geometry(f"{max(w, natural[0])}x{max(h, natural[1])}")      # opens a little larger than it has to be
        root.bind("<Configure>", on_configure)
    state["poll"] = root.after(80, poll)

    if self_test:
        def fail(_exc, value, _tb):
            state["failure"] = repr(value)
            root.destroy()

        def check():
            demo = os.path.join(test_dir, "demo photo.png")
            demo_image().save(demo)
            on_drop(type("Drop", (), {"data": "{" + demo + "}", "action": "copy"})())
            assert state["img"] is not None and state["idx"] is not None, "dropped photo did not open"
            zoom.set(180)
            bright.set(15)
            state["pan"] = (30.0, -20.0)
            adjusted()
            render()
            for style_name in ("atk", "none", "fs"):
                style.pick(style_name)
            for name in ("text", "frame", "adjust"):
                tab.pick(name)
            photo_text.set("Self-test")
            for f in ("polaroid", "circle", "border", "rounded"):
                frame.pick(f)
                render()
                assert state["idx"] is not None, f"{f} frame did not render"
            text_style.pick("outline")
            show_kind.pick("qr")
            qr_text.set("https://example.org")
            render()
            assert state["idx"] is not None, "QR code did not render"
            show_kind.pick("card")
            card_title.set("To do")
            card_text.insert("1.0", "- one\n[ ] two\n[x] three")
            render()
            assert state["idx"] is not None, "text card did not render"
            show_kind.pick("nametag")
            tag_name.set("Sam Rivera")
            render()
            assert state["idx"] is not None, "name tag did not render"
            for way in ("countdown", "calendar", "now"):
                how.pick(way)
            # album: the loose picture moves in, more photos are added, reordered and edited
            how.pick("album")
            assert has_picture(1) and state["plan"][1]["editor"]["kind"] == "nametag", "picture did not move in"
            on_drop(type("Drop", (), {"data": f"{{{demo}}} {{{demo}}}"})())
            assert has_picture(2) and has_picture(3), "dropped photos were not added"
            third = state["plan"][3]
            move(3, 1)
            assert state["plan"][1] is third and state["plan"][2]["editor"]["kind"] == "nametag", "reorder failed"
            bind_slot(2)
            assert show_kind.value == "nametag" and tag_name.get() == "Sam Rivera", "editor did not load position 2"
            tag_colour.pick("green")
            render()
            bind_slot(1)
            assert show_kind.value == "photo", "editor did not load position 1"
            frame.pick("polaroid")
            render()
            assert state["plan"][1]["editor"]["frame"] == "polaroid", "edit did not reach the position"
            move_selected(1)
            assert state["selected"] == 2, "move button failed"
            store.set(7, state["plan"][2]["idx"])
            slots, gone = plan_changes()
            assert gone == [7] and slots == [1, 2, 3], f"wrong plan {slots} {gone}"
            # a send that breaks off after one picture: exactly that one counts as sent
            on_deleted(7)
            on_saved(3, bytes(state["plan"][3]["idx"]))
            on_saved(2, bytes(57600))                   # position 2 was edited while its old picture was sent
            slots, gone = plan_changes()
            assert gone == [] and slots == [1, 2], f"wrong plan after a partial send {slots} {gone}"
            on_wiped()
            assert plan_changes()[0] == [1, 2, 3], "pictures deleted from the tag must be sent again"
            on_connected(("AA:BB:CC:00:00:01", "MS01-ONE"))
            on_saved(1, bytes(state["plan"][1]["idx"]))
            on_connected(("AA:BB:CC:00:00:01", "MS01-ONE"))
            assert plan_changes()[0] == [1, 2, 3] and store.get(1) is not None and tag.known, "own tag not kept"
            on_connected(("AA:BB:CC:00:00:02", "MS01-TWO"))
            assert store.get(1) is None and state["plan"][1]["dirty"], "a different tag needs all pictures"
            forget_tag(ask=False)
            assert not tag.known and not TagMemory(store_dir).address, "tag was not forgotten"
            how.pick("slideshow")
            days.pick(7)
            bind_slot(5)
            remove_selected()
            how.pick("now")
            assert show_kind.value == "nametag" and state["bound"] is None, "loose picture not restored"
            if not stacked:                             # a larger window gives a larger preview
                before = state["mount"]
                root.geometry(f"{root.winfo_width() + 300}x{root.winfo_height() + 200}")
                root.update()
                relayout()
                assert state["mount"] > before, f"preview did not grow ({before} -> {state['mount']})"
            root.update()
            shot = os.environ.get("SLIDETAG_SELFTEST_SHOT")      # used by CI to look at the window
            if shot:
                try:
                    from PIL import ImageGrab
                    root.lift()
                    root.attributes("-topmost", True)
                    root.update()
                    root.after(400)
                    root.update()
                    x, y = root.winfo_rootx(), root.winfo_rooty()
                    grab = ImageGrab.grab()
                    ratio = grab.width / root.winfo_screenwidth()
                    grab.crop([round(v * ratio) for v in (x, y, x + root.winfo_width(), y + root.winfo_height())]).save(shot)
                except Exception as e:
                    print(f"screenshot skipped: {e!r}", file=sys.stderr)
            toggle_log()
            root.update()
            if not state["dnd"] and not os.environ.get("SLIDETAG_ALLOW_NO_DND"):
                raise AssertionError(f"drag and drop unavailable: {state.get('dnd_error')}")
            state["failure"] = ""
            root.destroy()

        state["failure"] = "window closed before the check ran"
        root.report_callback_exception = fail
        root.after(300, check)
    root.mainloop()
    loop.call_soon_threadsafe(loop.stop)
    if test_dir:
        shutil.rmtree(test_dir, ignore_errors=True)
    if self_test and state["failure"]:
        print(f"self-test failed: {state['failure']}", file=sys.stderr)
    return 1 if self_test and state["failure"] else 0
