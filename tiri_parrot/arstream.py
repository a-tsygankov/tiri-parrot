"""Jumping Sumo ARStream (v1) MJPEG reassembly and acknowledgments. Standard library only.

Wire format, checked against libARStream ARSTREAM_NetworkHeaders.h and
ARSTREAM_Reader.c (Parrot-Developers/libARStream at 34a4b21, BSD-3-Clause) and
node-sumo lib/sumo.js at c619bd6 (MIT). No upstream code is vendored.

- The robot sends each JPEG as fragments in ARNetwork frames of type 3
  (DATA_LOW_LATENCY) on device-to-controller buffer 125. Each payload starts
  with a packed little-endian header: frameNumber u16, frameFlags u8 (bit 0 =
  flush frame), fragmentNumber u8, fragmentsPerFrame u8; the JPEG bytes follow.
- The controller answers on buffer 13 with an ARNetwork DATA frame (type 2)
  holding frameNumber u16, highPacketsAck u64, lowPacketsAck u64. Bit i of the
  128-bit field marks fragment i received. Like ARSTREAM_Reader, bits at and
  above fragmentsPerFrame are pre-set when a new frame number starts.
- A frame is complete when every fragment bit is set. The reader never
  retransmits; an incomplete frame is dropped when the next frame number starts.

ARStream v1 carries no capture timestamp. `captured_at` is the host monotonic
time of the frame's first received fragment, so it lags the real exposure by an
unmeasured camera, encode and Wi-Fi delay.
"""
import struct
import time
from dataclasses import dataclass, field

DATA, DATA_LOW_LATENCY, DATA_WITH_ACK = 2, 3, 4
VIDEO_DATA_BUFFER = 125  # device to controller
VIDEO_ACK_BUFFER = 13  # controller to device
COMMAND_ACK_BUFFER = 11  # controller to device, acknowledged commands
DATA_HEADER = struct.Struct("<HBBB")
ACK_PACKET = struct.Struct("<HQQ")
NET_HEADER = struct.Struct("<BBBI")
FLUSH_FRAME = 0x01
MAX_FRAGMENTS = 128  # the ack bitfield is 128 bits wide
# jpsumo project 3, MediaStreaming class 18, VideoEnable cmd 0, arg enable u8
# (arsdk-xml jpsumo.xml at 6faa468). Not a motion command.
VIDEO_ENABLE_ID = bytes((3, 18, 0, 0))
# jpsumo MediaStreamingState class 19, VideoEnableChanged cmd 0, arg enum u32
VIDEO_ENABLE_CHANGED_ID = bytes((3, 19, 0, 0))
_ALL = (1 << 128) - 1


def video_enable_frame(enable: bool, seq: int) -> bytes:
    """MediaStreaming.VideoEnable as a DATA_WITH_ACK frame on controller buffer 11."""
    if type(enable) is not bool:
        raise ValueError("enable must be a bool")
    payload = VIDEO_ENABLE_ID + bytes([1 if enable else 0])
    return NET_HEADER.pack(DATA_WITH_ACK, COMMAND_ACK_BUFFER, seq % 256, NET_HEADER.size + len(payload)) + payload


def parse_data_header(payload: bytes):
    """(frame_number, flags, fragment_number, fragments_per_frame, fragment) or None if malformed."""
    if len(payload) <= DATA_HEADER.size:
        return None
    number, flags, index, count = DATA_HEADER.unpack_from(payload)
    if not 1 <= count <= MAX_FRAGMENTS or index >= count:
        return None
    return number, flags, index, count, bytes(payload[DATA_HEADER.size:])


def encode_ack(frame_number: int, bits: int) -> bytes:
    """ARSTREAM_NetworkHeaders_AckPacket_t: frameNumber, then the high 64 bits, then the low 64."""
    return ACK_PACKET.pack(frame_number & 0xFFFF, (bits >> 64) & (2**64 - 1), bits & (2**64 - 1))


def decode_ack(payload: bytes):
    """(frame_number, 128-bit field) from an ack payload, or None."""
    if len(payload) != ACK_PACKET.size:
        return None
    number, high, low = ACK_PACKET.unpack(payload)
    return number, (high << 64) | low


def fragment_frame(jpeg: bytes, frame_number: int, fragment_size: int = 1000, flags: int = FLUSH_FRAME):
    """Sender side, for fakes and tests: ARStream payloads (without ARNetwork headers)."""
    if fragment_size < 1:
        raise ValueError("fragment_size must be positive")
    parts = [jpeg[i:i + fragment_size] for i in range(0, len(jpeg), fragment_size)] or [b""]
    if len(parts) > MAX_FRAGMENTS:
        raise ValueError("frame needs more than 128 fragments")
    return [DATA_HEADER.pack(frame_number & 0xFFFF, flags, i, len(parts)) + part for i, part in enumerate(parts)]


def jpeg_info(data: bytes):
    """(width, height, components) for a complete baseline/progressive JPEG, else None.

    Checks the SOI marker, walks segments to the first SOF and requires an EOI at
    the end (trailing zero padding allowed). Does not decode pixels.
    """
    if len(data) < 4 or data[:2] != b"\xff\xd8" or not data.rstrip(b"\0").endswith(b"\xff\xd9"):
        return None
    offset = 2
    while offset + 4 <= len(data):
        if data[offset] != 0xFF:
            return None
        marker = data[offset + 1]
        if marker == 0xFF:  # fill byte
            offset += 1
            continue
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            offset += 2
            continue
        if marker in (0xD9, 0xDA):  # EOI or start of scan before any SOF
            return None
        length = int.from_bytes(data[offset + 2:offset + 4], "big")
        if length < 2 or offset + 2 + length > len(data):
            return None
        if marker in (0xC0, 0xC1, 0xC2) and length >= 8:
            height = int.from_bytes(data[offset + 5:offset + 7], "big")
            width = int.from_bytes(data[offset + 7:offset + 9], "big")
            components = data[offset + 9]
            if width and height and components in (1, 3):
                return width, height, components
            return None
        offset += 2 + length
    return None


@dataclass(frozen=True)
class Frame:
    """One complete JPEG. `captured_at` is host monotonic seconds (see module docstring)."""
    jpeg: bytes
    captured_at: float
    frame_number: int | None = None
    wall_time: float | None = None
    width: int | None = None
    height: int | None = None


@dataclass
class StreamStats:
    fragments: int = 0
    duplicate_fragments: int = 0
    malformed: int = 0
    frames_completed: int = 0
    frames_incomplete: int = 0  # dropped because the next frame number started first
    frame_number_gaps: int = 0  # frame numbers skipped between completed frames (includes incomplete ones)
    invalid_jpeg: int = 0
    acks_sent: int = 0

    def as_dict(self):
        return dict(self.__dict__)


@dataclass
class FrameAssembler:
    """Feeds ARStream payloads from buffer 125; returns ack payloads and completed frames.

    Mirrors ARSTREAM_Reader: one frame in flight, keyed by frame number. Not thread-safe.
    """
    clock: object = time.monotonic
    wall_clock: object = time.time
    stats: StreamStats = field(default_factory=StreamStats)

    def __post_init__(self):
        self._number = None
        self._count = 0
        self._bits = 0
        self._parts = {}
        self._first_at = None
        self._first_wall = None
        self._delivered = False
        self._last_completed = None

    def feed(self, payload: bytes, now: float | None = None):
        """Returns (ack_payload or None, Frame or None)."""
        parsed = parse_data_header(payload)
        if parsed is None:
            self.stats.malformed += 1
            return None, None
        number, _flags, index, count, part = parsed
        now = self.clock() if now is None else now
        if number != self._number:
            if self._number is not None and self._parts and not self._delivered:
                self.stats.frames_incomplete += 1
            self._number, self._count, self._parts, self._delivered = number, count, {}, False
            self._bits = _ALL ^ ((1 << count) - 1)  # ARSTREAM_NetworkHeaders_AckPacketResetUpTo
            self._first_at, self._first_wall = now, self.wall_clock()
        elif count != self._count:
            self.stats.malformed += 1
            return None, None
        self.stats.fragments += 1
        if self._bits >> index & 1:
            self.stats.duplicate_fragments += 1
        else:
            self._parts[index] = part
            self._bits |= 1 << index
        ack = encode_ack(number, self._bits)
        self.stats.acks_sent += 1
        if self._bits != _ALL or self._delivered:
            return ack, None
        self._delivered = True
        if self._last_completed is not None:
            self.stats.frame_number_gaps += (number - self._last_completed - 1) % 65536
        self._last_completed = number
        jpeg = b"".join(self._parts[i] for i in range(count))
        info = jpeg_info(jpeg)
        if info is None:
            self.stats.invalid_jpeg += 1
            return ack, None
        self.stats.frames_completed += 1
        return ack, Frame(jpeg, self._first_at, number, self._first_wall, info[0], info[1])
