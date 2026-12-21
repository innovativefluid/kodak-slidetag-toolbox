"""Pictures made by the app itself, and what it draws on photos: QR codes, name tags, text cards,
text on photos and frames. Everything is drawn in the tag's exact colours without anti-aliasing."""
import os
import shutil
import subprocess
import sys
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

from .core import _PREVIEW_PALETTE, H, PALETTE, W, dither, prepare

BLACK, WHITE, YELLOW, RED, BLUE, GREEN = (rgb for _, rgb in PALETTE)
COLOURS = {"red": RED, "blue": BLUE, "green": GREEN, "yellow": YELLOW, "black": BLACK}
FRAME_COLOURS = {"white": WHITE, "black": BLACK, "red": RED, "blue": BLUE, "green": GREEN, "yellow": YELLOW}
CODE = {rgb: code for code, rgb in PALETTE}
FRAMES = ("none", "border", "polaroid", "rounded", "circle")
TEXT_POSITIONS = ("top", "bottom")
TEXT_STYLES = ("dark", "light", "outline")


MAX_TEXT = 300                  # longest text accepted for a QR code, caption or name tag line


def _clean(text, limit=MAX_TEXT):
    return " ".join(str(text)[:limit * 20].split())[:limit]


def system_env():
    """Environment for starting programs of the system. The packaged Linux app points LD_LIBRARY_PATH at its own
    libraries; a browser or font tool must not load those."""
    env = dict(os.environ)
    if sys.platform.startswith("linux") and getattr(sys, "frozen", False):
        original = env.pop("LD_LIBRARY_PATH_ORIG", None)
        env.pop("LD_LIBRARY_PATH", None)
        if original:
            env["LD_LIBRARY_PATH"] = original
    return env


@lru_cache(maxsize=None)
def _font_file(bold):
    """A sans-serif font file on this system, or None to use Pillow's built-in font."""
    if sys.platform == "win32":
        fonts = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
        names = ["segoeuib.ttf", "arialbd.ttf"] if bold else ["segoeui.ttf", "arial.ttf"]
        candidates = [os.path.join(fonts, n) for n in names]
    elif sys.platform == "darwin":
        names = ["Arial Bold.ttf", "Verdana Bold.ttf"] if bold else ["Arial.ttf", "Verdana.ttf"]
        candidates = [os.path.join(d, n) for d in ("/System/Library/Fonts/Supplemental", "/Library/Fonts") for n in names]
    else:
        candidates = []
        if shutil.which("fc-match"):
            try:
                out = subprocess.run(["fc-match", "-f", "%{file}", "sans:bold" if bold else "sans"],
                                     capture_output=True, text=True, timeout=5, env=system_env()).stdout.strip()
                if out:
                    candidates.append(out)
            except (OSError, subprocess.SubprocessError):
                pass
    return next((c for c in candidates if os.path.isfile(c)), None)


@lru_cache(maxsize=256)
def _font(size, bold=True):
    path = _font_file(bold)
    if path:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            pass
    try:
        return ImageFont.load_default(size)
    except TypeError:                      # Pillow < 10.1
        return ImageFont.load_default()


def _wrap(draw, text, font, width, max_lines):
    """Greedy word wrap; None if it does not fit in max_lines lines of `width`."""
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if draw.textlength(trial, font=font) <= width:
            line = trial
        else:
            if not line or len(lines) + 1 >= max_lines:
                return None
            lines.append(line)
            line = word
            if draw.textlength(line, font=font) > width:
                return None
    return lines + [line] if line else lines


def _ink(colour):
    """Readable text colour on a background colour."""
    return BLACK if colour in (WHITE, YELLOW) else WHITE


def _text_box(draw, text, box, colour, bold=True, max_size=96, min_size=9, max_lines=2, stroke=0, stroke_fill=None):
    """Draw text centred in box (x0, y0, x1, y1) at the largest size that fits."""
    x0, y0, x1, y1 = box
    for size in range(max_size, min_size - 1, -1):
        font = _font(size, bold)
        lines = _wrap(draw, text, font, x1 - x0, max_lines)
        if lines is None:
            continue
        asc, desc = font.getmetrics()
        step = round((asc + desc) * 1.02)
        if step * len(lines) <= y1 - y0:
            break
    else:
        font, lines, step = _font(min_size, bold), [text], min_size + 3
    y = y0 + (y1 - y0 - step * len(lines)) / 2
    for line in lines:
        at = ((x0 + x1) / 2, y + step / 2)
        if stroke:            # outline drawn by hand: Pillow's stroke can leave stray values in palette images
            for dx in range(-stroke, stroke + 1):
                for dy in range(-stroke, stroke + 1):
                    if (dx or dy) and dx * dx + dy * dy <= stroke * stroke + 1:
                        draw.text((at[0] + dx, at[1] + dy), line, font=font, fill=stroke_fill, anchor="mm")
        draw.text(at, line, font=font, fill=colour, anchor="mm")
        y += step


def _canvas():
    im = Image.new("RGB", (W, H), WHITE)
    d = ImageDraw.Draw(im)
    d.fontmode = "1"                       # no anti-aliasing: the tag only has six flat colours
    return im, d


def render_qr(text, caption=""):
    """QR code for a link or text, optionally with a caption underneath."""
    import segno
    text, caption = str(text), _clean(caption, 60)
    if len(text) > MAX_TEXT * 4:
        raise ValueError("That is too much text for a QR code")
    try:
        rows = segno.make(text, error="m", micro=False).matrix
    except segno.DataOverflowError:
        raise ValueError("That is too much text for a QR code") from None
    n, quiet, cap_h = len(rows), 2, 30 if caption else 0
    scale = (H - cap_h) // (n + 2 * quiet)
    if scale < 3:
        raise ValueError("Too much text to stay scannable on this screen. Shorten it" + (" or drop the caption." if caption else "."))
    im, d = _canvas()
    side = n * scale
    ox, oy = (W - side) // 2, (H - cap_h - side) // 2
    for y, row in enumerate(rows):
        for x, dark in enumerate(row):
            if dark:
                d.rectangle((ox + x * scale, oy + y * scale, ox + (x + 1) * scale - 1, oy + (y + 1) * scale - 1), fill=BLACK)
    if caption:
        _text_box(d, caption, (8, H - cap_h - 2, W - 8, H - 4), BLACK, max_size=22, max_lines=1)
    return im


def render_nametag(name, top="HELLO, MY NAME IS", line="", colour="red"):
    """Name badge: coloured band with a top line, the name large in the middle, an optional bottom line."""
    name, top, line = _clean(name, 80), _clean(top, 60), _clean(line, 80)
    band = COLOURS.get(colour, RED)
    on_band = BLACK if band == YELLOW else WHITE
    im, d = _canvas()
    head = 64 if top else 14
    d.rectangle((0, 0, W, head - 1), fill=band)
    d.rectangle((0, H - 12, W, H), fill=band)
    if top:
        _text_box(d, top, (12, 6, W - 12, head - 6), on_band, max_size=30)
    bottom = H - 12
    if line:
        _text_box(d, line, (12, H - 54, W - 12, H - 18), BLACK, bold=False, max_size=24)
        bottom = H - 54
    _text_box(d, name, (12, head + 6, W - 12, bottom - 4), BLACK, max_size=96)
    return im


def app_icon(size=64):
    """The app icon, drawn in code (also used to build the installer icons)."""
    s = size / 64
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((3 * s, 3 * s, 60 * s, 60 * s), 9 * s, fill="#ece5d6", outline="#cfc5ae", width=max(1, round(s)))
    d.rectangle((15 * s, 17 * s, 48 * s, 50 * s), fill="#191715")
    d.rectangle((16 * s, 18 * s, 47 * s, 49 * s), fill="#4650a0")
    d.ellipse((34 * s, 22 * s, 43 * s, 31 * s), fill="#e6dc14")
    d.polygon([(16 * s, 49 * s), (16 * s, 40 * s), (27 * s, 30 * s), (35 * s, 38 * s), (40 * s, 34 * s),
               (47 * s, 42 * s), (47 * s, 49 * s)], fill="#3c8250")
    d.polygon([(16 * s, 49 * s), (16 * s, 44 * s), (24 * s, 38 * s), (33 * s, 49 * s)], fill="#aa3c28")
    d.rounded_rectangle((16 * s, 8 * s, 33 * s, 11 * s), 1.5 * s, fill="#f2a71b")
    return im


def demo_image():
    """A drawn landscape, used by the self-test and for screenshots."""
    w, h = 900, 900
    im = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(im)
    for y in range(h):
        t = y / h
        d.line([(0, y), (w, y)], fill=(int(70 + 150 * t), int(110 + 110 * t), int(190 + 30 * t)))
    d.ellipse((600, 130, 760, 290), fill=(250, 226, 90))
    d.polygon([(0, h), (0, 560), (230, 380), (430, 560), (610, 430), (w, 640), (w, h)], fill=(52, 122, 78))
    d.polygon([(0, h), (0, 720), (260, 600), (560, h)], fill=(176, 66, 44))
    d.polygon([(380, h), (700, 690), (w, 780), (w, h)], fill=(40, 90, 60))
    return im


# ---------- text cards ----------
MAX_CARD = 800                  # characters of card text
MAX_CARD_LINES = 24


def _wrap_all(draw, text, font, width, max_lines):
    """Wrap text into at most max_lines lines (None if it needs more); words longer than a line are split."""
    lines, line = [], ""
    for word in text.split():
        if len(lines) > max_lines:
            return None
        # (a slice is enough to see that a word is too long; measuring 800 characters again and again is slow)
        while len(word) > 1 and draw.textlength(word[:width], font=font) > width:
            cut, too_long = 1, min(len(word), width)
            while too_long - cut > 1:                  # longest beginning that fits, by halving
                mid = (cut + too_long) // 2
                if draw.textlength(word[:mid], font=font) > width:
                    too_long = mid
                else:
                    cut = mid
            if len(lines) > max_lines:
                return None
            if line:
                lines.append(line)
                line = ""
            lines.append(word[:cut])
            word = word[cut:]
        trial = f"{line} {word}".strip()
        if draw.textlength(trial, font=font) <= width:
            line = trial
        else:
            lines.append(line)
            line = word
    lines = lines + [line] if line else lines or [""]
    return lines if len(lines) <= max_lines else None


def _card_items(body):
    """Body text -> [(kind, text)]. kind: text | bullet | todo | done. Blank lines become gaps."""
    items = []
    for raw in str(body).replace("\r", "").split("\n")[:MAX_CARD_LINES]:
        line = " ".join(raw.split())
        low = line.lower()
        if not line:
            items.append(("gap", ""))
        elif low.startswith(("[x]", "[✓]")):
            items.append(("done", line[3:].strip()))
        elif line.startswith("[]") or line.startswith("[ ]"):
            items.append(("todo", line[line.index("]") + 1:].strip()))
        elif line[:2] in ("- ", "* ", "• "):
            items.append(("bullet", line[2:].strip()))
        else:
            items.append(("text", line))
    while items and items[-1][0] == "gap":
        items.pop()
    return items


def render_card(title="", body="", colour="blue"):
    """Text card: optional title band, then text. Lines starting with "- " become bullets,
    "[ ]" and "[x]" become check boxes, so it doubles as a to-do list."""
    band = COLOURS.get(colour, BLUE)
    title, body = _clean(title, 80), str(body)[:MAX_CARD]
    items = _card_items(body)
    if not title and not items:
        raise ValueError("Type a title or some text")
    im, d = _canvas()
    top = 8
    if title:
        d.rectangle((0, 0, W, 51), fill=band)
        _text_box(d, title, (12, 6, W - 12, 46), _ink(band), max_size=30, max_lines=1)
        top = 62
    left, right, bottom = 14, W - 14, H - 10
    for size in range(30, 9, -1):
        font = _font(size, False)
        asc, desc = font.getmetrics()
        step, box = round((asc + desc) * 1.08), round(size * 0.62)
        indent = box + round(size * 0.45)
        laid, y = [], 0
        for kind, text in items:
            if kind == "gap":
                y += step // 2
                continue
            pad = indent if kind != "text" else 0
            lines = _wrap_all(d, text, font, right - left - pad, (bottom - top - y) // step)
            if lines is None:                          # already too tall at this size
                break
            laid.append((kind, lines, y, pad))
            y += step * len(lines) + round(step * 0.12)
        else:
            if top + y <= bottom:
                break
    else:
        raise ValueError("That is too much text for one card")
    for kind, lines, y, pad in laid:
        y += top
        mid = y + step / 2
        if kind == "bullet":
            r = max(2, size // 6)
            d.ellipse((left + box / 2 - r, mid - r, left + box / 2 + r, mid + r), fill=band)
        elif kind in ("todo", "done"):
            b0 = (left, round(mid - box / 2), left + box, round(mid + box / 2))
            d.rectangle(b0, outline=BLACK, width=max(1, size // 12))
            if kind == "done":
                inset = max(2, box // 5)
                d.rectangle((b0[0] + inset, b0[1] + inset, b0[2] - inset, b0[3] - inset), fill=band)
        for line in lines:
            d.text((left + pad, y + step / 2), line, font=font, fill=BLACK if kind != "done" else _dim(band), anchor="lm")
            if kind == "done" and line:
                lw = d.textlength(line, font=font)
                d.line((left + pad, y + step / 2, left + pad + lw, y + step / 2), fill=BLACK, width=max(1, size // 14))
            y += step
    return im


def _dim(band):
    return band if band not in (YELLOW, BLACK) else BLACK


# ---------- frames and text on photos ----------
def photo_box(frame="none"):
    """Where the photo goes for a frame: (x, y, width, height) on the 240x240 screen."""
    return {"border": (10, 10, 220, 220), "polaroid": (12, 12, 216, 178)}.get(frame, (0, 0, W, H))


def place(photo, frame="none", colour="white"):
    """Put a photo prepared at photo_box(frame) size onto a full screen in the frame colour, ready to dither."""
    x, y, w, h = photo_box(frame)
    if (x, y, w, h) == (0, 0, W, H):
        return photo
    out = Image.new("RGB", (W, H), FRAME_COLOURS.get(colour, WHITE))
    out.paste(photo, (x, y))
    return out


def _draw_decoration(im, fill, frame, colour, text, position, style):
    """Draw frame and text on im. fill(rgb) gives the value to paint with: a colour code or the RGB itself."""
    d = ImageDraw.Draw(im)
    d.fontmode = "1"
    fc = FRAME_COLOURS.get(colour, WHITE)
    x, y, w, h = photo_box(frame)
    if frame in ("border", "polaroid"):
        d.rectangle((0, 0, W - 1, y - 1), fill=fill(fc))
        d.rectangle((0, y + h, W - 1, H - 1), fill=fill(fc))
        d.rectangle((0, 0, x - 1, H - 1), fill=fill(fc))
        d.rectangle((x + w, 0, W - 1, H - 1), fill=fill(fc))
    elif frame in ("rounded", "circle"):
        mask = Image.new("1", (W, H), 1)
        md = ImageDraw.Draw(mask)
        if frame == "rounded":
            md.rounded_rectangle((0, 0, W - 1, H - 1), 34, fill=0)
        else:
            md.ellipse((6, 6, W - 7, H - 7), fill=0)
        im.paste(fill(fc), mask=mask)
    if not text:
        return
    if frame == "polaroid":
        _text_box(d, text, (x + 4, y + h + 4, x + w - 4, H - 6), fill(_ink(fc)), max_size=26, max_lines=2)
        return
    band_h = 46
    y0 = y + (0 if position == "top" else h - band_h)
    box = (x, y0, x + w - 1, y0 + band_h - 1)
    if frame == "circle":                             # keep the band inside the round picture
        shift = 14 if position == "top" else -14
        box = (x + 40, y0 + shift, x + w - 41, y0 + band_h - 1 + shift)
    inner = (box[0] + 8, box[1] + 3, box[2] - 8, box[3] - 3)
    if style == "outline":
        _text_box(d, text, inner, fill(WHITE), max_size=28, max_lines=2, stroke=2, stroke_fill=fill(BLACK))
    else:
        bg = BLACK if style == "dark" else WHITE
        d.rectangle(box, fill=fill(bg))
        _text_box(d, text, inner, fill(_ink(bg)), max_size=26, max_lines=2)


def _options(frame, text, position, style):
    return (frame if frame in FRAMES else "none", _clean(text, 120),
            position if position in TEXT_POSITIONS else "bottom", style if style in TEXT_STYLES else "dark")


def decorate(idx, frame="none", colour="white", text="", position="bottom", style="dark"):
    """Draw a frame and text over a dithered photo (colour codes in, colour codes out).

    Drawn after dithering so edges and letters stay crisp. With the polaroid frame the text goes in the strip below.
    """
    frame, text, position, style = _options(frame, text, position, style)
    if frame == "none" and not text:
        return idx
    im = Image.frombytes("P", (W, H), bytes(idx))
    im.putpalette(_PREVIEW_PALETTE)
    _draw_decoration(im, CODE.__getitem__, frame, colour, text, position, style)
    return bytearray(im.tobytes())


def decorate_rgb(img, frame="none", colour="white", text="", position="bottom", style="dark"):
    """Same as decorate() on an undithered RGB picture (quick previews)."""
    frame, text, position, style = _options(frame, text, position, style)
    img = img.copy()
    _draw_decoration(img, lambda rgb: rgb, frame, colour, text, position, style)
    return img


def photo_picture(img, fit="cover", rot=0, kind="fs", frame="none", colour="white", text="", position="bottom",
                  style="dark", fast=False, **edits):
    """Photo with edits, frame and text -> colour codes, or with fast=True an undithered RGB preview."""
    x, y, w, h = photo_box(frame)
    full = place(prepare(img, fit, rot, size=(w, h), fast=fast, **edits), frame, colour)
    if fast:
        return decorate_rgb(full, frame, colour, text, position, style)
    return decorate(dither(full, kind), frame, colour, text, position, style)
