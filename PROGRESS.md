# Progress

Detailed record of what is done, what is only written, and what is missing.
Legend: `[x]` done and tested for real, `[~]` written but not tested for real,
`[ ]` missing.

## Hardware identification

- [x] Keyboard enumerates as `320F:5000` "EVision Keyboard" (product "RGB
  Keyboard", manufacturer Evision, USB rev `1.07`), ABNT2 layout (user
  confirmed), 107 keys. Vendor HID collection: interface 1, usage page
  `0xFF1C`, usage `0x92`, report id 4, 63-byte in/out reports.
- [x] Controller family: `EVisionKeyboardController` (layout 1: config header
  at 0, key table at `0xC0`, 128 entries x 3 bytes, 126 LEDs).
- [x] Key table read from the board (cmd 0x05 @0xC0, 384 bytes): 106 keys
  (incl. 7 international usages `0x87-0x8B, 0x90, 0x91`, `0x31`, numpad comma),
  7 modifiers, 4 media usages, Fn, 8 vendor entries `d0 a2 01..08`, 2 empty
  slots -> 126 non-empty entries = 126 LED slots.
- [x] LED grid is 21 x 6 = 126 LEDs (custom color order `row * 21 + col`):
  OpenRGB's published 23x6 map (104 cells, 34 gaps) is not the LED grid and
  drops 22 LEDs; the app now uses the real 21x6 grid.
- [x] Live (RAM) colors, command `0x12`, work on this board: a hold with all
  128 slots set made every key light in one color (user confirmed), writes
  ACK with status 0.
- [x] Channel order GRB confirmed by the user ("grb ta certo"); default GRB.

## Transport: direct vendor HID (OpenRGB removed)

- [x] `evision.py`: hidapi transport, 64-byte packet build with 16-bit
  checksum, request/reply matching on cmd+offset, config read/write, key table
  read, Custom mode switch (one 8-byte config write only when mode != 0x14),
  live colors with changed-56-byte-chunk deltas, keepalive, end live.
- [x] No flash writes during playback (command 0x11 writes flash at ~22 ms per
  packet and would wear it; only `0x12` RAM writes are used).
- [x] OpenRGB path (`openrgb_sdk.py`, `tools/fake_openrgb.py`) deleted; the app
  no longer needs an OpenRGB server.
- [x] Key table decode: layout codes 105 cells from `LAYOUT` (OpenEVision
  21-col table); 21 unresolved live slots remain (7 intl, 0x31, numpad comma,
  4 media, 8 vendor).

## Desktop app (`app.py`, Tkinter)

- [x] UI: status pill, color swatches, channel-order dropdown, FPS dropdown
  (5/8/10/12/15/20/24/30, default 15, persisted), 21x6 preview (all 126 cells,
  no gaps), Open video / Play / Restart, timer, frame counter, timeline with
  thumbnails + playhead + progress bar, message line.
- [x] Delta streaming: buffer = 384 bytes (128 slots x 3); only chunks whose
  bytes changed vs the last sent buffer are written; identical frames send
  nothing; while idle the last buffer is re-sent every 0.12 s (keepalive).
- [x] Playback paced by wall clock with drop-frame; push rate capped by the FPS
  setting.
- [x] Verified on Windows at 21x6: loaded 6569 frames, Play/Pause via real
  click (0:11, frame 333/6569), status `RGB Keyboard 320F:5000 — 126 LEDs`,
  no errors. Live read-back is not possible over HID (visual check is the user's).
- [x] App closes with `0x13` (end live) and closes the HID handle.

## Audio (synchronized ffplay child)

- [x] `AUDIO` toggle in the UI (On/Off, persisted as `sound` in config.json;
  `n/a` and disabled when ffplay is missing); default On.
- [x] Play spawns `ffplay -nodisp -autoexit -vn -loglevel quiet -ss <elapsed>
  <video>` as a child (no console window on Windows); Pause suspends it
  (Windows: NtSuspendProcess via PROCESS_SUSPEND_RESUME; POSIX: SIGSTOP),
  resume SIGCONTs / NtResumeProcess, restart and end kill and respawn with the
  right `-ss`, close kills it, toggling off while playing kills it.
- [x] Windows: app spawned ffplay on the real video (`-ss 0.000`, real user
  playback at FPS 30 with audio On); suspend/resume verified in isolation:
  ffplay held suspended 2 s (poll None) then resumed and finished 1.72 s later.
- [x] Arch VM (SDL_AUDIODRIVER=dummy, app + fake keyboard): Play -> ffplay
  running (state S, `-ss 0.000`); Pause -> state T; resume -> state S.
- Note: the VM has no audio device (ffplay fails to open audio without the
  dummy driver), so actual sound output was only checked on Windows (ffplay
  process + user confirmation).

## LED map calibration (ABNT2 Mitra)

- [x] Hardware probing on the board (user reports the lit key for slot sets):
  lighting all 21 unresolved live slots lit exactly ONE visible key: the `?`
  key; lighting slot 100 ("Intl1" entry) alone lit the same `?` key. The other
  20 unresolved slots light nothing (internal entries without a visible LED).
- [x] `DEFAULT_CALIBRATION = {"100": 96}` in `evision.py`: `?` key LED at row
  4, col 12 of the 21x6 grid (between `/` and right Shift, matching its
  key-table position between Slash and ShiftRight). Remaining 20 invisible
  slots are paired with the remaining free cells (harmless).
- [x] `tools/calibrate.py` (Tk) kept for other boards / overriding: lights each
  uncalibrated live slot white and saves `layout.json` per cell click (launched
  on Windows; first click during probing saved a bogus `7 -> 112` entry, deleted).
- [x] `build_mapping(codes, calibration)` merges defaults + calibration; tests
  cover overrides, invalid entries and the default `?`-key placement.

## Tests (`tests/test_core.py`)

- [x] 22 tests pass on Windows (Python 3.14.9, hidapi 0.16.0) and Arch VM
  (Python 3.14.10, python-hidapi 0.14.0): channel order (6 permutations, GRB),
  layout shape (6x21, 105 named cells), key table decode (named/mod/media/Fn/
  vendor/empty), mapping named cells + guesses + calibration overrides +
  invalid calibration ignored, frame mask bits, live buffer construction
  (slot placement, bg fill, unmapped cells, spare slots), packet layout +
  checksum, protocol against an in-memory device (key table read, Custom mode
  write only when needed + begin/end bracket, 7-chunk full send, 0 chunks for
  identical buffer, 1 chunk for a single changed byte, force resend, refused
  write raises, end live), video helpers + ffmpeg decode of a generated clip.

## Verification in the Arch Linux VM (QEMU, Plasma/Wayland)

- [x] `python-hidapi` installed (0.14.0); unit tests 21/21 pass.
- [x] App launches under Plasma/Wayland (X11 via XWayland; needs `DISPLAY` and
  `XAUTHORITY` from the Xwayland process) and loads the video.
- [x] `tools/fake_keyboard.py`: virtual EVision keyboard on kernel uhid
  (report descriptor equal to the real device, ABNT2 key table hex from the
  board, logs live writes). Creates `/dev/hidraw2`; hidapi enumerates it with
  `usage_page 0xFF1C`, `usage 0x92`, product "RGB Keyboard".
- [x] App connected to the fake keyboard (status green), config fg `#ff0000`,
  GRB, FPS 10: Play/Pause via kernel uinput click (xdotool is blocked by KDE's
  Remote Control prompt). Fake log after ~6 s: only cmd 0x12 writes (no flash
  writes), live slot colors `(0,255,0)` x79 + `(0,0,0)` x49 (red permuted to
  GRB, all 128 slots written, 126 LEDs mapped), changed-only bursts of 2-5
  chunks during playback (26 delta bursts in 5.6 s on the mostly-static intro)
  plus 7-chunk keepalive bursts while paused; UI paused at 0:07, frame 214/6569.

## Removed / superseded

- Web prototype (`server.py`, `ui.html`), OpenRGB SDK client and fake OpenRGB
  server removed; git history keeps them. PROGRESS/ROADMAP/README in English
  per the user's request for this repo.

## Limits

- Live colors are RAM-only: the keyboard drops them when idle, hence the
  0.12 s keepalive (7 packets) even while paused.
- Resolution 21x6, max 30 fps, pacing is wall-clock with dropped frames.
- On Linux the app needs read/write access to the hidraw node (udev rule in
  README); not tested against a physical EVision keyboard on Linux (only
  against the uhid fake; the Windows host has the real board).
- 21 of 126 cells use guessed positions until calibrated.
