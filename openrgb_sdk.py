"""Minimal OpenRGB SDK client (standard library only).

Talks protocol version 4 to an OpenRGB SDK server (default 127.0.0.1:6742):
controller discovery including LED matrix zones, switching to Custom mode and
per-LED color updates. No third-party packages so the app runs on Windows and
Linux unchanged.
"""
from __future__ import annotations

import socket
import struct
from dataclasses import dataclass

MAGIC = b"ORGB"
PROTOCOL_VERSION = 4

PKT_REQUEST_CONTROLLER_COUNT = 0
PKT_REQUEST_CONTROLLER_DATA = 1
PKT_REQUEST_PROTOCOL_VERSION = 40
PKT_SET_CLIENT_NAME = 50
PKT_UPDATELEDS = 1050
PKT_SETCUSTOMMODE = 1100

CHANNEL_ORDERS = ("RGB", "GRB", "BRG", "GBR", "RBG", "BGR")

# Layout of the EVision 320F:5000 board (126 LEDs, 23x6, None = gap). Used as a
# preview/decoding fallback while no keyboard is connected, and by the fake SDK
# server; live layouts always come from the controller's own matrix map.
KNOWN_EVISION_MATRIX = [
    [0, None, 1, 2, 3, 4, None, 5, 6, 7, 8, None, 9, 10, 11, 12, 14, 15, 16, None, None, None, None],
    [21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, None, 32, 33, 34, None, 35, 36, 37, 38, 39, 40, 41],
    [42, None, 43, 44, 45, 46, None, 47, 48, 49, 50, 51, 52, 53, 54, 55, 56, 57, 58, 59, 60, 61, 62],
    [63, None, 64, 65, 66, 67, None, 68, 69, 70, 71, 72, 73, 74, 76, None, None, None, None, 80, 81, 82, None],
    [84, None, 86, 87, 88, 89, None, 90, None, 91, 92, 93, 94, 95, 97, None, None, 99, None, 101, 102, 103, 104],
    [105, 106, 107, None, None, None, None, 108, None, None, None, None, 109, 110, 111, 113, 119, 120, 121, 123, None, 124, None],
]


class SdkError(RuntimeError):
    pass


class _Reader:
    """Sequential little-endian reader over a controller-data blob."""

    def __init__(self, blob: bytes):
        self.blob = blob
        self.pos = 0

    def take(self, n: int) -> bytes:
        if self.pos + n > len(self.blob):
            raise SdkError("truncated controller data from SDK server")
        chunk = self.blob[self.pos:self.pos + n]
        self.pos += n
        return chunk

    def _unpack(self, fmt: str):
        return struct.unpack(fmt, self.take(struct.calcsize(fmt)))[0]

    def u16(self) -> int:
        return self._unpack("<H")

    def u32(self) -> int:
        return self._unpack("<I")

    def i32(self) -> int:
        return self._unpack("<i")

    def string(self) -> str:
        return self.take(self.u16()).decode("utf-8", "replace").rstrip("\0")


@dataclass
class Controller:
    index: int
    name: str
    leds: int
    matrix: list[list[int | None]] | None = None
    zone_name: str = ""

    @property
    def cols(self) -> int:
        return len(self.matrix[0]) if self.matrix else 0

    @property
    def rows(self) -> int:
        return len(self.matrix) if self.matrix else 0

    def led_bits(self) -> list[int]:
        """Frame-mask bit position per LED index (row*cols + col), -1 if unmapped."""
        bits = [-1] * self.leds
        if self.matrix:
            cols = self.cols
            for r, row in enumerate(self.matrix):
                for c, idx in enumerate(row):
                    if idx is not None and 0 <= idx < self.leds:
                        bits[idx] = r * cols + c
        return bits


def _parse_mode(r: _Reader) -> None:
    r.string()                 # mode name
    r.i32()                    # value
    r.u32()                    # flags
    for _ in range(6):         # speed/resize/brightness/color min+max
        r.u32()
    for _ in range(4):         # speed, brightness, direction, color mode
        r.u32()
    r.take(4 * r.u16())        # mode-specific colors


def _parse_controller(blob: bytes, index: int) -> Controller:
    r = _Reader(blob)
    r.u32()                    # embedded data size
    r.i32()                    # device type
    name = r.string()
    r.string()                 # vendor
    r.string()                 # description
    r.string()                 # version
    r.string()                 # serial
    r.string()                 # location
    num_modes = r.u16()
    r.i32()                    # active mode
    for _ in range(num_modes):
        _parse_mode(r)
    matrix = None
    zone_name = ""
    for _ in range(r.u16()):
        zname = r.string()
        r.i32()                # zone type
        r.u32()                # leds min
        r.u32()                # leds max
        r.u32()                # zone led count
        matrix_size = r.u16()
        zone_matrix = None
        if matrix_size:
            height, width = r.u32(), r.u32()
            zone_matrix = []
            for _row in range(height):
                zone_matrix.append([None if (v := r.u32()) == 0xFFFFFFFF else v for _col in range(width)])
        for _ in range(r.u16()):  # segments (protocol v4)
            r.string()
            r.i32()
            r.u32()
            r.u32()
        if matrix is None and zone_matrix is not None:
            matrix, zone_name = zone_matrix, zname
    leds = r.u16()
    for _ in range(leds):      # LED list
        r.string()
        r.u32()
    return Controller(index, name, leds, matrix, zone_name)


def permute_color(rgb: tuple[int, int, int], order: str) -> tuple[int, int, int]:
    """Map a visual (r, g, b) to the channel tuple the controller expects.

    `order` names which visual channel each transmitted byte controls: the
    board's LEDs are wired GRB, so pure red must be transmitted as (0, 255, 0).
    """
    channels = {"R": rgb[0], "G": rgb[1], "B": rgb[2]}
    a, b, c = order.upper()
    return channels[a], channels[b], channels[c]


def frame_colors(controller: Controller, mask: int, fg, bg) -> list[tuple[int, int, int]]:
    """One color per LED for a frame mask (bit row*cols+col set = foreground)."""
    return [fg if (bit >= 0 and (mask >> bit) & 1) else bg for bit in controller.led_bits()]


class OpenRGB:
    """Synchronous SDK connection: request/reply plus fire-and-forget updates."""

    def __init__(self, host: str = "127.0.0.1", port: int = 6742,
                 name: str = "mitra-bad-apple", timeout: float = 3.0):
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.sock.settimeout(timeout)
        self.protocol = PROTOCOL_VERSION
        self._handshake(name)

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass

    # -- low level -----------------------------------------------------------
    def _send(self, device: int, packet: int, data: bytes = b"") -> None:
        self.sock.sendall(MAGIC + struct.pack("<III", device, packet, len(data)) + data)

    def _recv_exact(self, n: int) -> bytes:
        buf = bytearray()
        while len(buf) < n:
            chunk = self.sock.recv(n - len(buf))
            if not chunk:
                raise SdkError("SDK server closed the connection")
            buf += chunk
        return bytes(buf)

    def _recv(self) -> tuple[int, int, bytes]:
        header = self._recv_exact(16)
        if header[:4] != MAGIC:
            raise SdkError("bad packet magic from SDK server")
        device, packet, size = struct.unpack("<III", header[4:])
        return device, packet, self._recv_exact(size) if size else b""

    def _reply(self, want_packet: int, want_device: int | None = None) -> bytes:
        # Unsolicited device-list broadcasts may arrive between request and reply.
        for _ in range(16):
            device, packet, data = self._recv()
            if packet == want_packet and (want_device is None or device == want_device):
                return data
        raise SdkError("SDK server did not answer the request")

    def _handshake(self, name: str) -> None:
        self._send(0, PKT_REQUEST_PROTOCOL_VERSION, struct.pack("<I", PROTOCOL_VERSION))
        data = self._reply(PKT_REQUEST_PROTOCOL_VERSION)
        server = struct.unpack("<I", data[:4])[0] if len(data) >= 4 else 0
        if not server:
            raise SdkError("SDK server reported protocol version 0")
        self.protocol = min(PROTOCOL_VERSION, server)
        self._send(0, PKT_SET_CLIENT_NAME, name.encode("utf-8") + b"\0")

    # -- commands ------------------------------------------------------------
    def controllers(self) -> list[Controller]:
        self._send(0, PKT_REQUEST_CONTROLLER_COUNT)
        count = struct.unpack("<I", self._reply(PKT_REQUEST_CONTROLLER_COUNT)[:4])[0]
        found = []
        for index in range(count):
            self._send(index, PKT_REQUEST_CONTROLLER_DATA, struct.pack("<I", self.protocol))
            found.append(_parse_controller(self._reply(PKT_REQUEST_CONTROLLER_DATA, index), index))
        return found

    def set_custom_mode(self, controller: Controller) -> None:
        self._send(controller.index, PKT_SETCUSTOMMODE)

    def update_leds(self, controller: Controller, colors) -> None:
        """Send one color per LED ((r, g, b) tuples, already channel-ordered)."""
        n = len(colors)
        if n != controller.leds:
            raise ValueError(f"expected {controller.leds} colors, got {n}")
        payload = bytearray(struct.pack("<IH", 6 + 4 * n, n))
        for r, g, b in colors:
            payload += bytes((r & 0xFF, g & 0xFF, b & 0xFF, 0))
        self._send(controller.index, PKT_UPDATELEDS, bytes(payload))
