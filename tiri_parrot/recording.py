"""Record and replay camera clips. Standard library only.

A clip is a directory holding `frames.mjpeg` (complete JPEGs back to back, so
`ffplay -f mjpeg frames.mjpeg` or VLC can open it) and `index.jsonl`. The first
index line describes the clip; every later line locates one frame:

    {"schema": 1, "kind": "tiri-clip", "created_utc": "...", "source": "..."}
    {"i": 0, "t": 0.0, "frame_number": 17, "offset": 0, "size": 23110, "width": 640, "height": 480}

`t` is seconds since the clip's first frame on the host monotonic clock. Clips
can contain the home and people: keep them under the git-ignored `local/` or
`recordings/` folders and never commit them (AGENTS.md).
"""
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from .arstream import Frame, jpeg_info

SCHEMA = 1
DEFAULT_MAX_FRAMES = 9000  # 10 minutes at 15 fps
DEFAULT_MAX_BYTES = 512 * 1024 * 1024


class ClipWriter:
    def __init__(self, directory, *, source="unknown", max_frames=DEFAULT_MAX_FRAMES, max_bytes=DEFAULT_MAX_BYTES):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        if (self.directory / "index.jsonl").exists():
            raise FileExistsError(f"{self.directory} already holds a clip")
        self.max_frames, self.max_bytes = max_frames, max_bytes
        self._data = open(self.directory / "frames.mjpeg", "wb")
        self._index = open(self.directory / "index.jsonl", "w", encoding="utf-8", newline="\n")
        header = {"schema": SCHEMA, "kind": "tiri-clip", "source": source,
                  "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        self._index.write(json.dumps(header) + "\n")
        self.frames = 0
        self.bytes = 0
        self._t0 = None
        self.full = False

    def write(self, frame: Frame) -> bool:
        """Appends a frame; returns False (and writes nothing) once a size limit is reached."""
        if self.frames >= self.max_frames or self.bytes + len(frame.jpeg) > self.max_bytes:
            self.full = True
            return False
        if self._t0 is None:
            self._t0 = frame.captured_at
        entry = {"i": self.frames, "t": round(frame.captured_at - self._t0, 6), "frame_number": frame.frame_number,
                 "offset": self.bytes, "size": len(frame.jpeg), "width": frame.width, "height": frame.height}
        self._data.write(frame.jpeg)
        self._index.write(json.dumps(entry) + "\n")
        self.frames += 1
        self.bytes += len(frame.jpeg)
        return True

    def flush(self):
        """Pictures before the index, so a crash never leaves an index line without its picture."""
        self._data.flush()
        self._index.flush()

    def close(self):
        self._data.close()
        self._index.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def read_clip(directory, *, start_at: float = 0.0):
    """Yields Frames from a clip directory; captured_at = start_at + t."""
    directory = Path(directory)
    with open(directory / "index.jsonl", encoding="utf-8") as index, open(directory / "frames.mjpeg", "rb") as data:
        header = json.loads(index.readline())
        if header.get("kind") != "tiri-clip" or header.get("schema") != SCHEMA:
            raise ValueError("not a schema-1 tiri clip")
        for line in index:
            if not line.strip():
                continue
            entry = json.loads(line)
            data.seek(entry["offset"])
            jpeg = data.read(entry["size"])
            info = jpeg_info(jpeg)
            if info is None:
                raise ValueError(f"frame {entry['i']} is not a complete JPEG")
            yield Frame(jpeg, start_at + entry["t"], entry.get("frame_number"), None, info[0], info[1])


def split_mjpeg(data: bytes):
    """Complete JPEGs from a raw MJPEG byte stream (SOI ... EOI)."""
    start = data.find(b"\xff\xd8")
    while start != -1:
        end = data.find(b"\xff\xd9", start + 2)
        while end != -1:
            candidate = data[start:end + 2]
            if jpeg_info(candidate) is not None:
                yield candidate
                break
            end = data.find(b"\xff\xd9", end + 2)
        if end == -1:
            return
        start = data.find(b"\xff\xd8", end + 2)


def read_frames(path, *, fps: float = 15.0, start_at: float = 0.0):
    """Frames from a clip directory, a folder of .jpg files or a raw .mjpeg file.

    Sources without timestamps get evenly spaced times at `fps`.
    """
    path = Path(path)
    if path.is_dir() and (path / "index.jsonl").exists():
        yield from read_clip(path, start_at=start_at)
        return
    if fps <= 0:
        raise ValueError("fps must be positive")
    if path.is_dir():
        files = sorted(p for p in path.iterdir() if p.suffix.lower() in (".jpg", ".jpeg"))
        blobs = (p.read_bytes() for p in files)
    else:
        blobs = split_mjpeg(path.read_bytes())
    for i, jpeg in enumerate(blobs):
        info = jpeg_info(jpeg)
        if info is None:
            continue
        yield Frame(jpeg, start_at + i / fps, i, None, info[0], info[1])


def default_clip_dir(root="local/recordings"):
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    return Path(root) / f"clip-{stamp}-{os.getpid()}"
