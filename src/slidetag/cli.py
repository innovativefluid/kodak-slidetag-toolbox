"""slidetag command: no arguments opens the window."""
import argparse
import asyncio
import sys
from datetime import date

from . import __version__
from .album import AlbumStore, TagMemory
from .content import (COLOURS, FRAME_COLOURS, FRAMES, TEXT_POSITIONS, TEXT_STYLES, photo_picture, render_card,
                      render_nametag, render_qr)
from .core import SLOTS, OtherTag, Tag, dither, open_image, preview, printable


def pictures(a):
    edits = dict(zoom=a.zoom, brightness=a.brightness, contrast=a.contrast, saturation=a.saturation)
    look = dict(frame=a.frame, colour=a.frame_colour, text=a.text, position=a.text_position, style=a.text_style)
    out = [photo_picture(open_image(p), a.fit, a.rotate, a.dither, **look, **edits) for p in a.photos]
    if a.qr:
        out.append(dither(render_qr(a.qr, a.caption), "none"))
    if a.nametag:
        out.append(dither(render_nametag(a.nametag, a.top, a.line, a.colour), "none"))
    if a.card is not None or a.body:
        out.append(dither(render_card(a.card or "", (a.body or "").replace("\\n", "\n"), a.colour), "none"))
    return out


def slot_list(text):
    """'1,3,5-7' -> [1, 3, 5, 6, 7]"""
    out = set()
    for part in text.replace(" ", "").split(","):
        if not part:
            continue
        lo, _, hi = part.partition("-")
        lo, hi = int(lo), int(hi or lo)
        if lo > hi or lo not in SLOTS or hi not in SLOTS:
            raise argparse.ArgumentTypeError("positions run from 1 to 12, e.g. 1,3,5-7")
        out.update(range(lo, hi + 1))
    if not out:
        raise argparse.ArgumentTypeError("give positions like 1,3,5-7")
    return sorted(out)


async def send(a, images):
    def progress(done, total):
        print(f"\r  page {done}/{total}", end="\n" if done == total else "", flush=True)

    store, memory = AlbumStore(), TagMemory()
    tag = Tag(log=lambda m: print(printable(m)), address=a.address, progress=progress, known=memory.address)
    try:
        await tag.connect()
    except OtherTag as e:
        raise RuntimeError(f"{e} To use that one from now on, run: slidetag --forget-tag") from None
    try:
        if tag.device:
            if memory.is_new(tag.device):
                store.clear_all()                  # those pictures are on another tag
            memory.connected(tag.device, own=not a.address)
        if a.beep:
            await tag.beep()
        if a.clear:
            await tag.clear()
        if a.delete_all:
            await tag.delete_all()
            store.clear_all()
        for slot in a.delete or []:
            await tag.delete(slot, missing_ok=True)
            store.clear(slot)
        if images and a.countdown:
            await tag.countdown(images[0], a.countdown, a.style)
        elif images and a.calendar:
            await tag.calendar(images[0], a.style)
        elif len(images) == 1 and not a.slot and not a.slideshow:
            await tag.show(images[0])
        elif images:
            items = [((a.slot or 1) + i, im) for i, im in enumerate(images)]
            if a.slideshow:
                await tag.slideshow(items, a.slideshow, a.wipe, saved=store.set, wiped=store.clear_all)
            else:
                await tag.album(items, a.wipe, a.random, saved=store.set, wiped=store.clear_all)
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
    from .content import photo_picture, render_card
    assert set(dither(render_card("To do", "- a\n[x] b", "green"), "none")) == {0, 1, 6}
    framed = photo_picture(core.normalize(demo_image()), frame="polaroid", colour="red", text="Hi", style="outline")
    assert not bytes(framed).translate(None, core.VALID_CODES)
    assert len(set(dither(render_nametag("Sam Rivera", line="Team"), "none"))) >= 3
    from bleak.backends.client import get_platform_client_backend_type
    from bleak.backends.scanner import get_platform_scanner_backend_type
    get_platform_client_backend_type()
    get_platform_scanner_backend_type()
    if window:
        import tkinterdnd2  # noqa: F401  (drag and drop)
        from .gui import gui
        if gui(self_test=True):
            return 1
    print("self-test ok")
    return 0


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):        # a console that cannot show a character must not stop the app
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    p = argparse.ArgumentParser(prog="slidetag", description="Send photos, QR codes and name tags to a KODAK SlideTag over Bluetooth.")
    p.add_argument("--version", action="version", version=f"slidetag {__version__}")
    p.add_argument("photos", nargs="*", help="one photo to show now, or several to save as an album")
    g = p.add_argument_group("made by the app")
    g.add_argument("--qr", metavar="TEXT", help="show a QR code for a link or text")
    g.add_argument("--caption", default="", help="caption under the QR code")
    g.add_argument("--nametag", metavar="NAME", help="show a name tag")
    g.add_argument("--top", default="HELLO, MY NAME IS", help="name tag top line")
    g.add_argument("--line", default="", help="name tag bottom line")
    g.add_argument("--colour", choices=list(COLOURS), default="red", help="name tag / text card colour")
    g.add_argument("--card", metavar="TITLE", help="show a text card with this title (can be empty)")
    g.add_argument("--body", metavar="TEXT", help="text card text; \\n starts a new line, '- ' a bullet, '[ ]' a check box")
    g = p.add_argument_group("how to send")
    g.add_argument("--slot", type=int, choices=range(1, 13), metavar="1-12", help="save starting at this album position")
    g.add_argument("--wipe", action="store_true", help="delete what is saved on the tag before an album upload")
    g.add_argument("--random", action="store_true", help="album: the tag's button picks a random picture")
    g.add_argument("--slideshow", type=int, choices=range(1, 31), metavar="DAYS",
                   help="save as a slideshow that moves on at midnight every DAYS days (1-30)")
    g.add_argument("--delete", type=slot_list, metavar="1,3,5-7", help="delete these album positions on the tag")
    g.add_argument("--delete-all", action="store_true", help="delete every saved picture on the tag")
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
    g.add_argument("--text", default="", help="text on the photo")
    g.add_argument("--text-position", choices=TEXT_POSITIONS, default="bottom")
    g.add_argument("--text-style", choices=TEXT_STYLES, default="dark", help="dark band, light band or outlined letters")
    g.add_argument("--frame", choices=FRAMES, default="none")
    g.add_argument("--frame-colour", choices=list(FRAME_COLOURS), default="white")
    g = p.add_argument_group("tag")
    g.add_argument("--address", help="use the tag with this Bluetooth address, just this once (default: your remembered tag)")
    g.add_argument("--forget-tag", action="store_true", help="forget your tag; the closest one is remembered next time")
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
    has_picture = bool(a.photos or a.qr or a.nametag or a.card is not None or a.body)
    if (a.preview or a.countdown or a.calendar or a.slideshow) and not has_picture:
        p.error("--preview, --countdown, --calendar and --slideshow need a photo, --qr, --nametag or --card")
    count = len(a.photos) + bool(a.qr) + bool(a.nametag) + (a.card is not None or bool(a.body))
    if (a.slot or 1) + count - 1 > 12:
        p.error("the tag has 12 positions, that is more pictures than fit")
    if count > 1 and (a.countdown or a.calendar):
        p.error("--countdown and --calendar take one picture")
    if a.forget_tag:
        TagMemory().forget()
        print("Forgotten. The next connection remembers the closest SlideTag.")
        if not (has_picture or a.beep or a.clear or a.delete or a.delete_all):
            return 0
    if not (has_picture or a.beep or a.clear or a.delete or a.delete_all):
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
        print(f"Error: {printable(e)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
