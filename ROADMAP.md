# Roadmap

Execution order, simplest -> most complex. Details and proofs live in PROGRESS.md.

- [x] Identify the keyboard controller (EVision `320F:5000`, 126 LEDs, 23x6 matrix, `Custom` mode) and confirm OpenRGB detects it
- [x] Web color-control prototype (`server.py` + `ui.html`) — superseded by the desktop app and removed
- [x] Set up PROGRESS.md and ROADMAP.md
- [x] Minimal stdlib OpenRGB SDK client + channel-order setting (RGB / GRB / ..., default GRB)
- [x] Video decode via ffmpeg into binary 21x6 frames
- [x] Desktop app (Tkinter): color pickers, live matrix preview, play/pause/restart, frame counter
- [x] Playback clock: wall-clock timer, drop-frame pacing, elapsed/total time
- [x] Timeline strip with frame thumbnails, playhead and progress bar
- [x] Real-hardware run on Windows through OpenRGB (later superseded by direct HID)
- [x] Linux check in the Arch QEMU VM through a fake OpenRGB server (later superseded)
- [x] Confirm what the board actually is: real LED grid 21x6 = 126 LEDs; key table 128 entries; GRB wiring; ABNT2 layout; live RAM colors (0x12) work
- [x] Direct vendor-HID transport (no OpenRGB, no flash writes per frame)
- [x] FPS setting (5..30) and changed-chunk delta updates + keepalive
- [x] 21x6 dense LED grid replacing OpenRGB's 23x6 map
- [x] Tests rewritten for the HID protocol (21 checks, no hardware)
- [x] Windows real-hardware run on the HID transport (playback at 21x6, GRB frame bytes)
- [x] Linux verification in the Arch VM with a virtual EVision keyboard (kernel uhid): connect, config read, live writes, GRB colors, delta chunks, keepalive
- [x] Audio synchronized with the animation via ffplay child + AUDIO On/Off toggle
- [x] README update (HID transport, FPS, calibration, fake keyboard, udev rule)
- [x] Map the ABNT2 `?` key LED (live slot 100); other 20 unlabelled slots light nothing on this board
- [x] Replace the topological 21x6 grid with the real ABNT2 key geometry: per-key frame sampling, keyboard-shaped preview and timeline thumbnails
- [ ] User check on the physical keyboard with the app: picture, colors/GRB, FPS and no flicker
- [ ] Packaging: Linux desktop entry / launcher
- [ ] Release v0.1.0
