"""Pure deterministic simulation; no robot transport or hardware safety claim."""
from dataclasses import dataclass
from enum import Enum
import math

def _finite_measurement(value):
    if isinstance(value, bool) or not isinstance(value, (float, int)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        # Arbitrary-size Python integers may be outside the floating-point range.
        return False


class Mode(str, Enum):
    NERVOUS = "nervous"
    RUNAWAY = "runaway"

@dataclass(frozen=True)
class Observation:
    now: float
    observed_at: float
    cat_distance_m: float | None
    retreat_clear: bool
    connected: bool = True
    owner_held: bool = True
    battery_ok: bool = True

@dataclass(frozen=True)
class Intent:
    speed_mps: float = 0.0  # positive means verified retreat, not robot-forward
    reason: str = "idle"

class Simulator:
    """Single session; stops are latched until a NEW session is created.
    Caller supplies monotonic seconds; actual transport/watchdog is absent.
    Thresholds are illustrative, never hardware-approved.
    """
    MAX_SPEED = 0.15
    STOP_DISTANCE = 0.8
    MAX_AGE = 0.25
    SESSION_SECONDS = 120.0

    def __init__(self, mode: Mode, started_at: float):
        if not isinstance(mode, Mode) or not _finite_measurement(started_at):
            raise ValueError("invalid session")
        self.mode = mode
        self.started_at = self.last_now = started_at
        self.latched = False

    def stop(self, reason: str) -> Intent:
        self.latched = True
        return Intent(reason=reason)

    def tick(self, obs: Observation) -> Intent:
        if self.latched:
            return Intent(reason="latched")
        if not _finite_measurement(obs.now) or not _finite_measurement(obs.observed_at):
            return self.stop("invalid-clock")
        if obs.now < self.last_now:
            return self.stop("clock-regression")
        self.last_now = obs.now
        if obs.now - self.started_at >= self.SESSION_SECONDS:
            return self.stop("timeout")
        if obs.owner_held is not True or obs.connected is not True or obs.battery_ok is not True:
            return self.stop("interlock")
        if not 0 <= obs.now - obs.observed_at <= self.MAX_AGE:
            return self.stop("stale-observation")
        d = obs.cat_distance_m
        if not _finite_measurement(d) or d < 0:
            return self.stop("unknown-cat")
        if d <= self.STOP_DISTANCE:
            return self.stop("freeze-for-catch")
        if obs.retreat_clear is not True:
            return self.stop("blocked-path")
        elapsed = obs.now - self.started_at
        if self.mode == Mode.RUNAWAY and d <= 2.0 and elapsed % 4 < 0.5:
            return Intent(self.MAX_SPEED, "retreat-burst")
        if self.mode == Mode.NERVOUS and elapsed % 6 < 0.25:
            return Intent(0.05, "tiny-retreat")
        return Intent(reason="observe")
