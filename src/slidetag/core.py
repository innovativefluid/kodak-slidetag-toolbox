"""SlideTag protocol, image conversion and Bluetooth link.

Unofficial. Protocol as documented by https://github.com/Fexiven/kodak-slidetag
"""
import asyncio
import time
import warnings
from datetime import datetime

from PIL import Image, ImageEnhance, ImageOps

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


def normalize(img, limit=1600):
    """Any PIL image -> upright RGB on white, at most `limit` px on its long side."""
    img = ImageOps.exif_transpose(img)
    if img.mode != "RGB":
        img = img.convert("RGBA")
        img = Image.alpha_composite(Image.new("RGBA", img.size, "white"), img).convert("RGB")
    img.thumbnail((limit, limit), Image.LANCZOS)
    return img


def _scale(img, fit, zoom, size=(W, H)):
    return (min if fit == "contain" else max)(size[0] / img.width, size[1] / img.height) * max(1.0, zoom)


def clamp_pan(img, fit="cover", rot=0, zoom=1.0, pan=(0, 0), size=(W, H)):
    """Limit a drag (in tag pixels) so the picture cannot leave its area."""
    if rot % 360:
        img = img.transpose(ROTATE[rot % 360])
    s = _scale(img, fit, zoom, size)
    mx, my = max(0.0, (img.width * s - size[0]) / 2), max(0.0, (img.height * s - size[1]) / 2)
    return max(-mx, min(mx, pan[0])), max(-my, min(my, pan[1]))


def prepare(img, fit="cover", rot=0, zoom=1.0, pan=(0, 0), brightness=0, contrast=0, saturation=0, fast=False,
            size=(W, H)):
    """Normalized image -> RGB picture of `size` (the whole screen unless a frame leaves less room).

    fit: 'cover' crops to fill, 'contain' adds white bars. zoom >= 1 and pan (tag pixels) choose the crop.
    brightness / contrast / saturation run from -100 to 100, 0 = unchanged.
    """
    if rot % 360:
        img = img.transpose(ROTATE[rot % 360])
    zoom = max(1.0, min(8.0, float(zoom)))
    brightness, contrast, saturation = (max(-100, min(100, v)) for v in (brightness, contrast, saturation))
    w, h = size
    s = _scale(img, fit, zoom, size)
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


def dither(img, kind="fs"):
    """240x240 RGB image -> bytearray of 57600 device colour codes."""
    if img.size != (W, H) or img.mode != "RGB":
        raise ValueError("dither() needs a 240x240 RGB image")
    data = img.tobytes()
    idx = bytearray(W * H)
    codes = [c for c, _ in PALETTE]
    if kind == "none":                      # no error diffusion: one lookup per distinct colour
        seen = {}
        for i in range(W * H):
            px = data[i * 3:i * 3 + 3]
            code = seen.get(px)
            if code is None:
                code = seen[px] = codes[_nearest(*px)]
            idx[i] = code
        return idx
    kernel = [(dx + dy * W, dx, dy, f) for dx, dy, f in KERNELS[kind]]
    rgbs = [rgb for _, rgb in PALETTE]
    pal = [(*lab, code, *rgb) for lab, code, rgb in zip(PAL_LAB, codes, rgbs)]
    third, k1, k2 = 1 / 3, 16 / 116, 7.787
    buf = list(data)
    i = 0
    for y in range(H):
        for x in range(W):
            k = i * 3
            r, g, b = buf[k], buf[k + 1], buf[k + 2]
            # sRGB -> Lab, written out (this loop runs 57600 times)
            c = r / 255
            R = c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
            c = g / 255
            G = c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
            c = b / 255
            Bl = c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
            t = (R * 0.4124 + G * 0.3576 + Bl * 0.1805) / 0.95047
            fx = t ** third if t > 0.008856 else k2 * t + k1
            t = R * 0.2126 + G * 0.7152 + Bl * 0.0722
            fy = t ** third if t > 0.008856 else k2 * t + k1
            t = (R * 0.0193 + G * 0.1192 + Bl * 0.9505) / 1.08883
            fz = t ** third if t > 0.008856 else k2 * t + k1
            L, A, B = 116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)
            bd = 1e18
            for pl, pa, pb, pcode, pr, pg, pbl in pal:
                d = (L - pl) ** 2 + (A - pa) ** 2 + (B - pb) ** 2
                if d < bd:
                    bd, code, cr, cg, cb = d, pcode, pr, pg, pbl
            idx[i] = code
            er, eg, eb = r - cr, g - cg, b - cb
            for off, dx, dy, f in kernel:
                nx = x + dx
                if 0 <= nx < W and y + dy < H:
                    n = (i + off) * 3
                    v = buf[n] + er * f
                    buf[n] = 0.0 if v < 0.0 else 255.0 if v > 255.0 else v
                    v = buf[n + 1] + eg * f
                    buf[n + 1] = 0.0 if v < 0.0 else 255.0 if v > 255.0 else v
                    v = buf[n + 2] + eb * f
                    buf[n + 2] = 0.0 if v < 0.0 else 255.0 if v > 255.0 else v
            i += 1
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
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        try:
            with Image.open(path) as im:
                if im.width * im.height > MAX_PIXELS:
                    raise ValueError("That image is too large")
                im.draft("RGB", (1600, 1600))      # lets JPEGs decode at reduced size; no-op otherwise
                return normalize(im)
        except (Image.DecompressionBombWarning, Image.DecompressionBombError):
            raise ValueError("That image is too large") from None


def load(path, fit="cover", rot=0, kind="fs", **edits):
    return dither(prepare(open_image(path), fit, rot, **edits), kind)


# ---------- Bluetooth ----------
class Tag:
    def __init__(self, log=print, address=None, progress=None):
        self.log, self.address, self.progress = log, address, progress or (lambda done, total: None)
        self.client = self.w = self.n = None
        self.rx, self.waiters, self.chunk, self.with_resp = bytearray(), [], 20, False

    @property
    def connected(self):
        return bool(self.client and self.client.is_connected and self.w)

    async def connect(self, timeout=30):
        from bleak import BleakClient, BleakScanner
        if self.connected:
            return
        self.log("Looking for the SlideTag - press its button to wake it…")
        if self.address:
            dev = await BleakScanner.find_device_by_address(self.address, timeout=timeout)
        else:
            def match(d, adv):
                name = adv.local_name or d.name or ""
                return (name.startswith("MS01") or SVC in adv.service_uuids
                        or 0x5258 in adv.manufacturer_data or 0x5458 in adv.manufacturer_data)
            dev = await BleakScanner.find_device_by_filter(match, timeout=timeout)
        if not dev:
            raise RuntimeError("No SlideTag found. Press its button and try again.")
        self.log(f"Found {dev.name or '?'} ({dev.address}), connecting…")
        self.client = BleakClient(dev, disconnected_callback=self._lost, timeout=20)
        await self.client.connect()
        svc = self.client.services.get_service(SVC)
        if not svc:
            seen = ", ".join(s.uuid for s in self.client.services) or "none"
            await self.client.disconnect()
            raise RuntimeError(f"The tag does not expose the photo service. Services seen: {seen}")
        chars = svc.characteristics

        def pick(uuid, *props):
            ok = [c for c in chars if set(props) & set(c.properties)]
            return next((c for c in ok if c.uuid == uuid), ok[0] if ok else None)
        self.w = pick(WRITE, "write", "write-without-response")
        self.n = pick(NOTIFY, "notify", "indicate")
        if not self.w or not self.n:
            raise RuntimeError("Write/notify characteristics not found")
        self.with_resp = "write-without-response" not in self.w.properties
        try:
            self.chunk = max(20, min(244, int(self.w.max_write_without_response_size)))
        except Exception:
            self.chunk = 20
        self.rx.clear()
        await self.client.start_notify(self.n, self._on_notify)
        self.log(f"Connected (write size {self.chunk})")
        try:
            await self.expect_ok("time sync", time_sync_order())
        except Exception as e:
            self.log(f"Clock sync: {e}")

    async def disconnect(self):
        if self.client and self.client.is_connected:
            await self.client.disconnect()

    def _lost(self, _client):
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
        if not self.connected:
            raise RuntimeError("Not connected")
        for i in range(0, len(data), self.chunk):
            await self.client.write_gatt_char(self.w, data[i:i + self.chunk], response=self.with_resp)
            await asyncio.sleep(0.005)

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

    async def expect_ok(self, name, frame, timeout=10):
        r = await self.command(name, frame, timeout)
        if len(r) < 8 or r[7] != 0xFF:
            raise RuntimeError(f"{name} rejected" + (f" (status 0x{r[7]:02x})" if len(r) > 7 else ""))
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

    async def album(self, items, wipe=False, random=False, mode=ALBUM, days=1):
        """Save several pictures. items: [(slot, idx)].

        mode ALBUM: the tag's button steps through them in order, or at random.
        mode SLIDESHOW: the tag moves on by itself at midnight every `days` days (1-30).
        wipe: delete everything saved on the tag first. The lowest slot is sent last so it ends up on screen.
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
        if wipe:
            try:
                await self.command("delete all", confirm_order(mode, DEL_ALL_QUIET, 0))
            except RuntimeError as e:
                self.log(f"Delete before sending: {e}")
        for i, (slot, idx) in enumerate(items):
            last = i == len(items) - 1
            self.log(f"[{i + 1}/{len(items)}] position {slot}")
            interval = (days if last else 1) if mode == SLIDESHOW else 0
            await self.transfer(idx, slot, mode, SAVE_SHOW if last else SAVE, interval=interval)
            await asyncio.sleep(0.1)

    async def slideshow(self, items, days=1, wipe=True):
        await self.album(items, wipe=wipe, mode=SLIDESHOW, days=days)

    async def delete(self, slot):
        """Delete one saved picture."""
        if slot not in SLOTS:
            raise ValueError("Album positions run from 1 to 12")
        await self.expect_ok(f"delete position {slot}", confirm_order(ALBUM, DEL_ONE, slot))

    async def countdown(self, idx, day, layout=1):
        """Picture with the tag's own countdown to local midnight of `day` (a date) drawn over it."""
        if not 1 <= layout <= 6:
            raise ValueError("Styles run from 1 to 6")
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
