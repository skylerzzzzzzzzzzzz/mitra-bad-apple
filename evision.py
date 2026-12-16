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

The LED geometry is 21 columns x 6 rows = 126 LEDs; custom (flash) color order
is row * 21 + col. The live order is the keyboard's key table: 128 entries,
entry index == live slot. 105 entries map to cells through the key table's key
codes and LAYOUT; one unlabelled visible LED (the ABNT2 "?" key) comes from
DEFAULT_CALIBRATION, the rest of the unknown slots light nothing on this board.
"""
from __future__ import annotations

import time

VID_PIDS = (
    (0x320F, (0x5000, 0x502A, 0x505B, 0x5064, 0x5078, 0x5084)),
    (0x0C45, (0x5004, 0x5104, 0x5204, 0x652F, 0x7672, 0x7698, 0x8520)),
)
VENDOR_USAGE_PAGE = 0xFF1C

COLS, ROWS = 21, 6
LED_COUNT = COLS * ROWS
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

# Key code at each cell of the 21x6 LED grid (row-major, custom color order).
# Missing cells (None) are LEDs whose keys are not named by the published maps;
# tools/calibrate.py resolves them on a real keyboard.
LAYOUT = [
    ["Escape", "F1", "F2", "F3", "F4", "F5", "F6", "F7", "F8", "F9", "F10", "F11", "F12", None,
     "PrintScreen", "ScrollLock", "Pause", None, None, None, None],
    ["Backquote", "Digit1", "Digit2", "Digit3", "Digit4", "Digit5", "Digit6", "Digit7", "Digit8",
     "Digit9", "Digit0", "Minus", "Equal", "Backspace", "Insert", "Home", "PageUp", "NumLock",
     "NumpadDivide", "NumpadMultiply", "NumpadSubtract"],
    ["Tab", "KeyQ", "KeyW", "KeyE", "KeyR", "KeyT", "KeyY", "KeyU", "KeyI", "KeyO", "KeyP",
     "BracketLeft", "BracketRight", None, "Delete", "End", "PageDown", "Numpad7", "Numpad8",
     "Numpad9", "NumpadAdd"],
    ["CapsLock", "KeyA", "KeyS", "KeyD", "KeyF", "KeyG", "KeyH", "KeyJ", "KeyK", "KeyL", "Semicolon",
     "Quote", "Backslash", "Enter", None, None, None, "Numpad4", "Numpad5", "Numpad6", None],
    ["ShiftLeft", "IntlBackslash", "KeyZ", "KeyX", "KeyC", "KeyV", "KeyB", "KeyN", "KeyM", "Comma",
     "Period", "Slash", None, "ShiftRight", None, "ArrowUp", None, "Numpad1", "Numpad2", "Numpad3",
     "NumpadEnter"],
    ["ControlLeft", "MetaLeft", "AltLeft", "Space", "AltRight", "Fn", "ContextMenu", None,
     "ControlRight", None, None, None, None, None, "ArrowLeft", "ArrowDown", "ArrowRight", None,
     "Numpad0", "NumpadDecimal", None],
]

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

LAYOUT_CELLS = {code: r * COLS + c for r, row in enumerate(LAYOUT) for c, code in enumerate(row) if code}

# ABNT2 Mitra (320f:5000): of the 21 cells without a named key, only one has a
# visible LED -- the "?" key (live slot 100, "Intl1" entry) at row 4, col 12,
# between "/" and right Shift. The other 20 unknown slots light nothing.
DEFAULT_CALIBRATION = {"100": 96}


class EvisionError(RuntimeError):
    pass


def permute_color(rgb, order):
    """Map a visual (r, g, b) to the channel tuple the keyboard expects.

    The board's LEDs are wired GRB, so pure red must go out as (0, 255, 0).
    """
    channels = {"R": rgb[0], "G": rgb[1], "B": rgb[2]}
    a, b, c = order.upper()
    return channels[a], channels[b], channels[c]


def frame_mask(rows):
    """Turn rows of '#'/'.' strings into a frame mask (bit r * COLS + c)."""
    mask = 0
    for r in range(min(len(rows), ROWS)):
        for c in range(min(len(rows[r]), COLS)):
            if rows[r][c] == "#":
                mask |= 1 << (r * COLS + c)
    return mask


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


def build_mapping(codes, calibration=None):
    """Map every cell of the 21x6 grid to its live slot.

    Returns (live_of_cell, guessed, free_cells): live_of_cell[cell] is the live
    slot index (-1 if the keyboard has fewer LEDs than cells), guessed lists the
    slots placed only by order (not by key code or calibration), free_cells are
    the cells without a named key (valid targets for calibration).
    calibration maps live slot -> cell (as saved by tools/calibrate.py).
    """
    calibration = {**DEFAULT_CALIBRATION, **(calibration or {})}
    live_of_cell = [-1] * LED_COUNT
    unresolved: list[int] = []
    for slot, code in enumerate(codes):
        if code is None:
            continue
        cell = LAYOUT_CELLS.get(code)
        if cell is not None and live_of_cell[cell] < 0:
            live_of_cell[cell] = slot
        else:
            unresolved.append(slot)
    free_cells = [c for c in range(LED_COUNT) if c not in LAYOUT_CELLS.values()]

    calibrated = {}
    for str_slot, cell in calibration.items():
        slot, cell = int(str_slot), int(cell)
        if (0 <= slot < LIVE_SLOTS and cell in free_cells and live_of_cell[cell] < 0
                and slot in unresolved):
            live_of_cell[cell] = slot
            calibrated[slot] = cell
            unresolved.remove(slot)

    guessed: list[int] = []
    odd_cells = [c for c in free_cells if c not in calibrated.values()]
    for slot, cell in zip(unresolved, odd_cells):
        live_of_cell[cell] = slot
        guessed.append(slot)
    return live_of_cell, guessed, free_cells


def build_live_buffer(mask: int, fg, bg, live_of_cell) -> bytearray:
    """Live-color buffer (128 entries x 3 bytes) for a frame mask and two colors."""
    buf = bytearray(bytes(bg) * LIVE_SLOTS)
    fg_bytes = bytes(fg)
    for cell, slot in enumerate(live_of_cell):
        if slot >= 0 and (mask >> cell) & 1:
            buf[slot * 3:slot * 3 + 3] = fg_bytes
    return buf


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
