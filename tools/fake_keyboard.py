#!/usr/bin/env python3
"""Virtual EVision keyboard for Linux (kernel uhid), for testing without hardware.

Creates a HID device shaped like the EVision 320f:5000 vendor collection
(usage page 0xFF1C, report id 4, 63-byte input/output reports, the real
device's descriptor), answers config/key-table reads (0x05) with an ABNT2
Mitra key table, accepts live color writes (0x12) and logs them (raw chunks)
to a JSON-lines file. Needs access to /dev/uhid (run as root: sudo python3 ...).
"""
from __future__ import annotations

import argparse
import os
import struct
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import evision as ev  # noqa: E402

UHID_CREATE2, UHID_OUTPUT, UHID_INPUT2 = 11, 6, 12
BUS_USB = 0x03
REPORT_DESCRIPTOR = bytes.fromhex(
    "061cff0992a1018504190029ff150026ff007508953f8100190029ff150026ff007508953f9100c0"
)
# Key table read from a Redragon Mitra (320f:5000, ABNT2): 106 keys, 7 modifiers,
# 4 media entries, Fn, 8 vendor entries and 2 empty slots.
ABNT2_TABLE = bytes.fromhex(
    "02022902023502022b020239020102020101020253d0a20102023a02021e020214020204020264020108020254d0a202"
    "02023b02021f02021a02021602021d020104020255d0a20302023c02022002020802020702021b020291020256d0a204"
    "02023d02022102021502020902020602028b02025fd0a20502023e02022202021702020a02021902022c020260d0a206"
    "02023f02022302021c02020b02020502028a020261d0a20702024002022402021802020d02021102028802025cd0a208"
    "02024102022502020c02020e02021002029002025d02000002024202022602021202020f02023602014002025e020000"
    "02024302022702021302023302023705020202025703ea0002024402022d02022f02023402023802026502025a038301"
    "02024502022e02023002023202028702011002025b03cd0002024602022a02023102022802012002025002026203e900"
    "02024702024902024c02024b02025202025102026302028902024802024a02024d02024e02025902024f020258020285"
)


class Device:
    def __init__(self, table: bytes, log_path: str):
        self.config = bytearray(0x400)
        self.config[0] = ev.MODE_CUSTOM
        self.config[1] = 0x04
        self.config[ev.KEYTABLE_OFFSET:ev.KEYTABLE_OFFSET + len(table)] = table
        self.live = bytearray(ev.LIVE_SIZE)
        self.log_path = log_path

    def log(self, entry: dict) -> None:
        import json
        with open(self.log_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry) + "\n")

    def handle(self, packet: bytes) -> bytes | None:
        """Process one 64-byte request report; return the 64-byte reply (or None)."""
        if len(packet) < 8 or packet[0] != ev.REPORT_ID:
            return None
        cmd, size = packet[3], packet[4]
        offset = packet[5] | (packet[6] << 8)
        payload = packet[8:8 + size]
        reply = bytearray(ev.PACKET)
        reply[0] = ev.REPORT_ID
        reply[3] = cmd
        reply[5], reply[6] = offset & 0xFF, (offset >> 8) & 0xFF
        data = b""
        if cmd == ev.CMD_READ_CONFIG:
            data = bytes(self.config[offset:offset + size])
        elif cmd == ev.CMD_WRITE_CONFIG:
            self.config[offset:offset + len(payload)] = payload
            self.log({"t": round(time.time(), 3), "cmd": cmd, "offset": offset, "hex": payload.hex()})
        elif cmd == ev.CMD_LIVE:
            self.live[offset:offset + len(payload)] = payload
            self.log({"t": round(time.time(), 3), "cmd": cmd, "offset": offset,
                      "len": len(payload), "hex": payload.hex()})
        elif cmd == ev.CMD_LIVE_END:
            self.log({"t": round(time.time(), 3), "cmd": cmd})
        reply[4] = len(data)
        reply[8:8 + len(data)] = data
        return bytes(reply)


def create_device(event_fd: int) -> None:
    req = bytearray()
    req += "RGB Keyboard".encode().ljust(128, b"\0")
    req += b"\0" * 64          # phys
    req += b"\0" * 64          # uniq
    req += struct.pack("<HHIIII", len(REPORT_DESCRIPTOR), BUS_USB, 0x320F, 0x5000, 0x0107, 0)
    req += REPORT_DESCRIPTOR.ljust(4096, b"\0")
    event = struct.pack("<I", UHID_CREATE2) + bytes(req)
    os.write(event_fd, event)


def chmod_hidraw() -> None:
    sysdir = Path("/sys/class/hidraw")
    for node in sorted(sysdir.glob("hidraw*")):
        try:
            uevent = (node / "device" / "uevent").read_text()
        except OSError:
            continue
        if "0000320F" in uevent.upper() and "00005000" in uevent.upper():
            dev = Path("/dev") / node.name
            try:
                os.chmod(dev, 0o666)
                print(f"chmod 666 {dev}", flush=True)
            except OSError as exc:
                print(f"could not chmod {dev}: {exc}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log", default="/tmp/fake_keyboard.jsonl")
    parser.add_argument("--table", help="key table hex (default: ABNT2 Mitra table)")
    args = parser.parse_args()
    table = bytes.fromhex(args.table) if args.table else ABNT2_TABLE
    device = Device(table, args.log)
    fd = os.open("/dev/uhid", os.O_RDWR)
    create_device(fd)
    time.sleep(0.5)
    chmod_hidraw()
    print(f"virtual EVision keyboard created, logging to {args.log}", flush=True)
    try:
        while True:
            data = os.read(fd, 4384)
            if len(data) < 4:
                continue
            (etype,) = struct.unpack_from("<I", data, 0)
            if etype == UHID_OUTPUT and len(data) >= 4 + 4096 + 3:
                size = struct.unpack_from("<H", data, 4 + 4096)[0]
                packet = data[4:4 + size]
                reply = device.handle(packet)
                if reply is not None:
                    os.write(fd, struct.pack("<IH", UHID_INPUT2, len(reply)) + reply)
    except KeyboardInterrupt:
        pass
    finally:
        os.close(fd)


if __name__ == "__main__":
    main()
