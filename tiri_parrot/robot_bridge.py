"""Bench bridge: the control server drives a real Jumping Sumo, wheels off the floor only.

Off by default. `python -m tiri_parrot.control_server --robot bench ...` uses it;
without that flag the server stays a pure simulator. The cat is still simulated
(SimWorld), so this mode exists to test the real stop paths end to end on a stand:
deadman release, STOP, link loss, server shutdown and process death, with the
robot's wheels in the air and no cat in the room.

Every frame goes through bench.BenchDriver, so the bench limits apply on top of
the play gate: at most bench.MAX_SPEED_PERCENT, turn always zero, a latched stop on
a stale link, low battery, a released deadman or the 60 s bench session limit.
Bursts are cut to PULSE_CAP_SECONDS (zero frames after that until the play logic
itself returns to zero), which keeps them under bench.MAX_PULSE_SECONDS. These
limits are illustrative bench values, not hardware approval, and this mode is not
a pet-safety control.
"""
import time

from . import bench
from .bench import (COMMAND_PERIOD, LINK_MAX_AGE, MAX_SPEED_PERCENT, STOP_REPEATS, ZERO, BenchDriver, BenchGate,
                    WheelCommand, encode_pcmd)

# Assumption, not measured: Parrot lists the Jumping Sumo at about 7 km/h. Used only
# to turn play speeds (m/s) into PCMD percent; the bench cap applies afterwards.
FULL_SPEED_MPS = 2.0
PULSE_CAP_SECONDS = 0.4
assert PULSE_CAP_SECONDS + COMMAND_PERIOD < bench.MAX_PULSE_SECONDS


def speed_to_percent(speed_mps, full_speed_mps=FULL_SPEED_MPS):
    """Play speed in m/s to a PCMD speed percent, capped at the bench limit."""
    if not isinstance(speed_mps, (int, float)) or speed_mps != speed_mps:
        return 0
    percent = int(round(speed_mps / full_speed_mps * 100))
    return max(-MAX_SPEED_PERCENT, min(MAX_SPEED_PERCENT, percent))


class BenchRobot:
    """Robot side of the control server in bench mode.

    The controller calls `tick` once per server tick (50 ms) with the speed the play
    gate allows and whether the deadman is held, `stop` on any stop, and `idle`
    whenever no session is running. Exactly one PCMD frame goes out per tick.
    """

    source = "robot-bench"

    def __init__(self, link, clock=time.monotonic, full_speed_mps=FULL_SPEED_MPS):
        self.link = link
        self.clock = clock
        self.full_speed_mps = full_speed_mps
        self.driver = None  # a BenchDriver per armed session; its gate latches once
        self.latched_reason = None
        self._burst_started = None
        self._burst_spent = False
        self._idle_seq = 0
        self.last_percent = 0

    # -- telemetry
    def connected(self, now):
        seen = self.link.last_seen
        return self.link.connected and seen is not None and 0 <= now - seen <= LINK_MAX_AGE

    @property
    def battery_percent(self):
        return self.link.battery_percent

    @property
    def measured_speed_mps(self):
        """From SpeedChanged, if this firmware sends it (unknown on 1.0.101)."""
        pct = self.link.motor_speed
        return None if pct is None else round(pct * self.full_speed_mps / 100, 3)

    def evidence(self):
        return self.link.evidence()

    def bench_status(self):
        """Small, display-only summary for the control app's Robot card."""
        link = self.link
        return {"command_percent": self.last_percent, "motor_percent": link.motor_speed,
                "posture": link.posture, "alert": link.alert,
                "event_kinds": len(link.received_commands), "gate_reason": self.latched_reason}

    # -- commands
    def _send_zero(self):
        self.link.send(encode_pcmd(ZERO, self._idle_seq))
        self._idle_seq = (self._idle_seq + 1) % 256

    def idle(self):
        """No armed session: read the robot and keep sending zero."""
        self.link.poll()
        if self.driver is not None:
            self.driver.stop("session-over")
            self._idle_seq = self.driver.seq
            self.driver = None
        self._send_zero()
        self.last_percent = 0

    def tick(self, speed_mps, owner_held):
        """Send one frame. Returns a stop reason once the bench gate latches, else None."""
        now = self.clock()
        if self.driver is None:
            self.driver = BenchDriver(BenchGate(now, allow_motion=True, wheels_off_floor=True), self.link, self.clock)
            self.driver.seq = self._idle_seq
            self.latched_reason = None
            self._burst_started, self._burst_spent = None, False
        percent = speed_to_percent(speed_mps, self.full_speed_mps)
        if percent == 0:
            self._burst_started, self._burst_spent = None, False
        else:
            if self._burst_started is None:
                self._burst_started = now
            if self._burst_spent or now - self._burst_started > PULSE_CAP_SECONDS:
                self._burst_spent = True  # zero until the play logic itself returns to zero
                percent = 0
        command, _reason = self.driver.tick(WheelCommand(percent, 0), owner_present=owner_held, wheels_off_floor=True)
        self.last_percent = command.speed
        if self.driver.gate.latched:
            self.latched_reason = self.driver.gate.arbiter.reason
            return self.latched_reason
        return None

    def stop(self, reason):
        """Immediate zero frames (STOP, deadman release, shutdown). Safe to call any time."""
        if self.driver is not None:
            self.driver.stop(reason)
            self._idle_seq = self.driver.seq
            self.driver = None
        else:
            for _ in range(STOP_REPEATS):
                self._send_zero()
        self.last_percent = 0

    def close(self):
        try:
            self.stop("shutdown")
        finally:
            self.link.close()
