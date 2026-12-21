"""Album, slideshow, delete, frames, text on photos, text cards and the album memory."""
import asyncio

import pytest

from slidetag import cli, content, core
from slidetag.album import AlbumStore


class FakeTag(core.Tag):
    """Records what would be sent instead of using Bluetooth."""

    def __init__(self):
        super().__init__(log=lambda m: None)
        self.sent = []

    async def command(self, name, frame, timeout=10):
        self.sent.append(("cmd", frame[6], bytes(frame[7:])))
        return b"\0" * 7 + b"\xff"

    async def transfer(self, idx, slot, mode, action, index=None, target=0, interval=0, retries=2):
        self.sent.append(("pic", slot, mode, action, interval))


def blank():
    return bytearray([1]) * 57600


def run(coro):
    return asyncio.run(coro)


def test_album_order_wipe_and_random():
    tag = FakeTag()
    run(tag.album([(3, blank()), (1, blank()), (2, blank())], wipe=True, random=True))
    assert tag.sent[0] == ("cmd", 0x1C, b"\x01")                          # random order
    assert tag.sent[1][:2] == ("cmd", 0x1B) and tag.sent[1][2][:2] == bytes([core.ALBUM, core.DEL_ALL_QUIET])
    pics = [s for s in tag.sent if s[0] == "pic"]
    assert [p[1] for p in pics] == [2, 3, 1]                               # lowest last, so it is on screen
    assert [p[3] for p in pics] == [core.SAVE, core.SAVE, core.SAVE_SHOW]


def test_slideshow_interval_on_last_picture():
    tag = FakeTag()
    run(tag.slideshow([(1, blank()), (2, blank())], days=7, wipe=False))
    pics = [s for s in tag.sent if s[0] == "pic"]
    assert [(p[1], p[2], p[4]) for p in pics] == [(2, core.SLIDESHOW, 1), (1, core.SLIDESHOW, 7)]
    assert not any(s[0] == "cmd" and s[1] == 0x1B for s in tag.sent)       # nothing deleted


def test_album_checks():
    tag = FakeTag()
    with pytest.raises(ValueError):
        run(tag.album([(1, blank()), (1, blank())]))
    with pytest.raises(ValueError):
        run(tag.album([(13, blank())]))
    with pytest.raises(ValueError):
        run(tag.album([]))


def test_delete_frames(monkeypatch):
    monkeypatch.setattr(core, "fw_time", lambda t: 0)
    frames = []

    async def ok(self, name, frame, timeout=10):
        frames.append(frame)

    monkeypatch.setattr(core.Tag, "expect_ok", ok)
    tag = core.Tag(log=lambda m: None)
    run(tag.delete(5))
    run(tag.delete_all())
    run(tag.delete_all(refresh=False))
    assert [f[7:11] for f in frames] == [bytes([2, 3, 5, 0]), bytes([2, 4, 0, 0]), bytes([2, 5, 0, 0])]
    with pytest.raises(ValueError):
        run(tag.delete(0))


def test_frames_keep_exact_colours():
    img = core.normalize(content.demo_image())
    for frame in content.FRAMES:
        for colour in ("red", "white"):
            idx = content.photo_picture(img, frame=frame, colour=colour, text="Hello", style="outline")
            assert len(idx) == 57600 and set(idx) <= {0, 1, 2, 3, 5, 6}
    border = content.photo_picture(img, frame="border", colour="red")
    assert border[0] == 3 and border[5 * 240 + 120] == 3                    # frame painted, not dithered
    corner = content.photo_picture(img, frame="rounded", colour="blue")
    assert corner[0] == 5 and corner[239 * 240 + 239] == 5
    for style in content.TEXT_STYLES:
        idx = content.decorate(blank(), text="Hello", style=style)
        assert set(idx) <= {0, 1}
    assert content.photo_picture(img, fast=True, frame="circle", text="x").size == (240, 240)


def test_text_band_styles():
    base = blank()
    dark = content.decorate(base, text="Hello", position="bottom", style="dark")
    assert dark[235 * 240 + 2] == 0 and dark[5 * 240 + 2] == 1             # black band at the bottom only
    light = content.decorate(bytearray(57600), text="Hello", position="top", style="light")
    assert light[2 * 240 + 2] == 1
    assert content.decorate(base) is base                                   # nothing to draw


def test_card_items_and_limits():
    items = content._card_items("- a\n* b\n[ ] c\n[x] d\n\ntext\n\n")
    assert [k for k, _ in items] == ["bullet", "bullet", "todo", "done", "gap", "text"]
    card = core.dither(content.render_card("Title", "- one\n[x] two", "green"), "none")
    assert set(card) == {0, 1, 6}
    with pytest.raises(ValueError):
        content.render_card("", "  ")
    with pytest.raises(ValueError):
        content.render_card("", "\n".join("word " * 30 for _ in range(24)))


def test_album_store(tmp_path):
    store = AlbumStore(str(tmp_path))
    pic = bytearray(core.VALID_CODES) * 9600
    store.set(4, pic)
    store.set(12, blank())
    again = AlbumStore(str(tmp_path))
    assert again.get(4) == pic and again.get(12) == blank() and again.get(1) is None
    again.clear(4)
    assert AlbumStore(str(tmp_path)).get(4) is None
    again.clear_all()
    assert AlbumStore(str(tmp_path)).slots == {}
    with pytest.raises(ValueError):
        store.set(13, pic)
    (tmp_path / "position-02.png").write_bytes(b"broken")
    assert AlbumStore(str(tmp_path)).get(2) is None


def test_cli_new_options(tmp_path):
    assert cli.slot_list("1,3,5-7") == [1, 3, 5, 6, 7]
    with pytest.raises(Exception):
        cli.slot_list("0-3")
    out = tmp_path / "c.png"
    assert cli.main(["--card", "To do", "--body", r"- a\n[ ] b", "--preview", str(out)]) == 0 and out.exists()
    photo = tmp_path / "p.png"
    content.demo_image().save(photo)
    assert cli.main([str(photo), "--frame", "polaroid", "--text", "Hi", "--preview", str(out)]) == 0
    with pytest.raises(SystemExit):
        cli.main(["--slideshow", "3"])                                      # needs pictures
