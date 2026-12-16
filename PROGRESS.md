# Progress

Detailed record of what is done, what is only written, and what is missing.
Legend: `[x]` done and tested for real, `[~]` written but not tested for real,
`[ ]` missing.

## Hardware identification

- [x] Keyboard enumerates as `320F:5000` "EVision Keyboard" (product "RGB
  Keyboard", manufacturer Evision, USB rev `1.07`), ABNT2 full-size layout
  (user confirmed), 107 keys. Vendor HID collection: interface 1, usage page
  `0xFF1C`, usage `0x92`, report id 4, 63-byte in/out reports.
- [x] Controller family: `EVisionKeyboardController` (layout 1: config header
  at 0, key table at `0xC0`, 128 entries x 3 bytes).
- [x] Key table read from the board (cmd 0x05 @0xC0, 384 bytes): 106 visible
  keys, 7 modifiers, 4 media usages, Fn, 8 vendor entries `d0 a2 01..08`, 2
  empty slots -> 126 non-empty entries.
- [x] Live (RAM) colors, command `0x12`, work on this board: a hold with all
  128 slots set made every key light in one color (user confirmed), writes
  ACK with status 0.
- [x] Channel order GRB confirmed by the user ("grb ta certo"); default GRB.

## Key map: real ABNT2 geometry

- [x] Single-slot probing on the board (user reports the lit key): slot 0 ->
  Esc, slot 21 -> left Alt, slot 100 -> the ABNT2 `?` key, slots 110 / 118 ->
  numpad `0` / numpad `,`, slots 127 (NumpadComma entry) and 106 (IntlHash
  entry) -> nothing. All 21 unlabelled slots together -> only the `?` key.
- [x] The published 21-column OpenEVision table is a *topological* key list
  (one cell per key in row order, wide keys as one cell), not a metric LED
  grid; using it as a raster sheared the picture across the real keys and its
  21 unnamed cells matched no LED (this caused colours on random keys).
- [x] `KEY_LAYOUT` in `evision.py`: real key geometry for the ABNT2 Mitra,
  (code, x, width) per key row in 1u units over 22.5 x 6 units, 106 keys;
  ABNT2 specifics: `Intl1` = `/ ?` key at row 4 x 12.25 (w 1) with the right
  Shift shortened to 1.75u, ISO tall Enter at x 13.5 (w 1.5), numpad `,` is
  the `NumpadDecimal` entry, `?`-less extras absent. Keys whose key-table
  entry has no visible LED (Intl2-5, Lang1-2, media, volume, IntlHash,
  NumpadComma, vendor) are not in the table and never written.
- [x] Video frames decode into a 90 x 6 sampling raster (0.25 key unit per
  column); every key reads the pixel at its own centre (`KEY_BITS`), so the
  picture follows the physical key positions (wide keys, gaps, numpad).
- [x] Preview and timeline draw the real keyboard shape: per-key rectangles
  with real widths/gaps for the preview; timeline thumbnails are PhotoImages
  built from a pixel -> key-bit map (braced row lists; Tk fills a flat list
  one pixel per row otherwise).
- [x] First attempt at a per-key 21x6 raster + `tools/calibrate.py` +
  `layout.json` + `DEFAULT_CALIBRATION` removed (obsolete).

## Transport: direct vendor HID (OpenRGB removed)

- [x] `evision.py`: hidapi transport, 64-byte packet build with 16-bit
  checksum, request/reply matching on cmd+offset, config read/write, key table
  read, Custom mode switch (one 8-byte config write only when mode != 0x14),
  live colors with changed-56-byte-chunk deltas, keepalive, end live.
- [x] No flash writes during playback (command 0x11 writes flash at ~22 ms per
  packet and would wear it; only `0x12` RAM writes are used).
- [x] OpenRGB path (`openrgb_sdk.py`, `tools/fake_openrgb.py`) deleted; the app
  no longer needs an OpenRGB server.
- [x] `build_keys(codes)`: keys mapped by key code (not by cell order), unknown
  and repeated codes dropped; `build_live_buffer(mask, fg, bg, keys)` fills bg
  on all 128 slots and fg on the keys whose raster bit is set; `idle_mask()`
  oval for the panel preview.

## Desktop app (`app.py`, Tkinter)

- [x] UI: status pill, color swatches, channel-order dropdown, FPS dropdown
  (5/8/10/12/15/20/24/30, persisted), AUDIO toggle, keyboard-shaped preview,
  Open video / Play / Restart, timer, frame counter, timeline with
  keyboard-shaped thumbnails + playhead + progress bar, message line.
- [x] Delta streaming: buffer = 384 bytes (128 slots x 3); only chunks whose
  bytes changed vs the last sent buffer are written; identical frames send
  nothing; while idle the last buffer is re-sent every 0.12 s (keepalive).
- [x] Playback paced by wall clock with drop-frame; push rate capped by the FPS
  setting.
- [x] Verified on Windows: loaded 6569 frames, Play/Pause via real click
  (0:06, frame 188/6569), preview shows the Bad Apple frame on real key shapes,
  timeline thumbnails show keyboard silhouettes, status
  `RGB Keyboard 320F:5000 — 106 LEDs`, no errors. Live read-back is not
  possible over HID (visual check on the board is the user's).
- [x] App closes with `0x13` (end live) and closes the HID handle.

## Audio (synchronized ffplay child)

- [x] `AUDIO` toggle in the UI (On/Off, persisted as `sound` in config.json;
  `n/a` and disabled when ffplay is missing); default On.
- [x] Play spawns `ffplay -nodisp -autoexit -vn -loglevel quiet -ss <elapsed>
  <video>` as a child (no console window on Windows); Pause suspends it
  (Windows: NtSuspendProcess via PROCESS_SUSPEND_RESUME; POSIX: SIGSTOP),
  resume SIGCONTs / NtResumeProcess, restart and end kill and respawn with the
  right `-ss`, close kills it, toggling off while playing kills it.
- [x] Windows: ffplay spawned on the real video (`-ss 0.000`); suspend/resume
  verified in isolation (ffplay held suspended 2 s, resumed, finished 1.72 s
  later).
- [x] Arch VM (SDL_AUDIODRIVER=dummy, app + fake keyboard): Play -> ffplay
  running (state S, `-ss 0.000`); Pause -> state T; resume -> state S.

## Tests (`tests/test_core.py`)

- [x] 21 tests pass on Windows (Python 3.14.9, hidapi 0.16.0) and Arch VM
  (Python 3.14.10, python-hidapi 0.14.0): channel order (6 permutations, GRB),
  geometry rows fit 22.5u with no overlaps, 106 keys with distinct sample bits
  (`Escape`, `Space`, `Intl1`, `NumpadDecimal` spots), idle mask, key table
  decode, build_keys (by code, ordered, unknown/duplicate codes dropped), live
  buffer construction (slot placement, bg fill, spare slots), packet layout +
  checksum, protocol against an in-memory device (key table read, Custom mode
  write only when needed + begin/end bracket, 7-chunk full send, 0 chunks for
  identical buffer, 1 chunk for a single changed byte, force resend, refused
  write raises, end live), video helpers + ffmpeg decode of a generated clip
  into the 90 x 6 raster.

## Verification in the Arch Linux VM (QEMU, Plasma/Wayland)

- [x] `python-hidapi` installed (0.14.0); unit tests 21/21 pass.
- [x] App launches under Plasma/Wayland (X11 via XWayland; needs `DISPLAY` and
  `XAUTHORITY` from the Xwayland process) and loads the video.
- [x] `tools/fake_keyboard.py`: virtual EVision keyboard on kernel uhid
  (report descriptor equal to the real device, ABNT2 key table hex from the
  board, logs live writes). Creates `/dev/hidraw2`; hidapi enumerates it with
  `usage_page 0xFF1C`, `usage 0x92`, product "RGB Keyboard".
- [x] App connected to the fake keyboard (status green, 106 LEDs): preview and
  timeline render the keyboard shape (red foreground `#ff0000`, GRB, FPS 10);
  fake log from earlier run: only cmd 0x12 writes, live slots `(0,255,0)` (GRB
  red), changed-only bursts of 2-5 chunks + 7-chunk keepalive bursts while
  paused.

## Removed / superseded

- Web prototype (`server.py`, `ui.html`), OpenRGB SDK client, fake OpenRGB
  server, `tools/calibrate.py` and `layout.json` handling removed; git history
  keeps them. PROGRESS/ROADMAP/README in English per the user's request.

## Limits

- Live colors are RAM-only: the keyboard drops them when idle, hence the
  0.12 s keepalive (7 packets) even while paused.
- Display resolution is the 106 key LEDs stretched over the 22.5 x 6 key field
  (3.75:1), max 30 fps, pacing is wall-clock with dropped frames.
- Keys whose key-table entry has no LED stay dark (the extra numpad `.` key
  included: the board has no LED slot for it).
- On Linux the app needs read/write access to the hidraw node (udev rule in
  README); not tested against a physical EVision keyboard on Linux (only
  against the uhid fake; the Windows host has the real board).
- Another board sharing `320F:5000` may use a different `KEY_LAYOUT`.
