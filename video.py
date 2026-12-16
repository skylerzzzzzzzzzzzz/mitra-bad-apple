"""Decode a video into binary LED-matrix frames using ffmpeg.

Each frame becomes an int bitmask over the matrix cells (bit r*cols+col set =
foreground). ffmpeg and ffprobe are external binaries and must be on PATH.
"""
from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass

FFMPEG = "ffmpeg"
FFPROBE = "ffprobe"
THRESHOLD = 128


class VideoError(RuntimeError):
    pass


@dataclass
class Frames:
    width: int
    height: int
    fps: float
    masks: list[int]

    @property
    def count(self) -> int:
        return len(self.masks)

    @property
    def duration(self) -> float:
        return self.count / self.fps if self.fps else 0.0


def _parse_rate(text, default: float = 0.0) -> float:
    num, _, den = str(text or "").partition("/")
    try:
        rate = float(num) / float(den or 1)
    except (TypeError, ValueError, ZeroDivisionError):
        return default
    return rate if 0 < rate < 1000 else default


def probe(path: str, ffprobe: str = FFPROBE) -> float:
    """Return the nominal frame rate of the first video stream."""
    cmd = [ffprobe, "-v", "error", "-select_streams", "v:0",
           "-show_entries", "stream=avg_frame_rate,r_frame_rate",
           "-of", "json", str(path)]
    out = subprocess.run(cmd, capture_output=True, text=True)
    if out.returncode != 0:
        raise VideoError(out.stderr.strip() or f"ffprobe failed on {path}")
    try:
        stream = (json.loads(out.stdout or "{}").get("streams") or [{}])[0]
    except ValueError:
        stream = {}
    return (_parse_rate(stream.get("avg_frame_rate"))
            or _parse_rate(stream.get("r_frame_rate")) or 30.0)


def mask_from_gray(frame: bytes, threshold: int = THRESHOLD) -> int:
    """Bitmask of cells at or above the threshold (row-major ordering)."""
    mask = 0
    for i, value in enumerate(frame):
        if value >= threshold:
            mask |= 1 << i
    return mask


def load_frames(path: str, width: int, height: int, ffmpeg: str = FFMPEG,
                ffprobe: str = FFPROBE, threshold: int = THRESHOLD) -> Frames:
    """Decode the whole video into width x height binary frames (grayscale, area-scaled)."""
    if width <= 0 or height <= 0:
        raise VideoError("matrix has no size")
    fps = probe(path, ffprobe)
    cell_count = width * height
    cmd = [ffmpeg, "-v", "error", "-i", str(path),
           "-vf", f"scale={width}:{height}:flags=area",
           "-pix_fmt", "gray", "-fps_mode", "passthrough",
           "-f", "rawvideo", "-"]
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError as exc:
        raise VideoError(f"cannot run ffmpeg: {exc}") from exc
    stdout, stderr_pipe = proc.stdout, proc.stderr
    if stdout is None or stderr_pipe is None:
        raise VideoError("ffmpeg pipes unavailable")
    masks: list[int] = []
    try:
        while True:
            frame = stdout.read(cell_count)
            if len(frame) < cell_count:
                break
            masks.append(mask_from_gray(frame, threshold))
    finally:
        stdout.close()
        stderr = stderr_pipe.read().decode("utf-8", "replace")
        stderr_pipe.close()
        returncode = proc.wait()
    if returncode != 0:
        raise VideoError(stderr.strip() or f"ffmpeg exited with {returncode}")
    if not masks:
        raise VideoError("no video frames decoded")
    return Frames(width, height, fps, masks)


def sample_indices(count: int, wanted: int) -> list[int]:
    """Evenly spaced frame indices for timeline thumbnails."""
    if count <= 0:
        return []
    if wanted <= 1 or count == 1:
        return [0]
    return sorted({round(k * (count - 1) / (wanted - 1)) for k in range(wanted)})
