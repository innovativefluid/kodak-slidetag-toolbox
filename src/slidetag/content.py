"""Pictures made by the app itself: QR codes and name tags. Drawn in the tag's exact colours."""
import os
import shutil
import subprocess
import sys
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

from .core import H, PALETTE, W

BLACK, WHITE, YELLOW, RED, BLUE, GREEN = (rgb for _, rgb in PALETTE)
COLOURS = {"red": RED, "blue": BLUE, "green": GREEN, "yellow": YELLOW, "black": BLACK}


MAX_TEXT = 300                  # longest text accepted for a QR code, caption or name tag line


def _clean(text, limit=MAX_TEXT):
    return " ".join(str(text).split())[:limit]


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
                                     capture_output=True, text=True, timeout=5).stdout.strip()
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


def _text_box(draw, text, box, colour, bold=True, max_size=96, min_size=9, max_lines=2):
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
        draw.text(((x0 + x1) / 2, y + step / 2), line, font=font, fill=colour, anchor="mm")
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
