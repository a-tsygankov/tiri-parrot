"""Pure deterministic simulation and shared safety arbiter; no transport or hardware safety claim."""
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

class SafetyArbiter:
    """Session-scoped, fail-closed checks shared by gameplay and the bench driver.

    The first stop reason latches until a NEW arbiter is created. Callers supply
    monotonic seconds. Limits are illustrative, never hardware-approved.
    """

    def __init__(self, started_at: float, session_seconds: float, max_age: float):
        for value in (started_at, session_seconds, max_age):
            if not _finite_measurement(value):
                raise ValueError("invalid session")
        if session_seconds <= 0 or max_age < 0:
            raise ValueError("invalid session")
        self.started_at = self.last_now = started_at
        self.session_seconds = session_seconds
        self.max_age = max_age
        self.latched = False
        self.reason = None

    def stop(self, reason: str) -> str:
        if not self.latched:
            self.latched = True
            self.reason = reason
        return reason

    def check(self, now, observed_at, *, connected, owner_held, battery_ok):
        """Return a stop reason, or None when these inputs permit an intent."""
        if self.latched:
            return "latched"
        if not _finite_measurement(now) or not _finite_measurement(observed_at):
            return self.stop("invalid-clock")
        if now < self.last_now:
            return self.stop("clock-regression")
        self.last_now = now
        if now - self.started_at >= self.session_seconds:
            return self.stop("timeout")
        if owner_held is not True or connected is not True or battery_ok is not True:
            return self.stop("interlock")
        if not 0 <= now - observed_at <= self.max_age:
            return self.stop("stale-observation")
        return None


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
        self.started_at = started_at
        self.arbiter = SafetyArbiter(started_at, self.SESSION_SECONDS, self.MAX_AGE)

    @property
    def latched(self) -> bool:
        return self.arbiter.latched

    def stop(self, reason: str) -> Intent:
        self.arbiter.stop(reason)
        return Intent(reason=reason)

    def tick(self, obs: Observation) -> Intent:
        reason = self.arbiter.check(obs.now, obs.observed_at, connected=obs.connected,
                                    owner_held=obs.owner_held, battery_ok=obs.battery_ok)
        if reason is not None:
            return Intent(reason=reason)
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
