#!/usr/bin/env python3
"""Fake OpenRGB SDK server: one synthetic EVision controller, no hardware.

Serves the EVision 320F:5000 shape (126 LEDs, 23x6 matrix map, Custom mode) so
the app and tests can run on machines without the keyboard (e.g. the Linux VM),
and records every SetCustomMode / UpdateLEDs packet to a JSON-lines log.
"""
from __future__ import annotations

import argparse
import json
import socketserver
import struct
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from openrgb_sdk import KNOWN_EVISION_MATRIX, MAGIC, PROTOCOL_VERSION  # noqa: E402

MATRIX = KNOWN_EVISION_MATRIX
LED_COUNT = 126


def _str(text: str) -> bytes:
    raw = text.encode("utf-8") + b"\0"
    return struct.pack("<H", len(raw)) + raw


def _mode(name: str, colors: int = 0) -> bytes:
    # name, value, flags, 10 u32 fields (speed/brightness/color ranges...), color_mode, num_colors
    return _str(name) + struct.pack("<iI", 0, 0) + b"\0" * 40 + struct.pack("<H", colors) + b"\0\0\0\0" * colors


def _zone(name: str, matrix: list[list[int | None]]) -> bytes:
    rows, cols = len(matrix), len(matrix[0])
    out = _str(name) + struct.pack("<iIII", 1, LED_COUNT, LED_COUNT, LED_COUNT)
    out += struct.pack("<HII", rows * cols, rows, cols)
    flat = [0xFFFFFFFF if v is None else v for row in matrix for v in row]
    out += struct.pack(f"<{len(flat)}I", *flat)
    return out + struct.pack("<H", 0)  # no segments


def controller_blob() -> bytes:
    body = struct.pack("<i", 5)
    body += _str("EVision Keyboard 320F:5000")
    body += _str("Evision") + _str("RGB Keyboard") + _str("1.07") + _str("") + _str("")
    body += struct.pack("<Hi", 2, 0) + _mode("Direct", 1) + _mode("Custom")
    body += struct.pack("<H", 1) + _zone("Keyboard", MATRIX)
    body += struct.pack("<H", LED_COUNT)
    body += b"".join(_str(f"Keyboard LED {i}") + struct.pack("<I", i) for i in range(LED_COUNT))
    body += struct.pack("<H", LED_COUNT) + b"\0\0\0\0" * LED_COUNT
    return struct.pack("<I", len(body)) + body


class Handler(socketserver.BaseRequestHandler):
    def handle(self):
        sock = self.request
        while True:
            header = _recv_exact(sock, 16)
            if header is None or header[:4] != MAGIC:
                return
            device, packet, size = struct.unpack("<III", header[4:])
            data = _recv_exact(sock, size) if size else b""
            if data is None:
                return
            server = self.server
            assert isinstance(server, FakeSdkServer)
            server.handle_packet(sock, device, packet, data)


def _recv_exact(sock, n: int) -> bytes | None:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            return None
        buf += chunk
    return bytes(buf)


class FakeSdkServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, server_address=("127.0.0.1", 6742), log_path: str | Path | None = None):
        super().__init__(server_address, Handler)
        self.log_path = Path(log_path) if log_path else None
        self.blob = controller_blob()
        self._lock = threading.Lock()

    def record(self, entry: dict) -> None:
        if not self.log_path:
            return
        with self._lock, self.log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry) + "\n")

    @staticmethod
    def _send(sock, device: int, packet: int, data: bytes = b"") -> None:
        sock.sendall(MAGIC + struct.pack("<III", device, packet, len(data)) + data)

    def handle_packet(self, sock, device: int, packet: int, data: bytes) -> None:
        if packet == 0:      # controller count
            self._send(sock, 0, 0, struct.pack("<I", 1))
        elif packet == 1:    # controller data
            self._send(sock, device, 1, self.blob)
        elif packet == 40:   # protocol version
            self._send(sock, 0, 40, struct.pack("<I", PROTOCOL_VERSION))
        elif packet == 1050:  # UpdateLEDs: u32 size, u16 count, count * (r, g, b, 0)
            count = struct.unpack("<H", data[4:6])[0] if len(data) >= 6 else 0
            colors = [[data[6 + 4 * i], data[7 + 4 * i], data[8 + 4 * i]] for i in range(count)]
            self.record({"t": round(time.time(), 3), "packet": packet, "device": device,
                         "leds": count, "colors": colors})
        elif packet == 1100:  # SetCustomMode
            self.record({"t": round(time.time(), 3), "packet": packet, "device": device})
        # client name (50) and anything else: no reply, nothing to record


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=6742)
    parser.add_argument("--log", default="fake_openrgb.jsonl")
    args = parser.parse_args()
    server = FakeSdkServer(("127.0.0.1", args.port), log_path=args.log)
    print(f"fake OpenRGB SDK server on 127.0.0.1:{args.port}, logging to {args.log}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
