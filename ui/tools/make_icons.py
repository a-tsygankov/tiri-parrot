"""Write the control app's PNG icons (stdlib only).

    python ui/tools/make_icons.py

A red rounded square with a white stop bar: the app is mostly a STOP button.
The maskable icon keeps the mark inside the central 80 % safe zone.
"""
import struct
import zlib
from pathlib import Path

RED = (0xFF, 0x4D, 0x4F)
BG = (0x12, 0x14, 0x1A)
WHITE = (0xFF, 0xFF, 0xFF)


def png(size, pixel):
    rows = bytearray()
    for y in range(size):
        rows.append(0)
        for x in range(size):
            rows.extend(pixel(x + 0.5, y + 0.5))

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    head = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", zlib.compress(bytes(rows), 9)) + chunk(b"IEND", b"")


def inside_rounded(x, y, x0, y0, x1, y1, r):
    cx = min(max(x, x0 + r), x1 - r)
    cy = min(max(y, y0 + r), y1 - r)
    return (x - cx) ** 2 + (y - cy) ** 2 <= r * r and x0 <= x <= x1 and y0 <= y <= y1


def icon(size, scale):
    """scale: fraction of the canvas the red square covers (1.0 = edge to edge)."""
    m = size * (1 - scale) / 2

    def pixel(x, y):
        if not inside_rounded(x, y, m, m, size - m, size - m, size * scale * 0.18):
            return BG
        s = size * scale
        bar_w, bar_h = s * 0.62, s * 0.2
        if abs(x - size / 2) <= bar_w / 2 and abs(y - size / 2) <= bar_h / 2:
            return WHITE
        return RED

    return png(size, pixel)


def main():
    out = Path(__file__).resolve().parent.parent / "icons"
    out.mkdir(exist_ok=True)
    (out / "icon-192.png").write_bytes(icon(192, 0.92))
    (out / "icon-512.png").write_bytes(icon(512, 0.92))
    (out / "maskable-512.png").write_bytes(icon_maskable(512))
    (out / "apple-touch-icon.png").write_bytes(icon_maskable(180))


def icon_maskable(size):
    # full-bleed red background, white bar inside the safe zone
    def pixel(x, y):
        bar_w, bar_h = size * 0.46, size * 0.15
        if abs(x - size / 2) <= bar_w / 2 and abs(y - size / 2) <= bar_h / 2:
            return WHITE
        return RED

    return png(size, pixel)


if __name__ == "__main__":
    main()
