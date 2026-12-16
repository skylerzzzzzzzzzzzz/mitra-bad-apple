# mitra-bad-apple

Streams [Bad Apple!!](https://en.wikipedia.org/wiki/Bad_Apple!!) as per-key RGB frames to a Redragon Mitra RGB keyboard, using OpenRGB's SDK as the transport. No firmware changes needed.

## Hardware notes

- Tested unit enumerates as `320F:5000` "EVision Keyboard" (manufacturer Evision, USB rev 1.07): 126 LEDs in a 23x6 matrix, handled by OpenRGB's standard EVision controller (VID `0x320F`), not the EVision V2 controller.
- Older K551RGB revisions enumerate as `0C45:5004` (Sonix VID) and are handled by the same OpenRGB controller.
- Single-color Mitra variants (K551-1, K551-W) cannot do per-key colors.

## Current state

- `server.py` + `ui.html`: local control panel with two color pickers — "white" (foreground, lit pixels) and "black" (background, off pixels) — a live preview of the test frame on the keyboard matrix, and an Apply button that pushes the test frame to the keyboard and saves the colors to `config.json`.
- Video playback is not written yet. The player will read `fg`/`bg` from `config.json` and stream frames.

## Running the control panel

Requirements: Python 3.10+, `openrgb-python`, and OpenRGB running with its SDK server on `127.0.0.1:6742` (the default).

```sh
python -m pip install openrgb-python
python server.py          # UI at http://127.0.0.1:8765/
python server.py --check  # validates the test frame against the LED matrix (no writes)
```

Close the official Redragon software while streaming; it competes for the device.

## Limits

- Resolution is the LED matrix (23x6), so frames are coarse by design.
- Frame rate will be limited by how fast the firmware accepts full-frame updates (target 12-15 fps; 30 fps for the stream is not expected).

## License

MIT
