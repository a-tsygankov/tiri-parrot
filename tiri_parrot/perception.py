"""Abstract cat-perception contract consumed by the prey play logic.

Any source of cat sightings (scripted simulation, recorded replay, the future
video pipeline, a room camera) implements :class:`CatPerception` and returns
:class:`CatObservation` values. The play logic never talks to a camera or a
detector directly, so a source can be swapped without touching behavior code.

Conventions (all illustrative, nothing here is calibrated):
- Times are monotonic seconds from the same clock the control loop uses.
- ``observed_at`` is when the underlying frame was captured, not when the
  detector finished, so detector latency counts against freshness.
- Distances are metres on the floor between the cat and the robot's nearest
  point. ``closing_speed_mps`` is positive when the cat approaches the robot.
- ``bearing_deg`` is the cat's direction relative to the robot's retreat axis:
  0 means the cat is directly behind the retreat path (ideal), +/-180 means the
  cat stands in the way of the retreat. It is advisory for now.
- ``detected`` is True when a cat is seen, False when the source is confident
  there is no cat in view, and None when it cannot tell (occlusion, blur,
  camera not streaming). Unknown always means stop in the play logic.
- ``rule`` is set when only a recognition rule (recognition.py) let this sighting
  count although the detector was not sure. Such a cat is LIKELY, never PRESENT,
  whatever its confidence: reason to stand still, not to move.
- ``source`` names the sensor. "No cat" is trusted only from sources that see
  the whole play area (WIDE_VIEW_SOURCES); from "front-camera" it is unknown.

This module only describes and validates data. It makes no safety claim.
"""
from dataclasses import asdict, dataclass
from enum import Enum
import math
from typing import Protocol, runtime_checkable

SCHEMA_VERSION = 1


def finite(value) -> bool:
    if isinstance(value, bool) or not isinstance(value, (float, int)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


@dataclass(frozen=True)
class CatObservation:
    observed_at: float
    detected: bool | None
    distance_m: float | None = None
    closing_speed_mps: float | None = None
    bearing_deg: float | None = None
    confidence: float = 0.0
    source: str = "unknown"
    rule: str | None = None

    def to_dict(self) -> dict:
        out = {"schema": SCHEMA_VERSION, **asdict(self)}
        if self.rule is None:  # optional, additive field
            del out["rule"]
        return out

    @classmethod
    def from_dict(cls, data: dict) -> "CatObservation":
        """Build from a JSON-decoded mapping. Unknown keys are ignored.

        Values are not coerced: a malformed field stays malformed and is
        classified as invalid by :func:`classify`.
        """
        if not isinstance(data, dict) or data.get("schema", SCHEMA_VERSION) != SCHEMA_VERSION:
            raise ValueError("unsupported cat observation")
        fields = ("observed_at", "detected", "distance_m", "closing_speed_mps",
                  "bearing_deg", "confidence", "source", "rule")
        return cls(**{k: data[k] for k in fields if k in data})


@runtime_checkable
class CatPerception(Protocol):
    """Anything that can report the latest cat observation.

    ``latest(now)`` must not block. It returns the newest observation it has,
    or None if it has never produced one. It must not invent fresh data: an old
    observation is returned with its original ``observed_at`` so the safety
    gate can reject it as stale.
    """

    def latest(self, now: float) -> CatObservation | None: ...


class CatStatus(str, Enum):
    PRESENT = "present"  # valid, confident sighting with distance
    LIKELY = "likely"    # weak sighting accepted by a recognition rule; hold still
    ABSENT = "absent"    # confident that no cat is in view
    UNKNOWN = "unknown"  # cannot tell; play logic must stop


# Sources whose "no cat" covers the whole play area. The robot's front camera
# sees only a narrow forward cone, so its detected=False means "not in view",
# not "no cat nearby", and is treated as unknown.
WIDE_VIEW_SOURCES = frozenset({"sim", "room-camera"})


def classify(obs, min_confidence: float, absence_sources=WIDE_VIEW_SOURCES) -> CatStatus:
    """Reduce an observation to present / likely / absent / unknown, failing closed.

    detected=False counts as ABSENT only from a source in ``absence_sources``.
    Freshness is checked separately by the safety arbiter, because it depends
    on the loop's clock.
    """
    if not isinstance(obs, CatObservation) or not finite(obs.observed_at):
        return CatStatus.UNKNOWN
    if not finite(obs.confidence) or not 0 <= obs.confidence <= 1:
        return CatStatus.UNKNOWN
    if obs.confidence < min_confidence and not (obs.rule and obs.detected is True):
        return CatStatus.UNKNOWN
    if obs.detected is False:
        return CatStatus.ABSENT if obs.source in absence_sources else CatStatus.UNKNOWN
    if obs.detected is not True:
        return CatStatus.UNKNOWN
    if not finite(obs.distance_m) or obs.distance_m < 0:
        return CatStatus.UNKNOWN
    if obs.closing_speed_mps is not None and not finite(obs.closing_speed_mps):
        return CatStatus.UNKNOWN
    if obs.bearing_deg is not None and not finite(obs.bearing_deg):
        return CatStatus.UNKNOWN
    return CatStatus.PRESENT if obs.rule is None else CatStatus.LIKELY
