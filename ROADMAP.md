# Roadmap

Execution order, simplest -> most complex. Details and limits live in PROGRESS.md.

- [x] Identify the keyboard controller (EVision `320F:5000`, 126 LEDs, 23x6 matrix, `Custom` mode) and confirm OpenRGB detects it
- [x] Web color-control prototype (`server.py` + `ui.html`) — superseded by the desktop app and removed
- [x] Set up PROGRESS.md and ROADMAP.md
- [ ] Minimal stdlib OpenRGB SDK client (controller discovery, matrix parse, `Custom` mode, `UpdateLEDs`)
- [ ] Channel-order setting (RGB / GRB / ...) applied before colors are sent, default GRB
- [ ] Video decode via ffmpeg into binary 23x6 frames
- [ ] Desktop app (Tkinter): foreground/background color pickers, live matrix preview, play/pause/restart, frame counter
- [ ] Playback clock: wall-clock timer, drop-frame pacing, elapsed/total time
- [ ] Timeline strip with frame thumbnails, playhead and progress bar
- [ ] Core tests: channel order, SDK client against a fake server, frame-to-LED mapping
- [ ] Real-hardware run on Windows: app plays Bad Apple on the keyboard (GRB order confirmed on the board by the user)
- [ ] Linux verification in the Arch QEMU VM: app launches under Plasma/Wayland, video loads and plays, timer/timeline advance, fake OpenRGB server confirms packets and channel order
- [ ] Rewrite README for the desktop app
- [ ] Packaging: Linux desktop entry / launcher
- [ ] Release v0.1.0
