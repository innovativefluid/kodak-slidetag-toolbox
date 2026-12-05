"""SlideTag Toolbox window: a slide mount with editing tools on the left, content and sending on the right."""
import asyncio
import os
import queue
import sys
import threading
import tkinter as tk
from datetime import date, timedelta
from tkinter import filedialog
from tkinter import font as tkfont

from PIL import Image, ImageTk

from .content import COLOURS, app_icon, demo_image, render_nametag, render_qr
from .core import Tag, clamp_pan, dither, normalize, open_image, prepare, preview

APP_NAME = "SlideTag Toolbox"
MAC, WINDOWS = sys.platform == "darwin", sys.platform == "win32"
BG, PANEL, RAISED, HOVER, LINE = "#1b1917", "#24201d", "#322d29", "#3e3833", "#3a342f"
TEXT, MUTED, DIM = "#f1ebe0", "#a0978b", "#6a6259"
ACCENT, ACCENT_HI, ON_ACCENT = "#f2a71b", "#ffc04a", "#1b1917"
MOUNT, MOUNT_EDGE, INK, WINDOW = "#ece5d6", "#cfc5ae", "#7a705f", "#191715"
GOOD, BAD = "#86c67f", "#ec7462"
IMAGE_TYPES = ("jpg", "jpeg", "png", "webp", "avif", "gif", "bmp", "tif", "tiff")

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


def _rounded(canvas, x0, y0, x1, y1, r, **kw):
    pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1,
           x0 + r, y1, x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]
    return canvas.create_polygon(pts, smooth=True, **kw)


def _platform_setup():
    """Things that must happen before the window exists."""
    if WINDOWS:
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("innovativefluid.SlideTagToolbox")
            ctypes.windll.shcore.SetProcessDpiAwareness(1)      # crisp text on scaled displays
        except Exception:
            pass


def gui(address=None, self_test=False):
    """Open the window. With self_test, exercise the interface without a tag and return 0 if all went well."""
    global _scale
    _platform_setup()
    loop = asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever, daemon=True).start()
    events = queue.Queue()
    tag = Tag(log=lambda m: events.put(("log", m)), address=address,
              progress=lambda d, t: events.put(("prog", d / t)))
    state = {"img": None, "name": "", "rot": 0, "pan": (0.0, 0.0), "idx": None, "busy": False,
             "photo": None, "log": False, "pending": None, "drag": None, "failure": None}

    root = tk.Tk(className="slidetag-toolbox")
    root.title(APP_NAME)
    root.configure(bg=BG)
    # 96 dpi is the design size. macOS draws in points and scales by itself, so only text needs help there.
    dpi = 1.0 if MAC else min(3.0, max(1.0, float(root.tk.call("tk", "scaling")) / (96 / 72)))
    screen_w, screen_h = root.winfo_screenwidth(), root.winfo_screenheight()

    def room(w, h):
        """How much of the design size (w x h at 96 dpi) fits on this screen, at most 1."""
        return min(1.0, screen_w / (w * dpi), (screen_h - 90 * dpi) / (h * dpi))

    beside, below = room(940, 810), room(540, 1450)       # controls beside the preview, or below it
    stacked = below > beside + 0.05                       # narrow / portrait screens
    shrink = max(0.6, below if stacked else beside)       # small screens get a smaller window, not a cut-off one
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

    # ================= left: slide mount + adjustments =================
    left = tk.Frame(root, bg=BG)
    left.grid(row=0, column=0, padx=(px(24), px(12)), pady=(px(24), px(12)), sticky="n")
    mount = tk.Canvas(left, width=size, height=size, bg=BG, highlightthickness=0)
    mount.pack()
    _rounded(mount, px(4), px(6), size - px(2), size, px(30), fill="#100f0e")                       # shadow
    _rounded(mount, px(2), px(2), size - px(4), size - px(4), px(30), fill=MOUNT, outline=MOUNT_EDGE)
    mount.create_rectangle(border - px(3), border - px(3), border + view + px(3), border + view + px(3),
                           fill=MOUNT_EDGE, outline="")
    mount.create_rectangle(border, border, border + view, border + view, fill=WINDOW, outline="")
    mount.create_rectangle(border, px(22), border + px(54), px(27), fill=ACCENT, outline="")
    mount.create_text(border + px(64), px(25), text="S L I D E T A G", anchor="w", fill=INK, font=caps)
    mount.create_text(size - border, px(25), text="240 × 240  ·  6 COLOURS", anchor="e", fill=INK, font=caps)
    mount_note = mount.create_text(border, size - px(27), text="", anchor="w", fill=INK, font=caps)
    mount_pos = mount.create_text(size - border, size - px(27), text="", anchor="e", fill=INK, font=caps)
    picture = mount.create_image(border, border, anchor="nw")
    hint1 = mount.create_text(size / 2, size / 2 - px(12), text="", fill=TEXT, font=bold, width=view - px(40),
                              justify="center")
    hint2 = mount.create_text(size / 2, size / 2 + px(4), text="", fill=MUTED, font=small, width=view - px(40),
                              justify="center", anchor="n")

    # ================= right: content, sending =================
    side = tk.Frame(root, bg=BG)
    if stacked:
        side.grid(row=1, column=0, padx=px(24), pady=(0, px(12)), sticky="ew")
    else:
        side.grid(row=0, column=1, padx=(px(12), px(24)), pady=(px(24), px(12)), sticky="n")
    tk.Frame(side, bg=BG, width=side_w, height=0).pack()

    def heading(parent, text, pady=(14, 6)):
        tk.Label(parent, text=text, bg=BG, fg=MUTED, font=caps, anchor="w").pack(fill="x", pady=(px(pady[0]), px(pady[1])))

    def note(parent, text, pady=(8, 0)):
        tk.Label(parent, text=text, bg=BG, fg=MUTED, font=small, anchor="w", justify="left",
                 wraplength=side_w).pack(fill="x", pady=(px(pady[0]), px(pady[1])))

    def entry(parent, label, value="", pady=(0, 6)):
        heading(parent, label, pady=pady)
        var = tk.StringVar(value=value)
        e = tk.Entry(parent, textvariable=var, width=1, bg=RAISED, fg=TEXT, insertbackground=TEXT, relief="flat",
                     highlightthickness=1, highlightbackground=LINE, highlightcolor=ACCENT,
                     disabledbackground=PANEL, disabledforeground=DIM, selectbackground=ACCENT, selectforeground=ON_ACCENT)
        e.pack(fill="x", ipady=px(7))
        var.trace_add("write", lambda *_: later())
        return var, e

    # ----- drawing the preview -----
    def edits():
        return dict(zoom=zoom.value / 100, pan=state["pan"], brightness=bright.value,
                    contrast=contr.value, saturation=satur.value)

    def compose(fast):
        """-> (240x240 image, dither kind), or (None, (headline, detail)) when there is nothing to show."""
        kind = content.value
        if kind == "photo":
            if state["img"] is None:
                return None, ("Choose a photo", f"tap here, or press {mod_label}O")
            return prepare(state["img"], fit.value, state["rot"], fast=fast, **edits()), style.value
        if kind == "qr":
            text = qr_text.get().strip()
            if not text:
                return None, ("QR code", "type a link or some text")
            return render_qr(text, qr_caption.get().strip()), "none"
        name = tag_name.get().strip()
        if not name:
            return None, ("Name tag", "type a name")
        return render_nametag(name, tag_top.get().strip(), tag_line.get().strip(), tag_colour.value), "none"

    def render(fast=False):
        if state["pending"]:
            root.after_cancel(state["pending"])
            state["pending"] = None
        try:
            img, extra = compose(fast)
        except ValueError as e:
            img, extra = None, ("Can't draw that", str(e))
        if img is None:
            state["idx"] = None
            mount.itemconfig(picture, image="")
            mount.itemconfig(hint1, text=extra[0])
            mount.itemconfig(hint2, text=extra[1])
        else:
            if fast:                                   # cheap look while dragging; exact colours follow
                shown = img
                state["pending"] = root.after(160, render)
            else:
                state["idx"] = dither(img, extra)
                shown = preview(state["idx"])
            state["photo"] = ImageTk.PhotoImage(shown.resize((view, view), Image.BILINEAR if fast else Image.NEAREST))
            mount.itemconfig(picture, image=state["photo"])
            mount.itemconfig(hint1, text="")
            mount.itemconfig(hint2, text="")
        label = {"photo": state["name"] or "NO PHOTO", "qr": "QR CODE", "nametag": "NAME TAG"}[content.value]
        mount.itemconfig(mount_note, text=(label if len(label) <= 32 else label[:29] + "…").upper())
        refresh()

    def later(ms=250):
        """Redraw once typing pauses."""
        if state["pending"]:
            root.after_cancel(state["pending"])
        state["pending"] = root.after(ms, render)

    def adjusted():
        state["pan"] = (clamp_pan(state["img"], fit.value, state["rot"], zoom.value / 100, state["pan"])
                        if state["img"] else (0.0, 0.0))
        render(fast=True)

    # ----- photo actions -----
    def set_photo(img, name):
        state["img"], state["name"], state["rot"] = img, name, 0
        reset(redraw=False)
        if content.value != "photo":
            content.pick("photo")
        else:
            render()

    def open_photo(*_):
        if state["busy"]:
            return
        patterns = tuple(f"*.{e}" for e in IMAGE_TYPES) + tuple(f"*.{e.upper()}" for e in IMAGE_TYPES)
        path = filedialog.askopenfilename(title="Choose a photo", filetypes=[("Images", patterns), ("All files", "*")])
        if not path:
            return
        try:
            img = open_image(path)
        except Exception as e:
            return say(f"Could not read that file: {e}", BAD)
        set_photo(img, os.path.basename(path))
        say("Drag the picture to move it, scroll or use Zoom to crop.", MUTED)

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
        return content.value == "photo" and state["img"] is not None and not state["busy"]

    def press(e):
        state["drag"] = (e.x, e.y, state["pan"], False)

    def drag(e):
        if not state["drag"] or not editable():
            return
        x, y, pan, moved = state["drag"]
        if moved or abs(e.x - x) + abs(e.y - y) > px(4):
            ratio = view / 240
            state["drag"] = (x, y, pan, True)
            state["pan"] = (pan[0] + (e.x - x) / ratio, pan[1] + (e.y - y) / ratio)
            adjusted()

    def release(e):
        moved = state["drag"] and state["drag"][3]
        state["drag"] = None
        if not moved and content.value == "photo" and state["img"] is None:
            open_photo()

    def wheel(e):
        if editable():
            up = e.num == 4 or getattr(e, "delta", 0) > 0
            zoom.set(zoom.value + (15 if up else -15))

    # ----- adjustments under the mount -----
    adjust = tk.Frame(left, bg=BG)
    adjust.pack(fill="x", pady=(px(14), 0))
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

    # ----- header + content chooser -----
    tk.Label(side, text=APP_NAME, bg=BG, fg=TEXT, font=fonts["title"], anchor="w").pack(fill="x")
    tk.Label(side, text="Photos for your keychain, straight over Bluetooth.", bg=BG, fg=MUTED,
             font=small, anchor="w").pack(fill="x")

    def content_changed():
        pages.show(content.value)
        render()

    heading(side, "SHOW")
    content = Choice(side, [("Photo", "photo"), ("QR code", "qr"), ("Name tag", "nametag")], content_changed)
    content.pack(fill="x")
    pages = Stack(side)
    pages.pack(fill="x", pady=(px(10), 0))

    p = pages.page("photo")
    r = tk.Frame(p, bg=BG)
    r.pack(fill="x")
    b_open = Button(r, "Choose photo…", open_photo)
    b_open.pack(side="left", fill="x", expand=True, padx=(0, px(2)))
    b_rot = Button(r, "Rotate ⟳", rotate)
    b_rot.pack(side="left", fill="x", expand=True, padx=(0, px(2)))
    b_reset = Button(r, "Reset", reset)
    b_reset.pack(side="left", fill="x", expand=True)
    heading(p, "FRAMING")
    fit = Choice(p, [("Fill", "cover"), ("Fit with bars", "contain")], adjusted)
    fit.pack(fill="x")
    heading(p, "COLOUR")
    style = Choice(p, [("Natural", "fs"), ("Contrast", "atk"), ("Flat", "none")], lambda: render())
    style.pack(fill="x")

    p = pages.page("qr")
    qr_text, _ = entry(p, "LINK OR TEXT")
    qr_caption, _ = entry(p, "CAPTION (OPTIONAL)", pady=(14, 6))
    note(p, "Short links scan best. The code is drawn in pure black and white.")

    p = pages.page("nametag")
    tag_name, _ = entry(p, "NAME")
    r = tk.Frame(p, bg=BG)
    r.pack(fill="x", pady=(px(10), 0))
    r.columnconfigure(0, weight=1, uniform="tag")
    r.columnconfigure(1, weight=1, uniform="tag")
    c = tk.Frame(r, bg=BG)
    c.grid(row=0, column=0, sticky="ew", padx=(0, px(4)))
    tag_top, _ = entry(c, "TOP LINE", "HELLO, MY NAME IS")
    c = tk.Frame(r, bg=BG)
    c.grid(row=0, column=1, sticky="ew", padx=(px(4), 0))
    tag_line, _ = entry(c, "BOTTOM LINE")
    heading(p, "COLOUR")
    tag_colour = Choice(p, [(k.capitalize(), k) for k in COLOURS], lambda: render(), padx=0)
    tag_colour.pack(fill="x")

    # ----- how to send -----
    def how_changed():
        ways.show(how.value)
        b_send.config(text={"now": "Show on tag", "album": f"Save to position {slot.value}",
                            "countdown": "Start countdown", "calendar": "Show calendar"}[how.value])
        mount.itemconfig(mount_pos, text={"now": "SHOW NOW", "album": f"POSITION {slot.value:02d}",
                                          "countdown": "COUNTDOWN", "calendar": "CALENDAR"}[how.value])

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
    how = Choice(side, [("Now", "now"), ("Album", "album"), ("Countdown", "countdown"), ("Calendar", "calendar")],
                 how_changed, padx=0)
    how.pack(fill="x")
    ways = Stack(side)
    ways.pack(fill="x", pady=(px(10), 0))
    note(ways.page("now"), "Shows it straight away. It is not kept in the tag's album.", pady=(0, 0))
    p = ways.page("album")
    slot = Choice(p, [(str(i), i) for i in range(1, 13)], how_changed, columns=6, padx=0, pady=8)
    slot.pack(fill="x")
    note(p, "Keeps it in one of the tag's 12 album positions.", pady=(6, 0))
    p = ways.page("countdown")
    r = tk.Frame(p, bg=BG)
    r.pack(fill="x")
    r.columnconfigure(0, weight=2, uniform="cd")
    r.columnconfigure(1, weight=3, uniform="cd")
    c = tk.Frame(r, bg=BG)
    c.grid(row=0, column=0, sticky="ew", padx=(0, px(8)))
    cd_date, _ = entry(c, "DAY")
    c = tk.Frame(r, bg=BG)
    c.grid(row=0, column=1, sticky="ew")
    heading(c, "NUMBER STYLE", pady=(0, 6))
    cd_style = Choice(c, [(str(i), i) for i in range(1, 7)], lambda: None, padx=0, pady=9)
    cd_style.pack(fill="x")
    cd_hint = tk.Label(p, text="", bg=BG, fg=MUTED, font=small, anchor="w", justify="left", wraplength=side_w)
    cd_hint.pack(fill="x", pady=(px(8), 0))
    cd_date.trace_add("write", date_changed)
    cd_date.set((date.today() + timedelta(days=30)).isoformat())
    p = ways.page("calendar")
    heading(p, "DATE STYLE", pady=(0, 6))
    cal_style = Choice(p, [(str(i), i) for i in range(1, 7)], lambda: None, padx=0, pady=9)
    cal_style.pack(fill="x")
    note(p, "The tag draws today's date over your picture.")

    # ----- sending -----
    def run(name, make):
        if state["busy"]:
            return
        state["busy"] = True
        refresh()
        set_progress(0)
        say(f"{name}…", ACCENT)

        async def job():
            try:
                await tag.connect()
                await make()
                events.put(("done", (f"{name}: done", GOOD)))
            except Exception as e:
                events.put(("done", (f"{name} failed. {e}", BAD)))
        asyncio.run_coroutine_threadsafe(job(), loop)

    def send(*_):
        if state["busy"]:
            return
        if state["pending"]:
            render()                                   # make sure the exact picture is what goes out
        idx, way = state["idx"], how.value
        if idx is None:
            return
        if way == "now":
            run("Showing on tag", lambda: tag.show(idx))
        elif way == "album":
            pos = slot.value
            run(f"Saving to position {pos}", lambda: tag.save(idx, pos))
        elif way == "countdown":
            day, layout = target_day(), cd_style.value
            if day is None or day <= date.today():
                return say("Enter a future day for the countdown, like 2027-06-30.", BAD)
            run(f"Starting countdown to {day.isoformat()}", lambda: tag.countdown(idx, day, layout))
        else:
            layout = cal_style.value
            run("Showing calendar", lambda: tag.calendar(idx, layout))

    b_send = Button(side, "Show on tag", send, kind="primary", font=bold, pady=14)
    b_send.pack(fill="x", pady=(px(14), 0))
    heading(side, "TAG")
    r = tk.Frame(side, bg=BG)
    r.pack(fill="x")
    b_beep = Button(r, "Beep", lambda: run("Beep", tag.beep))
    b_beep.pack(side="left", fill="x", expand=True, padx=(0, px(2)))
    b_clear = Button(r, "Clear screen", lambda: run("Clearing screen", tag.clear))
    b_clear.pack(side="left", fill="x", expand=True)

    # ================= status bar =================
    foot = tk.Frame(root, bg=PANEL)
    foot.grid(row=2, column=0, columnspan=1 if stacked else 2, sticky="ew")
    root.columnconfigure(0, weight=1)
    bar = tk.Canvas(foot, height=px(3), bg=LINE, highlightthickness=0)
    bar.pack(fill="x")
    fill = bar.create_rectangle(0, 0, 0, px(3), fill=ACCENT, outline="")
    line = tk.Frame(foot, bg=PANEL)
    line.pack(fill="x", padx=px(24), pady=px(10))
    dot = tk.Canvas(line, width=px(10), height=px(10), bg=PANEL, highlightthickness=0)
    dot.pack(side="left", padx=(0, px(10)))
    lamp = dot.create_oval(px(1), px(1), px(9), px(9), fill=MUTED, outline="")
    status = tk.Label(line, text="Choose a photo to begin.", bg=PANEL, fg=TEXT, anchor="w", justify="left",
                      wraplength=px(620))
    status.pack(side="left", fill="x", expand=True)
    details = tk.Label(line, text="Details ▸", bg=PANEL, fg=MUTED, font=small, cursor="hand2")
    details.pack(side="right")
    logbox = tk.Text(foot, height=7, bg=BG, fg=MUTED, font=small, relief="flat", highlightthickness=0,
                     padx=px(24), pady=px(8), wrap="word", state="disabled")

    def toggle_log(_=None):
        state["log"] = not state["log"]
        details.config(text="Details ▾" if state["log"] else "Details ▸")
        if state["log"]:
            logbox.pack(fill="x")
        else:
            logbox.pack_forget()

    def say(msg, colour):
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
        ready = idle and (state["idx"] is not None or state["pending"] is not None)
        b_send.enable(ready)
        for b in (b_open, b_beep, b_clear):
            b.enable(idle)
        for b in (b_rot, b_reset):
            b.enable(can_edit)
        for s in (zoom, bright, contr, satur):
            s.enable(can_edit)
        for ch in (content, fit, style, tag_colour, how, slot, cd_style, cal_style):
            ch.enable(idle)
        mount.config(cursor="fleur" if can_edit else "hand2" if content.value == "photo" and idle else "arrow")

    def poll():
        try:
            while True:
                kind, val = events.get_nowait()
                if kind == "prog":
                    set_progress(val)
                elif kind == "log":
                    say(val, ACCENT)
                else:
                    state["busy"] = False
                    say(*val)
                    if val[1] == BAD:
                        set_progress(0)
                    refresh()
        except queue.Empty:
            pass
        root.after(80, poll)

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
    pages.show("photo")
    how_changed()
    render()
    root.resizable(False, False)
    root.after(80, poll)

    if self_test:
        def fail(_exc, value, _tb):
            state["failure"] = repr(value)
            root.destroy()

        def check():
            set_photo(normalize(demo_image()), "demo.png")
            assert state["idx"] is not None, "photo did not render"
            zoom.set(180)
            bright.set(15)
            state["pan"] = (30.0, -20.0)
            adjusted()
            render()
            for style_name in ("atk", "none", "fs"):
                style.pick(style_name)
            content.pick("qr")
            qr_text.set("https://example.org")
            render()
            assert state["idx"] is not None, "QR code did not render"
            content.pick("nametag")
            tag_name.set("Sam Rivera")
            render()
            assert state["idx"] is not None, "name tag did not render"
            for way in ("album", "countdown", "calendar", "now"):
                how.pick(way)
            content.pick("photo")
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
            state["failure"] = ""
            root.destroy()

        state["failure"] = "window closed before the check ran"
        root.report_callback_exception = fail
        root.after(300, check)
    root.mainloop()
    loop.call_soon_threadsafe(loop.stop)
    if self_test and state["failure"]:
        print(f"self-test failed: {state['failure']}", file=sys.stderr)
    return 1 if self_test and state["failure"] else 0
