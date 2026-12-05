"""Protocol and image pipeline. Reference values were checked byte-for-byte against the web tool's JavaScript."""
import asyncio
import hashlib

import pytest
from PIL import Image

from slidetag import core

NOW = 1796470000


def pattern():
    b = bytearray()
    for y in range(240):
        for x in range(240):
            b += bytes(((x * 255) // 239, (y * 255) // 239, (x * 7 + y * 13) % 256))
    return Image.frombytes("RGB", (240, 240), bytes(b))


def sha(data):
    return hashlib.sha256(bytes(data)).hexdigest()


@pytest.fixture
def plain_clock(monkeypatch):
    monkeypatch.setattr(core, "fw_time", lambda t: int(t))      # leave the local time zone out of it


def test_command_frames(plain_clock):
    assert core.find_order().hex() == "58544501091b1a0100"
    assert core.switch_mode_order().hex() == "58544501081c1c00"
    assert core.erase_order(28838, 0).hex() == "58544501141701000070a6000000000000000000"
    assert core.time_sync_order(NOW).hex() == "585445010b69076b13f4f0"
    assert core.confirm_order(2, 1, 3, now=NOW).hex() == "5854450113831b020103006b13f4f000000000"
    assert core.confirm_order(5, 1, 3, 0, 1814200000, now=NOW).hex() == "5854450113521b050103006b13f4f06c227ec0"


def test_fw_time_is_local_time_in_utc_plus_8():
    from datetime import datetime
    offset = datetime.fromtimestamp(NOW).astimezone().utcoffset().total_seconds()
    assert core.fw_time(NOW) == NOW + offset - 8 * 3600


def test_blank_payload_and_pages():
    payload = core.build_payload(bytearray([1]) * 57600)
    assert len(payload) == 4096
    assert sha(payload) == "bad642f32c20db43812a77c453645ea991f2504e366381f807c8198ce13a56ac"
    pages = core.page_packets(payload)
    assert len(pages) == 4 and pages[0][:12].hex() == "5854450204c4970400585445"
    assert b"".join(p[9:] for p in pages) == payload


def test_too_many_pages_is_refused():
    with pytest.raises(ValueError):
        core.page_packets(bytes(core.PAGE * core.MAX_PAGES + 1))


@pytest.mark.parametrize("kind,idx_hash,payload_hash,size,pages", [
    ("fs", "53b3a1ca30c5ae5bc78d881d5baae838fd6fd24f56a07f68bf85b8d96797f405",
     "d713f73e56156ab0a051ba74eb4895d949d506bde529ad7418f879ad99b9e576", 28838, 24),
    ("atk", "5b51f23d3c6911dee54bae349a12bf81b02ccf6ae457a2bd8c5e1c67b5ea68f7",
     "9c8239c7c0e7c8b4bd9958a437d4d7087c9bd8bbbe8779145815382e076e9120", 28838, 24),
    ("none", "f237137a2f287cc98547e16957754374d9a41eb6381392eab912fb43c46ff916",
     "c96254b112f180d6cbc89aa9e5ff73984610a7b2d9a7ba4d6ba922665a8e812e", 12862, 11),
])
def test_dither_and_payload(kind, idx_hash, payload_hash, size, pages):
    idx = core.dither(pattern(), kind)
    assert set(idx) <= {0, 1, 2, 3, 5, 6}
    payload = core.build_payload(idx)
    assert (len(payload), len(core.page_packets(payload))) == (size, pages)
    assert (sha(idx), sha(payload)) == (idx_hash, payload_hash)


def test_exact_palette_colours_survive():
    for code, rgb in core.PALETTE:
        assert set(core.dither(Image.new("RGB", (240, 240), rgb), "none")) == {code}
        assert core.preview(bytearray([code]) * 57600).getpixel((5, 5)) == rgb


def test_dither_rejects_wrong_size():
    with pytest.raises(ValueError):
        core.dither(Image.new("RGB", (100, 100)), "fs")


def test_prepare_fit_crop_and_clamp():
    wide = Image.new("RGB", (400, 200), (200, 30, 30))
    assert core.prepare(wide).getpixel((0, 0)) == (200, 30, 30)                    # cover fills the square
    bars = core.prepare(wide, "contain")
    assert bars.getpixel((120, 5)) == (255, 255, 255) and bars.getpixel((120, 120)) == (200, 30, 30)
    assert core.clamp_pan(wide, "cover", 0, 1.0, (999, 999)) == (120.0, 0.0)       # cannot drag it off screen
    assert core.clamp_pan(wide, "contain", 0, 1.0, (50, 50)) == (0.0, 0.0)
    assert core.prepare(wide, zoom=99, brightness=999, contrast=-999, saturation=999).size == (240, 240)
    assert core.prepare(wide, rot=90).size == (240, 240)


def test_open_image_limits(tmp_path, monkeypatch):
    path = tmp_path / "p.png"
    Image.new("RGBA", (3000, 1000), (10, 200, 10, 128)).save(path)
    img = core.open_image(path)
    assert img.mode == "RGB" and max(img.size) == 1600
    monkeypatch.setattr(core, "MAX_PIXELS", 1000)
    with pytest.raises(ValueError):
        core.open_image(path)
    bad = tmp_path / "bad.jpg"
    bad.write_bytes(b"not an image")
    with pytest.raises(Exception):
        core.open_image(bad)


def test_reply_parser_handles_noise_and_split_frames():
    async def run():
        tag = core.Tag(log=lambda m: None)
        reply = core.order(0x07, b"\xff")
        fut = asyncio.get_running_loop().create_future()
        tag.waiters.append((0x07, fut))
        tag._on_notify(None, b"\x00junkXTE\x01\x02")          # marker with an impossible length
        tag._on_notify(None, b"X" + reply[1:4])
        tag._on_notify(None, reply[4:] + b"XT")
        assert await asyncio.wait_for(fut, 1) == reply
        tag._on_notify(None, bytes(100_000))                  # a flood must not grow the buffer
        assert len(tag.rx) <= core.RX_LIMIT
        bad = bytearray(core.order(0x07, b"\xff"))
        bad[5] ^= 1                                           # wrong checksum is ignored
        fut2 = asyncio.get_running_loop().create_future()
        tag.waiters.append((0x07, fut2))
        tag._on_notify(None, bytes(bad))
        assert not fut2.done()
    asyncio.run(run())


def test_tag_argument_checks():
    async def run():
        tag = core.Tag(log=lambda m: None)
        with pytest.raises(ValueError):
            await tag.save(bytearray(57600), 13)
        with pytest.raises(ValueError):
            await tag.calendar(bytearray(57600), 7)
        with pytest.raises(ValueError):
            await tag.transfer(bytearray(10), 0, core.SHOW, core.DISPLAY)
    asyncio.run(run())
