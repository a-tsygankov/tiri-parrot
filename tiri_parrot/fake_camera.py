"""Fake robot camera for tests: FakeSumo plus an ARStream MJPEG sender. Not a model of the real firmware.

Streams the given JPEGs on buffer 125 at `fps` once MediaStreaming.VideoEnable(1)
arrives (or from the start when `require_enable` is False). `loss` drops
fragments with a seeded RNG to exercise incomplete-frame handling. The real
sender's fragment size, frame rate and retransmission behavior are unverified.
"""
import random
import struct

from . import arstream, diagnostics
from .bench import ACK, DATA_WITH_ACK, EVENT_BUFFER
from .fake_robot import FakeSumo


class CameraFakeSumo(FakeSumo):
    def __init__(self, jpegs, *, fps=15.0, fragment_size=1000, require_enable=True, loss=0.0, seed=1,
                 loop=True, **kwargs):
        super().__init__(**kwargs)
        if not jpegs:
            raise ValueError("need at least one frame")
        self.jpegs = list(jpegs)
        self.period = 1.0 / fps
        self.fragment_size = fragment_size
        self.streaming = not require_enable
        self.loss = loss
        self.loop = loop
        self.rng = random.Random(seed)
        self.enable_commands = []
        self.stream_acks = []  # (frame_number, bits)
        self.frames_sent = 0
        self._next_frame = 0.0
        self._state_pending = self.streaming
        self._acks_due = []
        self.ack_enable = True

    def receive(self, packet, now):
        super().receive(packet, now)
        for kind, channel, seq, payload in diagnostics.frames(packet, {"malformed_datagrams": 0}):
            if kind == DATA_WITH_ACK:
                self._acks_due.append((channel, seq))
            if (kind, channel) == (arstream.DATA, arstream.VIDEO_ACK_BUFFER):
                ack = arstream.decode_ack(payload)
                if ack is not None:
                    self.stream_acks.append(ack)
            elif (kind, channel) == (DATA_WITH_ACK, arstream.COMMAND_ACK_BUFFER) and \
                    len(payload) == 5 and payload[:4] == arstream.VIDEO_ENABLE_ID:
                self.enable_commands.append(payload[4])
                self.streaming = payload[4] == 1
                self._state_pending = True

    def emit(self, now):
        out = super().emit(now)
        if self.ack_enable:
            for channel, seq in self._acks_due:
                out.append(self._frame(ACK, channel + 128, bytes([seq])))
        self._acks_due = []
        if self._state_pending:
            state = 0 if self.streaming else 1  # VideoEnableChanged: 0 enabled, 1 disabled
            out.append(self._frame(DATA_WITH_ACK, EVENT_BUFFER, arstream.VIDEO_ENABLE_CHANGED_ID + struct.pack("<I", state)))
            self._state_pending = False
        if self.streaming and now >= self._next_frame and (self.loop or self.frames_sent < len(self.jpegs)):
            jpeg = self.jpegs[self.frames_sent % len(self.jpegs)]
            for payload in arstream.fragment_frame(jpeg, self.frames_sent, self.fragment_size):
                if self.loss and self.rng.random() < self.loss:
                    continue
                out.append(self._frame(arstream.DATA_LOW_LATENCY, arstream.VIDEO_DATA_BUFFER, payload))
            self.frames_sent += 1
            self._next_frame = max(now, self._next_frame) + self.period
        return out
