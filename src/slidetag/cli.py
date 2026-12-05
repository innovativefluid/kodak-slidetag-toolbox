"""slidetag command: no arguments opens the window."""
import argparse
import asyncio
import sys
from datetime import date

from . import __version__
from .content import COLOURS, render_nametag, render_qr
from .core import Tag, dither, load, preview


def pictures(a):
    edits = dict(zoom=a.zoom, brightness=a.brightness, contrast=a.contrast, saturation=a.saturation)
    out = [load(p, a.fit, a.rotate, a.dither, **edits) for p in a.photos]
    if a.qr:
        out.append(dither(render_qr(a.qr, a.caption), "none"))
    if a.nametag:
        out.append(dither(render_nametag(a.nametag, a.top, a.line, a.colour), "none"))
    return out


async def send(a, images):
    def progress(done, total):
        print(f"\r  page {done}/{total}", end="\n" if done == total else "", flush=True)

    tag = Tag(address=a.address, progress=progress)
    await tag.connect()
    try:
        if a.beep:
            await tag.beep()
        if a.clear:
            await tag.clear()
        if images and a.countdown:
            await tag.countdown(images[0], a.countdown, a.style)
        elif images and a.calendar:
            await tag.calendar(images[0], a.style)
        elif len(images) == 1 and not a.slot:
            await tag.show(images[0])
        elif images:
            first = a.slot or 1
            if first + len(images) - 1 > 12:
                raise RuntimeError("The tag has 12 positions")
            await tag.album([(first + i, im) for i, im in enumerate(images)], a.wipe)
        print("Done")
    finally:
        await tag.disconnect()


def self_test(window=True):
    """Check this installation without a tag: protocol, pictures, Bluetooth backend, window. -> exit code"""
    from . import core
    from .content import demo_image

    assert core.order(0x1A, b"\x01\x00").hex() == "58544501091b1a0100"
    assert core.erase_order(4096, 3).hex() == "5854450114140100001000000000000000000003"
    idx = dither(core.prepare(core.normalize(demo_image())), "fs")
    assert len(idx) == 57600 and set(idx) <= {0, 1, 2, 3, 5, 6}
    payload = core.build_payload(idx)
    assert payload[:4] == b"XTEK" and len(core.page_packets(payload)) <= core.MAX_PAGES
    assert set(dither(render_qr("https://example.org", "Scan me"), "none")) == {0, 1}
    assert len(set(dither(render_nametag("Sam Rivera", line="Team"), "none"))) >= 3
    from bleak.backends.client import get_platform_client_backend_type
    from bleak.backends.scanner import get_platform_scanner_backend_type
    get_platform_client_backend_type()
    get_platform_scanner_backend_type()
    if window:
        from .gui import gui
        if gui(self_test=True):
            return 1
    print("self-test ok")
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="slidetag", description="Send photos, QR codes and name tags to a KODAK SlideTag over Bluetooth.")
    p.add_argument("--version", action="version", version=f"slidetag {__version__}")
    p.add_argument("photos", nargs="*", help="one photo to show now, or several to save as an album")
    g = p.add_argument_group("made by the app")
    g.add_argument("--qr", metavar="TEXT", help="show a QR code for a link or text")
    g.add_argument("--caption", default="", help="caption under the QR code")
    g.add_argument("--nametag", metavar="NAME", help="show a name tag")
    g.add_argument("--top", default="HELLO, MY NAME IS", help="name tag top line")
    g.add_argument("--line", default="", help="name tag bottom line")
    g.add_argument("--colour", choices=list(COLOURS), default="red", help="name tag colour")
    g = p.add_argument_group("how to send")
    g.add_argument("--slot", type=int, choices=range(1, 13), metavar="1-12", help="save starting at this album position")
    g.add_argument("--wipe", action="store_true", help="delete what is saved on the tag before an album upload")
    g.add_argument("--countdown", type=date.fromisoformat, metavar="YYYY-MM-DD", help="count down to this day over the picture")
    g.add_argument("--calendar", action="store_true", help="show today's date over the picture")
    g.add_argument("--style", type=int, choices=range(1, 7), default=1, metavar="1-6", help="countdown / calendar style")
    g = p.add_argument_group("photo editing")
    g.add_argument("--fit", choices=["cover", "contain"], default="cover", help="crop to fill (default) or white bars")
    g.add_argument("--dither", choices=["fs", "atk", "none"], default="fs", help="natural (default), high contrast, flat")
    g.add_argument("--rotate", type=int, choices=[0, 90, 180, 270], default=0)
    g.add_argument("--zoom", type=float, default=1.0, metavar="1-4", help="crop in towards the centre")
    for name in ("brightness", "contrast", "saturation"):
        g.add_argument(f"--{name}", type=int, default=0, metavar="-100..100")
    g = p.add_argument_group("tag")
    g.add_argument("--address", help="Bluetooth address of the tag (default: first MS01… found)")
    g.add_argument("--beep", action="store_true", help="make the tag beep")
    g.add_argument("--clear", action="store_true", help="blank the screen")
    g.add_argument("--preview", metavar="OUT.png", help="only write what the first picture will look like, send nothing")
    g.add_argument("--self-test", action="store_true", help="check the installation without a tag")
    g.add_argument("--no-window", action="store_true", help=argparse.SUPPRESS)
    a = p.parse_args(argv)
    if a.self_test:
        try:
            return self_test(window=not a.no_window)
        except Exception as e:
            print(f"self-test failed: {e!r}", file=sys.stderr)
            return 1
    has_picture = bool(a.photos or a.qr or a.nametag)
    if (a.preview or a.countdown or a.calendar) and not has_picture:
        p.error("--preview, --countdown and --calendar need a photo, --qr or --nametag")
    if not (has_picture or a.beep or a.clear):
        from .gui import gui
        return gui(a.address)
    try:
        images = pictures(a)
        if a.preview:
            preview(images[0]).save(a.preview)
        else:
            asyncio.run(send(a, images))
    except KeyboardInterrupt:
        return 1
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
