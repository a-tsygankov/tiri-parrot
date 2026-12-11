"""Summarize a saved Linux /proc/asound/pcm listing on the bench host."""
import argparse
import json
import re
from pathlib import Path

DEVICE = re.compile(r"[0-9]+-[0-9]+:\s*(.*)")
STREAM = re.compile(r"(playback|capture)\s+([0-9]{1,4})")


def summarize(listing):
    devices = {}
    incomplete = False
    for line in listing.splitlines():
        if not line.strip():
            continue
        device = DEVICE.fullmatch(line.strip())
        if device is None:
            incomplete = True
            continue
        counts = {}
        # Stream counts are trailing colon-separated fields after the device name.
        fields = device[1].split(":")
        for field in reversed(fields[1:]):
            stream = STREAM.fullmatch(field.strip())
            if stream is None:
                break
            if stream[1] in counts:
                counts.clear()
                break
            counts[stream[1]] = int(stream[2])
        key = line.strip().split(":", 1)[0]
        if not counts or key in devices:
            incomplete = True
        else:
            devices[key] = counts

    return {
        "source": "saved_proc_asound_pcm",
        "all_rows_recognized": bool(devices) and not incomplete,
        "playback_devices_observed": sum(d.get("playback", 0) > 0 for d in devices.values()),
        "capture_devices_observed": sum(d.get("capture", 0) > 0 for d in devices.values()),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("listing", type=Path, help="local text copy of /proc/asound/pcm")
    args = parser.parse_args()
    if not args.listing.is_file():
        parser.error("expected a saved regular file")
    with args.listing.open("rb") as source:
        data = source.read(65537)
    if len(data) > 65536:
        parser.error("listing exceeds 64 KiB")
    print(json.dumps(summarize(data.decode("utf-8", errors="replace")), sort_keys=True))


if __name__ == "__main__":
    main()
