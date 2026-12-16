# mitra-bad-apple

Streams [Bad Apple!!](https://en.wikipedia.org/wiki/Bad_Apple!!) as per-key RGB frames to a Redragon Mitra RGB (K551RGB) keyboard.

## How it works

The Mitra RGB uses the eVision/Sonix keyboard controller (USB `0c45:5004`), the same platform as the K556/K582/Shrapnel. It supports per-key colors over the vendor HID protocol, so the keyboard itself needs no firmware changes:

1. OpenRGB (running on the host) detects the keyboard as an EVision device and exposes its LEDs through the OpenRGB SDK.
2. A Python script resamples each video frame to the keyboard's key grid, thresholds it to black/white, and pushes one color per key at the chosen frame rate.

## Requirements

- Redragon Mitra **RGB** (K551RGB). The single-color variants (K551-1, K551-W) cannot do this.
- [OpenRGB](https://openrgb.org/) with its SDK server enabled (`--server`).
- Python 3.10+ and `openrgb-python`.

## Status

WIP — script not written yet. This repo currently only documents the approach and constraints:

- Resolution is the key grid (~17x6 on a tenkeyless layout), so frames are coarse by design.
- Realistic frame rate is limited by the keyboard firmware refresh; 12-15 fps is the target, 30 fps is not expected.
- Close the official Redragon software while streaming; it competes for the device.

## License

MIT
