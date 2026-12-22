"""A simulated SlideTag behind bleak's interface. It speaks the real protocol: checks frames, collects pages, replies."""
import asyncio
from types import SimpleNamespace

from slidetag import core


class FakeTag:
    """The device. break_after / hang_after: lose the link, or stop answering writes, after that many pictures."""

    def __init__(self, name="MS01-TEST", break_after=None, hang_after=None, characteristics=True, reject_delete=False):
        self.name, self.break_after, self.hang_after = name, break_after, hang_after
        self.characteristics, self.reject_delete = characteristics, reject_delete
        self.slots, self.log, self.pages, self.received, self.client = {}, [], [], 0, None

    def reply(self, op, status=0xFF):
        self.client.notify(None, bytearray(core.order(op, bytes([status]))))

    def frame(self, f):
        if f[3] == 2:                                                # a page
            assert int.from_bytes(f[4:6], "big") == len(f) and sum(f[7:]) & 255 == f[6]
            self.pages.append(f[9:])
            return
        op, p = f[6], f[7:]
        assert f[4] == len(f) and sum(f[6:]) & 255 == f[5]
        if op == 0x01:
            self.pages, self.size, self.slot = [], int.from_bytes(p[:4], "big"), p[12]
        elif op == 0x1B:
            mode, action, index = p[0], p[1], p[2]
            self.log.append((mode, action, index, p[3]))
            if action == core.DEL_ONE:
                if self.reject_delete:
                    return self.reply(op, 0)
                self.slots.pop(index, None)
            elif action in (core.DEL_ALL, core.DEL_ALL_QUIET):
                self.slots.clear()
            else:
                data = b"".join(self.pages)
                assert len(data) == self.size and data[:4] == b"XTEK"
                self.slots[self.slot] = data
                self.received += 1
                if self.received == self.break_after:
                    self.reply(op)
                    return self.client.drop()
        self.reply(op)


def install(monkeypatch, tag, nearby=None):
    """Make bleak find and connect to this simulated tag. nearby: [(address, name, signal)] in the order they are seen."""
    nearby = nearby or [("AA:BB:CC:DD:EE:FF", tag.name, -50)]
    import bleak

    class Client:
        def __init__(self, device, disconnected_callback=None, timeout=None):
            self.is_connected, self.lost, self.buffer, self.notify = False, disconnected_callback, b"", None
            tag.client, tag.address = self, device.address
            props = [(core.WRITE, ["write-without-response"]), (core.NOTIFY, ["notify"])] if tag.characteristics else []
            chars = [SimpleNamespace(uuid=u, properties=p, max_write_without_response_size=180) for u, p in props]
            service = SimpleNamespace(uuid=core.SVC, characteristics=chars)
            self.services = SimpleNamespace(get_service=lambda uuid: service if uuid == core.SVC else None)

        async def connect(self):
            self.is_connected = True

        def drop(self):
            if self.is_connected:
                self.is_connected = False
                self.lost(self)

        async def disconnect(self):
            self.drop()

        async def start_notify(self, _char, callback):
            self.notify = callback

        async def write_gatt_char(self, _char, data, response=False):
            if tag.hang_after is not None and tag.received >= tag.hang_after:
                await asyncio.sleep(3600)
            assert len(data) <= 180
            self.buffer += bytes(data)
            while len(self.buffer) > 6:
                n = int.from_bytes(self.buffer[4:6], "big") if self.buffer[3] == 2 else self.buffer[4]
                if len(self.buffer) < n:
                    break
                f, self.buffer = self.buffer[:n], self.buffer[n:]
                tag.frame(f)

    class Scanner:
        @staticmethod
        async def find_device_by_filter(match, timeout=None):
            for address, name, signal in nearby:
                device = SimpleNamespace(name=name, address=address)
                if match(device, SimpleNamespace(local_name=name, service_uuids=[], manufacturer_data={}, rssi=signal)):
                    return device

    monkeypatch.setattr(bleak, "BleakClient", Client)
    monkeypatch.setattr(bleak, "BleakScanner", Scanner)
    real_sleep = asyncio.sleep
    monkeypatch.setattr(core, "asyncio", SimpleNamespace(**{**vars(asyncio), "sleep": lambda t: real_sleep(0)}))
