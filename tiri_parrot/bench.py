"""M2 bench driver: zero or tiny bounded wheel commands, wheels off the floor only.

Simulation by default: `python -m tiri_parrot.bench` drives a fake robot in
virtual time and opens no socket. A live session needs `--live` plus explicit
adapter and robot addresses, and it sends only zero commands unless
`--allow-tiny-motion`, `--wheels-off-floor` and a typed confirmation are all
given. Every tick goes through core.SafetyArbiter; the first fault latches zero
until a new session. Only Jumping Sumo Piloting.PCMD is encoded. There is no
jump, posture, animation or raw command interface. Bench tooling only; this is
not a pet-safety control and limits are illustrative, not hardware-approved.
"""
import argparse
import json
import socket
import struct
import time
from dataclasses import dataclass

from . import diagnostics
from .core import SafetyArbiter

HEADER = diagnostics.HEADER
ACK, DATA, DATA_WITH_ACK = 1, 2, 4
PING_BUFFER, PONG_BUFFER = 0, 1
NONACK_BUFFER = 10  # controller-to-device NON_ACK buffer used for PCMD
EVENT_BUFFER, NAV_BUFFER = 126, 127
PCMD_ID = bytes((3, 0, 0, 0))  # jpsumo project 3, Piloting class 0, PCMD cmd 0
SPEED_CHANGED_ID = bytes((3, 1, 2, 0))  # jpsumo PilotingState.SpeedChanged
# jpsumo PilotingState.PostureChanged (an event the robot sends; read only). Named
# "stance" here so no posture *command* name ever exists in this module.
STANCE_EVENT_ID = bytes((3, 1, 0, 0))  # u32 enum
ALERT_CHANGED_ID = bytes((3, 1, 1, 0))  # jpsumo PilotingState.AlertStateChanged, u32 enum
# Enum names from Parrot arsdk-xml xml/jpsumo.xml (BSD-3-Clause), last present at
# commit acbd609ba4af0534b39a486c93e06c5c05b3b976.
STANCE_NAMES = ("standing", "jumper", "kicker", "stuck", "unknown")
ALERTS = ("none", "critical_battery", "low_battery")
MAX_COMMAND_KINDS = 64  # distinct received command ids kept in a report
BATTERY_ID = b"\x00\x05\x01\x00"  # common CommonState.BatteryStateChanged

MAX_SPEED_PERCENT = 10  # of the robot's [-100, 100] range
MAX_TURN_PERCENT = 10
MAX_PULSE_SECONDS = 0.5  # longest continuous nonzero command
COMMAND_PERIOD = 0.05  # seconds between PCMD frames
SESSION_SECONDS = 60.0
LINK_MAX_AGE = 1.0  # longest silence from the robot before a latched stop
MIN_BATTERY_PERCENT = 30
STOP_REPEATS = 3  # zero frames sent on every explicit stop (NON_ACK can be lost)


@dataclass(frozen=True)
class WheelCommand:
    speed: int = 0
    turn: int = 0

    @property
    def is_zero(self) -> bool:
        return self.speed == 0 and self.turn == 0


ZERO = WheelCommand()


def _bounded_int(value, limit):
    return type(value) is int and -limit <= value <= limit


def within_bench_limits(command) -> bool:
    return (isinstance(command, WheelCommand) and _bounded_int(command.speed, MAX_SPEED_PERCENT)
            and _bounded_int(command.turn, MAX_TURN_PERCENT))


def encode_pcmd(command: WheelCommand, seq: int) -> bytes:
    """One ARNetwork DATA frame carrying PCMD. Refuses anything beyond the bench limits."""
    if not within_bench_limits(command):
        raise ValueError("command outside bench limits")
    payload = PCMD_ID + struct.pack("<Bbb", 0 if command.is_zero else 1, command.speed, command.turn)
    return HEADER.pack(DATA, NONACK_BUFFER, seq % 256, HEADER.size + len(payload)) + payload


def decode_pcmd(kind, channel, payload):
    """Return (flag, speed, turn) for a PCMD frame, else None. Accepts the full robot range."""
    if (kind, channel) != (DATA, NONACK_BUFFER) or len(payload) != 7 or payload[:4] != PCMD_ID:
        return None
    return struct.unpack("<Bbb", payload[4:])


@dataclass(frozen=True)
class BenchInputs:
    now: float
    link_seen_at: float | None  # monotonic time of the last datagram from the robot
    connected: bool
    battery_percent: int | None
    owner_present: bool = True
    wheels_off_floor: bool = False


class BenchGate:
    """Decides the only command that may be sent. Unarmed sessions allow zero only."""

    def __init__(self, started_at, *, allow_motion=False, wheels_off_floor=False):
        self.arbiter = SafetyArbiter(started_at, SESSION_SECONDS, LINK_MAX_AGE)
        self.motion_armed = allow_motion is True and wheels_off_floor is True
        self._pulse_started = None

    @property
    def latched(self):
        return self.arbiter.latched

    def decide(self, inputs: BenchInputs, requested: WheelCommand):
        battery = inputs.battery_percent
        battery_ok = type(battery) is int and MIN_BATTERY_PERCENT <= battery <= 100
        reason = self.arbiter.check(inputs.now, inputs.link_seen_at, connected=inputs.connected,
                                    owner_held=inputs.owner_present, battery_ok=battery_ok)
        if reason is not None:
            return ZERO, reason
        if not within_bench_limits(requested):
            return ZERO, self.arbiter.stop("command-out-of-bounds")
        if requested.is_zero:
            self._pulse_started = None
            return ZERO, "zero"
        if not self.motion_armed:
            return ZERO, self.arbiter.stop("motion-not-armed")
        if inputs.wheels_off_floor is not True:
            return ZERO, self.arbiter.stop("wheels-on-floor")
        if self._pulse_started is None:
            self._pulse_started = inputs.now
        if inputs.now - self._pulse_started > MAX_PULSE_SECONDS:
            return ZERO, self.arbiter.stop("pulse-limit")
        return requested, "tiny-motion"


class RobotLink:
    """Shared receive handling: pong pings, acknowledge events, read battery and speed."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.connected = True
        self.last_seen = None
        self.battery_percent = None
        self.motor_speed = None  # SpeedChanged.speed: command applied to motors, percent
        self.real_speed_cm_s = None
        self.posture = None  # PostureChanged, by name
        self.alert = None  # AlertStateChanged, by name
        # Every command id the robot sent ("project.class.cmd" -> count). Read-only
        # evidence of what this firmware reports; nothing is decoded beyond the id.
        self.received_commands = {}
        self.malformed = {"malformed_datagrams": 0}
        self._ack_seq = 0

    def send(self, frame: bytes):
        raise NotImplementedError

    def handle(self, packet: bytes, now: float):
        self.last_seen = now
        for kind, channel, seq, payload in diagnostics.frames(packet, self.malformed):
            if channel == PING_BUFFER and kind == DATA:
                self.send(HEADER.pack(DATA, PONG_BUFFER, seq, HEADER.size + len(payload)) + payload)
            if (kind, channel) == (DATA_WITH_ACK, EVENT_BUFFER):
                self.send(HEADER.pack(ACK, EVENT_BUFFER + 128, self._ack_seq, HEADER.size + 1) + bytes([seq]))
                self._ack_seq = (self._ack_seq + 1) % 256
            if channel in (EVENT_BUFFER, NAV_BUFFER):
                self._count(payload)
                if len(payload) == 8 and payload[:4] in (STANCE_EVENT_ID, ALERT_CHANGED_ID):
                    value = int.from_bytes(payload[4:], "little")
                    names = STANCE_NAMES if payload[:4] == STANCE_EVENT_ID else ALERTS
                    name = names[value] if value < len(names) else f"value-{value}"
                    if payload[:4] == STANCE_EVENT_ID:
                        self.posture = name
                    else:
                        self.alert = name
                if len(payload) == 5 and payload[:4] == BATTERY_ID and payload[4] <= 100:
                    self.battery_percent = payload[4]
                if len(payload) == 7 and payload[:4] == SPEED_CHANGED_ID:
                    self.motor_speed, self.real_speed_cm_s = struct.unpack("<bh", payload[4:])

    def _count(self, payload):
        if len(payload) < 4:
            return
        key = f"{payload[0]}.{payload[1]}.{int.from_bytes(payload[2:4], 'little')}"
        if key in self.received_commands or len(self.received_commands) < MAX_COMMAND_KINDS:
            self.received_commands[key] = self.received_commands.get(key, 0) + 1

    def evidence(self):
        """What the robot reported, for a bench report. Missing values stay None."""
        return {"battery_percent": self.battery_percent, "motor_speed_last": self.motor_speed,
                "real_speed_cm_s_last": self.real_speed_cm_s, "posture_last": self.posture,
                "alert_last": self.alert, "received_commands": dict(sorted(self.received_commands.items()))}

    def poll(self):
        """Process any datagrams already received. Never blocks."""

    def close(self):
        self.connected = False


class UdpLink(RobotLink):
    """Real ARNetwork session over UDP after TCP discovery. Opened only by explicit live calls."""

    def __init__(self, robot, bind, discovery_port=44444, *, allow_loopback=False, clock=time.monotonic,
                 receive_port=0):
        super().__init__(clock)
        if not allow_loopback:
            robot, bind = diagnostics.endpoint(robot), diagnostics.endpoint(bind)
            if robot == bind:
                raise ValueError("robot and bind addresses must differ")
        self.robot = robot
        self.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self.udp.bind((bind, receive_port))
            with socket.create_connection((robot, discovery_port), timeout=3,
                                          source_address=(bind, 0)) as tcp:
                port = diagnostics.discovery(tcp, self.udp.getsockname()[1], time.monotonic() + 3)
            self.target = (robot, port)
            self.udp.setblocking(False)
            self.udp.sendto(diagnostics.STATE_REQUEST, self.target)  # read-only, for battery
        except BaseException:
            self.udp.close()
            raise

    def send(self, frame):
        if self.connected:
            self.udp.sendto(frame, self.target)

    def poll(self):
        while self.connected:
            try:
                packet, peer = self.udp.recvfrom(65535)
            except (BlockingIOError, InterruptedError):
                return
            except ConnectionResetError:  # Windows reports ICMP port unreachable here
                continue
            if peer[0] == self.robot:
                self.handle(packet, self.clock())

    def close(self):
        super().close()
        self.udp.close()


class BenchDriver:
    """Sends exactly one PCMD per tick: the gate's decision, which is zero on any fault."""

    def __init__(self, gate: BenchGate, link: RobotLink, clock=time.monotonic):
        self.gate, self.link, self.clock = gate, link, clock
        self.started_at = clock()
        self.seq = 0
        self.log = []

    def _send(self, command):
        self.link.send(encode_pcmd(command, self.seq))
        self.seq = (self.seq + 1) % 256

    def wait_ready(self, timeout=3.0, sleep=time.sleep):
        """Wait, sending nothing, until the robot has spoken and reported its battery."""
        deadline = self.clock() + timeout
        while self.clock() < deadline:
            self.link.poll()
            if self.link.last_seen is not None and self.link.battery_percent is not None:
                return True
            sleep(COMMAND_PERIOD)
        return False

    def tick(self, requested=ZERO, *, owner_present=True, wheels_off_floor=False):
        self.link.poll()
        now = self.clock()
        inputs = BenchInputs(now, self.link.last_seen, self.link.connected, self.link.battery_percent,
                             owner_present, wheels_off_floor)
        command, reason = self.gate.decide(inputs, requested)
        self._send(command)
        self.log.append({"t": round(now - self.started_at, 3), "speed": command.speed,
                         "turn": command.turn, "reason": reason})
        return command, reason

    def stop(self, reason="operator-stop"):
        self.gate.arbiter.stop(reason)
        for _ in range(STOP_REPEATS):
            self._send(ZERO)
        self.log.append({"t": round(self.clock() - self.started_at, 3), "speed": 0, "turn": 0,
                         "reason": reason})


def run_script(driver, script, *, wheels_off_floor=False, sleep=time.sleep, period=COMMAND_PERIOD):
    """Run (seconds, WheelCommand) steps, then always send an explicit stop."""
    try:
        for seconds, command in script:
            end = driver.clock() + seconds
            while driver.clock() < end:
                driver.tick(command, wheels_off_floor=wheels_off_floor)
                sleep(period)
    finally:
        driver.stop("script-complete")
    return driver.log


def bench_script(speed, pulse):
    """Zero, a forward pulse, zero, a turn pulse of the same size, zero."""
    return [(1.0, ZERO), (pulse, WheelCommand(speed, 0)), (1.0, ZERO),
            (pulse, WheelCommand(0, speed)), (1.0, ZERO)]


def summarize(log):
    nonzero = [e for e in log if e["speed"] or e["turn"]]
    reasons = sorted({e["reason"] for e in log})
    return {"frames": len(log), "nonzero_frames": len(nonzero), "reasons": reasons,
            "final_reason": log[-1]["reason"] if log else None}


def _percent(value):
    number = int(value)
    if not 1 <= number <= MAX_SPEED_PERCENT:
        raise argparse.ArgumentTypeError(f"choose 1..{MAX_SPEED_PERCENT}")
    return number


def _pulse(value):
    number = float(value)
    if not 0.05 <= number <= MAX_PULSE_SECONDS:
        raise argparse.ArgumentTypeError(f"choose 0.05..{MAX_PULSE_SECONDS}")
    return number


CONFIRMATION = "WHEELS OFF FLOOR"


def main(argv=None, *, input_fn=input):
    from .fake_robot import FakeSumo, SimLink, VirtualClock

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--live", action="store_true", help="talk to a real robot (zero commands only by default)")
    parser.add_argument("--robot", help="robot IPv4 on the isolated adapter")
    parser.add_argument("--bind", help="IPv4 address assigned to the isolated robot adapter")
    parser.add_argument("--allow-tiny-motion", action="store_true", help="permit the bounded pulse script")
    parser.add_argument("--wheels-off-floor", action="store_true", help="operator confirms the robot is on a stand")
    parser.add_argument("--speed", type=_percent, default=5, help=f"pulse size, 1..{MAX_SPEED_PERCENT} percent")
    parser.add_argument("--pulse", type=_pulse, default=0.3, help=f"pulse seconds, up to {MAX_PULSE_SECONDS}")
    args = parser.parse_args(argv)
    motion = args.allow_tiny_motion and args.wheels_off_floor
    if args.allow_tiny_motion != args.wheels_off_floor:
        parser.error("--allow-tiny-motion and --wheels-off-floor must be given together")
    script = bench_script(args.speed, args.pulse) if motion else [(2.0, ZERO)]

    if not args.live:
        clock = VirtualClock()
        link = SimLink(FakeSumo(), clock)
        driver = BenchDriver(BenchGate(clock(), allow_motion=motion, wheels_off_floor=motion), link, clock)
        driver.wait_ready(sleep=clock.sleep)
        log = run_script(driver, script, wheels_off_floor=motion, sleep=clock.sleep)
        print(json.dumps({"mode": "simulation", "motion_armed": motion, **summarize(log)}, sort_keys=True))
        return 0

    if not args.robot or not args.bind:
        parser.error("--live requires --robot and --bind")
    if motion and input_fn(f"Robot on a stand, wheels clear, cat absent? Type {CONFIRMATION}: ").strip() != CONFIRMATION:
        print(json.dumps({"mode": "live", "error": "not-confirmed"}))
        return 1
    try:
        link = UdpLink(args.robot, args.bind)
    except (OSError, ValueError) as exc:
        print(json.dumps({"mode": "live", "error": type(exc).__name__}))
        return 1
    try:
        driver = BenchDriver(BenchGate(time.monotonic(), allow_motion=motion, wheels_off_floor=motion), link)
        ready = driver.wait_ready()
        log = run_script(driver, script, wheels_off_floor=motion) if ready else []
        report = {"mode": "live", "motion_armed": motion, "ready": ready,
                  **link.evidence(), **link.malformed, **summarize(log)}
    finally:
        link.close()
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
