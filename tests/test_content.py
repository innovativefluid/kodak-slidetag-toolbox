"""QR codes, name tags and the command line."""
import pytest

from slidetag import cli, content, core


def codes(img):
    return set(core.dither(img, "none"))


def test_qr_is_pure_black_and_white():
    assert codes(content.render_qr("https://example.org")) == {0, 1}
    assert codes(content.render_qr("https://example.org", "Scan me")) == {0, 1}


def test_qr_refuses_text_that_would_not_scan():
    with pytest.raises(ValueError):
        content.render_qr("x" * 600)
    with pytest.raises(ValueError):
        content.render_qr("x" * 5000)


def test_nametag_uses_the_chosen_colour():
    assert codes(content.render_nametag("Sam Rivera", line="Platform team", colour="blue")) == {0, 1, 5}
    assert codes(content.render_nametag("Mia", colour="yellow")) == {0, 1, 2}
    assert content.render_nametag("x" * 1000, "y" * 1000, "z" * 1000).size == (240, 240)


def test_icon_and_demo_image():
    assert content.app_icon(64).size == (64, 64)
    assert content.demo_image().mode == "RGB"


def test_cli_preview_and_checks(tmp_path, capsys):
    out = tmp_path / "q.png"
    assert cli.main(["--qr", "https://example.org", "--preview", str(out)]) == 0 and out.exists()
    assert cli.main(["--qr", "x" * 5000, "--preview", str(out)]) == 1
    assert cli.main(["--self-test", "--no-window"]) == 0
    with pytest.raises(SystemExit):
        cli.main(["--countdown", "2030-01-01"])          # needs a picture
