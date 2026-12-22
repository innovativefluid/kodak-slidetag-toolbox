"""Remembering the user's own tag."""
import asyncio
from types import SimpleNamespace

import pytest
from fake_ble import FakeTag, install

from slidetag import album, cli, content, core
from slidetag.album import AlbumStore, TagMemory

MINE, OTHER = ("AA:00:00:00:00:01", "MS01-MINE"), ("AA:00:00:00:00:02", "MS01-OTHER")


def connect(monkeypatch, nearby, known=None):
    device = FakeTag()
    install(monkeypatch, device, nearby)

    async def main():
        tag = core.Tag(log=lambda m: None, known=known)
        await tag.connect()
        await tag.disconnect()
        return tag.device
    return asyncio.run(main())


def test_closest_tag_is_used_the_first_time(monkeypatch):
    assert connect(monkeypatch, [(*OTHER, -80), (*MINE, -40)]) == MINE


def test_known_tag_wins_over_a_closer_one(monkeypatch):
    assert connect(monkeypatch, [(*OTHER, -30), (*MINE, -90)], known=MINE[0].lower()) == MINE


def test_never_switches_silently(monkeypatch):
    with pytest.raises(core.OtherTag) as e:
        connect(monkeypatch, [(*OTHER, -30)], known=MINE[0])
    assert (e.value.address, e.value.name) == OTHER


def test_unrelated_devices_are_ignored(monkeypatch):
    with pytest.raises(RuntimeError, match="No SlideTag"):
        connect(monkeypatch, [("AA:00:00:00:00:09", "Headphones", -20)])


def test_changing_addresses_are_not_remembered():
    def device(address, kind):
        return SimpleNamespace(address=address, details={"props": {"AddressType": kind}})
    assert core._changes_address(device("5A:00:00:00:00:01", "random"))
    assert not core._changes_address(device("DA:00:00:00:00:01", "random"))
    assert not core._changes_address(device("5A:00:00:00:00:01", "public"))
    assert not core._changes_address(SimpleNamespace(address="5A:00", details=None))


def test_memory_file(tmp_path):
    m = TagMemory(str(tmp_path))
    assert not m.address and not m.is_new(MINE)
    m.connected(MINE)
    again = TagMemory(str(tmp_path))
    assert (again.address, again.name) == MINE and again.is_new(OTHER) and not again.is_new(MINE)
    again.connected(OTHER, own=False)                        # --address: just this once
    assert TagMemory(str(tmp_path)).address == MINE[0] and TagMemory(str(tmp_path)).album == OTHER[0]
    again.forget()
    assert not TagMemory(str(tmp_path)).address and TagMemory(str(tmp_path)).album == OTHER[0]
    for junk in (b"", b"[]", b"{", b'{"address": 5, "album": "", "name": ""}', b'{"address": "x; rm", "album": "", "name": "a"}'):
        (tmp_path / "tag.json").write_bytes(junk)
        assert not TagMemory(str(tmp_path)).address


def test_command_line_keeps_to_your_tag(monkeypatch, tmp_path, capsys):
    folder = str(tmp_path / "album")
    monkeypatch.setattr(album, "default_dir", lambda: folder)
    photo = tmp_path / "p.png"
    content.demo_image().save(photo)
    device = FakeTag()
    install(monkeypatch, device, [(*MINE, -50)])
    assert cli.main([str(photo), "--slot", "3"]) == 0
    assert TagMemory().address == MINE[0] and AlbumStore().get(3) is not None
    install(monkeypatch, device, [(*OTHER, -50)])
    assert cli.main(["--beep"]) == 1 and "--forget-tag" in capsys.readouterr().err
    assert AlbumStore().get(3) is not None
    assert cli.main(["--forget-tag"]) == 0
    assert cli.main(["--beep"]) == 0
    assert device.address == OTHER[0] == TagMemory().address and AlbumStore().slots == {}
