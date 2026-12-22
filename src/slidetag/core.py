"""SlideTag protocol, image conversion and Bluetooth link.

Unofficial. Protocol as documented by https://github.com/Fexiven/kodak-slidetag
"""
import asyncio
import time
import warnings
from datetime import datetime

from PIL import Image, ImageEnhance, UnidentifiedImageError

from ._nearest import TABLE

SVC = "00002760-08c2-11e1-9073-0e8ac72e1001"
WRITE = "00002760-08c2-11e1-9073-0e8ac72e0001"
NOTIFY = "00002760-08c2-11e1-9073-0e8ac72e0002"
W = H = 240
PAGE, MAX_PAGES, MIN_PAYLOAD = 1211, 24, 4096
SHOW, ALBUM, SLIDESHOW, CALENDAR, COUNTDOWN = 1, 2, 3, 4, 5      # modes
DISPLAY, SAVE_SHOW, SAVE, DEL_ONE, DEL_ALL, DEL_ALL_QUIET = 0, 1, 2, 3, 4, 5   # actions
SLOTS = range(1, 13)             # album positions
# (device colour code, RGB the picture is dithered against)
PALETTE = [(0, (35, 25, 40)), (1, (210, 218, 220)), (2, (230, 220, 20)),
           (3, (170, 60, 40)), (5, (70, 80, 160)), (6, (60, 130, 80))]
VALID_CODES = bytes(c for c, _ in PALETTE)
MAGIC = b"XTE"
MAX_PIXELS = 100_000_000          # refuse absurdly large images instead of exhausting memory
RX_LIMIT = 4096                  # replies are a few bytes; never buffer more than this
WRITE_TIMEOUT = 30               # seconds for one page; a healthy link needs well under one
# Only these decoders ever see a file, whatever it is called. Pillow knows many more, and some of them are risky:
# its EPS reader, for one, runs Ghostscript on the file.
FORMATS = ("JPEG", "MPO", "PNG", "WEBP", "AVIF", "GIF", "BMP", "TIFF")


def printable(text, limit=300):
    """Text from outside (device names, file names, error messages) without control or direction-changing characters."""
    return "".join(c if c.isprintable() else " " for c in str(text)[:limit])


# ---------- frames ----------
def u32(v):
    return (int(v) & 0xFFFFFFFF).to_bytes(4, "big")


def order(op, params=b""):
    body = bytes([op]) + bytes(params)
    return MAGIC + bytes([1, 6 + len(body), sum(body) & 255]) + body


def fw_time(utc):
    """The tag's clock assumes UTC+8: firmware time = UTC + local offset - 8h."""
    off = datetime.fromtimestamp(utc).astimezone().utcoffset().total_seconds()
    return int(utc + off - 28800)


def time_sync_order(now=None):
    return order(0x07, u32(fw_time(now or time.time())))


def erase_order(size, slot):
    return order(0x01, u32(size) + u32(0) + u32(0) + bytes([slot]))


def confirm_order(mode, action, index, interval=0, target=0, now=None):
    return order(0x1B, bytes([mode, action, index, interval]) + u32(fw_time(now or time.time())) + u32(target))


def switch_mode_order(random=False):
    return order(0x1C, bytes([1 if random else 0]))


def find_order():
    return order(0x1A, b"\x01\x00")


def page_packets(data):
    total = -(-len(data) // PAGE)
    if total > MAX_PAGES:
        raise ValueError(f"Image needs {total} pages, the tag accepts {MAX_PAGES}")
    pages = []
    for i in range(total):
        chunk = data[i * PAGE:(i + 1) * PAGE]
        n = len(chunk) + 9
        tail = bytes([total, i]) + chunk
        pages.append(MAGIC + bytes([2, n >> 8, n & 255, sum(tail) & 255]) + tail)
    return pages


# ---------- image payload ----------
def _rle(buf):
    out, i, end = bytearray(), 0, len(buf)
    while i < end:
        v, j = buf[i], i + 1
        while j < end and buf[j] == v:
            j += 1
        n = j - i
        while n > 255:
            out += bytes([255, v])
            n -= 255
        if n:
            out += bytes([n, v])
        i = j
    return out


def build_payload(idx, rle=True):
    """idx: 57600 colour codes -> the file the tag stores."""
    packed = bytes(((idx[2 * i] & 15) << 4) | (idx[2 * i + 1] & 15) for i in range(W * H // 2))
    body, compress = packed, 0
    if rle:
        half = len(packed) // 2
        r = bytes(_rle(packed[:half]) + _rle(packed[half:]))
        if len(r) <= len(packed):
            body, compress = r, 1
    n = 38 + len(body)
    f = bytearray(max(n, MIN_PAYLOAD))
    f[0:4] = b"XTEK"
    f[8:12] = u32(n)
    f[12] = 1
    f[13:17] = u32(17)
    f[25:29] = u32(W)
    f[29:33] = u32(H)
    f[33] = compress
    f[34:38] = u32(len(body))
    f[38:n] = body
    f[4:8] = u32(sum(f[12:n]))
    return bytes(f)


# ---------- photo + dithering ----------
def _lab(r, g, b):
    def lin(c):
        c /= 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    def f(t):
        return t ** (1 / 3) if t > 0.008856 else 7.787 * t + 16 / 116

    R, G, B = lin(r), lin(g), lin(b)
    x = f((R * 0.4124 + G * 0.3576 + B * 0.1805) / 0.95047)
    y = f(R * 0.2126 + G * 0.7152 + B * 0.0722)
    z = f((R * 0.0193 + G * 0.1192 + B * 0.9505) / 1.08883)
    return 116 * y - 16, 500 * (x - y), 200 * (y - z)


PAL_LAB = [_lab(*rgb) for _, rgb in PALETTE]
KERNELS = {
    "fs": [(1, 0, 7 / 16), (-1, 1, 3 / 16), (0, 1, 5 / 16), (1, 1, 1 / 16)],
    "atk": [(dx, dy, 1 / 8) for dx, dy in [(1, 0), (2, 0), (-1, 1), (0, 1), (1, 1), (0, 2)]],
    "none": [],
}


ROTATE = {90: Image.ROTATE_270, 180: Image.ROTATE_180, 270: Image.ROTATE_90}
EXIF_TURN = {2: Image.FLIP_LEFT_RIGHT, 3: Image.ROTATE_180, 4: Image.FLIP_TOP_BOTTOM, 5: Image.TRANSPOSE,
             6: Image.ROTATE_270, 7: Image.TRANSVERSE, 8: Image.ROTATE_90}
_turned = (None, 0, None)        # the last rotated picture, so dragging a rotated photo doesn't rotate it every time


def _rotated(img, rot):
    global _turned
    rot %= 360
    if not rot:
        return img
    if _turned[0] is not img or _turned[1] != rot:
        _turned = (img, rot, img.transpose(ROTATE[rot]))
    return _turned[2]


def _to_8bit(img):
    """16-bit, 32-bit and floating point greyscale -> 8-bit, scaled instead of clipped to white."""
    img = img.convert("F")
    top = img.getextrema()[1]
    top = 1 if top <= 1 else 255 if top <= 255 else 65535 if top <= 65535 else top
    return img.point(lambda v: v * (255 / top) + 0.0).convert("L")


def normalize(img, limit=1600):
    """Any PIL image -> upright RGB on white, at most `limit` px on its long side."""
    img.load()                                       # (TIFFs turn themselves upright here)
    try:
        turn = EXIF_TURN.get(img.getexif().get(0x0112))
    except Exception:                                # damaged metadata is no reason to refuse the picture
        turn = None
    if img.mode[0] in "IF":
        img = _to_8bit(img)
    if img.mode not in ("RGB", "RGBA") or "transparency" in img.info:
        img = img.convert("RGB" if img.mode == "L" and "transparency" not in img.info else "RGBA")
    img.thumbnail((limit, limit), Image.LANCZOS)     # shrink first: everything after it is then cheap
    if img.mode == "RGBA":
        img = Image.alpha_composite(Image.new("RGBA", img.size, "white"), img).convert("RGB")
    return img if turn is None else img.transpose(turn)


def _scale(dims, fit, zoom, size=(W, H)):
    return (min if fit == "contain" else max)(size[0] / dims[0], size[1] / dims[1]) * max(1.0, zoom)


def clamp_pan(img, fit="cover", rot=0, zoom=1.0, pan=(0, 0), size=(W, H)):
    """Limit a drag (in tag pixels) so the picture cannot leave its area."""
    iw, ih = (img.height, img.width) if rot % 180 else img.size
    s = _scale((iw, ih), fit, zoom, size)
    mx, my = max(0.0, (iw * s - size[0]) / 2), max(0.0, (ih * s - size[1]) / 2)
    return max(-mx, min(mx, pan[0])), max(-my, min(my, pan[1]))


def prepare(img, fit="cover", rot=0, zoom=1.0, pan=(0, 0), brightness=0, contrast=0, saturation=0, fast=False,
            size=(W, H)):
    """Normalized image -> RGB picture of `size` (the whole screen unless a frame leaves less room).

    fit: 'cover' crops to fill, 'contain' adds white bars. zoom >= 1 and pan (tag pixels) choose the crop.
    brightness / contrast / saturation run from -100 to 100, 0 = unchanged.
    """
    img = _rotated(img, rot)
    zoom = max(1.0, min(8.0, float(zoom)))
    brightness, contrast, saturation = (max(-100, min(100, v)) for v in (brightness, contrast, saturation))
    w, h = size
    s = _scale(img.size, fit, zoom, size)
    dx, dy = clamp_pan(img, fit, 0, zoom, pan, size)
    left, top = img.width / 2 - (w / 2 + dx) / s, img.height / 2 - (h / 2 + dy) / s
    box = (max(0.0, left), max(0.0, top), min(float(img.width), left + w / s), min(float(img.height), top + h / s))
    x0, y0 = round((box[0] - left) * s), round((box[1] - top) * s)
    part_size = (max(1, min(w - x0, round((box[2] - box[0]) * s))), max(1, min(h - y0, round((box[3] - box[1]) * s))))
    part = img.resize(part_size, Image.BILINEAR if fast else Image.LANCZOS, box=box)
    for enhancer, v in ((ImageEnhance.Brightness, brightness), (ImageEnhance.Contrast, contrast),
                        (ImageEnhance.Color, saturation)):
        if v:
            part = enhancer(part).enhance(1 + v / 100)
    out = Image.new("RGB", size, "white")
    out.paste(part, (x0, y0))
    return out


def _nearest(r, g, b):
    """Index into PALETTE of the closest colour in Lab space."""
    L, A, B = _lab(r, g, b)
    best, bd = 0, 1e18
    for p, (pl, pa, pb) in enumerate(PAL_LAB):
        d = (L - pl) ** 2 + (A - pa) ** 2 + (B - pb) ** 2
        if d < bd:
            bd, best = d, p
    return best


class _Nearest(dict):
    """(r, g, b) -> device colour code, worked out once per distinct colour."""

    def __missing__(self, rgb):
        self[rgb] = code = PALETTE[_nearest(*rgb)][0]
        return code


def dither(img, kind="fs"):
    """240x240 RGB image -> bytearray of 57600 device colour codes."""
    if img.size != (W, H) or img.mode != "RGB":
        raise ValueError("dither() needs a 240x240 RGB image")
    data = img.tobytes()
    if kind == "none":                      # no error diffusion: one lookup per distinct colour
        nearest = _Nearest()
        return bytearray([nearest[rgb] for rgb in zip(data[0::3], data[1::3], data[2::3])])
    # Error diffusion. The loop runs 57600 times, so it is written out: the picture sits in a flat list with one
    # spare pixel on the left, two on the right and two rows below, which take the error that falls off the edge,
    # and TABLE answers the "nearest colour" question directly wherever there is only one possible answer.
    row = (W + 3) * 3
    buf = []
    for y in range(H):
        buf += (0, 0, 0)
        buf += data[y * W * 3:(y + 1) * W * 3]
        buf += (0, 0, 0, 0, 0, 0)
    buf += [0] * (2 * row)
    kernel = [(dx * 3 + dy * row, f) for dx, dy, f in KERNELS[kind]]
    pal = [(p, code, *rgb) for p, (code, rgb) in enumerate(PALETTE)]
    table, nearest = TABLE, _nearest
    idx = bytearray()
    put = idx.append
    for y in range(H):
        start = y * row + 3
        for k in range(start, start + W * 3, 3):
            r, g, b = buf[k], buf[k + 1], buf[k + 2]
            p = table[(int(r) >> 2 << 12) | (int(g) >> 2 << 6) | (int(b) >> 2)]
            if p == 6:
                p = nearest(r, g, b)
            _, code, cr, cg, cb = pal[p]
            put(code)
            r -= cr
            g -= cg
            b -= cb
            for off, f in kernel:
                n = k + off
                v = buf[n] + r * f
                buf[n] = 0.0 if v < 0.0 else 255.0 if v > 255.0 else v
                v = buf[n + 1] + g * f
                buf[n + 1] = 0.0 if v < 0.0 else 255.0 if v > 255.0 else v
                v = buf[n + 2] + b * f
                buf[n + 2] = 0.0 if v < 0.0 else 255.0 if v > 255.0 else v
    return idx


_PREVIEW_PALETTE = [0] * 768
for _code, _rgb in PALETTE:
    _PREVIEW_PALETTE[_code * 3:_code * 3 + 3] = _rgb


def preview(idx):
    """Colour codes -> RGB image of what the tag will show."""
    im = Image.frombytes("P", (W, H), bytes(idx))
    im.putpalette(_PREVIEW_PALETTE)
    return im.convert("RGB")


def open_image(path):
    """Read a picture file safely -> normalized RGB image (first frame of animations)."""
    Image.init()
    formats = [f for f in FORMATS if f in Image.OPEN]
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        try:
            with Image.open(path, formats=formats) as im:
                if im.width * im.height > MAX_PIXELS:
                    raise ValueError("That image is too large")
                im.draft("RGB", (1600, 1600))      # lets JPEGs decode at reduced size; no-op otherwise
                return normalize(im)
        except (Image.DecompressionBombWarning, Image.DecompressionBombError):
            raise ValueError("That image is too large") from None
        except UnidentifiedImageError:
            raise ValueError("This is not a picture the app can open (JPEG, PNG, WebP, AVIF, GIF, BMP, TIFF)") from None


def load(path, fit="cover", rot=0, kind="fs", **edits):
    return dither(prepare(open_image(path), fit, rot, **edits), kind)


# ---------- Bluetooth ----------
class Rejected(RuntimeError):
    """The tag answered a command with "no"."""


class OtherTag(RuntimeError):
    """The remembered tag did not answer, but a different SlideTag is nearby."""

    def __init__(self, address, name):
        super().__init__(f"Your SlideTag did not answer. A different one ({name}) is nearby.")
        self.address, self.name = address, name


def _changes_address(dev):
    """True for a device that keeps changing its Bluetooth address, which makes it pointless to remember."""
    try:                                            # only BlueZ tells; "random" addresses starting with 11 are fixed
        return dev.details["props"]["AddressType"] == "random" and int(dev.address[:2], 16) >> 6 != 3
    except Exception:
        return False


class Tag:
    """address: use exactly this device. known: the user's own tag from an earlier connection; without it the
    closest SlideTag is used. After connecting, device is (address, name), or None if that can't be remembered."""

    def __init__(self, log=print, address=None, progress=None, known=None):
        self.log, self.address, self.progress = log, address, progress or (lambda done, total: None)
        self.known, self.device = known, None
        self.client = self.w = self.n = None
        self.rx, self.waiters, self.chunk, self.with_resp = bytearray(), [], 20, False

    @property
    def connected(self):
        return bool(self.client and self.client.is_connected and self.w)

    async def connect(self, timeout=30):
        from bleak import BleakClient, BleakScanner
        if self.connected:
            return
        await self.disconnect()
        self.log("Looking for the SlideTag - press its button to wake it…")
        if self.address:
            dev = await BleakScanner.find_device_by_address(self.address, timeout=timeout)
        else:
            dev = await self._find(BleakScanner, timeout)
        if not dev:
            raise RuntimeError("No SlideTag found. Press its button and try again.")
        name = printable(dev.name or "SlideTag", 40)
        self.log(f"Found {name} ({dev.address}), connecting…")
        self.device = None if _changes_address(dev) else (dev.address, name)
        client = self.client = BleakClient(dev, disconnected_callback=self._lost, timeout=20)
        try:
            await client.connect()
            await self._set_up(client)
        except BaseException:                       # never keep a half-working connection around
            await self.disconnect()
            raise
        self.log(f"Connected (write size {self.chunk})")
        try:
            await self.expect_ok("time sync", time_sync_order())
        except Exception as e:
            self.log(f"Clock sync: {e}")

    async def _find(self, scanner, timeout):
        """The known tag, or the closest one if none is known yet."""
        seen = {}                                   # address -> (signal strength, device)

        def looks_right(d, adv):
            name = adv.local_name or d.name or ""
            ok = (name.startswith("MS01") or SVC in adv.service_uuids
                  or 0x5258 in adv.manufacturer_data or 0x5458 in adv.manufacturer_data)
            if ok:
                seen[d.address] = (adv.rssi if adv.rssi is not None else -999, d)
            return ok

        def is_known(d, adv):
            return looks_right(d, adv) and bool(self.known) and d.address.upper() == self.known.upper()

        dev = await scanner.find_device_by_filter(looks_right, timeout=timeout)
        if not dev or (self.known and dev.address.upper() == self.known.upper()):
            return dev
        # Some other tag was first. Give the right one a chance, or look around for a closer one.
        dev = await scanner.find_device_by_filter(is_known, timeout=8 if self.known else 1.5)
        if dev:
            return dev
        closest = max(seen.values(), key=lambda v: v[0])[1]
        if self.known:
            raise OtherTag(closest.address, printable(closest.name or "SlideTag", 40))
        if len(seen) > 1:
            self.log(f"{len(seen)} SlideTags are nearby, using the closest")
        return closest

    async def _set_up(self, client):
        svc = client.services.get_service(SVC)
        if not svc:
            seen = ", ".join(s.uuid for s in client.services) or "none"
            raise RuntimeError(f"The tag does not expose the photo service. Services seen: {seen}")

        def pick(uuid, *props):
            ok = [c for c in svc.characteristics if set(props) & set(c.properties)]
            return next((c for c in ok if c.uuid == uuid), ok[0] if ok else None)
        w = pick(WRITE, "write", "write-without-response")
        n = pick(NOTIFY, "notify", "indicate")
        if not w or not n:
            raise RuntimeError("Write/notify characteristics not found")
        self.with_resp = "write-without-response" not in w.properties
        try:
            self.chunk = max(20, min(244, int(w.max_write_without_response_size)))
        except Exception:
            self.chunk = 20
        self.rx.clear()
        try:
            await asyncio.wait_for(client.start_notify(n, self._on_notify), 15)
        except asyncio.TimeoutError:
            raise RuntimeError("The tag did not finish connecting. Press its button and try again.") from None
        self.w, self.n = w, n

    async def disconnect(self):
        client, self.w, self.n = self.client, None, None
        if client and client.is_connected:
            await client.disconnect()

    def _lost(self, client):
        if client is not self.client:               # a late goodbye from an earlier connection
            return
        self.w = self.n = None
        for _, fut in self.waiters:
            if not fut.done():
                fut.set_exception(RuntimeError("Disconnected"))
        self.waiters.clear()
        self.log("Disconnected")

    def _on_notify(self, _char, data):
        rx = self.rx
        rx += data
        if len(rx) > RX_LIMIT:
            del rx[:len(rx) - RX_LIMIT]
        while len(rx) >= 6:
            s = rx.find(MAGIC)
            if s < 0:
                keep = 1 if rx[-1:] == b"X" else 2 if rx[-2:] == b"XT" else 0
                del rx[:len(rx) - keep]
                break
            del rx[:s]
            if len(rx) < 6:
                break
            n = rx[4]
            if n < 7:                       # not a real frame: skip this marker and keep looking
                del rx[:3]
                continue
            if len(rx) < n:
                break
            f = bytes(rx[:n])
            del rx[:n]
            if sum(f[6:]) & 255 != f[5]:
                continue
            for w in self.waiters:
                if w[0] == f[6]:
                    self.waiters.remove(w)
                    if not w[1].done():
                        w[1].set_result(f)
                    break

    async def _write(self, data):
        async def chunks():
            for i in range(0, len(data), self.chunk):
                if not self.connected:
                    raise RuntimeError("The connection to the tag was lost. Press its button and send again.")
                await self.client.write_gatt_char(self.w, data[i:i + self.chunk], response=self.with_resp)
                await asyncio.sleep(0.005)
        try:
            await asyncio.wait_for(chunks(), WRITE_TIMEOUT)
        except asyncio.TimeoutError:                # without this a stuck link would block the app for good
            await self.disconnect()
            raise RuntimeError("The tag stopped responding. Press its button and try again.") from None

    async def command(self, name, frame, timeout=10):
        w = (frame[6], asyncio.get_running_loop().create_future())
        self.waiters.append(w)
        try:
            await self._write(frame)
            return await asyncio.wait_for(w[1], timeout)
        except asyncio.TimeoutError:
            raise RuntimeError(f"No reply to {name}") from None
        finally:
            if w in self.waiters:
                self.waiters.remove(w)
            if w[1].done() and not w[1].cancelled():
                w[1].exception()                    # mark as seen when the write failed first

    async def expect_ok(self, name, frame, timeout=10):
        r = await self.command(name, frame, timeout)
        if len(r) < 8 or r[7] != 0xFF:
            raise Rejected(f"{name} rejected" + (f" (status 0x{r[7]:02x})" if len(r) > 7 else ""))
        return r

    async def transfer(self, idx, slot, mode, action, index=None, target=0, interval=0, retries=2):
        if len(idx) != W * H:
            raise ValueError("Picture must be 240x240")
        if bytes(idx).translate(None, VALID_CODES):
            raise ValueError("Picture contains colours the tag does not have")
        file = build_payload(idx)
        pages = page_packets(file)
        self.log(f"Sending {len(file)} bytes in {len(pages)} pages…")
        for attempt in range(1, retries + 2):
            await self.expect_ok("start receive", erase_order(len(file), slot), 15)
            for i, p in enumerate(pages):
                await self._write(p)
                self.progress(i + 1, len(pages))
                await asyncio.sleep(0.002)
            r = await self.command("confirm", confirm_order(mode, action, slot if index is None else index, interval, target), 20)
            if len(r) > 7 and r[7] == 0xFF:
                return
            self.log(f"The tag rejected the image (try {attempt}/{retries + 1})")
        raise RuntimeError("Image not accepted by the tag")

    # ----- operations -----
    async def show(self, idx):
        await self.transfer(idx, 0, SHOW, DISPLAY)

    async def save(self, idx, slot):
        if not 1 <= slot <= 12:
            raise ValueError("Album positions run from 1 to 12")
        await self.transfer(idx, slot, ALBUM, SAVE_SHOW)

    async def album(self, items, wipe=False, random=False, mode=ALBUM, days=1, saved=None, wiped=None):
        """Save several pictures. items: [(slot, idx)].

        mode ALBUM: the tag's button steps through them in order, or at random.
        mode SLIDESHOW: the tag moves on by itself at midnight every `days` days (1-30).
        wipe: delete everything saved on the tag first. The lowest slot is sent last so it ends up on screen.
        saved(slot, idx) is called after each picture and wiped() after deleting, so that a connection lost
        half-way leaves the caller with a true record of what is on the tag.
        """
        items = sorted(items, key=lambda q: q[0])
        if not items:
            raise ValueError("Nothing to send")
        slots = [s for s, _ in items]
        if len(set(slots)) != len(slots) or not all(s in SLOTS for s in slots):
            raise ValueError("Each picture needs its own position from 1 to 12")
        if mode not in (ALBUM, SLIDESHOW):
            raise ValueError("mode must be ALBUM or SLIDESHOW")
        days = max(1, min(30, int(days)))
        items.append(items.pop(0))
        if len(items) > 1:
            try:
                await self.command("switch mode", switch_mode_order(random))
            except RuntimeError as e:
                self.log(f"Order setting: {e}")
                if not self.connected:
                    raise
        if wipe:
            try:
                await self.command("delete all", confirm_order(mode, DEL_ALL_QUIET, 0))
            except RuntimeError as e:
                self.log(f"Delete before sending: {e}")
                if not self.connected:
                    raise
            if wiped:
                wiped()
        for i, (slot, idx) in enumerate(items):
            last = i == len(items) - 1
            self.log(f"[{i + 1}/{len(items)}] position {slot}")
            interval = (days if last else 1) if mode == SLIDESHOW else 0
            await self.transfer(idx, slot, mode, SAVE_SHOW if last else SAVE, interval=interval)
            if saved:
                saved(slot, idx)
            await asyncio.sleep(0.1)

    async def slideshow(self, items, days=1, wipe=True, saved=None, wiped=None):
        await self.album(items, wipe=wipe, mode=SLIDESHOW, days=days, saved=saved, wiped=wiped)

    async def delete(self, slot, missing_ok=False):
        """Delete one saved picture. missing_ok: a "no" from the tag (nothing there to delete) is not an error."""
        if slot not in SLOTS:
            raise ValueError("Album positions run from 1 to 12")
        try:
            await self.expect_ok(f"delete position {slot}", confirm_order(ALBUM, DEL_ONE, slot))
        except Rejected as e:
            if not missing_ok:
                raise
            self.log(f"{e}: probably empty already")

    async def countdown(self, idx, day, layout=1):
        """Picture with the tag's own countdown to local midnight of `day` (a date) drawn over it."""
        if not 1 <= layout <= 6:
            raise ValueError("Styles run from 1 to 6")
        if day.year >= 2100:                        # the tag keeps time in 32 bits
            raise ValueError("The countdown date is too far away")
        target = datetime(day.year, day.month, day.day).timestamp()
        if target <= time.time():
            raise ValueError("The countdown date must be in the future")
        await self.expect_ok("time sync", time_sync_order())
        await self.transfer(idx, 0, COUNTDOWN, SAVE_SHOW, index=layout, target=fw_time(target))

    async def calendar(self, idx, layout=1):
        """Picture with the tag's own date display drawn over it."""
        if not 1 <= layout <= 6:
            raise ValueError("Styles run from 1 to 6")
        await self.expect_ok("time sync", time_sync_order())
        await self.transfer(idx, 0, CALENDAR, SAVE_SHOW, index=layout)

    async def clear(self):
        await self.show(bytearray([1]) * (W * H))

    async def beep(self):
        await self.command("beep", find_order())

    async def delete_all(self, refresh=True):
        """Delete every saved picture. refresh redraws the screen afterwards."""
        await self.expect_ok("delete all", confirm_order(ALBUM, DEL_ALL if refresh else DEL_ALL_QUIET, 0))
