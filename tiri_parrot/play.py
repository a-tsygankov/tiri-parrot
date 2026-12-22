"""Prey play logic: a seeded behavior state machine behind a final safety gate.

Layering (see docs/PLAY.md):

    CatPerception --> PreyBehavior --(proposal)--> PlayGate --(allowed)--> robot
                                                   (wraps core.SafetyArbiter)

PreyBehavior decides what a small nervous prey animal would do next: invite,
observe, short retreat bursts, unpredictable pauses, freeze when stalked. It
never touches a driver and has no say over safety. PlayGate is the last step
before any output. It runs the shared SafetyArbiter (clock, timeout, owner,
connection, battery, freshness) and adds the play-specific checks: unknown cat,
catch envelope, speed cap, burst length, a limited time with a merely likely cat, motion only with a known cat and a
verified clear retreat path. The first stop latches zero.

Speed is retreat speed along a verified clear path, never robot-forward, and
is in m/s only as a simulation unit: there is no calibration from m/s to the
robot's PCMD percent yet. All limits are illustrative. Simulation only; this is
not a pet-safety control.
"""
from dataclasses import dataclass, field, replace
from enum import Enum
import random

from .core import Intent, SafetyArbiter
from .perception import CatObservation, CatPerception, CatStatus, WIDE_VIEW_SOURCES, classify, finite

SCHEMA_VERSION = 1
HARD_MAX_SPEED_MPS = 0.15  # absolute ceiling; no config can exceed it
MAX_SKITTER_STEPS = 4      # steps per stop-and-go retreat
MAX_LIKELY_S = 10.0        # no config lets a merely likely cat keep a session going longer
MIN_SKITTER_GAP_S = 0.2    # still time between steps; the gate sees each step as its own burst


SEEN = (CatStatus.PRESENT, CatStatus.LIKELY)
NOT_SURE = (CatStatus.UNKNOWN, CatStatus.LIKELY)  # never enough to start or to rearm


class PreyState(str, Enum):
    IDLE = "idle"          # not armed
    INVITE = "invite"      # cat far and calm: occasional tiny movement away
    OBSERVE = "observe"    # still, watching
    RETREAT = "retreat"    # short burst away from an approaching cat
    PAUSE = "pause"        # still after a burst, for a random time
    FREEZE = "freeze"      # cat close or path blocked: hold still
    CAUGHT = "caught"      # cat reached the catch envelope; latched until rearm
    COOLDOWN = "cooldown"  # winding down: still
    ENDED = "ended"        # session over; latched
    FAULT = "fault"        # safety stop; latched until a new session


@dataclass(frozen=True)
class GateLimits:
    """Safety-side limits. Owned by the gate, not by behavior tuning."""
    max_speed_mps: float = HARD_MAX_SPEED_MPS
    catch_envelope_m: float = 0.8
    max_burst_s: float = 0.8
    max_age_s: float = 0.25
    session_s: float = 120.0
    min_confidence: float = 0.6
    max_likely_s: float = 5.0  # a cat only a recognition rule vouches for: still, and at most this long
    release_distance_m: float = 1.5  # cat must be at least this far to rearm after a catch
    absence_sources: frozenset = WIDE_VIEW_SOURCES  # whose "no cat" is trusted

    def validate(self):
        values = (self.max_speed_mps, self.catch_envelope_m, self.max_burst_s, self.max_age_s,
                  self.session_s, self.min_confidence, self.release_distance_m, self.max_likely_s)
        if not all(finite(v) for v in values):
            raise ValueError("invalid gate limits")
        if not 0 < self.max_speed_mps <= HARD_MAX_SPEED_MPS:
            raise ValueError("max speed out of range")
        if self.catch_envelope_m <= 0 or self.max_burst_s <= 0 or self.max_age_s < 0:
            raise ValueError("invalid gate limits")
        if self.session_s <= 0 or not 0 < self.min_confidence <= 1:
            raise ValueError("invalid gate limits")
        if not 0 <= self.max_likely_s <= MAX_LIKELY_S:
            raise ValueError("likely time out of range")
        if self.release_distance_m <= self.catch_envelope_m:
            raise ValueError("release distance must exceed catch envelope")
        if not isinstance(self.absence_sources, frozenset):
            raise ValueError("absence sources must be a frozenset")


@dataclass(frozen=True)
class PlayConfig:
    """Behavior tuning. Validated against GateLimits so it cannot plan unsafe moves."""
    retreat_speed_mps: tuple[float, float] = (0.09, 0.15)
    invite_speed_mps: float = 0.05
    freeze_distance_m: float = 1.2
    freeze_release_m: float = 1.5     # hysteresis: leave freeze only beyond this
    retreat_trigger_m: float = 2.0    # an approaching cat inside this triggers a burst
    invite_distance_m: float = 2.5    # a calm cat beyond this gets invites
    approach_mps: float = 0.05        # closing speed that counts as approaching
    burst_s: tuple[float, float] = (0.25, 0.8)
    pause_s: tuple[float, float] = (2.0, 8.0)
    invite_burst_s: float = 0.25
    invite_period_s: tuple[float, float] = (4.0, 8.0)
    disengage_s: float = 20.0         # cat absent this long ends the session
    cooldown_s: float = 3.0
    # Stop-and-go ("skitter"): one retreat becomes N short steps with still gaps.
    # (1, 1) is a single burst, the original behavior.
    skitter_steps: tuple[int, int] = (1, 1)
    skitter_gap_s: tuple[float, float] = (0.3, 0.6)
    # A cat closing at least this fast ("pounce") makes the prey freeze instead of
    # fleeing. None disables it (original behavior).
    pounce_freeze_mps: float | None = None

    def validate(self, limits: GateLimits):
        nums = (*self.retreat_speed_mps, self.invite_speed_mps, self.freeze_distance_m,
                self.freeze_release_m, self.retreat_trigger_m, self.invite_distance_m,
                self.approach_mps, *self.burst_s, *self.pause_s, self.invite_burst_s,
                *self.invite_period_s, self.disengage_s, self.cooldown_s)
        if not all(finite(v) for v in nums):
            raise ValueError("invalid play config")
        lo, hi = self.retreat_speed_mps
        if not 0 < lo <= hi <= limits.max_speed_mps or not 0 < self.invite_speed_mps <= limits.max_speed_mps:
            raise ValueError("speeds exceed gate limit")
        if not (limits.catch_envelope_m < self.freeze_distance_m < self.freeze_release_m
                and self.freeze_distance_m < self.retreat_trigger_m <= self.invite_distance_m):
            raise ValueError("distance bands out of order")
        for pair in (self.burst_s, self.pause_s, self.invite_period_s):
            if not 0 < pair[0] <= pair[1]:
                raise ValueError("invalid range")
        if self.burst_s[1] > limits.max_burst_s or self.invite_burst_s > limits.max_burst_s:
            raise ValueError("burst exceeds gate limit")
        if self.invite_burst_s <= 0 or self.approach_mps <= 0 or self.disengage_s <= 0:
            raise ValueError("invalid play config")
        if not 0 < self.cooldown_s < limits.session_s:
            raise ValueError("invalid cooldown")
        steps = self.skitter_steps
        if (len(steps) != 2 or not all(type(n) is int for n in steps)
                or not 1 <= steps[0] <= steps[1] <= MAX_SKITTER_STEPS):
            raise ValueError("invalid skitter steps")
        gap = self.skitter_gap_s
        if not all(finite(v) for v in gap) or not MIN_SKITTER_GAP_S <= gap[0] <= gap[1]:
            raise ValueError("invalid skitter gap")
        if self.pounce_freeze_mps is not None and (
                not finite(self.pounce_freeze_mps) or self.pounce_freeze_mps <= self.approach_mps):
            raise ValueError("pounce threshold must exceed approach speed")


@dataclass(frozen=True)
class Interlocks:
    connected: bool = True
    owner_held: bool = True
    battery_ok: bool = True
    retreat_clear: bool = True

    def to_dict(self) -> dict:
        return {k: (v if isinstance(v, bool) else None) for k, v in
                (("connected", self.connected), ("owner_held", self.owner_held),
                 ("battery_ok", self.battery_ok), ("retreat_clear", self.retreat_clear))}


@dataclass(frozen=True)
class CatView:
    status: CatStatus
    distance_m: float | None = None
    closing_speed_mps: float = 0.0
    age_s: float | None = None

    def to_dict(self) -> dict:
        return {"status": self.status.value, "distance_m": self.distance_m,
                "closing_speed_mps": self.closing_speed_mps, "age_s": self.age_s}


@dataclass(frozen=True)
class Proposal:
    state: PreyState
    intent: Intent


class PreyBehavior:
    """Deterministic for a given seed and observation sequence. Times are session seconds."""

    def __init__(self, config: PlayConfig, seed: int):
        self.config = config
        self.rng = random.Random(seed)
        self.state = PreyState.OBSERVE
        self.until = 0.0          # end of current burst / pause / cooldown
        self.speed = 0.0
        self.next_invite = self._draw(config.invite_period_s) / 2
        self.absent_since = None
        self.steps_left = 0       # remaining skitter steps in the current retreat

    def _draw(self, pair):
        return round(self.rng.uniform(*pair), 3)

    def _go(self, state, reason, speed=0.0):
        self.state = state
        return Proposal(state, Intent(speed, reason))

    def step(self, t: float, cat: CatView, path_clear, session_s: float) -> Proposal:
        c = self.config
        if self.state == PreyState.ENDED:
            return self._go(PreyState.ENDED, "ended")
        if self.state != PreyState.COOLDOWN and t >= session_s - c.cooldown_s - 1.0:
            self.until = t + c.cooldown_s
            return self._go(PreyState.COOLDOWN, "session-ending")
        if self.state == PreyState.COOLDOWN:
            if t >= self.until:
                return self._go(PreyState.ENDED, "cooldown-complete")
            return self._go(PreyState.COOLDOWN, "cooldown")
        if cat.status == CatStatus.UNKNOWN:
            return self._go(PreyState.FREEZE, "cat-unknown")
        if cat.status == CatStatus.LIKELY:  # stay in the game, but still
            self.absent_since = None
            if self.state == PreyState.RETREAT:  # the burst ends here and earns its pause
                self.until = t + self._draw(c.pause_s)
            pausing = self.state in (PreyState.RETREAT, PreyState.PAUSE)
            self.speed, self.steps_left = 0.0, 0
            return self._go(PreyState.PAUSE if pausing else PreyState.FREEZE, "cat-likely")
        if cat.status == CatStatus.ABSENT:
            if self.absent_since is None:
                self.absent_since = t
            if t - self.absent_since >= c.disengage_s:
                self.until = t + c.cooldown_s
                return self._go(PreyState.COOLDOWN, "cat-disengaged")
            return self._go(PreyState.OBSERVE, "no-cat")
        self.absent_since = None
        d, v = cat.distance_m, cat.closing_speed_mps
        if d <= c.freeze_distance_m:
            self.steps_left = 0
            return self._go(PreyState.FREEZE, "cat-close")
        if c.pounce_freeze_mps is not None and v >= c.pounce_freeze_mps:
            self.speed, self.steps_left = 0.0, 0
            return self._go(PreyState.FREEZE, "pounce-freeze")
        if self.state == PreyState.FREEZE and d < c.freeze_release_m:
            return self._go(PreyState.FREEZE, "holding-freeze")
        if self.state in (PreyState.RETREAT, PreyState.INVITE) and t < self.until and self.speed > 0:
            if path_clear is not True:
                self.speed, self.steps_left = 0.0, 0
                return self._go(PreyState.FREEZE, "path-blocked")
            return self._go(self.state, self._burst_reason(), self.speed)
        if self.state == PreyState.RETREAT:  # burst or step finished
            if self.steps_left > 0:
                self.until = t + self._draw(c.skitter_gap_s)
                return self._go(PreyState.PAUSE, "skitter-gap")
            self.speed = 0.0
            self.until = t + self._draw(c.pause_s)
            return self._go(PreyState.PAUSE, "pause")
        if self.state == PreyState.PAUSE and t < self.until:
            return self._go(PreyState.PAUSE, "skitter-gap" if self.steps_left > 0 else "pause")
        if self.state == PreyState.PAUSE and self.steps_left > 0:  # next skitter step
            if path_clear is not True:
                self.speed, self.steps_left = 0.0, 0
                return self._go(PreyState.FREEZE, "path-blocked")
            self.steps_left -= 1
            self.until = t + self._draw(c.burst_s)
            return self._go(PreyState.RETREAT, "skitter-step", self.speed)
        self.speed, self.steps_left = 0.0, 0
        if v >= c.approach_mps and d <= c.retreat_trigger_m:
            if path_clear is not True:
                return self._go(PreyState.FREEZE, "path-blocked")
            self.speed = round(self.rng.uniform(*c.retreat_speed_mps), 3)
            lo, hi = c.skitter_steps
            # Draw the step count only for stop-and-go configs, so single-burst
            # configs keep the original random sequence for a given seed.
            self.steps_left = (self.rng.randint(lo, hi) if hi > lo else lo) - 1
            self.until = t + self._draw(c.burst_s)
            return self._go(PreyState.RETREAT, "skitter-step" if hi > 1 else "burst", self.speed)
        if d >= c.invite_distance_m and v < c.approach_mps:
            if t >= self.next_invite and path_clear is True:
                self.speed = c.invite_speed_mps
                self.until = t + c.invite_burst_s
                self.next_invite = t + self._draw(c.invite_period_s)
                return self._go(PreyState.INVITE, "invite-wiggle", self.speed)
            return self._go(PreyState.INVITE, "invite-wait")
        return self._go(PreyState.OBSERVE, "watching")

    def _burst_reason(self):
        if self.state == PreyState.INVITE:
            return "invite-wiggle"
        lo, hi = self.config.skitter_steps
        return "skitter-step" if hi > 1 else "burst"

    def halt(self, state: PreyState):
        self.state, self.speed, self.steps_left = state, 0.0, 0

    def resume(self):
        self.state, self.speed, self.until, self.steps_left = PreyState.OBSERVE, 0.0, 0.0, 0


class PlayGate:
    """Final gate between behavior and any output. Fails closed and latches."""

    def __init__(self, limits: GateLimits, started_at: float):
        limits.validate()
        self.limits = limits
        self.started_at = started_at
        self.arbiter = SafetyArbiter(started_at, limits.session_s, limits.max_age_s)
        self.moving_since = None
        self.likely_since = None

    @property
    def latched(self):
        return self.arbiter.latched

    @property
    def cause(self):
        return self.arbiter.reason

    def stop(self, cause):
        self.moving_since = None
        self.arbiter.stop(cause)
        return Intent(reason=self.arbiter.reason)

    def evaluate(self, now, obs, cat: CatView, locks: Interlocks, proposed: Intent) -> Intent:
        if self.arbiter.latched:
            return Intent(reason="latched")
        if not isinstance(obs, CatObservation):  # no observation at all: unknown cat
            return self.stop("unknown-cat")
        observed_at = obs.observed_at
        reason = self.arbiter.check(now, observed_at, connected=locks.connected,
                                    owner_held=locks.owner_held, battery_ok=locks.battery_ok)
        if reason is not None:
            self.moving_since = None
            return Intent(reason=reason)
        if not isinstance(locks.retreat_clear, bool):
            return self.stop("interlock")
        if cat.status == CatStatus.UNKNOWN:
            return self.stop("unknown-cat")
        if cat.status != CatStatus.LIKELY:
            self.likely_since = None
        elif self.likely_since is None:
            self.likely_since = now
        elif now - self.likely_since > self.limits.max_likely_s:
            return self.stop("unknown-cat")
        if cat.status in SEEN and cat.distance_m <= self.limits.catch_envelope_m:
            return self.stop("catch-envelope")
        speed = proposed.speed_mps if isinstance(proposed, Intent) else None
        if not finite(speed) or not 0 <= speed <= self.limits.max_speed_mps:
            return self.stop("intent-out-of-bounds")
        if speed == 0:
            self.moving_since = None
            return Intent(0.0, proposed.reason)
        if cat.status != CatStatus.PRESENT:
            return self.stop("motion-without-cat")
        if locks.retreat_clear is not True:
            return self.stop("blocked-path")
        if self.moving_since is None:
            self.moving_since = now
        if now - self.moving_since > self.limits.max_burst_s:
            return self.stop("burst-too-long")
        return Intent(speed, proposed.reason)

    def rearm(self, now):
        """Fresh arbiter on the same session clock (timeout is not reset)."""
        self.arbiter = SafetyArbiter(self.started_at, self.limits.session_s, self.limits.max_age_s)
        self.arbiter.last_now = now
        self.moving_since = None
        self.likely_since = None


_ENDED_CAUSES = {"owner-ended", "session-ended", "timeout"}


@dataclass(frozen=True)
class Decision:
    session_id: str
    seq: int
    t: float
    state: PreyState
    proposed: Intent
    allowed: Intent
    latched: bool
    stop_cause: str | None
    cat: CatView
    interlocks: Interlocks

    def to_dict(self) -> dict:
        return {"schema": SCHEMA_VERSION, "session_id": self.session_id, "seq": self.seq,
                "t": round(self.t, 3), "state": self.state.value,
                "proposed": {"speed_mps": self.proposed.speed_mps, "reason": self.proposed.reason},
                "allowed": {"speed_mps": self.allowed.speed_mps, "reason": self.allowed.reason},
                "latched": self.latched, "stop_cause": self.stop_cause,
                "cat": self.cat.to_dict(), "interlocks": self.interlocks.to_dict()}


class PlaySession:
    """One supervised play session. The only object a UI or driver loop talks to.

    ``tick`` returns a Decision; ``decision.allowed`` is the only intent that may
    reach a driver. Faults latch until a NEW PlaySession is created. A catch can
    be rearmed by the owner once the cat has moved away; nothing restarts itself.
    """

    def __init__(self, perception: CatPerception, seed: int, *, session_id: str = "sim",
                 config: PlayConfig = PlayConfig(), limits: GateLimits = GateLimits()):
        if not isinstance(perception, CatPerception):
            raise TypeError("perception must implement CatPerception")
        if type(seed) is not int:
            raise ValueError("seed must be an int")
        limits.validate()
        config.validate(limits)
        self.perception = perception
        self.seed = seed
        self.session_id = session_id
        self.config, self.limits = config, limits
        self.behavior = PreyBehavior(config, seed)
        self.gate = None
        self.started_at = None
        self.seq = 0
        self.last = None

    @property
    def state(self) -> PreyState:
        return self.last.state if self.last else PreyState.IDLE

    def arm(self, now: float, locks: Interlocks) -> str | None:
        """Owner action: start the session. Returns None on success, else why not.

        Preflight: interlocks true, path flag a bool, and a fresh observation
        that is not unknown. A refused arm leaves the session idle.
        """
        if self.gate is not None:
            return "already-armed"
        if not finite(now):
            return "invalid-clock"
        if not all(v is True for v in (locks.connected, locks.owner_held, locks.battery_ok)) \
                or not isinstance(locks.retreat_clear, bool):
            return "interlock"
        try:
            obs = self.perception.latest(now)
        except Exception:
            obs = None
        cat = self._view(now, obs)
        if cat.status in NOT_SURE:
            return "unknown-cat"
        if not 0 <= cat.age_s <= self.limits.max_age_s:
            return "stale-observation"
        if cat.status == CatStatus.PRESENT and cat.distance_m <= self.limits.release_distance_m:
            return "cat-too-close"
        self.started_at = now
        self.gate = PlayGate(self.limits, now)
        return None

    def _view(self, now, obs) -> CatView:
        status = classify(obs, self.limits.min_confidence, self.limits.absence_sources)
        age = round(now - obs.observed_at, 3) if status != CatStatus.UNKNOWN and finite(now) else None
        if status in SEEN:
            v = obs.closing_speed_mps if obs.closing_speed_mps is not None else 0.0
            return CatView(status, obs.distance_m, v, age)
        return CatView(status, None, 0.0, age)

    def _latched_state(self) -> PreyState:
        cause = self.gate.cause
        if cause == "catch-envelope":
            return PreyState.CAUGHT
        if cause in _ENDED_CAUSES:
            return PreyState.ENDED
        return PreyState.FAULT

    def tick(self, now: float, locks: Interlocks) -> Decision:
        try:
            obs = self.perception.latest(now)
        except Exception:  # a broken perception source is an unknown cat
            obs = None
        cat = self._view(now, obs)
        if self.gate is None:
            return self._record(now, PreyState.IDLE, Intent(reason="not-armed"),
                                Intent(reason="not-armed"), cat, locks)
        t = now - self.started_at if finite(now) else float("nan")
        if self.gate.latched:
            zero = Intent(reason="latched")
            return self._record(now, self._latched_state(), zero, zero, cat, locks)
        proposal = self.behavior.step(t, cat, locks.retreat_clear, self.limits.session_s) \
            if finite(t) else Proposal(PreyState.FAULT, Intent(reason="invalid-clock"))
        allowed = self.gate.evaluate(now, obs, cat, locks, proposal.intent)
        state = proposal.state
        if self.gate.latched:
            state = self._latched_state()
            self.behavior.halt(state)
        elif proposal.state == PreyState.ENDED:
            self.gate.stop("session-ended")
            allowed = Intent(reason="session-ended")
        return self._record(now, state, proposal.intent, allowed, cat, locks)

    def _record(self, now, state, proposed, allowed, cat, locks) -> Decision:
        self.seq += 1
        t = now - self.started_at if self.started_at is not None and finite(now) else 0.0
        latched = bool(self.gate and self.gate.latched)
        self.last = Decision(self.session_id, self.seq, t, state, proposed, allowed, latched,
                             self.gate.cause if latched else None, cat, locks)
        return self.last

    def emergency_stop(self):
        if self.gate is None:  # stop before arming: make the session unusable
            self.started_at = 0.0
            self.gate = PlayGate(self.limits, 0.0)
        self.gate.stop("emergency-stop")
        self.behavior.halt(PreyState.FAULT)

    def end(self):
        if self.gate is not None:
            self.gate.stop("owner-ended")
            self.behavior.halt(PreyState.ENDED)

    def rearm_after_catch(self, now: float, locks: Interlocks) -> bool:
        """Owner action. Allowed only after a catch, with the cat clearly away."""
        if self.gate is None or self.gate.cause != "catch-envelope":
            return False
        if locks.owner_held is not True or locks.connected is not True or locks.battery_ok is not True:
            return False
        if not finite(now) or now < self.gate.arbiter.last_now:
            return False
        if now - self.started_at >= self.limits.session_s - self.config.cooldown_s - 1.0:
            return False
        try:
            obs = self.perception.latest(now)
        except Exception:
            return False
        cat = self._view(now, obs)
        if cat.age_s is None or not 0 <= cat.age_s <= self.limits.max_age_s:
            return False
        if cat.status == CatStatus.PRESENT and cat.distance_m < self.limits.release_distance_m:
            return False
        if cat.status in NOT_SURE:
            return False
        self.gate.rearm(now)
        self.behavior.resume()
        return True
