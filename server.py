#!/usr/bin/env python3
"""Control panel for mitra-bad-apple.

Serves ui.html and pushes a two-color test frame to the EVision keyboard through
a running OpenRGB SDK server (127.0.0.1:6742). Chosen colors are saved to
config.json, which the Bad Apple player reads later.
"""
import json
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from openrgb import OpenRGBClient
from openrgb.utils import RGBColor

ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / "config.json"
HOST, PORT = "127.0.0.1", 8765
DEFAULTS = {"fg": "#ffffff", "bg": "#000000"}

# Test frame shown while tuning colors: '#' = foreground, '.' = background.
# 23x6 matches the keyboard's LED matrix (126 LEDs, zone "Keyboard").
SAMPLE = (
    ".......#####...........",
    ".....###########.......",
    "....#############......",
    "....#############......",
    ".....###########.......",
    ".......#######.........",
)


def hex_to_rgb(value):
    m = re.fullmatch(r"#?([0-9a-fA-F]{6})", str(value).strip())
    if not m:
        raise ValueError(f"cor inválida: {value!r} (use #rrggbb)")
    h = m.group(1)
    return RGBColor(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def rgb_to_hex(color):
    return "#%02x%02x%02x" % (color.red, color.green, color.blue)


def load_config():
    try:
        cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return dict(DEFAULTS)
    return {k: cfg.get(k, v) for k, v in DEFAULTS.items()}


def save_config(cfg):
    CONFIG.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")


def find_keyboard():
    client = OpenRGBClient("127.0.0.1", 6742, name="mitra-bad-apple")
    for dev in client.devices:
        if "EVision" in dev.name:
            return dev
    raise LookupError("teclado EVision não encontrado no OpenRGB (servidor SDK em 127.0.0.1:6742?)")


def pattern_colors(dev, fg, bg):
    """One RGBColor per LED for the SAMPLE frame, indexed by the zone matrix map."""
    matrix = dev.zones[0].matrix_map
    if len(SAMPLE) != len(matrix) or any(len(SAMPLE[r]) != len(matrix[r]) for r in range(len(matrix))):
        raise ValueError(
            f"padrão de teste {len(SAMPLE)}x{len(SAMPLE[0])} não bate com a matriz do teclado "
            f"{len(matrix)}x{len(matrix[0])}"
        )
    colors = [bg] * len(dev.leds)
    for r, row in enumerate(matrix):
        for c, idx in enumerate(row):
            if idx is not None:
                colors[idx] = fg if SAMPLE[r][c] == "#" else bg
    return colors


def apply_colors(fg_hex, bg_hex):
    fg, bg = hex_to_rgb(fg_hex), hex_to_rgb(bg_hex)
    dev = find_keyboard()
    colors = pattern_colors(dev, fg, bg)
    dev.set_mode("Custom")
    dev.set_colors(colors)
    return dev


def status():
    cfg = load_config()
    out = {"ok": True, "colors": cfg, "pattern": list(SAMPLE), "device": None, "error": None}
    try:
        dev = find_keyboard()
        out["device"] = {"name": dev.name, "leds": len(dev.leds), "matrix": dev.zones[0].matrix_map}
    except Exception as exc:
        out["ok"] = False
        out["error"] = str(exc)
    return out


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(data)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.end_headers()

    def do_GET(self):
        if self.path in ("/", "/ui.html"):
            self._send(200, (ROOT / "ui.html").read_bytes(), "text/html; charset=utf-8")
        elif self.path == "/api/status":
            self._send(200, status())
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/api/colors":
            self._send(404, {"error": "not found"})
            return
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            fg, bg = rgb_to_hex(hex_to_rgb(body["fg"])), rgb_to_hex(hex_to_rgb(body["bg"]))
            dev = apply_colors(fg, bg)
            save_config({"fg": fg, "bg": bg})
            self._send(200, {"ok": True, "fg": fg, "bg": bg, "device": dev.name})
        except Exception as exc:
            self._send(400, {"ok": False, "error": str(exc)})


def self_check():
    assert len(SAMPLE) == 6 and all(len(r) == 23 and set(r) <= {"#", "."} for r in SAMPLE)
    dev = find_keyboard()
    fg, bg = RGBColor(0xFF, 0xFF, 0xFF), RGBColor(0, 0, 0)
    colors = pattern_colors(dev, fg, bg)
    matrix = dev.zones[0].matrix_map
    assert len(colors) == len(dev.leds)
    for r, row in enumerate(matrix):
        for c, idx in enumerate(row):
            if idx is not None:
                got = (colors[idx].red, colors[idx].green, colors[idx].blue)
                want = (255, 255, 255) if SAMPLE[r][c] == "#" else (0, 0, 0)
                assert got == want, (r, c, idx, got)
    print(f"ok: {dev.name}: {len(dev.leds)} LEDs, matriz {len(matrix[0])}x{len(matrix)}")


if __name__ == "__main__":
    if "--check" in sys.argv:
        self_check()
    else:
        print(f"ui: http://{HOST}:{PORT}/")
        ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
