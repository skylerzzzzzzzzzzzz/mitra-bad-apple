# mitra-bad-apple

Desktop app that plays Bad Apple!! on a Redragon Mitra RGB keyboard as per-key RGB frames. Colors, channel order, video, timeline and timer live in one dark Tkinter window; OpenRGB (SDK server) is the transport under the hood.

## What it does

- **White / Black color pickers** — pick the foreground (lit pixels) and background (off pixels) colors; changes are pushed to the keyboard right away and saved to `config.json`.
- **Channel order** — the board's LEDs are wired GRB on the tested unit (green/red swapped against RGB) and that can differ per unit. All six orders are selectable (RGB, GRB, BRG, GBR, RBG, BGR), default GRB.
- **Video playback** — ffmpeg decodes the video into binary frames on the keyboard's LED matrix (23x6, 104 key LEDs + 22 LEDs outside the matrix). Play/Pause/Restart, wall-clock timer, drop-frame pacing capped at 15 fps for the firmware.
- **Timeline** — evenly spaced frame thumbnails across the bottom, with a playhead and progress bar showing how far playback got, plus elapsed/total time and the frame counter.
- Idle state shows a test frame so colors can be tuned before loading a video.

## Hardware notes

- Tested unit enumerates as `320F:5000` "EVision Keyboard" (manufacturer Evision, USB rev 1.07), handled by OpenRGB's standard EVision controller (VID `0x320F`), not the EVision V2 controller. 126 LEDs: 104 in the 23x6 matrix map, 22 not mapped.
- Older K551RGB revisions enumerate as `0C45:5004` (Sonix VID), handled by the same OpenRGB controller.
- Single-color Mitra variants (K551-1, K551-W) cannot do per-key colors.
- Close the official Redragon software while streaming; it competes for the device.

## Requirements

- Python 3.10+ with tkinter (`tk` on Arch, `python3-tk` on Debian/Ubuntu).
- `ffmpeg` and `ffprobe` on PATH.
- OpenRGB running with its SDK server on `127.0.0.1:6742` (the default).
- A Bad Apple video file, e.g. `media/bad_apple.mp4` (not committed — copyright; `*.mp4` is gitignored).

## Run

```sh
python app.py                     # opens the app, reloads the last video from config.json
python app.py media/bad_apple.mp4 # opens the app with a video
python app.py --port 6742         # OpenRGB SDK server port (default 6742)
```

## Tests

```sh
python -m unittest tests.test_core -v
```

10 checks, no keyboard required: channel-order permutations, matrix/frame mapping, ffmpeg decode, SDK client against the fake server.

## No keyboard attached? Use the fake server

```sh
python tools/fake_openrgb.py --port 6742 --log fake.jsonl
python app.py media/bad_apple.mp4
```

Serves a synthetic EVision controller (23x6, 126 LEDs) and logs every `SetCustomMode`/`UpdateLEDs` packet with its colors — the app then runs on preview + mock transport. Used to verify the Linux build in a VM.

## Files

| File | Purpose |
|---|---|
| `app.py` | Tkinter app: UI, playback loop, timeline, config |
| `openrgb_sdk.py` | minimal stdlib OpenRGB SDK client (protocol 4) |
| `video.py` | ffmpeg decode to binary frame masks |
| `tools/fake_openrgb.py` | fake SDK server for VMs and tests |
| `tests/test_core.py` | stdlib unittest suite |
| `PROGRESS.md`, `ROADMAP.md` | what is done/verified and what remains |

## Limits

- Resolution is the LED matrix (23x6); frames are coarse by design.
- Streaming is capped at 15 fps (`MAX_FPS`) and drops frames when behind; 30 fps is not expected from the board.
- The color chooser is the native tkinter dialog; there is no inline color editor.

## License

MIT
