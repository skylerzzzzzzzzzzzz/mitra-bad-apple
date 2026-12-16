"""Core checks for mitra-bad-apple: stdlib unittest, no hardware needed."""
from __future__ import annotations

import itertools
import json
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import openrgb_sdk as sdk  # noqa: E402
import video  # noqa: E402
from tools import fake_openrgb  # noqa: E402


class ChannelOrderTest(unittest.TestCase):
    def test_identity(self):
        self.assertEqual(sdk.permute_color((10, 20, 30), "RGB"), (10, 20, 30))

    def test_grb_swaps_red_and_green(self):
        self.assertEqual(sdk.permute_color((255, 0, 0), "GRB"), (0, 255, 0))
        self.assertEqual(sdk.permute_color((0, 255, 0), "GRB"), (255, 0, 0))
        self.assertEqual(sdk.permute_color((0, 0, 255), "GRB"), (0, 0, 255))

    def test_all_six_orders_are_permutations(self):
        seen = {sdk.permute_color((1, 2, 3), order) for order in sdk.CHANNEL_ORDERS}
        self.assertEqual(len(seen), 6)
        self.assertEqual(set(sdk.CHANNEL_ORDERS),
                         {"".join(p) for p in itertools.permutations("RGB")})


class FrameMappingTest(unittest.TestCase):
    def test_matrix_bits_and_colors(self):
        ctrl = sdk.Controller(0, "test", 3, [[0, None], [2, 1]])
        self.assertEqual(ctrl.led_bits(), [0, 3, 2])
        fg, bg = (255, 255, 255), (0, 0, 0)
        self.assertEqual(sdk.frame_colors(ctrl, 1 << 2, fg, bg), [bg, bg, fg])
        self.assertEqual(sdk.frame_colors(ctrl, 0, fg, bg), [bg, bg, bg])
        self.assertEqual(sdk.frame_colors(ctrl, 0b1111, fg, bg), [fg, fg, fg])

    def test_known_evision_matrix_shape(self):
        ctrl = sdk.Controller(0, "EVision", 126, sdk.KNOWN_EVISION_MATRIX)
        self.assertEqual((ctrl.rows, ctrl.cols), (6, 23))
        bits = ctrl.led_bits()
        self.assertEqual(len(bits), 126)
        self.assertEqual(bits.count(-1), 22)          # LEDs outside the matrix
        self.assertEqual(len(set(b for b in bits if b >= 0)), 104)  # 104 keys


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
                ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=white:s=23x6:r=30:d=0.1",
                 "-c:v", "mpeg4", "-q:v", "2", "-pix_fmt", "yuv420p", "-y", str(path)],
                check=True,
            )
            frames = video.load_frames(str(path), 23, 6)
            self.assertGreaterEqual(frames.count, 2)
            self.assertTrue(all(m == (1 << 138) - 1 for m in frames.masks))


class FakeServerSdkTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.log = Path(self.tmp.name) / "packets.jsonl"
        self.server = fake_openrgb.FakeSdkServer(("127.0.0.1", 0), log_path=self.log)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       kwargs={"poll_interval": 0.05}, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def _entries(self) -> list[dict]:
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines() if line]

    def _wait_entries(self, count: int) -> list[dict]:
        deadline = time.time() + 3
        while time.time() < deadline and len(self._entries()) < count:
            time.sleep(0.02)
        return self._entries()

    def test_discover_set_mode_and_update(self):
        client = sdk.OpenRGB("127.0.0.1", self.port)
        try:
            ctrls = client.controllers()
            self.assertEqual(len(ctrls), 1)
            ctrl = ctrls[0]
            self.assertEqual(ctrl.name, "EVision Keyboard 320F:5000")
            self.assertEqual(ctrl.leds, 126)
            self.assertEqual((ctrl.rows, ctrl.cols), (6, 23))
            self.assertEqual(ctrl.matrix, sdk.KNOWN_EVISION_MATRIX)

            client.set_custom_mode(ctrl)
            fg_perm = sdk.permute_color((255, 0, 0), "GRB")
            client.update_leds(ctrl, sdk.frame_colors(ctrl, 1, fg_perm, (0, 0, 0)))
        finally:
            client.close()

        entries = self._wait_entries(2)
        self.assertEqual([e["packet"] for e in entries], [1100, 1050])
        update = entries[1]
        self.assertEqual(update["device"], ctrl.index)
        self.assertEqual(update["leds"], 126)
        self.assertEqual(len(update["colors"]), 126)
        # mask bit 0 is matrix cell (0,0) = LED 0 -> foreground, GRB-swapped to (0,255,0)
        self.assertEqual(update["colors"][0], [0, 255, 0])
        self.assertTrue(all(c in ([0, 255, 0], [0, 0, 0]) for c in update["colors"]))

    def test_wrong_color_count_is_rejected_client_side(self):
        client = sdk.OpenRGB("127.0.0.1", self.port)
        try:
            ctrl = client.controllers()[0]
            with self.assertRaises(ValueError):
                client.update_leds(ctrl, [(0, 0, 0)] * 5)
        finally:
            client.close()
        self.assertEqual(self._entries(), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
