"""Regression tests for the security and robustness reviews."""
import asyncio
import os
import random
import time
from datetime import date

import pytest
from fake_ble import FakeTag, install
from PIL import Image, ImageOps

from slidetag import cli, content, core
from slidetag.album import AlbumStore


def pic(code):
    return bytearray([code]) * 57600


# ---------- files ----------
def test_disguised_postscript_never_reaches_ghostscript(tmp_path, monkeypatch):
    from PIL import EpsImagePlugin
    monkeypatch.setattr(EpsImagePlugin, "Ghostscript", lambda *a, **k: pytest.fail("Ghostscript was started"))
    path = tmp_path / "holiday.jpg"
    path.write_bytes(b"%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 50 50\n%%EndComments\n%%EOF\n")
    with pytest.raises(ValueError, match="not a picture"):
        core.open_image(path)


@pytest.mark.parametrize("ext", ["jpg", "png", "webp", "tif"])
def test_all_orientations_match_pillow(tmp_path, ext):
    src = content.demo_image().resize((400, 300))
    for turn in range(1, 9):
        exif = Image.Exif()
        exif[0x0112] = turn
        path = tmp_path / f"{turn}.{ext}"
        src.save(path, exif=exif)
        with Image.open(path) as im:
            im.load()
            want = ImageOps.exif_transpose(im).convert("RGB")
        assert core.open_image(path).tobytes() == want.tobytes(), (ext, turn)


def test_deep_greyscale_is_scaled_not_clipped(tmp_path):
    path = tmp_path / "scan.png"
    Image.new("I;16", (300, 200), 32768).save(path)
    assert core.open_image(path).getpixel((5, 5)) in [(127,) * 3, (128,) * 3]


def test_transparency_goes_onto_white(tmp_path):
    path = tmp_path / "logo.png"
    Image.new("RGBA", (3000, 2000), (255, 0, 0, 0)).save(path)
    assert core.open_image(path).getpixel((5, 5)) == (255, 255, 255)


def test_rotation_cache_follows_the_picture():
    a, b = Image.new("RGB", (40, 20), "red"), Image.new("RGB", (40, 20), "blue")
    assert core.prepare(a, rot=90).getpixel((9, 9)) == (255, 0, 0)
    assert core.prepare(b, rot=90).getpixel((9, 9)) == (0, 0, 255)
    for rot in (0, 90, 180, 270):
        turned = a.transpose(core.ROTATE[rot]) if rot else a
        assert core.clamp_pan(a, rot=rot, pan=(999, 999)) == core.clamp_pan(turned, pan=(999, 999))


# ---------- drawing ----------
def test_lookup_table_agrees_with_the_full_calculation():
    rnd = random.Random(7)
    for _ in range(60000):
        r, g, b = (rnd.uniform(0, 255) for _ in range(3))
        p = core.TABLE[(int(r) >> 2 << 12) | (int(g) >> 2 << 6) | (int(b) >> 2)]
        assert p == 6 or p == core._nearest(r, g, b), (r, g, b)
    assert core.TABLE.count(6) < len(core.TABLE) * 0.1


def test_long_unbroken_text_does_not_freeze():
    start = time.perf_counter()
    for body in ("x" * 800, "x" * 100_000, "W" * 300 + " " + "i" * 400):
        try:
            content.render_card("", body)
        except ValueError:
            pass
    content.render_nametag("a " * 2_000_000)
    assert time.perf_counter() - start < 15                 # was over 90 seconds


def test_outside_text_is_made_harmless():
    assert core.printable("MS01\x1b]0;x\x07\n\u202egpj") == "MS01 ]0;x   gpj"
    assert len(core.printable("x" * 9999)) == 300


# ---------- album memory ----------
def test_album_store_ignores_foreign_files(tmp_path):
    folder = tmp_path / "album"
    store = AlbumStore(str(folder))
    store.set(1, pic(3))
    if os.name == "posix":
        assert folder.stat().st_mode & 0o077 == 0
    bad = Image.frombytes("P", (240, 240), bytes([4]) * 57600)      # a colour the tag does not have
    bad.putpalette([0] * 768)
    bad.save(folder / "position-02.png")
    Image.new("RGB", (240, 240)).save(folder / "position-03.png")
    (folder / "position-04.png").write_bytes(b"%!PS-Adobe-3.0 EPSF-3.0\n")
    assert list(AlbumStore(str(folder)).slots) == [1]
    assert [f for f in os.listdir(folder) if f.endswith(".tmp")] == []


# ---------- Bluetooth ----------
def connected(monkeypatch, device, job, logs=None):
    install(monkeypatch, device)

    async def main():
        tag = core.Tag(log=(logs if logs is not None else []).append)
        try:
            await tag.connect()
            return await job(tag)
        finally:
            await tag.disconnect()
    return asyncio.run(main())


def test_whole_protocol_against_simulated_tag(monkeypatch):
    device = FakeTag()
    photo = core.dither(core.prepare(core.normalize(content.demo_image())))
    items = [(4, photo), (2, pic(5)), (9, pic(1))]
    connected(monkeypatch, device, lambda t: t.slideshow(items, days=3, wipe=True))
    assert {s: d == core.build_payload(dict(items)[s]) for s, d in device.slots.items()} == {2: True, 4: True, 9: True}
    assert device.log == [(3, 5, 0, 0), (3, 2, 4, 1), (3, 2, 9, 1), (3, 1, 2, 3)]


def test_lost_connection_keeps_a_true_record(monkeypatch):
    device, saved = FakeTag(break_after=2), []
    items = [(i, pic(i % 2)) for i in (1, 2, 3, 4)]
    with pytest.raises(RuntimeError):
        connected(monkeypatch, device, lambda t: t.album(items, saved=lambda s, idx: saved.append(s)))
    assert device.received == 2 and set(saved) <= set(device.slots) == {2, 3}


def test_stuck_connection_gives_up(monkeypatch):
    monkeypatch.setattr(core, "WRITE_TIMEOUT", 0.2)
    device = FakeTag(hang_after=0)
    install(monkeypatch, device)

    async def main():
        tag = core.Tag(log=lambda m: None)
        await tag.connect()                                  # (only the clock sync fails)
        assert not tag.connected
        with pytest.raises(RuntimeError):
            await tag.beep()
    asyncio.run(main())


def test_failed_setup_does_not_stay_half_connected(monkeypatch):
    device = FakeTag(characteristics=False)
    with pytest.raises(RuntimeError, match="characteristics"):
        connected(monkeypatch, device, lambda t: t.beep())
    assert not device.client.is_connected


def test_late_disconnect_of_an_old_connection_is_ignored(monkeypatch):
    async def job(tag):
        tag._lost(object())
        assert tag.connected
    connected(monkeypatch, FakeTag(), job)


def test_device_name_cannot_control_the_terminal(monkeypatch):
    logs = []

    async def job(tag):
        pass
    connected(monkeypatch, FakeTag(name="MS01\x1b[2J\x07"), job, logs)
    assert logs and all(line.isprintable() for line in logs)


def test_deleting_an_empty_position(monkeypatch):
    connected(monkeypatch, FakeTag(reject_delete=True), lambda t: t.delete(3, missing_ok=True))
    with pytest.raises(core.Rejected):
        connected(monkeypatch, FakeTag(reject_delete=True), lambda t: t.delete(3))


def test_countdown_date_must_fit_the_tags_clock():
    with pytest.raises(ValueError, match="too far"):
        asyncio.run(core.Tag(log=lambda m: None).countdown(pic(1), date(9999, 12, 31)))


# ---------- command line ----------
def test_cli_checks_the_number_of_pictures_first(capsys):
    with pytest.raises(SystemExit):
        cli.main(["missing.jpg"] * 13)
    with pytest.raises(SystemExit):
        cli.main(["a.jpg", "b.jpg", "--slot", "12"])
    with pytest.raises(SystemExit):
        cli.main(["a.jpg", "b.jpg", "--calendar"])
