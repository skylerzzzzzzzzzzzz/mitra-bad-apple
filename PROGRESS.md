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
- [x] 126 LEDs in one MATRIX zone, 23 columns x 6 rows (138 cells, 126 LED
  indices, `None` gaps). Fetched live from the SDK (`zone.matrix_map`), not
  hardcoded.
- [x] Per-key colors work through OpenRGB: active mode set to `Custom`,
  per-LED update accepted; state read back from the SDK matched the intended
  pattern (60 white cells on black). Physical result confirmed by the user.
- Note: the user reports the board's LED order is GRB (green/red swapped against
  standard RGB) and is not sure whether it is constant. OpenRGB's EVision
  controller sends bytes as R,G,B; the app therefore applies a configurable
  channel order (default GRB) before sending.

## Transport: OpenRGB SDK

- [x] OpenRGB runs on this Windows host with the SDK server on `127.0.0.1:6742`
  and detects the keyboard as device 1 (`EVision Keyboard 320F:5000`).
- [x] Web prototype proved `set_custom_mode` + per-LED updates through
  `openrgb-python` (protocol 4).
- [ ] Own stdlib client (`openrgb_sdk.py`) replacing the `openrgb-python`
  dependency: handshake, controller discovery, matrix parse, `Custom` mode,
  `UpdateLEDs`.

## Web prototype (removed)

- [x] `server.py` + `ui.html`: local HTTP control panel with two color pickers
  and a test frame; verified end to end on Windows (status API, colors API,
  SDK read-back) and in a browser screenshot. Superseded by the desktop app and
  deleted from the repo (history keeps it) because the user wants a real app,
  not a localhost page.

## Desktop app (target design)

- Tkinter (stdlib) so it runs on Windows and Linux with no pip dependencies;
  needs `python3-tk` and `ffmpeg` on Linux, ffmpeg on Windows.
- Files: `app.py` (UI + playback), `openrgb_sdk.py` (SDK client), `video.py`
  (ffmpeg decode), `tools/fake_openrgb.py` (mock SDK server for tests/VM),
  `tests/test_core.py`.
- [ ] SDK client
- [ ] Video decode into binary frame masks
- [ ] UI: color pickers, live matrix preview, timeline strip, timer, playback
- [ ] Tests

## Platform verification

- [ ] Windows + real keyboard: Bad Apple playback through the app, SD
  read-back of pushed frames, colors checked on the board by the user.
- [x] Arch Linux QEMU VM available (Plasma/Wayland, ssh port 2223, wrapper
  `~/vm-arch/vm.sh`), `python3` 3.14 + `tk` installed, `ffmpeg` present, no
  OpenRGB (the real keyboard can only attach to Windows, so the VM uses the
  fake SDK server to assert what the app sends).

## Known limits

- Frame rate is bounded by the keyboard firmware; target 12-15 fps, 30 fps is
  not expected from the stream.
- Playback resolution is the 23x6 LED matrix.
- Bad Apple video file is not committed (copyright); `media/` is gitignored.
