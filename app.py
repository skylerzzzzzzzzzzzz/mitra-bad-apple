#!/usr/bin/env python3
"""Mitra Bad Apple: desktop control panel and player.

Streams video frames to an EVision keyboard (Redragon Mitra) as per-key colors
through the vendor HID interface: live/RAM colors (command 0x12), only changed
56-byte chunks sent, no OpenRGB and no flash writes per frame. Standard library
+ tkinter + hidapi; ffmpeg decodes the video.
"""
from __future__ import annotations

import argparse
import json
import os
import queue
import re
import shutil
import signal
import subprocess
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from tkinter import colorchooser, filedialog, ttk

import evision as ev
import video

ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / "config.json"
CALIBRATION = ROOT / "layout.json"
MEDIA_DIR = ROOT / "media"

FPS_CHOICES = (5, 8, 10, 12, 15, 20, 24, 30)
DEFAULTS = {"fg": "#ffffff", "bg": "#000000", "channel_order": "GRB", "fps": 15, "sound": True, "video": ""}

TICK_MS = 15
KEEPALIVE_S = 0.12        # the keyboard drops live colors when idle, re-send within this
RECONNECT_S = 2.0

HEX_RE = re.compile(r"^#?[0-9a-fA-F]{6}$")

# Idle test frame shown before a video is loaded ('#' = foreground, 21x6).
IDLE_PATTERN = (
    "........#####........",
    "......#########......",
    ".....###########.....",
    ".....###########.....",
    "......#########......",
    "........#####........",
)

BG = "#0b0d10"
CARD = "#12161b"
FIELD = "#0d1116"
BORDER = "#242b34"
TEXT = "#e6edf3"
MUTED = "#8b98a5"
ACCENT = "#4f8cff"
OK = "#3fb950"
ERR = "#f85149"

FONT_SIZE = 10


def norm_hex(value: str) -> str | None:
    value = str(value).strip()
    if not HEX_RE.match(value):
        return None
    value = value.lower()
    return value if value.startswith("#") else "#" + value


def hex_to_rgb(value: str) -> tuple[int, int, int]:
    h = value.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def load_config() -> dict:
    try:
        stored = json.loads(CONFIG.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        stored = {}
    cfg = dict(DEFAULTS)
    for key, default in DEFAULTS.items():
        value = stored.get(key, default)
        if key in ("fg", "bg"):
            value = norm_hex(value) or default
        elif key == "channel_order":
            value = value if value in ev.CHANNEL_ORDERS else default
        elif key == "fps":
            try:
                value = int(value)
            except (TypeError, ValueError):
                value = default
            if value not in FPS_CHOICES:
                value = default
        elif key == "sound":
            value = bool(value)
        cfg[key] = value
    return cfg


def save_config(cfg: dict) -> None:
    try:
        CONFIG.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass


def load_calibration() -> dict:
    try:
        return json.loads(CALIBRATION.read_text(encoding="utf-8")).get("calibration", {})
    except (OSError, ValueError, AttributeError):
        return {}


def fmt_time(seconds: float) -> str:
    seconds = max(0, int(seconds))
    return f"{seconds // 60}:{seconds % 60:02d}"


class App:
    def __init__(self, root: tk.Tk, video_path: str | None = None):
        self.root = root
        self.cfg = load_config()
        self.scale = max(1.0, root.winfo_fpixels("1i") / 96.0)
        self.fps = int(self.cfg["fps"])
        self.ffplay = shutil.which("ffplay")
        self.sound = bool(self.cfg["sound"]) and bool(self.ffplay)
        self.audio: subprocess.Popen | None = None
        self.audio_suspended = False

        family, mono = self._pick_fonts()
        self.font = tkfont.Font(family=family, size=FONT_SIZE)
        self.font_bold = tkfont.Font(family=family, size=FONT_SIZE, weight="bold")
        self.font_mono = tkfont.Font(family=mono, size=FONT_SIZE)

        self.fg = hex_to_rgb(self.cfg["fg"])
        self.bg = hex_to_rgb(self.cfg["bg"])
        self.fg_perm = ev.permute_color(self.fg, self.cfg["channel_order"])
        self.bg_perm = ev.permute_color(self.bg, self.cfg["channel_order"])

        self.frames: video.Frames | None = None
        self.video_path: str = ""
        self.frame_idx = 0
        self.playing = False
        self.t0 = 0.0
        self.last_push = 0.0
        self.loading = False

        self.kb: ev.EvisionKeyboard | None = None
        self.live_of_cell: list[int] = []
        self.connect_inflight = False
        self.next_connect = 0.0
        self.events: queue.Queue = queue.Queue()

        self.cells: list[tuple[int, int]] = []   # (canvas item, frame bit)
        self.cell_size = 0
        self.tl_fill = None
        self.tl_head = None
        self.tl_span = (0, 1)
        self.tl_bar_y = 0
        self.tl_width = 0

        self._build_ui()
        self._refresh_swatches()
        self._render_matrix(self.current_mask())
        self._update_progress()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(TICK_MS, self._poll)

        initial = video_path or self.cfg.get("video") or ""
        if initial and Path(initial).is_file():
            self.root.after(120, lambda: self.load_video(initial))

    # -- look & feel ---------------------------------------------------------
    def _pick_fonts(self) -> tuple[str, str]:
        families = set(tkfont.families(self.root))
        family = next((f for f in ("Segoe UI", "Inter", "Noto Sans", "DejaVu Sans",
                                   "Liberation Sans", "Helvetica") if f in families), "")
        mono = next((f for f in ("Cascadia Mono", "Consolas", "DejaVu Sans Mono",
                                 "Liberation Mono", "Courier New") if f in families), "TkFixedFont")
        return family or str(tkfont.nametofont("TkDefaultFont").cget("family")), mono

    def _px(self, value: float) -> int:
        return max(1, int(round(value * self.scale)))

    def _card(self, parent: tk.Misc) -> tk.Frame:
        return tk.Frame(parent, bg=CARD, highlightbackground=BORDER, highlightthickness=1)

    # -- UI construction -----------------------------------------------------
    def _build_ui(self) -> None:
        root = self.root
        root.title("Mitra Bad Apple")
        root.configure(bg=BG)
        root.geometry(f"{self._px(980)}x{self._px(650)}")
        root.minsize(self._px(860), self._px(600))

        outer = tk.Frame(root, bg=BG)
        outer.pack(fill="both", expand=True, padx=self._px(18), pady=self._px(14))
        outer.columnconfigure(0, weight=1)

        # header
        header = tk.Frame(outer, bg=BG)
        header.grid(row=0, column=0, sticky="ew")
        tk.Label(header, text="Mitra Bad Apple", bg=BG, fg=TEXT, font=self.font_bold).pack(side="left")
        self.status_label = tk.Label(header, text="connecting…", bg=BG, fg=MUTED, font=self.font)
        self.status_label.pack(side="right")

        # colors + channel order + fps
        color_card = self._card(outer)
        color_card.grid(row=1, column=0, sticky="ew", pady=(self._px(12), self._px(10)))
        self.swatch: dict[str, tk.Button] = {}
        self.hex_label: dict[str, tk.Label] = {}
        for key, title in (("fg", "WHITE · FOREGROUND"), ("bg", "BLACK · BACKGROUND")):
            block = tk.Frame(color_card, bg=CARD)
            block.pack(side="left", padx=self._px(14), pady=self._px(10))
            tk.Label(block, text=title, bg=CARD, fg=MUTED, font=self.font).pack(anchor="w")
            row = tk.Frame(block, bg=CARD)
            row.pack(anchor="w", pady=(self._px(5), 0))
            swatch = tk.Button(row, width=4, height=1, relief="flat", bd=0, cursor="hand2",
                               highlightthickness=1, highlightbackground=BORDER,
                               command=lambda k=key: self._pick_color(k))
            swatch.pack(side="left")
            label = tk.Label(row, text=self.cfg[key], bg=CARD, fg=TEXT, font=self.font_mono,
                             padx=self._px(8), cursor="hand2")
            label.pack(side="left")
            label.bind("<Button-1>", lambda _e, k=key: self._pick_color(k))
            self.swatch[key] = swatch
            self.hex_label[key] = label

        style = ttk.Style(root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("TCombobox", fieldbackground=FIELD, background=FIELD, foreground=TEXT,
                        arrowcolor=MUTED, bordercolor=BORDER, lightcolor=FIELD, darkcolor=FIELD,
                        padding=self._px(4), relief="flat", font=self.font)
        style.map("TCombobox",
                  fieldbackground=[("readonly", FIELD)],
                  foreground=[("readonly", TEXT)],
                  selectbackground=[("readonly", FIELD)],
                  selectforeground=[("readonly", TEXT)],
                  bordercolor=[("focus", ACCENT)])
        root.option_add("*TCombobox*Listbox.background", FIELD)
        root.option_add("*TCombobox*Listbox.foreground", TEXT)
        root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
        root.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")
        root.option_add("*TCombobox*Listbox.font", self.font)

        right = tk.Frame(color_card, bg=CARD)
        right.pack(side="right", padx=self._px(14), pady=self._px(10))

        fps_block = tk.Frame(right, bg=CARD)
        fps_block.pack(side="right", padx=(self._px(14), 0))
        tk.Label(fps_block, text="FPS", bg=CARD, fg=MUTED, font=self.font).pack(anchor="w")
        self.fps_var = tk.StringVar(value=str(self.fps))
        self.fps_box = ttk.Combobox(fps_block, values=[str(v) for v in FPS_CHOICES],
                                    textvariable=self.fps_var, state="readonly", width=3,
                                    font=self.font)
        self.fps_box.pack(anchor="w", pady=(self._px(5), 0))
        self.fps_box.bind("<<ComboboxSelected>>", self._fps_changed)

        order_block = tk.Frame(right, bg=CARD)
        order_block.pack(side="right")
        tk.Label(order_block, text="CHANNEL ORDER", bg=CARD, fg=MUTED, font=self.font).pack(anchor="w")
        self.order_var = tk.StringVar(value=self.cfg["channel_order"])
        self.order_box = ttk.Combobox(order_block, values=ev.CHANNEL_ORDERS, textvariable=self.order_var,
                                      state="readonly", width=5, font=self.font)
        self.order_box.pack(anchor="w", pady=(self._px(5), 0))
        self.order_box.bind("<<ComboboxSelected>>", self._order_changed)

        sound_block = tk.Frame(right, bg=CARD)
        sound_block.pack(side="right", padx=(self._px(14), 0))
        tk.Label(sound_block, text="AUDIO", bg=CARD, fg=MUTED, font=self.font).pack(anchor="w")
        self.btn_sound = tk.Button(sound_block, width=4, relief="flat", bd=0, cursor="hand2",
                                   highlightthickness=1, highlightbackground=BORDER,
                                   padx=self._px(6), pady=self._px(3), font=self.font,
                                   command=self._toggle_sound)
        self.btn_sound.pack(anchor="w", pady=(self._px(5), 0))
        self._refresh_sound_btn()

        # preview card
        preview_card = self._card(outer)
        preview_card.grid(row=2, column=0, sticky="ew")
        self.preview = tk.Canvas(preview_card, bg=CARD, highlightthickness=0, height=self._px(210))
        self.preview.pack(fill="x", padx=self._px(10), pady=self._px(10))
        self.preview.bind("<Configure>", lambda _e: self._layout_preview())

        # transport row
        transport = tk.Frame(outer, bg=BG)
        transport.grid(row=3, column=0, sticky="ew", pady=(self._px(10), self._px(10)))
        self.btn_open = tk.Button(transport, text="Open video…", command=self._open_video,
                                  bg=CARD, fg=TEXT, activebackground=BORDER, activeforeground=TEXT,
                                  relief="flat", bd=0, highlightthickness=1, highlightbackground=BORDER,
                                  padx=self._px(14), pady=self._px(7), font=self.font, cursor="hand2")
        self.btn_open.pack(side="left")
        self.btn_play = tk.Button(transport, text="Play", command=self._toggle_play,
                                  bg=ACCENT, fg="#ffffff", activebackground="#3f79e0",
                                  activeforeground="#ffffff", disabledforeground=MUTED,
                                  relief="flat", bd=0, padx=self._px(20), pady=self._px(7),
                                  font=self.font_bold, cursor="hand2", state="disabled")
        self.btn_play.pack(side="left", padx=(self._px(8), 0))
        self.btn_restart = tk.Button(transport, text="Restart", command=self._restart,
                                     bg=CARD, fg=TEXT, activebackground=BORDER, activeforeground=TEXT,
                                     disabledforeground=MUTED, relief="flat", bd=0,
                                     highlightthickness=1, highlightbackground=BORDER,
                                     padx=self._px(14), pady=self._px(7), font=self.font,
                                     cursor="hand2", state="disabled")
        self.btn_restart.pack(side="left", padx=(self._px(8), 0))
        self.frame_label = tk.Label(transport, text="no video", bg=BG, fg=MUTED, font=self.font)
        self.frame_label.pack(side="right")
        self.timer_label = tk.Label(transport, text="0:00 / 0:00", bg=BG, fg=TEXT, font=self.font_mono)
        self.timer_label.pack(side="right", padx=(0, self._px(14)))

        # timeline card
        timeline_card = self._card(outer)
        timeline_card.grid(row=4, column=0, sticky="ew")
        self.timeline = tk.Canvas(timeline_card, bg=CARD, highlightthickness=0, height=self._px(78))
        self.timeline.pack(fill="x", padx=self._px(4), pady=self._px(4))
        self.timeline.bind("<Configure>", lambda _e: self._on_timeline_resize())

        # message line
        self.msg_label = tk.Label(outer, text="", bg=BG, fg=MUTED, font=self.font, anchor="w")
        self.msg_label.grid(row=5, column=0, sticky="ew", pady=(self._px(8), 0))

        self.set_msg("Open a video to start. Colors go to the keyboard as soon as it is connected.")

    # -- messages & status ---------------------------------------------------
    def set_msg(self, text: str, color: str = MUTED) -> None:
        self.msg_label.configure(text=text, fg=color)

    def set_status(self, text: str, color: str = MUTED) -> None:
        self.status_label.configure(text=text, fg=color)

    # -- colors --------------------------------------------------------------
    def _refresh_swatches(self) -> None:
        for key in ("fg", "bg"):
            self.swatch[key].configure(bg=self.cfg[key], activebackground=self.cfg[key])
            self.hex_label[key].configure(text=self.cfg[key])

    def _recompute_perms(self) -> None:
        order = self.cfg["channel_order"]
        self.fg_perm = ev.permute_color(self.fg, order)
        self.bg_perm = ev.permute_color(self.bg, order)

    def _set_color(self, key: str, value: str) -> None:
        hexv = norm_hex(value)
        if not hexv:
            return
        self.cfg[key] = hexv
        save_config(self.cfg)
        rgb = hex_to_rgb(hexv)
        if key == "fg":
            self.fg = rgb
        else:
            self.bg = rgb
        self._recompute_perms()
        self._refresh_swatches()
        self._draw_timeline()
        mask = self.current_mask()
        self._render_matrix(mask)
        self._push(mask)

    def _pick_color(self, key: str) -> None:
        title = "Pick the foreground (white) color" if key == "fg" else "Pick the background (black) color"
        _, chosen = colorchooser.askcolor(color=self.cfg[key], title=title, parent=self.root)
        if chosen:
            self._set_color(key, chosen)

    def _order_changed(self, _event=None) -> None:
        self.cfg["channel_order"] = self.order_var.get()
        save_config(self.cfg)
        self._recompute_perms()
        self._draw_timeline()
        mask = self.current_mask()
        self._render_matrix(mask)
        self._push(mask)

    def _fps_changed(self, _event=None) -> None:
        self.fps = int(self.fps_var.get())
        self.cfg["fps"] = self.fps
        save_config(self.cfg)

    # -- audio (ffplay child process, mirrored to the playback clock) --------
    def _refresh_sound_btn(self) -> None:
        if not self.ffplay:
            self.btn_sound.configure(text="n/a", bg=CARD, fg=MUTED, activebackground=CARD,
                                     activeforeground=MUTED, state="disabled")
        elif self.sound:
            self.btn_sound.configure(text="On", bg=ACCENT, fg="#ffffff", activebackground="#3f79e0",
                                     activeforeground="#ffffff", state="normal")
        else:
            self.btn_sound.configure(text="Off", bg=CARD, fg=MUTED, activebackground=BORDER,
                                     activeforeground=TEXT, state="normal")

    def _toggle_sound(self) -> None:
        if not self.ffplay:
            return
        self.sound = not self.sound
        self.cfg["sound"] = self.sound
        save_config(self.cfg)
        self._refresh_sound_btn()
        if not self.sound:
            self._audio_stop()
        elif self.playing and self.frames is not None:
            self._audio_start(self.frame_idx / self.frames.fps)

    def _audio_start(self, at: float) -> None:
        self._audio_stop()
        if not (self.sound and self.ffplay and self.video_path):
            return
        cmd = [self.ffplay, "-nodisp", "-autoexit", "-vn", "-loglevel", "quiet",
               "-ss", f"{max(0.0, at):.3f}", self.video_path]
        kwargs = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL,
                  "stderr": subprocess.DEVNULL}
        if os.name == "nt":
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        try:
            self.audio = subprocess.Popen(cmd, **kwargs)
            self.audio_suspended = False
        except OSError as exc:
            self.audio = None
            self.set_msg(f"Audio failed: {exc}", ERR)

    def _audio_stop(self) -> None:
        proc, self.audio = self.audio, None
        self.audio_suspended = False
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=0.5)
            except Exception:  # noqa: BLE001
                try:
                    proc.kill()
                except Exception:  # noqa: BLE001
                    pass

    def _audio_set_suspended(self, suspend: bool) -> None:
        proc = self.audio
        if proc is None or proc.poll() is not None or self.audio_suspended == suspend:
            return
        try:
            if os.name == "nt":
                import ctypes
                kernel32 = ctypes.windll.kernel32
                handle = kernel32.OpenProcess(0x0800, False, proc.pid)  # PROCESS_SUSPEND_RESUME
                if handle:
                    try:
                        if suspend:
                            ctypes.windll.ntdll.NtSuspendProcess(handle)
                        else:
                            ctypes.windll.ntdll.NtResumeProcess(handle)
                    finally:
                        kernel32.CloseHandle(handle)
            else:
                os.kill(proc.pid, signal.SIGSTOP if suspend else signal.SIGCONT)
            self.audio_suspended = suspend
        except OSError:
            pass

    # -- keyboard link -------------------------------------------------------
    def _start_connect(self) -> None:
        self.connect_inflight = True
        calibration = load_calibration()

        def worker() -> None:
            kb = None
            try:
                kb = ev.open_keyboard()
                codes = ev.decode_key_table(kb.read_key_table())
                live_of_cell, guessed, _free = ev.build_mapping(codes, calibration)
                kb.ensure_custom_mode()
                self.events.put(("connected", kb, live_of_cell, guessed))
            except Exception as exc:  # missing hidapi, HID timeout, refused write...
                if kb is not None:
                    kb.close()
                self.events.put(("connect_failed", str(exc)))

        threading.Thread(target=worker, daemon=True).start()

    def _drop_connection(self) -> None:
        if self.kb is not None:
            self.kb.close()
        self.kb = None
        self.live_of_cell = []
        self.next_connect = time.monotonic() + RECONNECT_S
        self.set_status("● keyboard offline — retrying…", ERR)

    def _push(self, mask: int, now: float | None = None, force: bool = False) -> None:
        if self.kb is None or not self.live_of_cell:
            return
        buf = ev.build_live_buffer(mask, self.fg_perm, self.bg_perm, self.live_of_cell)
        try:
            self.kb.set_live(buf, force=force)
            self.last_push = time.monotonic() if now is None else now
        except (OSError, TimeoutError, ev.EvisionError):
            self._drop_connection()

    # -- matrix preview ------------------------------------------------------
    def _layout_preview(self) -> None:
        canvas = self.preview
        width = max(canvas.winfo_width(), 1)
        cols, rows = ev.COLS, ev.ROWS
        gap = self._px(4)
        pad = self._px(8)
        cell = min(self._px(30), (width - 2 * pad - gap * (cols - 1)) // cols)
        cell = max(cell, self._px(8))
        total_w = cols * cell + (cols - 1) * gap
        total_h = rows * cell + (rows - 1) * gap
        x0 = max(pad, (width - total_w) // 2)
        y0 = pad
        canvas.configure(height=total_h + 2 * pad)
        canvas.delete("all")
        self.cells = []
        self.cell_size = cell
        for r in range(rows):
            for c in range(cols):
                x = x0 + c * (cell + gap)
                y = y0 + r * (cell + gap)
                item = canvas.create_rectangle(x, y, x + cell, y + cell, width=0, fill=CARD)
                self.cells.append((item, r * cols + c))
        self._render_matrix(self.current_mask())

    def _render_matrix(self, mask: int) -> None:
        fg, bg = self.cfg["fg"], self.cfg["bg"]
        for item, bit in self.cells:
            self.preview.itemconfigure(item, fill=fg if (mask >> bit) & 1 else bg)

    def current_mask(self) -> int:
        if self.frames is not None:
            return self.frames.masks[self.frame_idx]
        return ev.frame_mask(IDLE_PATTERN)

    # -- timeline ------------------------------------------------------------
    def _on_timeline_resize(self) -> None:
        width = self.timeline.winfo_width()
        if width != self.tl_width:
            self.tl_width = width
            self._draw_timeline()

    def _draw_timeline(self) -> None:
        canvas = self.timeline
        canvas.delete("all")
        self.tl_fill = self.tl_head = None
        width = max(canvas.winfo_width(), 1)
        margin = self._px(10)
        if self.frames is None:
            canvas.create_text(width // 2, self._px(38), text="no video loaded", fill=MUTED, font=self.font)
            return
        cols, rows = self.frames.width, self.frames.height
        fg, bg = self.cfg["fg"], self.cfg["bg"]
        mc = max(1, self._px(3))
        mg = max(1, self._px(1))
        thumb_w = cols * mc + (cols - 1) * mg
        thumb_h = rows * mc + (rows - 1) * mg
        spacing = self._px(10)
        n = max(1, (width - 2 * margin + spacing) // (thumb_w + spacing))
        indices = video.sample_indices(self.frames.count, n)
        top = self._px(10)
        for k, fi in enumerate(indices):
            x = margin + k * (thumb_w + spacing)
            mask = self.frames.masks[fi]
            for r in range(rows):
                for c in range(cols):
                    lit = (mask >> (r * cols + c)) & 1
                    canvas.create_rectangle(
                        x + c * (mc + mg), top + r * (mc + mg),
                        x + c * (mc + mg) + mc, top + r * (mc + mg) + mc,
                        width=0, fill=fg if lit else bg)
        bar_y = top + thumb_h + self._px(10)
        x0 = margin
        x1 = max(x0 + 1, margin + (len(indices) - 1) * (thumb_w + spacing) + thumb_w)
        self.tl_span = (x0, x1)
        self.tl_bar_y = bar_y
        canvas.create_rectangle(x0, bar_y, x1, bar_y + self._px(4), width=0, fill=BORDER)
        self.tl_fill = canvas.create_rectangle(x0, bar_y, x0 + 1, bar_y + self._px(4), width=0, fill=ACCENT)
        self.tl_head = canvas.create_line(x0, top - self._px(4), x0, bar_y + self._px(8),
                                          fill=TEXT, width=self._px(2))
        self._update_progress()

    def _update_progress(self) -> None:
        frames = self.frames
        if frames is None:
            self.timer_label.configure(text="0:00 / 0:00")
            self.frame_label.configure(text="no video")
            return
        total = frames.duration
        elapsed = self.frame_idx / frames.fps if frames.fps else 0.0
        self.timer_label.configure(text=f"{fmt_time(elapsed)} / {fmt_time(total)}")
        self.frame_label.configure(text=f"frame {self.frame_idx + 1} / {frames.count}")
        frac = self.frame_idx / max(1, frames.count - 1)
        if self.tl_fill is not None and self.tl_head is not None:
            x0, x1 = self.tl_span
            x = x0 + frac * (x1 - x0)
            self.timeline.coords(self.tl_fill, x0, self.tl_bar_y, max(x0 + 1, x), self.tl_bar_y + self._px(4))
            self.timeline.coords(self.tl_head, x, self._px(6), x, self.tl_bar_y + self._px(8))

    # -- video ---------------------------------------------------------------
    def _open_video(self) -> None:
        current = Path(self.video_path) if self.video_path else MEDIA_DIR
        initial = current if current.is_dir() else current.parent
        path = filedialog.askopenfilename(
            parent=self.root, title="Open video", initialdir=str(initial),
            filetypes=[("Video files", "*.mp4 *.mkv *.webm *.mov *.avi *.m4v"), ("All files", "*.*")])
        if path:
            self.load_video(path)

    def load_video(self, path: str) -> None:
        if self.loading:
            return
        self.loading = True
        self.playing = False
        self._audio_stop()
        self.btn_play.configure(text="Play", state="disabled")
        self.btn_restart.configure(state="disabled")
        self.set_msg(f"Loading {Path(path).name}…")

        def worker() -> None:
            try:
                frames = video.load_frames(path, ev.COLS, ev.ROWS)
            except Exception as exc:  # ffmpeg missing, bad file, no frames...
                self.events.put(("video_error", str(exc)))
                return
            self.events.put(("video", frames, path))

        threading.Thread(target=worker, daemon=True).start()

    def _on_video_loaded(self, frames: video.Frames, path: str) -> None:
        self.loading = False
        self.frames = frames
        self.video_path = path
        self.frame_idx = 0
        self.playing = False
        self.cfg["video"] = path
        save_config(self.cfg)
        self.btn_play.configure(text="Play", state="normal")
        self.btn_restart.configure(state="normal")
        self._draw_timeline()
        mask = self.current_mask()
        self._render_matrix(mask)
        self._push(mask, force=True)
        self._update_progress()
        self.set_msg(f"{Path(path).name}: {frames.count} frames at {frames.fps:.0f} fps, "
                     f"{fmt_time(frames.duration)} long.", OK)

    def _toggle_play(self) -> None:
        if self.frames is None or self.loading:
            return
        if self.playing:
            self.playing = False
            self.frame_idx = self._index_at(time.monotonic())
            self._audio_set_suspended(True)
            self.btn_play.configure(text="Play")
            self._update_progress()
        else:
            if self.frame_idx >= self.frames.count - 1:
                self.frame_idx = 0
                self._audio_stop()
            self.t0 = time.monotonic() - self.frame_idx / self.frames.fps
            self.playing = True
            if self.audio is not None and self.audio.poll() is None and self.audio_suspended:
                self._audio_set_suspended(False)
            else:
                self._audio_start(self.frame_idx / self.frames.fps)
            self.btn_play.configure(text="Pause")

    def _restart(self) -> None:
        if self.frames is None or self.loading:
            return
        self.frame_idx = 0
        self.t0 = time.monotonic()
        self._audio_stop()
        if self.playing:
            self._audio_start(0.0)
        self._show_frame(0, push=True)
        if not self.playing:
            self._update_progress()

    def _index_at(self, now: float) -> int:
        if self.frames is None:
            return 0
        return min(int(max(0.0, now - self.t0) * self.frames.fps), self.frames.count - 1)

    def _show_frame(self, idx: int, push: bool, now: float | None = None) -> None:
        self.frame_idx = idx
        mask = self.frames.masks[idx]
        self._render_matrix(mask)
        if push:
            self._push(mask, now)
        self._update_progress()

    def _finish_playback(self) -> None:
        self.playing = False
        self._audio_stop()
        self.frame_idx = self.frames.count - 1 if self.frames else 0
        self.btn_play.configure(text="Play")
        self._update_progress()

    # -- main loop -----------------------------------------------------------
    def _drain_events(self) -> None:
        while True:
            try:
                event = self.events.get_nowait()
            except queue.Empty:
                return
            kind = event[0]
            if kind == "connected":
                _, kb, live_of_cell, guessed = event
                self.connect_inflight = False
                self.kb = kb
                self.live_of_cell = live_of_cell
                self.set_status(f"● {kb.name} — {ev.LED_COUNT} LEDs", OK)
                self._push(self.current_mask(), force=True)
            elif kind == "connect_failed":
                self.connect_inflight = False
                self.next_connect = time.monotonic() + RECONNECT_S
                self.set_status("● keyboard offline — retrying…", ERR)
            elif kind == "video":
                self._on_video_loaded(event[1], event[2])
            elif kind == "video_error":
                self.loading = False
                self.btn_play.configure(state="normal" if self.frames is not None else "disabled")
                self.btn_restart.configure(state="normal" if self.frames is not None else "disabled")
                self.set_msg(f"Video error: {event[1]}", ERR)

    def _poll(self) -> None:
        self._drain_events()
        now = time.monotonic()
        if self.kb is None and not self.connect_inflight and now >= self.next_connect:
            self._start_connect()
        if self.kb is not None and self.kb._sent is not None and now - self.kb.last_live > KEEPALIVE_S:
            try:
                self.kb.keepalive()
            except (OSError, TimeoutError, ev.EvisionError):
                self._drop_connection()
        frames = self.frames
        if self.playing and frames is not None:
            idx = self._index_at(now)
            if idx != self.frame_idx:
                self.frame_idx = idx
                mask = frames.masks[idx]
                self._render_matrix(mask)
                if self.kb is not None and (now - self.last_push) >= 1.0 / self.fps:
                    self._push(mask, now)
                self._update_progress()
            if (now - self.t0) * frames.fps >= frames.count:
                self._finish_playback()
        self.root.after(TICK_MS, self._poll)

    def _on_close(self) -> None:
        self.playing = False
        self._audio_stop()
        if self.kb is not None:
            self.kb.end_live()
            self.kb.close()
        self.root.destroy()


def main() -> None:
    parser = argparse.ArgumentParser(description="Mitra Bad Apple desktop app")
    parser.add_argument("video", nargs="?", help="video file to load on start")
    args = parser.parse_args()
    root = tk.Tk()
    App(root, video_path=args.video)
    root.mainloop()


if __name__ == "__main__":
    main()
