# mitra-bad-apple

Desktop app that plays Bad Apple!! on a Redragon Mitra RGB keyboard (EVision `320F:5000`) as per-key RGB frames. It talks to the keyboard's vendor HID interface directly — no OpenRGB, and no flash writes while playing: frames go to the keyboard's RAM with command `0x12`, only changed 56-byte chunks are sent, and the last frame is refreshed every ~120 ms (the keyboard drops live colors when idle).

## What it does

- **White / Black color pickers** — visual foreground/background colors; the channel order (default **GRB**) maps them to the board's green/red/blue wiring.
- **Channel order** — RGB / GRB / BRG / GBR / RBG / BGR (default GRB, verified on the tested unit).
- **FPS** — 5 / 8 / 10 / 12 / 15 / 20 / 24 / 30 (default 15). Frames are paced by a wall clock and dropped when behind; unchanged frames send nothing.
- **Video** — ffmpeg decodes the file into a 90x6 sampling raster (0.25 key unit per column); each key reads the pixel at its own centre. Play / Pause / Restart, timer, frame counter.
- **Audio** — the video's audio plays through `ffplay` (ships with ffmpeg) on the same wall clock;
  `AUDIO` toggle (On/Off, persisted). Pause suspends the ffplay process, resume continues where it stopped,
  restart reseeks with `-ss`, end/close kills it. No ffplay on PATH: toggle shows `n/a` and playback is silent.
- **Timeline** — evenly spaced frame thumbnails, playhead and progress bar.
- **Key map** — the 106 keys with an LED are drawn at their real positions (ABNT2 geometry in 1u key units: 22.5 x 6, wide keys like Tab, Caps, Enter, Shift, Space and numpad; the extra `/ ?` key left of the shorter right Shift). Preview and timeline show the keyboard's real shape.

## Requirements

- Python 3.10+ with tkinter (Arch: `tk`, Debian/Ubuntu: `python3-tk`)
- hidapi for Python (`pip install hidapi`, Arch: `python-hidapi`)
- `ffmpeg`, `ffprobe` and `ffplay` on PATH (the audio uses ffplay)
- An EVision keyboard on its vendor HID collection (usage page `0xFF1C`): VID `0x320F` (PIDs 5000/502A/505B/5064/5078/5084) or `0x0C45` (5004/5104/5204/652F/7672/7698/8520)
- Linux: permission for the hidraw node, e.g. `/etc/udev/rules.d/60-mitra-bad-apple.rules`:
  `KERNEL=="hidraw*", ATTRS{idVendor}=="320f", ATTRS{idProduct}=="5000", MODE="0660", TAG+="uaccess"`
  then `udevadm control --reload && udevadm trigger` (replug the keyboard)
- Close the official Redragon software while streaming; it competes for the device.
- Video file, e.g. `media/bad_apple.mp4` (not committed — copyright, `*.mp4` is gitignored)

## Run

```sh
python app.py                      # reloads the last video from config.json
python app.py media/bad_apple.mp4
```

## Key map

`KEY_LAYOUT` in `evision.py` holds the ABNT2 Mitra geometry: `(key code, x, width)` per key row, 106 keys over 22.5 x 6 key units. Key-table entries without a visible LED on this board (media, volume, Fn-layer, `IntlHash`, `NumpadComma`, vendor) are left out; the firmware's `NumpadDecimal` entry is the numpad `,` key. Another keyboard sharing the same VID:PID may use a different layout — edit `KEY_LAYOUT` for it.

## Tests and hardware-free run

```sh
python -m unittest tests.test_core -v          # 21 checks, no hardware needed
sudo python3 tools/fake_keyboard.py --log /tmp/fake.jsonl   # Linux only: virtual EVision keyboard via kernel uhid
```

The fake keyboard answers the protocol reads with a real ABNT2 key table and logs every live-color write, so the app can be driven end to end on a machine without the board.

## Protocol notes

- 64-byte HID reports, report id 4: `[0]=4 [1..2]=checksum of bytes 3..63 (LE) [3]=cmd [4]=size [5..6]=offset (LE) [7]=status [8..]=data (<= 56 bytes)`
- `0x05` / `0x06`: read / write config (key table at `0xC0`, 128 entries x 3 bytes); `0x01` / `0x02`: begin / end config writes
- `0x12`: live colors — 128 slots x 3 bytes in key-table order, RAM only; `0x13`: end live colors
- Flash custom colors (`0x11`) exist but are slow (~22 ms per packet) and wear the flash, so animation never uses them. On connect the app switches the lighting mode to Custom (`0x14`) once if needed, then only streams `0x12`.
- The published OpenRGB "EVision" matrix map (23x6, 104 cells) is not the LED grid; the real grid is 21x6 and every one of the 126 LEDs can be addressed in the live order.

## Files

| File | Purpose |
|---|---|
| `app.py` | Tkinter UI, playback loop, timeline, config |
| `evision.py` | HID protocol, key table decode, key geometry, live buffer + changed-chunk deltas |
| `video.py` | ffmpeg decode to 21x6 binary frames |
| `tools/fake_keyboard.py` | virtual EVision keyboard via Linux uhid |
| `tests/test_core.py` | 21 stdlib unittest checks |
| `PROGRESS.md`, `ROADMAP.md` | what is verified and what remains |

## Limits

- Display resolution is the 106 key LEDs stretched over the keyboard's 3.75:1 key field; frames are coarse by design. The extra numpad `.` key has no LED slot on this board and stays dark.
- Max 30 fps, paced by the wall clock; the live array has 128 slots, 106 of them visible key LEDs.
- The color chooser is the native tkinter dialog.
- Audio sync is wall-clock based: ffplay spawn latency (~100-200 ms) can make audio trail the picture slightly.

## License

MIT
