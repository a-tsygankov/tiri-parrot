"""Simulated Jumping Sumo for bench-driver tests. Not a model of the real firmware.

FakeSumo applies decoded PCMD frames and reports battery, speed and pings. Its
`watchdog_seconds` is a hypothesis knob: None models firmware that keeps the
last command forever when commands stop arriving. Whether the real robot has a
command watchdog, and how long it is, is unknown until measured on the bench.
"""
import json
import socket
import struct
import threading
import time

from . import diagnostics
from .bench import (BATTERY_ID, DATA, DATA_WITH_ACK, EVENT_BUFFER, HEADER, NAV_BUFFER, PING_BUFFER,
                    SPEED_CHANGED_ID, RobotLink, decode_pcmd)


class VirtualClock:
    def __init__(self, start=0.0):
        self.now = start

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class FakeSumo:
    def __init__(self, *, watchdog_seconds=0.5, spin_down_seconds=0.1, battery_percent=80, ping_period=0.1):
        self.watchdog_seconds = watchdog_seconds
        self.spin_down_seconds = spin_down_seconds
        self.battery_percent = battery_percent
        self.ping_period = ping_period
        self.speed = self.turn = 0
        self.last_command_at = None
        self.transitions = []  # (time, speed, turn, cause) whenever the applied command changes
        self.pcmd_received = 0
        self._battery_sent = False
        self._next_ping = 0.0
        self._seq = {}
        self._speed_reported = None

    @property
    def moving(self):
        return bool(self.speed or self.turn)

    def _apply(self, at, speed, turn, cause):
        if (speed, turn) != (self.speed, self.turn):
            self.speed, self.turn = speed, turn
            self.transitions.append((at, speed, turn, cause))

    def advance(self, now):
        """Fire the watchdog at its exact due time if commands stopped arriving."""
        if self.watchdog_seconds is not None and self.moving and self.last_command_at is not None:
            due = self.last_command_at + self.watchdog_seconds
            if due <= now:
                self._apply(due, 0, 0, "watchdog")

    def receive(self, packet, now):
        self.advance(now)
        for kind, channel, _seq, payload in diagnostics.frames(packet, {"malformed_datagrams": 0}):
            pcmd = decode_pcmd(kind, channel, payload)
            if pcmd is None:
                continue
            flag, speed, turn = pcmd
            self.pcmd_received += 1
            self.last_command_at = now
            self._apply(now, speed if flag else 0, turn if flag else 0, "command")

    def _frame(self, kind, channel, payload):
        seq = self._seq.get(channel, 0)
        self._seq[channel] = (seq + 1) % 256
        return HEADER.pack(kind, channel, seq, HEADER.size + len(payload)) + payload

    def emit(self, now):
        """Datagrams the robot sends by `now`: battery once, periodic pings, speed changes."""
        self.advance(now)
        out = []
        if not self._battery_sent:
            out.append(self._frame(DATA_WITH_ACK, EVENT_BUFFER, BATTERY_ID + bytes([self.battery_percent])))
            self._battery_sent = True
        if now >= self._next_ping:
            out.append(self._frame(DATA, PING_BUFFER, struct.pack("<II", int(now), 0)))
            self._next_ping = now + self.ping_period
        if self._speed_reported != self.speed:
            out.append(self._frame(DATA, NAV_BUFFER, SPEED_CHANGED_ID + struct.pack("<bh", self.speed, -32768)))
            self._speed_reported = self.speed
        return out

    def zero_applied_after(self, t):
        """First time at or after t when the applied command was zero, else None."""
        zero = True
        for at, speed, turn, _cause in self.transitions:
            if at > t:
                break
            zero = not speed and not turn
        if zero:
            return t
        for at, speed, turn, _cause in self.transitions:
            if at > t and not speed and not turn:
                return at
        return None


class SimLink(RobotLink):
    """In-process link to a FakeSumo in virtual time, with optional total radio loss."""

    def __init__(self, robot: FakeSumo, clock):
        super().__init__(clock)
        self.robot = robot
        self.dropped = False

    def send(self, frame):
        if self.connected and not self.dropped:
            self.robot.receive(frame, self.clock())

    def poll(self):
        now = self.clock()
        self.robot.advance(now)
        if self.dropped or not self.connected:
            return
        for packet in self.robot.emit(now):
            self.handle(packet, now)


class LoopbackSumo:
    """FakeSumo behind real TCP discovery and UDP sockets on 127.0.0.1, in background threads.

    Used to exercise the real UdpLink and real process termination. Robot-side
    timestamps use this process's time.monotonic().
    """

    def __init__(self, robot=None, **robot_kwargs):
        self.robot = robot if robot is not None else FakeSumo(**robot_kwargs)
        self.lock = threading.Lock()
        self.drop = threading.Event()
        self.closed = threading.Event()
        self.tcp = socket.create_server(("127.0.0.1", 0))
        self.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.udp.bind(("127.0.0.1", 0))
        self.udp.settimeout(0.01)
        self.discovery_port = self.tcp.getsockname()[1]
        self.controller = None
        self._threads = [threading.Thread(target=self._discover, daemon=True),
                         threading.Thread(target=self._serve, daemon=True)]
        for thread in self._threads:
            thread.start()

    def _discover(self):
        self.tcp.settimeout(0.05)
        while not self.closed.is_set():
            try:
                conn, _ = self.tcp.accept()
            except (TimeoutError, OSError):
                continue
            with conn:
                try:
                    conn.settimeout(2)
                    data = conn.recv(8192)
                    request = json.loads(data.rstrip(b"\0"))
                    port = request["d2c_port"]
                    with self.lock:
                        self.controller = ("127.0.0.1", port)
                    reply = {"status": 0, "c2d_port": self.udp.getsockname()[1]}
                    conn.sendall(json.dumps(reply).encode("ascii") + b"\0")
                except (OSError, ValueError, KeyError):
                    continue

    def _serve(self):
        while not self.closed.is_set():
            try:
                packet, _ = self.udp.recvfrom(65535)
            except (TimeoutError, ConnectionResetError):
                packet = None
            except OSError:
                return
            now = time.monotonic()
            with self.lock:
                if packet is not None and not self.drop.is_set():
                    self.robot.receive(packet, now)
                out = [] if self.drop.is_set() or self.controller is None else self.robot.emit(now)
                self.robot.advance(now)
                target = self.controller
            for datagram in out:
                try:
                    self.udp.sendto(datagram, target)
                except OSError:
                    pass

    def snapshot(self):
        with self.lock:
            self.robot.advance(time.monotonic())
            return list(self.robot.transitions), self.robot.last_command_at, self.robot.pcmd_received

    def close(self):
        self.closed.set()
        for thread in self._threads:
            thread.join(1)
        self.tcp.close()
        self.udp.close()
