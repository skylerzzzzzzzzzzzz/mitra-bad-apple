"""EVision keyboard driver: direct vendor HID, live (RAM) per-key colors.

No OpenRGB and no flash writes per frame: frames go to the keyboard's RAM with
command 0x12 (the vendor also accepts 0x11 for flash, which is slow and wears
the flash). Only changed 56-byte chunks are sent; the keyboard drops live
colors after a short idle, so the last buffer is re-sent every ~150 ms.

Protocol facts from hex-dump/perihub docs/protocols/evision.md and
iefedev/OpenEVision docs/PROTOCOL.md:
  vendor HID collection (usage page 0xFF1C, VID 0x320F / 0x0C45 ids),
  64-byte reports with report id 4:
  [0]=4 [1..2]=checksum of bytes 3..63 (LE) [3]=cmd [4]=size [5..6]=offset (LE)
  [7]=status [8..]=data (up to 56 bytes)
  commands: 0x01/0x02 begin/end config write, 0x05/0x06 read/write config,
  0x12 live colors (128 entries x 3 bytes, key-table order), 0x13 end live.

The keys sit at their real physical positions: KEY_LAYOUT gives the ABNT2 Mitra
geometry in 1u key units (22.5 x 6); frames are decoded into a 90 x 6 sampling
raster and each LED takes the pixel at its own key centre. The live order is
the keyboard's key table: 128 entries, entry index == live slot; the 106 entries
with a visible key LED are placed by key code (the other entries are
Fn-layer/media/vendor slots and light nothing on this board).
"""
from __future__ import annotations

import time

VID_PIDS = (
    (0x320F, (0x5000, 0x502A, 0x505B, 0x5064, 0x5078, 0x5084)),
    (0x0C45, (0x5004, 0x5104, 0x5204, 0x652F, 0x7672, 0x7698, 0x8520)),
)
VENDOR_USAGE_PAGE = 0xFF1C

UNITS_WIDE = 22.5           # full-size keyboard width in 1u key units
SAMPLE = 0.25               # key units per column of the sampling raster
COLS = int(UNITS_WIDE / SAMPLE)   # 90
ROWS = 6
CELLS = COLS * ROWS
CHANNEL_ORDERS = ("RGB", "GRB", "BRG", "GBR", "RBG", "BGR")
LIVE_SLOTS = 128
LIVE_SIZE = LIVE_SLOTS * 3
KEYTABLE_OFFSET = 0xC0
KEYTABLE_ENTRIES = 128
KEYTABLE_SIZE = KEYTABLE_ENTRIES * 3
MODE_CUSTOM = 0x14
PACKET = 64
REPORT_ID = 4
MAX_PAYLOAD = 56

CMD_BEGIN, CMD_END = 0x01, 0x02
CMD_READ_CONFIG, CMD_WRITE_CONFIG = 0x05, 0x06
CMD_LIVE, CMD_LIVE_END = 0x12, 0x13

# Physical geometry of the ABNT2 Mitra: per key row, (code, x, width) in 1u key
# units (main block 15u, nav cluster 3u, numpad 4u; 106 keys). Codes are
# KeyboardEvent.code names; "Intl1" is the ABNT2 "/ ?" key left of the shorter
# right Shift. NumpadDecimal is the numpad "," key (the extra "." key has no LED
# slot: the NumpadComma entry lights nothing on this board, nor do the media,
# Fn-layer and vendor entries missing from this table).
KEY_LAYOUT = [
    [("Escape", 0, 1), ("F1", 2, 1), ("F2", 3, 1), ("F3", 4, 1), ("F4", 5, 1),
     ("F5", 6.5, 1), ("F6", 7.5, 1), ("F7", 8.5, 1), ("F8", 9.5, 1),
     ("F9", 11, 1), ("F10", 12, 1), ("F11", 13, 1), ("F12", 14, 1),
     ("PrintScreen", 15.25, 1), ("ScrollLock", 16.25, 1), ("Pause", 17.25, 1)],
    [("Backquote", 0, 1), ("Digit1", 1, 1), ("Digit2", 2, 1), ("Digit3", 3, 1),
     ("Digit4", 4, 1), ("Digit5", 5, 1), ("Digit6", 6, 1), ("Digit7", 7, 1),
     ("Digit8", 8, 1), ("Digit9", 9, 1), ("Digit0", 10, 1), ("Minus", 11, 1),
     ("Equal", 12, 1), ("Backspace", 13, 2), ("Insert", 15.25, 1), ("Home", 16.25, 1),
     ("PageUp", 17.25, 1), ("NumLock", 18.5, 1), ("NumpadDivide", 19.5, 1),
     ("NumpadMultiply", 20.5, 1), ("NumpadSubtract", 21.5, 1)],
    [("Tab", 0, 1.5), ("KeyQ", 1.5, 1), ("KeyW", 2.5, 1), ("KeyE", 3.5, 1),
     ("KeyR", 4.5, 1), ("KeyT", 5.5, 1), ("KeyY", 6.5, 1), ("KeyU", 7.5, 1),
     ("KeyI", 8.5, 1), ("KeyO", 9.5, 1), ("KeyP", 10.5, 1), ("BracketLeft", 11.5, 1),
     ("BracketRight", 12.5, 1), ("Enter", 13.5, 1.5), ("Delete", 15.25, 1),
     ("End", 16.25, 1), ("PageDown", 17.25, 1), ("Numpad7", 18.5, 1),
     ("Numpad8", 19.5, 1), ("Numpad9", 20.5, 1), ("NumpadAdd", 21.5, 1)],
    [("CapsLock", 0, 1.75), ("KeyA", 1.75, 1), ("KeyS", 2.75, 1), ("KeyD", 3.75, 1),
     ("KeyF", 4.75, 1), ("KeyG", 5.75, 1), ("KeyH", 6.75, 1), ("KeyJ", 7.75, 1),
     ("KeyK", 8.75, 1), ("KeyL", 9.75, 1), ("Semicolon", 10.75, 1), ("Quote", 11.75, 1),
     ("Backslash", 12.75, 1), ("Numpad4", 18.5, 1), ("Numpad5", 19.5, 1),
     ("Numpad6", 20.5, 1)],
    [("ShiftLeft", 0, 1.25), ("IntlBackslash", 1.25, 1), ("KeyZ", 2.25, 1),
     ("KeyX", 3.25, 1), ("KeyC", 4.25, 1), ("KeyV", 5.25, 1), ("KeyB", 6.25, 1),
     ("KeyN", 7.25, 1), ("KeyM", 8.25, 1), ("Comma", 9.25, 1), ("Period", 10.25, 1),
     ("Slash", 11.25, 1), ("Intl1", 12.25, 1), ("ShiftRight", 13.25, 1.75),
     ("ArrowUp", 16.25, 1), ("Numpad1", 18.5, 1), ("Numpad2", 19.5, 1),
     ("Numpad3", 20.5, 1), ("NumpadEnter", 21.5, 1)],
    [("ControlLeft", 0, 1.25), ("MetaLeft", 1.25, 1.25), ("AltLeft", 2.5, 1.25),
     ("Space", 3.75, 6.25), ("AltRight", 10, 1.25), ("Fn", 11.25, 1.25),
     ("ContextMenu", 12.5, 1.25), ("ControlRight", 13.75, 1.25), ("ArrowLeft", 15.25, 1),
     ("ArrowDown", 16.25, 1), ("ArrowRight", 17.25, 1), ("Numpad0", 18.5, 2),
     ("NumpadDecimal", 20.5, 1)],
]
KEYS = [(name, r, x, w) for r, row in enumerate(KEY_LAYOUT) for name, x, w in row]
KEY_BITS = {name: r * COLS + min(COLS - 1, int((x + w / 2) / SAMPLE + 0.5))
            for name, r, x, w in KEYS}
KEY_GEOM = {name: (r, x, w) for name, r, x, w in KEYS}
LED_COUNT = len(KEYS)

_USAGE = {
    0x28: "Enter", 0x29: "Escape", 0x2A: "Backspace", 0x2B: "Tab", 0x2C: "Space", 0x2D: "Minus",
    0x2E: "Equal", 0x2F: "BracketLeft", 0x30: "BracketRight", 0x31: "IntlHash", 0x32: "Backslash",
    0x33: "Semicolon", 0x34: "Quote", 0x35: "Backquote", 0x36: "Comma", 0x37: "Period", 0x38: "Slash",
    0x39: "CapsLock", 0x46: "PrintScreen", 0x47: "ScrollLock", 0x48: "Pause", 0x49: "Insert",
    0x4A: "Home", 0x4B: "PageUp", 0x4C: "Delete", 0x4D: "End", 0x4E: "PageDown", 0x4F: "ArrowRight",
    0x50: "ArrowLeft", 0x51: "ArrowDown", 0x52: "ArrowUp", 0x53: "NumLock", 0x54: "NumpadDivide",
    0x55: "NumpadMultiply", 0x56: "NumpadSubtract", 0x57: "NumpadAdd", 0x58: "NumpadEnter",
    0x62: "Numpad0", 0x63: "NumpadDecimal", 0x64: "IntlBackslash", 0x65: "ContextMenu",
    0x85: "NumpadComma", 0x87: "Intl1", 0x88: "Intl2", 0x89: "Intl3", 0x8A: "Intl4", 0x8B: "Intl5",
    0x90: "Lang1", 0x91: "Lang2",
}
for _i in range(26):
    _USAGE[0x04 + _i] = f"Key{chr(ord('A') + _i)}"
for _i in range(10):
    _USAGE[0x1E + _i] = f"Digit{(_i + 1) % 10}"
for _i in range(12):
    _USAGE[0x3A + _i] = f"F{_i + 1}"
for _i in range(9):
    _USAGE[0x59 + _i] = f"Numpad{_i + 1}"
_MOD = {0x01: "ControlLeft", 0x02: "ShiftLeft", 0x04: "AltLeft", 0x08: "MetaLeft",
        0x10: "ControlRight", 0x20: "ShiftRight", 0x40: "AltRight", 0x80: "MetaRight"}
_MEDIA = {0xB5: "NextTrack", 0xB6: "PrevTrack", 0xB7: "Stop", 0xCD: "PlayPause", 0xE2: "Mute",
          0xE9: "VolumeUp", 0xEA: "VolumeDown", 0x183: "MediaPlayer", 0x192: "Calculator"}

class EvisionError(RuntimeError):
    pass


def permute_color(rgb, order):
    """Map a visual (r, g, b) to the channel tuple the keyboard expects.

    The board's LEDs are wired GRB, so pure red must go out as (0, 255, 0).
    """
    channels = {"R": rgb[0], "G": rgb[1], "B": rgb[2]}
    a, b, c = order.upper()
    return channels[a], channels[b], channels[c]


def decode_key_table(table: bytes) -> list[str | None]:
    """Key code per key-table entry (None = empty or vendor-specific entry)."""
    codes: list[str | None] = []
    for i in range(KEYTABLE_ENTRIES):
        kind, page, value = table[i * 3:i * 3 + 3]
        if kind == 0x02 and page == 0x02:
            codes.append(_USAGE.get(value) if value else None)
        elif kind == 0x02 and page == 0x01:
            codes.append(_MOD.get(value, f"Mod0x{value:02X}"))
        elif kind == 0x03:
            usage = value << 8 | page
            codes.append(_MEDIA.get(usage, f"Media0x{usage:04X}"))
        elif kind == 0x05:
            codes.append("Fn")
        elif kind in (0x00, 0x02) and page == 0x00:
            codes.append(None)          # empty entry (no LED)
        else:
            codes.append(f"Vendor{kind:02X}{page:02X}{value:02X}")
    return codes


def build_keys(codes) -> list[tuple[int, int, int, float, float, int]]:
    """Visible keys of this keyboard: (slot, row, x, width, raster bit).

    Sorted by row then x. Codes without geometry (media keys, Fn, vendor
    entries, numpad comma) have no visible LED and are left out, as are
    repeated codes after the first occurrence.
    """
    keys = []
    seen = set()
    for slot, code in enumerate(codes):
        if code is None or code in seen:
            continue
        geom = KEY_GEOM.get(code)
        if geom is None:
            continue
        seen.add(code)
        r, x, w = geom
        keys.append((slot, r, x, w, KEY_BITS[code]))
    keys.sort(key=lambda k: (k[1], k[2], k[0]))
    return keys


def build_live_buffer(mask: int, fg, bg, keys) -> bytearray:
    """Live-color buffer (128 entries x 3 bytes) for a frame mask and two colors."""
    buf = bytearray(bytes(bg) * LIVE_SLOTS)
    fg_bytes = bytes(fg)
    for slot, _r, _x, _w, bit in keys:
        if (mask >> bit) & 1:
            buf[slot * 3:slot * 3 + 3] = fg_bytes
    return buf


def idle_mask() -> int:
    """Oval of keys lit in the preview before a video is loaded."""
    mask = 0
    for name, r, x, w in KEYS:
        dx = (x + w / 2 - UNITS_WIDE / 2) / (UNITS_WIDE * 0.40)
        dy = (r + 0.5 - ROWS / 2) / (ROWS * 0.42)
        if dx * dx + dy * dy <= 1:
            mask |= 1 << KEY_BITS[name]
    return mask


def build_packet(cmd: int, offset: int = 0, data: bytes = b"", size: int | None = None) -> bytes:
    """64-byte request report with the 16-bit checksum of bytes 3..63."""
    pkt = bytearray(PACKET)
    pkt[0] = REPORT_ID
    pkt[3] = cmd
    pkt[4] = len(data) if data else (size or 0)
    pkt[5] = offset & 0xFF
    pkt[6] = (offset >> 8) & 0xFF
    pkt[8:8 + len(data)] = data
    checksum = sum(pkt[3:]) & 0xFFFF
    pkt[1], pkt[2] = checksum & 0xFF, checksum >> 8
    return bytes(pkt)


class HidTransport:
    """hidapi report transport: write one 64-byte report, read the matching reply."""

    def __init__(self, path, product: str = "", vid: int = 0, pid: int = 0):
        import hid  # lazy: only needed when a real keyboard is opened

        self.product, self.vid, self.pid = product, vid, pid
        self.dev = hid.device()
        self.dev.open_path(path)
        self.dev.set_nonblocking(0)

    def close(self) -> None:
        try:
            self.dev.close()
        except Exception:  # noqa: BLE001
            pass

    def exchange(self, packet: bytes, cmd: int, offset: int, timeout: float = 0.5) -> bytes:
        while self.dev.read(PACKET, 1):     # drop stale replies
            pass
        self.dev.write(packet)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            reply = self.dev.read(PACKET, 50)
            if not reply:
                continue
            reply = bytes(reply)
            if (len(reply) >= 8 and reply[0] == REPORT_ID and reply[3] == cmd
                    and (reply[5] | (reply[6] << 8)) == offset):
                return reply + bytes(PACKET - len(reply))
        raise TimeoutError(f"keyboard did not answer cmd 0x{cmd:02X} offset 0x{offset:X}")


class EvisionKeyboard:
    """One open EVision keyboard."""

    def __init__(self, io, name: str = "EVision keyboard"):
        self.io = io
        self.name = name
        self._sent: bytearray | None = None
        self.last_live = 0.0

    # -- config / key table --------------------------------------------------
    def query(self, cmd: int, offset: int = 0, data: bytes = b"", size: int | None = None):
        reply = self.io.exchange(build_packet(cmd, offset, data, size), cmd, offset)
        return reply[7], reply[8:8 + reply[4]]

    def read_config(self, offset: int, size: int) -> bytes:
        out = bytearray()
        while size > 0:
            n = min(size, MAX_PAYLOAD)
            status, data = self.query(CMD_READ_CONFIG, offset, size=n)
            if status != 0 or not data:
                raise EvisionError(f"config read refused at 0x{offset:X} (status {status})")
            out += data
            offset += len(data)
            size -= len(data)
        return bytes(out)

    def read_key_table(self) -> bytes:
        return self.read_config(KEYTABLE_OFFSET, KEYTABLE_SIZE)

    def ensure_custom_mode(self) -> None:
        """Switch the lighting mode to Custom once (only writes when needed)."""
        header = bytearray(self.read_config(0, 8))
        if header[0] == MODE_CUSTOM:
            return
        header[0] = MODE_CUSTOM
        self.query(CMD_BEGIN)
        try:
            status, _ = self.query(CMD_WRITE_CONFIG, 0, bytes(header))
        finally:
            self.query(CMD_END)
        if status != 0:
            raise EvisionError(f"could not switch to Custom mode (status {status})")

    # -- live colors ---------------------------------------------------------
    def set_live(self, buf: bytes | bytearray, force: bool = False) -> int:
        """Send the changed 56-byte chunks of a live-color buffer; returns chunks sent."""
        sent = 0
        prev = None if force else self._sent
        for off in range(0, LIVE_SIZE, MAX_PAYLOAD):
            chunk = bytes(buf[off:off + MAX_PAYLOAD])
            if prev is not None and bytes(prev[off:off + MAX_PAYLOAD]) == chunk:
                continue
            status, _ = self.query(CMD_LIVE, off, chunk)
            if status != 0:
                raise EvisionError(f"live write refused at 0x{off:X} (status {status})")
            sent += 1
        self._sent = bytearray(buf)
        self.last_live = time.monotonic()
        return sent

    def keepalive(self) -> None:
        """Re-send the last buffer (the keyboard drops live colors when idle)."""
        if self._sent is not None:
            self.set_live(self._sent, force=True)

    def end_live(self) -> None:
        try:
            self.query(CMD_LIVE_END)
        except Exception:  # noqa: BLE001
            pass
        self._sent = None
        self.last_live = 0.0

    def close(self) -> None:
        self.io.close()


def open_keyboard() -> EvisionKeyboard:
    """Find and open the first EVision keyboard's vendor HID collection."""
    try:
        import hid
    except ImportError as exc:
        raise EvisionError("hidapi is not installed (pip install hidapi)") from exc
    for vid, pids in VID_PIDS:
        for pid in pids:
            try:
                infos = hid.enumerate(vid, pid)
            except OSError:
                continue
            for info in infos:
                if info.get("usage_page") != VENDOR_USAGE_PAGE:
                    continue
                product = info.get("product_string") or "EVision keyboard"
                io = HidTransport(info["path"], product, vid, pid)
                return EvisionKeyboard(io, f"{product} {vid:04X}:{pid:04X}")
    raise EvisionError("no EVision keyboard found (vendor HID interface 0xFF1C)")
