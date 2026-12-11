"""Offline, read-only inventory. Never extracts or executes firmware."""
import argparse
import hashlib
import json
import os
import stat
from pathlib import Path
import wave

AUDIO_EXTENSIONS = {".wav", ".ogg", ".mp3", ".aac", ".pcm", ".raw", ".flac", ".amr"}
PLAYERS = {"aplay", "arecord", "amixer", "alsactl", "play", "madplay", "ffplay", "tinyplay"}

def is_link(path):
    """Also skip Windows junctions and other filesystem reparse points."""
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def inventory(archive=None, root=None):
    result = {"schema": 1, "archive": None, "candidates": [], "warnings": []}
    if archive is not None:
        p = Path(archive)
        if not p.is_file() or is_link(p):
            raise ValueError("archive must be a regular non-symlink file")
        digest = hashlib.sha256()
        with p.open("rb") as f:
            header = f.read(16)
            digest.update(header)
            for block in iter(lambda: f.read(1024 * 1024), b""):
                digest.update(block)
        result["archive"] = {"name": p.name, "bytes": p.stat().st_size,
                             "sha256": digest.hexdigest(), "header_hex": header.hex()}
    if root is not None:
        base = Path(root)
        if not base.is_dir() or is_link(base):
            raise ValueError("root must be a non-symlink directory")
        for directory, dirs, names in os.walk(base, followlinks=False):
            dirs[:] = sorted(d for d in dirs if not is_link(Path(directory) / d))
            for name in sorted(names):
                p = Path(directory) / name
                if not p.is_file() or is_link(p):
                    continue
                lower = name.lower()
                if p.suffix.lower() in AUDIO_EXTENSIONS:
                    kind = "audio-asset"
                elif lower in PLAYERS:
                    kind = "utility-name"
                elif "asound" in lower or "libasound" in lower or "snd-" in lower:
                    kind = "alsa-candidate"
                else:
                    continue
                item = {"path": p.relative_to(base).as_posix(), "kind": kind, "bytes": p.stat().st_size}
                if p.suffix.lower() == ".wav":
                    try:
                        with wave.open(str(p), "rb") as f:
                            item["wav"] = {"channels": f.getnchannels(), "rate": f.getframerate(),
                                           "sample_width": f.getsampwidth(), "frames": f.getnframes()}
                    except (wave.Error, EOFError, OSError):
                        item["wav"] = None
                        result["warnings"].append("unreadable WAV: " + item["path"])
                result["candidates"].append(item)
    result["candidates"].sort(key=lambda item: item["path"])
    return result

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--root", type=Path, help="already extracted firmware directory")
    args = parser.parse_args()
    if args.archive is None and args.root is None:
        parser.error("provide --archive and/or --root")
    print(json.dumps(inventory(args.archive, args.root), indent=2, sort_keys=True))

if __name__ == "__main__":
    main()
