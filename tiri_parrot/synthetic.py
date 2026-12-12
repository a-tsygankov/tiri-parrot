"""Synthetic camera frames for offline tests: a tiny stdlib baseline JPEG encoder and a toy scene.

The encoder writes 8-bit grayscale baseline JPEGs with the standard ITU-T T.81
Annex K luminance tables, so ordinary decoders (OpenCV, Pillow, browsers) open
them. The scene is a flat floor with a dark blob standing in for a cat; its
ground-truth box lets the annotation detector and the observation estimator
be tested without footage. Not a model of the real camera or of a real cat.
"""
import math
from dataclasses import dataclass

_ZIGZAG = [0, 1, 8, 16, 9, 2, 3, 10, 17, 24, 32, 25, 18, 11, 4, 5, 12, 19, 26, 33, 40, 48, 41, 34, 27, 20, 13, 6, 7,
           14, 21, 28, 35, 42, 49, 56, 57, 50, 43, 36, 29, 22, 15, 23, 30, 37, 44, 51, 58, 59, 52, 45, 38, 31, 39,
           46, 53, 60, 61, 54, 47, 55, 62, 63]
_LUMA_Q = [16, 11, 10, 16, 24, 40, 51, 61, 12, 12, 14, 19, 26, 58, 60, 55, 14, 13, 16, 24, 40, 57, 69, 56, 14, 17,
           22, 29, 51, 87, 80, 62, 18, 22, 37, 56, 68, 109, 103, 77, 24, 35, 55, 64, 81, 104, 113, 92, 49, 64, 78,
           87, 103, 121, 120, 101, 72, 92, 95, 98, 112, 100, 103, 99]
_DC_BITS = [0, 1, 5, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0]
_DC_VALS = list(range(12))
_AC_BITS = [0, 2, 1, 3, 3, 2, 4, 3, 5, 5, 4, 4, 0, 0, 1, 0x7D]
_AC_VALS = bytes.fromhex(
    "01020300041105122131410613516107227114328191a1082342b1c11552d1f0"
    "2433627282090a161718191a25262728292a3435363738393a434445464748494a"
    "535455565758595a636465666768696a737475767778797a838485868788898a"
    "92939495969798999aa2a3a4a5a6a7a8a9aab2b3b4b5b6b7b8b9bac2c3c4c5c6c7"
    "c8c9cad2d3d4d5d6d7d8d9dae1e2e3e4e5e6e7e8e9eaf1f2f3f4f5f6f7f8f9fa")
_COS = [[(math.sqrt(0.5) if u == 0 else 1.0) * 0.5 * math.cos((2 * x + 1) * u * math.pi / 16) for x in range(8)]
        for u in range(8)]


def _codes(bits, vals):
    table, code, k = {}, 0, 0
    for length, count in enumerate(bits, 1):
        for _ in range(count):
            table[vals[k]] = (code, length)
            code += 1
            k += 1
        code <<= 1
    return table


_DC = _codes(_DC_BITS, _DC_VALS)
_AC = _codes(_AC_BITS, _AC_VALS)


class _Bits:
    def __init__(self):
        self.out = bytearray()
        self.acc = 0
        self.n = 0

    def put(self, code, length):
        self.acc = (self.acc << length) | code
        self.n += length
        while self.n >= 8:
            self.n -= 8
            byte = (self.acc >> self.n) & 0xFF
            self.out.append(byte)
            if byte == 0xFF:
                self.out.append(0)
        self.acc &= (1 << self.n) - 1

    def flush(self):
        if self.n:
            self.put((1 << (8 - self.n)) - 1, 8 - self.n)
        return bytes(self.out)


def _magnitude(value):
    size = abs(value).bit_length()
    return size, (value if value >= 0 else value + (1 << size) - 1)


def _dct(block):
    rows = [[sum(_COS[u][x] * block[y * 8 + x] for x in range(8)) for u in range(8)] for y in range(8)]
    return [sum(_COS[v][y] * rows[y][u] for y in range(8)) for v in range(8) for u in range(8)]


def encode_gray_jpeg(pixels, width: int, height: int, quality: int = 75) -> bytes:
    """Baseline grayscale JPEG from a row-major sequence of 0..255 ints."""
    if not (1 <= width <= 65535 and 1 <= height <= 65535) or len(pixels) != width * height:
        raise ValueError("pixel count does not match size")
    scale = 5000 // quality if quality < 50 else 200 - 2 * quality
    quant = [min(255, max(1, (q * scale + 50) // 100)) for q in _LUMA_Q]
    bits, prev_dc = _Bits(), 0
    for by in range(0, height, 8):
        for bx in range(0, width, 8):
            block = [pixels[min(by + y, height - 1) * width + min(bx + x, width - 1)] - 128
                     for y in range(8) for x in range(8)]
            if min(block) == max(block):  # flat block: only the DC term is nonzero
                coeffs = [block[0] * 8.0] + [0.0] * 63
            else:
                coeffs = _dct(block)
            q = [round(coeffs[_ZIGZAG[i]] / quant[_ZIGZAG[i]]) for i in range(64)]
            size, value = _magnitude(q[0] - prev_dc)
            prev_dc = q[0]
            bits.put(*_DC[size])
            if size:
                bits.put(value, size)
            run = 0
            for coefficient in q[1:]:
                if coefficient == 0:
                    run += 1
                    continue
                while run > 15:
                    bits.put(*_AC[0xF0])
                    run -= 16
                size, value = _magnitude(coefficient)
                bits.put(*_AC[(run << 4) | size])
                bits.put(value, size)
                run = 0
            if run:
                bits.put(*_AC[0x00])
    scan = bits.flush()

    def segment(marker, body):
        return bytes((0xFF, marker)) + (len(body) + 2).to_bytes(2, "big") + body

    dqt = bytes([0]) + bytes(quant[_ZIGZAG[i]] for i in range(64))
    sof = bytes([8]) + height.to_bytes(2, "big") + width.to_bytes(2, "big") + bytes([1, 1, 0x11, 0])
    dht = (bytes([0x00]) + bytes(_DC_BITS) + bytes(_DC_VALS) + bytes([0x10]) + bytes(_AC_BITS) + _AC_VALS)
    sos = bytes([1, 1, 0x00, 0, 63, 0])
    return (b"\xff\xd8" + segment(0xE0, b"JFIF\0\x01\x01\0\0\x01\0\x01\0\0") + segment(0xDB, dqt)
            + segment(0xC0, sof) + segment(0xC4, dht) + segment(0xDA, sos) + scan + b"\xff\xd9")


@dataclass(frozen=True)
class Blob:
    """Ground-truth 'cat' box in image fractions (x, y, w, h), top-left origin."""
    x: float
    y: float
    w: float
    h: float


def render_scene(width: int, height: int, blob: Blob | None, *, floor: int = 150, wall: int = 200,
                 cat: int = 45) -> bytes:
    """Wall above a floor line, optional dark ellipse with ears. Returns a JPEG."""
    horizon = height * 2 // 5
    pixels = [wall] * (width * horizon) + [floor] * (width * (height - horizon))
    if blob is not None:
        cx, cy = (blob.x + blob.w / 2) * width, (blob.y + blob.h * 0.6) * height
        rx, ry = blob.w * width / 2, blob.h * height * 0.4
        for y in range(max(0, int(blob.y * height)), min(height, math.ceil((blob.y + blob.h) * height))):
            for x in range(max(0, int(blob.x * width)), min(width, math.ceil((blob.x + blob.w) * width))):
                body = ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2 <= 1 if rx and ry else False
                ear_top = blob.y * height
                ear = y - ear_top < blob.h * height * 0.25 and (
                    abs(x - (cx - rx * 0.5)) < (y - ear_top) * 0.6 or abs(x - (cx + rx * 0.5)) < (y - ear_top) * 0.6)
                if body or ear:
                    pixels[y * width + x] = cat
    return encode_gray_jpeg(pixels, width, height)


def approach_track(frames: int, *, start: Blob = Blob(0.62, 0.42, 0.08, 0.10),
                   end: Blob = Blob(0.30, 0.20, 0.40, 0.75), absent_head: int = 3, absent_tail: int = 4):
    """A cat that appears off-centre, walks toward the camera and leaves. None = no cat in view."""
    track = [None] * absent_head
    for i in range(frames):
        t = i / max(1, frames - 1)
        # Box size is inversely proportional to distance: interpolate 1/size so the
        # cat closes distance at a steady pace instead of covering the far part in a blink.
        h = 1 / (1 / start.h + (1 / end.h - 1 / start.h) * t)
        u = (h - start.h) / (end.h - start.h) if end.h != start.h else t
        track.append(Blob(*(a + (b - a) * u for a, b in zip(
            (start.x, start.y, start.w, start.h), (end.x, end.y, end.w, end.h)))))
    return track + [None] * absent_tail
