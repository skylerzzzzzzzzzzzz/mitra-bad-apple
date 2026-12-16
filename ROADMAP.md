# Roadmap

Execution order, simplest -> most complex. Details and proofs live in PROGRESS.md.

- [x] Identify the keyboard controller (EVision `320F:5000`, 126 LEDs, 23x6 matrix, `Custom` mode) and confirm OpenRGB detects it
- [x] Web color-control prototype (`server.py` + `ui.html`) — superseded by the desktop app and removed
- [x] Set up PROGRESS.md and ROADMAP.md
- [x] Minimal stdlib OpenRGB SDK client (controller discovery, matrix parse, `Custom` mode, `UpdateLEDs`)
- [x] Channel-order setting (RGB / GRB / ...) applied before colors are sent, default GRB
- [x] Video decode via ffmpeg into binary 23x6 frames
- [x] Desktop app (Tkinter): foreground/background color pickers, live matrix preview, play/pause/restart, frame counter
- [x] Playback clock: wall-clock timer, drop-frame pacing, elapsed/total time
- [x] Timeline strip with frame thumbnails, playhead and progress bar
- [x] Core tests: channel order, SDK client against a fake server, frame-to-LED mapping
- [x] Real-hardware run on Windows: app plays Bad Apple through OpenRGB on the keyboard (frames pushed, device state read back)
- [x] Linux verification in the Arch QEMU VM: app launches under Plasma/Wayland, video loads and plays, timer/timeline advance, fake OpenRGB server confirms 126-LED updates and GRB-permuted colors
- [x] Rewrite README for the desktop app
- [ ] User eyeball check on the physical keyboard: foreground/background colors and GRB order look right on the board
- [ ] User check of the color-chooser dialog (pick a color, confirm it lands on the keyboard)
- [ ] Packaging: Linux desktop entry / launcher
- [ ] Release v0.1.0
