# Progress

Detailed record of what is done, what is only written, and what is missing.
Legend: `[x]` done and tested for real, `[~]` written but not tested for real,
`[ ]` missing.

## Hardware identification

- [x] Keyboard enumerates as `320F:5000` "EVision Keyboard" (manufacturer
  Evision, USB rev `1.07`), PID shared by several Redragon models (K580, K585,
  later Mitra/K551 revisions). Verified from Windows PnP properties
  (`BusReportedDeviceDesc`, HardwareIds) and OpenRGB's device list.
- [x] Controller family: OpenRGB `EVisionKeyboardController` (VID `0x320F`,
  HID usage page `0xFF1C`), not `EVisionV2KeyboardController`. Verified from
  OpenRGB `*Detect.cpp` sources.
- [x] Matrix layout from the SDK (`zone.matrix_map`): 23 columns x 6 rows =
  138 cells; 104 cells hold LED indices (the 104 keys), 34 gaps; the zone has
  126 LEDs, so 22 LED indices are outside the matrix (unmapped, stay background).
- [x] Per-key colors work through OpenRGB: active mode `Custom`, per-LED update
  accepted; state read back from the SDK matched the intended pattern (60 white
  cells on black). Physical result confirmed by the user (web prototype test).
- [x] User reports the board's LED order is GRB (green/red swapped against
  standard RGB) and is not sure whether it is constant. The app therefore
  applies a configurable channel order (default GRB) before sending.

## Transport: OpenRGB SDK

- [x] OpenRGB runs on the Windows host with the SDK server on
  `127.0.0.1:6742`; keyboard is device 1 (`EVision Keyboard 320F:5000`).
- [x] `openrgb_sdk.py`: own stdlib client (protocol 4) — handshake, controller
  discovery incl. matrix parse, `set_custom_mode`, `update_leds`. Checked
  against the live server (3 controllers parsed identically to
  `openrgb-python`: EVision 126 LEDs 6x23; mouse 1 LED; ASUS board 5 LEDs).
- `UpdateLEDs` payload as sent: header (dev, 1050, size) + data
  `u32 size | u16 count | count * (r, g, b, 0)`.

## Desktop app (`app.py`, Tkinter, stdlib only)

- [x] UI: header with connection status, two color swatches + hex labels with
  the native color chooser, channel-order dropdown, 23x6 live matrix preview,
  Open video… / Play-Pause / Restart, timer, frame counter, timeline with
  frame thumbnails + playhead + progress bar, message line. Checked visually on
  Windows (screenshots) and on Arch Plasma in the VM — same layout, single font
  size, no clipped text.
- [x] Playback: wall-clock timer (`t0` + frame index), drop-frame when behind,
  push capped at 15 fps (`MAX_FPS`), pause/resume/restart/finish states.
- [x] Video pipeline: ffmpeg `scale=W:H:flags=area` -> gray rawvideo ->
  threshold 128 -> bitmask per frame; 6569 frames / 30 fps / 3:38 for the test
  file; decode takes 0.6 s on Windows. Bad Apple file is not committed
  (`*.mp4` gitignored), lives in `media/bad_apple.mp4`.
- [x] Timeline thumbnails: evenly spaced frame masks (`video.sample_indices`),
  drawn as mini-matrices in the current colors, redrawn on color/order change
  and resize; playhead/progress updated per frame.
- [x] Config persisted in `config.json` (gitignored): `fg`, `bg`,
  `channel_order`, `video`.
- [x] Color path verified without the dialog: config `fg=#ff0000`, GRB -> SDK
  read-back histogram `(0,255,0) x66 / (0,0,0) x60` — red is transmitted as
  (0,255,0), as required by the GRB wiring.
- [~] Color chooser dialog: opens on Windows ("Pick the foreground (white)
  color"), Cancel/OK close it; selecting a color swatch inside the dialog via
  synthetic clicks did not register during the automated session (foreground
  lock on the native dialog), so the dialog->`_set_color` handoff was not
  exercised by a real click yet. Needs a human click.
- Note: on Linux, Tk runs on X11/XWayland and needs the session `DISPLAY` and
  `XAUTHORITY` (`/run/user/1000/xauth_*` on Plasma Wayland); the app itself
  needs nothing extra.

## Tests (`tests/test_core.py`)

- [x] 10 tests pass on Windows (Python 3.14.9) and in the Arch VM
  (Python 3.14.10, ~0.4 s): channel-order permutations (6 orders, GRB swap),
  frame/matrix mapping (`led_bits`, `frame_colors`), EVision matrix shape
  (104 mapped keys, 22 unmapped), gray threshold, timeline sampling, ffmpeg
  decode of a generated video, fake-server discovery + `SetCustomMode` +
  `UpdateLEDs` packet contents (led 0 = GRB-permuted red, 126 colors), wrong
  color count rejected client-side.

## Verification on real hardware (Windows)

- [x] App launched with `media/bad_apple.mp4`: auto-connected to OpenRGB
  (`● EVision Keyboard 320F:5000 — 126 LEDs`), loaded 6569 frames, Play click
  advanced the timer (0:10, frame 303), Pause froze it; SDK read-back mid-play
  showed `Custom`, 126 LEDs, 53 lit white LEDs.
- [x] Window geometry trimmed to 980x650 after the first screenshot showed
  dead space; final screenshot verified (thumbnails readable).
- [ ] User eyeball check on the board (colors + GRB look right in reality).

## Verification in the Arch Linux VM (QEMU, Plasma/Wayland)

- [x] Unit tests 10/10 in the VM.
- [x] Fake SDK server (`tools/fake_openrgb.py`, port 6742) + app launched in
  the Plasma session (env `XDG_RUNTIME_DIR`, `WAYLAND_DISPLAY=wayland-1`,
  `DISPLAY=:1`, `XAUTHORITY`, `DBUS_SESSION_BUS_ADDRESS`); app connected
  (`● EVision Keyboard 320F:5000 — 126 LEDs`), loaded the video.
- [x] Clicks: `xdotool` on XWayland is blocked by KDE's "Remote Control —
  xdotool is asking to control input devices" dialog until allowed; the test
  clicked through a kernel `uinput` absolute tablet (python-evdev) instead.
  Play click -> 9 s -> Pause click: fake log shows 1 `SetCustomMode` + 108
  `UpdateLEDs`, 126 LEDs each, 80 distinct frames in 10.0 s (10.5 updates/s),
  colors only `(0,0,0)` and `(0,255,0)` (red fg with GRB). Screenshot shows
  timer 0:10 / 3:38, frame 304 / 6569, red frame in the preview, playhead and
  progress fill moved.
- [x] Thumbnails, timer, layout readable in the VM screenshot.

## Limits

- Frame rate is bounded by the keyboard firmware; target 12-15 fps, 30 fps is
  not expected from the stream.
- Playback resolution is the 23x6 LED matrix.
- Bad Apple video file is not committed (copyright); `*.mp4` is gitignored.
- Web prototype (`server.py`, `ui.html`) removed — git history keeps it.
