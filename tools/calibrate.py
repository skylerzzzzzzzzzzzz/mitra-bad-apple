#!/usr/bin/env python3
"""One-time LED map calibration for the ABNT2 Mitra (EVision 320f:5000).

Lights each LED whose live slot is not placed by a known key code (the extra
ABNT2 keys and gap LEDs) in white, and asks you to click the grid cell where it
lit. Results are saved to layout.json, which app.py loads on connect.
Restart the app after calibrating.
"""
from __future__ import annotations

import json
import sys
import tkinter as tk
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import evision as ev  # noqa: E402

CALIBRATION = ROOT / "layout.json"

BG, CARD, BORDER, TEXT, MUTED, ACCENT, OK = "#0b0d10", "#12161b", "#242b34", "#e6edf3", "#8b98a5", "#4f8cff", "#3fb950"
WHITE = bytes((255, 255, 255))


def load_calibration() -> dict:
    try:
        return json.loads(CALIBRATION.read_text(encoding="utf-8")).get("calibration", {})
    except (OSError, ValueError, AttributeError):
        return {}


def save_calibration(cal: dict) -> None:
    CALIBRATION.write_text(json.dumps({"calibration": {str(k): int(v) for k, v in cal.items()}},
                                      indent=2) + "\n", encoding="utf-8")


class Calibrator:
    def __init__(self, root: tk.Tk, kb: ev.EvisionKeyboard):
        self.root = root
        self.kb = kb
        codes = ev.decode_key_table(kb.read_key_table())
        self.calibration = {int(k): int(v) for k, v in load_calibration().items()}
        live_of_cell, guessed, free = ev.build_mapping(codes, self.calibration)
        self.candidates = sorted(c for c in free if live_of_cell[c] in guessed)
        # named keys first, the 8 vendor entries (extra LEDs under wide keys) last
        self.queue = sorted(guessed, key=lambda slot: codes[slot].startswith("Vendor"))
        self.cells: dict[int, tuple[float, float, float, float]] = {}
        self.done = 0

        root.title("Calibrate LED map — Mitra Bad Apple")
        root.configure(bg=BG)
        root.geometry("820x420")
        self.info = tk.Label(root, bg=BG, fg=TEXT, font=("TkDefaultFont", 10), anchor="w",
                             justify="left", padx=16, pady=12)
        self.info.pack(fill="x")
        self.canvas = tk.Canvas(root, bg=CARD, highlightthickness=0, height=260)
        self.canvas.pack(fill="both", expand=True, padx=16)
        self.canvas.bind("<Button-1>", self._click)
        bar = tk.Frame(root, bg=BG)
        bar.pack(fill="x", padx=16, pady=10)
        self.skip_btn = tk.Button(bar, text="Skip this LED", command=self._next)
        self.skip_btn.pack(side="left")
        self.finish_btn = tk.Button(bar, text="Finish", command=self._finish)
        self.finish_btn.pack(side="left", padx=8)
        self.note = tk.Label(bar, text="", bg=BG, fg=MUTED)
        self.note.pack(side="right")
        root.protocol("WM_DELETE_WINDOW", self._finish)
        self._draw_grid()
        self._show_current()
        root.after(120, self._keepalive)

    def _draw_grid(self) -> None:
        self.canvas.delete("all")
        self.cells = {}
        w = max(self.canvas.winfo_width(), 1)
        if w <= 1:
            w = 788
        gap, pad = 4, 8
        cell = min(30, (w - 2 * pad - gap * (ev.COLS - 1)) // ev.COLS, (260 - 2 * pad - gap * (ev.ROWS - 1)) // ev.ROWS)
        x0 = (w - (ev.COLS * cell + gap * (ev.COLS - 1))) // 2
        y0 = pad
        for r in range(ev.ROWS):
            for c in range(ev.COLS):
                idx = r * ev.COLS + c
                x, y = x0 + c * (cell + gap), y0 + r * (cell + gap)
                self.cells[idx] = (x, y, x + cell, y + cell)
                outline = ACCENT if idx in self.candidates else BORDER
                width = 2 if idx in self.candidates else 1
                self.canvas.create_rectangle(x, y, x + cell, y + cell, fill="#0d1116",
                                             outline=outline, width=width)

    def _show_current(self) -> None:
        if not self.queue:
            self._write(None)
            self.info.configure(text="All unknown LEDs are mapped. Restart the app to use layout.json.")
            self.skip_btn.configure(state="disabled")
            return
        slot = self.queue[0]
        buf = bytearray(ev.LIVE_SIZE)
        buf[slot * 3:slot * 3 + 3] = WHITE
        self.kb.set_live(buf, force=True)
        total = self.done + len(self.queue)
        self.info.configure(text=f"LED {self.done + 1} of {total}: only this LED is lit in white on the keyboard.\n"
                                 f"Click the highlighted cell in the 21x6 grid where it lit up.")
        self.note.configure(text=f"slot {slot}")

    def _keepalive(self) -> None:
        try:
            if self.queue:
                self.kb.keepalive()
        except Exception:  # noqa: BLE001
            pass
        self.root.after(120, self._keepalive)

    def _click(self, event) -> None:
        if not self.queue:
            return
        for idx, (x0, y0, x1, y1) in self.cells.items():
            if idx in self.candidates and x0 <= event.x <= x1 and y0 <= event.y <= y1:
                slot = self.queue.pop(0)
                self.calibration[slot] = idx
                save_calibration(self.calibration)
                self.candidates.remove(idx)
                self.done += 1
                self._draw_grid()
                self._show_current()
                return
        self.note.configure(text="click a highlighted cell")

    def _next(self) -> None:
        if self.queue:
            self.queue.pop(0)
            self._write(None)
            self._show_current()

    def _write(self, slot: int | None) -> None:
        if slot is None:
            try:
                self.kb.set_live(bytes(ev.LIVE_SIZE), force=True)
            except Exception:  # noqa: BLE001
                pass

    def _finish(self) -> None:
        try:
            self.kb.end_live()
            self.kb.close()
        except Exception:  # noqa: BLE001
            pass
        self.root.destroy()


def main() -> None:
    kb = ev.open_keyboard()
    kb.ensure_custom_mode()
    root = tk.Tk()
    Calibrator(root, kb)
    root.mainloop()


if __name__ == "__main__":
    main()
