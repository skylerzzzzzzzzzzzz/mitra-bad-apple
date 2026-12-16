"""Core checks for mitra-bad-apple: stdlib unittest, no hardware needed."""
from __future__ import annotations

import itertools
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import evision as ev  # noqa: E402
import video  # noqa: E402


class ChannelOrderTest(unittest.TestCase):
    def test_identity(self):
        self.assertEqual(ev.permute_color((10, 20, 30), "RGB"), (10, 20, 30))

    def test_grb_swaps_red_and_green(self):
        self.assertEqual(ev.permute_color((255, 0, 0), "GRB"), (0, 255, 0))
        self.assertEqual(ev.permute_color((0, 255, 0), "GRB"), (255, 0, 0))
        self.assertEqual(ev.permute_color((0, 0, 255), "GRB"), (0, 0, 255))

    def test_all_six_orders_are_permutations(self):
        seen = {ev.permute_color((1, 2, 3), order) for order in ev.CHANNEL_ORDERS}
        self.assertEqual(len(seen), 6)
        self.assertEqual(set(ev.CHANNEL_ORDERS),
                         {"".join(p) for p in itertools.permutations("RGB")})


class LayoutTest(unittest.TestCase):
    def test_layout_shape(self):
        self.assertEqual(len(ev.LAYOUT), ev.ROWS)
        self.assertTrue(all(len(row) == ev.COLS for row in ev.LAYOUT))
        self.assertEqual(len(ev.LAYOUT_CELLS), 105)
        self.assertEqual(ev.LED_COUNT, 126)

    def test_decode_key_table(self):
        table = bytearray(ev.KEYTABLE_SIZE)
        table[0:3] = b"\x02\x02\x29"        # Escape
        table[3:6] = b"\x02\x01\x02"        # ShiftLeft
        table[6:9] = b"\x03\xea\x00"        # VolumeDown (consumer usage 0xEA)
        table[9:12] = b"\x05\x00\x00"       # Fn
        table[12:15] = b"\xd0\xa2\x01"      # vendor-specific (still an LED slot)
        table[15:18] = b"\x02\x00\x00"      # empty entry, no LED
        table[18:21] = b"\x02\x02\x00"      # disabled key
        codes = ev.decode_key_table(bytes(table))
        self.assertEqual(codes[:7], ["Escape", "ShiftLeft", "VolumeDown", "Fn", "VendorD0A201", None, None])
        self.assertTrue(all(c is None for c in codes[7:]))


class MappingTest(unittest.TestCase):
    def setUp(self):
        named = list(ev.LAYOUT_CELLS)
        self.named = named
        codes = [None] * ev.LIVE_SLOTS
        for slot, code in enumerate(named):
            codes[slot] = code
        codes[105] = "NumpadComma"
        codes[106] = "Intl1"
        codes[107] = "VendorD0A201"
        self.codes = codes

    def test_named_cells_and_guesses(self):
        live_of_cell, guessed, free = ev.build_mapping(self.codes)
        self.assertEqual(len(free), ev.LED_COUNT - len(self.named))
        self.assertEqual(guessed, [105, 106, 107])
        for code, cell in ev.LAYOUT_CELLS.items():
            self.assertEqual(live_of_cell[cell], self.named.index(code))
        self.assertEqual(sum(1 for x in live_of_cell if x >= 0), len(self.named) + 3)

    def test_calibration_overrides_guesses(self):
        live_of_cell0, _, free = ev.build_mapping(self.codes)
        calibration = {"107": free[5], "105": free[2]}
        live_of_cell, guessed, _ = ev.build_mapping(self.codes, calibration)
        self.assertEqual(live_of_cell[free[5]], 107)
        self.assertEqual(live_of_cell[free[2]], 105)
        self.assertEqual(guessed, [106])
        # every slot placed at most once
        placed = [x for x in live_of_cell if x >= 0]
        self.assertEqual(len(placed), len(set(placed)))

    def test_default_calibration_places_question_mark_key(self):
        named = list(ev.LAYOUT_CELLS)
        codes = [None] * ev.LIVE_SLOTS
        slots = [s for s in range(ev.LIVE_SLOTS) if s != 100][:len(named)]
        for slot, code in zip(slots, named):
            codes[slot] = code
        codes[100] = "Intl1"
        live_of_cell, guessed, _ = ev.build_mapping(codes)
        self.assertEqual(live_of_cell[96], 100)
        self.assertEqual(guessed, [])

    def test_invalid_calibration_is_ignored(self):
        _, _, free = ev.build_mapping(self.codes)
        live_of_cell, guessed, _ = ev.build_mapping(
            self.codes, {"106": 0, "200": free[0], "999": free[1]})
        self.assertEqual(guessed, [105, 106, 107])
        self.assertEqual(live_of_cell[0], self.named.index("Escape"))


class LiveBufferTest(unittest.TestCase):
    def test_frame_mask_bits(self):
        mask = ev.frame_mask(("##", ".."))
        self.assertEqual(mask, 0b11)
        row3 = "." * 3 + "#" + "." * 17
        blank = "." * ev.COLS
        self.assertEqual(ev.frame_mask((blank, blank, blank, row3)), 1 << (3 * ev.COLS + 3))

    def test_buffer_uses_live_slots_and_bg_fill(self):
        live_of_cell = list(range(ev.LED_COUNT))
        fg, bg = (10, 20, 30), (1, 2, 3)
        mask = (1 << 0) | (1 << 5)
        buf = ev.build_live_buffer(mask, fg, bg, live_of_cell)
        self.assertEqual(len(buf), ev.LIVE_SIZE)
        self.assertEqual(bytes(buf[0:3]), bytes(fg))
        self.assertEqual(bytes(buf[15:18]), bytes(fg))
        self.assertEqual(bytes(buf[3:6]), bytes(bg))
        self.assertEqual(bytes(buf[354:357]), bytes(bg))     # cell 118 (unlit)
        self.assertEqual(bytes(buf[378:384]), bytes(bg) * 2)  # spare slots stay background

    def test_unmapped_cell_is_skipped(self):
        live_of_cell = [-1] * ev.LED_COUNT
        buf = ev.build_live_buffer(1, (255, 0, 0), (0, 0, 0), live_of_cell)
        self.assertEqual(bytes(buf), bytes(ev.LIVE_SIZE))


class PacketTest(unittest.TestCase):
    def test_read_packet_checksum_and_fields(self):
        pkt = ev.build_packet(ev.CMD_READ_CONFIG, 0xC0, size=56)
        self.assertEqual(len(pkt), ev.PACKET)
        self.assertEqual(pkt[0], ev.REPORT_ID)
        self.assertEqual(pkt[3], ev.CMD_READ_CONFIG)
        self.assertEqual(pkt[4], 56)
        self.assertEqual(pkt[5] | (pkt[6] << 8), 0xC0)
        self.assertEqual(pkt[1] | (pkt[2] << 8), sum(pkt[3:]) & 0xFFFF)

    def test_write_packet_carries_data(self):
        pkt = ev.build_packet(ev.CMD_LIVE, 0x38, b"\x01\x02\x03")
        self.assertEqual(pkt[4], 3)
        self.assertEqual(pkt[5], 0x38)
        self.assertEqual(bytes(pkt[8:11]), b"\x01\x02\x03")
        self.assertEqual(pkt[1] | (pkt[2] << 8), sum(pkt[3:]) & 0xFFFF)


class FakeDeviceIO:
    """In-memory EVision device implementing the 64-byte report protocol."""

    def __init__(self):
        self.config = bytearray(0x400)
        self.live = bytearray(ev.LIVE_SIZE)
        self.writes: list[tuple[int, int, int]] = []
        self.refuse: set[int] = set()

    def close(self):
        pass

    def exchange(self, packet, cmd, offset, timeout=0.5):
        size = packet[4]
        payload = bytes(packet[8:8 + size])
        reply = bytearray(ev.PACKET)
        reply[0] = ev.REPORT_ID
        reply[3] = cmd
        reply[5] = offset & 0xFF
        reply[6] = (offset >> 8) & 0xFF
        status = 1 if cmd in self.refuse else 0
        reply[7] = status
        data = b""
        if status == 0:
            if cmd == ev.CMD_READ_CONFIG:
                data = bytes(self.config[offset:offset + size])
            elif cmd == ev.CMD_WRITE_CONFIG:
                self.config[offset:offset + len(payload)] = payload
                self.writes.append((cmd, offset, len(payload)))
            elif cmd == ev.CMD_LIVE:
                self.live[offset:offset + len(payload)] = payload
                self.writes.append((cmd, offset, len(payload)))
            elif cmd in (ev.CMD_BEGIN, ev.CMD_END, ev.CMD_LIVE_END):
                self.writes.append((cmd, offset, len(payload)))
        reply[4] = len(data)
        reply[8:8 + len(data)] = data
        return bytes(reply)


class KeyboardProtocolTest(unittest.TestCase):
    def setUp(self):
        self.io = FakeDeviceIO()
        self.kb = ev.EvisionKeyboard(self.io, "fake")

    def test_read_key_table(self):
        for i in range(ev.KEYTABLE_SIZE):
            self.io.config[ev.KEYTABLE_OFFSET + i] = (i * 7) & 0xFF
        self.assertEqual(self.kb.read_key_table(), bytes(self.io.config[ev.KEYTABLE_OFFSET:ev.KEYTABLE_OFFSET + ev.KEYTABLE_SIZE]))
        self.assertEqual(self.io.writes, [])

    def test_ensure_custom_mode_writes_only_when_needed(self):
        self.io.config[0] = 0x06      # static
        self.io.config[1] = 0x04      # brightness must be preserved
        self.kb.ensure_custom_mode()
        self.assertEqual(self.io.config[0], ev.MODE_CUSTOM)
        self.assertEqual(self.io.config[1], 0x04)
        self.assertEqual([w[0] for w in self.io.writes], [ev.CMD_BEGIN, ev.CMD_WRITE_CONFIG, ev.CMD_END])
        self.io.writes.clear()
        self.kb.ensure_custom_mode()
        self.assertEqual(self.io.writes, [])

    def test_set_live_sends_only_changed_chunks(self):
        buf = bytearray(ev.LIVE_SIZE)
        buf[0:3] = b"\xff\x00\x00"
        self.assertEqual(self.kb.set_live(buf), 7)
        self.assertEqual([w[1] for w in self.io.writes], [0, 56, 112, 168, 224, 280, 336])
        self.assertEqual(self.io.writes[-1][2], 48)
        self.assertEqual(bytes(self.io.live), bytes(buf))

        self.io.writes.clear()
        self.assertEqual(self.kb.set_live(buf), 0)
        self.assertEqual(self.io.writes, [])

        buf[180:183] = b"\x00\xff\x00"       # slot 60 lives in the chunk at offset 168
        self.assertEqual(self.kb.set_live(buf), 1)
        self.assertEqual(self.io.writes, [(ev.CMD_LIVE, 168, 56)])

        self.io.writes.clear()
        self.assertEqual(self.kb.set_live(buf, force=True), 7)
        self.assertEqual(len(self.io.writes), 7)

    def test_refused_write_raises(self):
        self.io.refuse = {ev.CMD_LIVE}
        with self.assertRaises(ev.EvisionError):
            self.kb.set_live(bytes(ev.LIVE_SIZE), force=True)

    def test_end_live(self):
        self.kb.set_live(bytes(ev.LIVE_SIZE), force=True)
        self.io.writes.clear()
        self.kb.end_live()
        self.assertIn((ev.CMD_LIVE_END, 0, 0), self.io.writes)
        self.assertIsNone(self.kb._sent)


class VideoHelpersTest(unittest.TestCase):
    def test_mask_from_gray_threshold(self):
        self.assertEqual(video.mask_from_gray(bytes([0, 127, 128, 255]), 128), 0b1100)

    def test_sample_indices(self):
        self.assertEqual(video.sample_indices(100, 5), [0, 25, 50, 74, 99])
        self.assertEqual(video.sample_indices(1, 5), [0])
        self.assertEqual(video.sample_indices(0, 5), [])

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg not installed")
    def test_ffmpeg_decode_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "white.mp4"
            subprocess.run(
                ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=white:s=21x6:r=30:d=0.1",
                 "-c:v", "mpeg4", "-q:v", "2", "-pix_fmt", "yuv420p", "-y", str(path)],
                check=True,
            )
            frames = video.load_frames(str(path), ev.COLS, ev.ROWS)
            self.assertGreaterEqual(frames.count, 2)
            self.assertTrue(all(m == (1 << ev.LED_COUNT) - 1 for m in frames.masks))


if __name__ == "__main__":
    unittest.main(verbosity=2)
