"""Cat observations from camera frames. The core is standard library only.

Pipeline: Frame -> Detector -> list[Detection] -> CatEstimator -> CatObservation.

Observations are tiri_parrot.perception.CatObservation (play-logic contract,
schema 1): observed_at is the frame capture time on the monotonic clock,
detected is True (cat seen), False (confident no cat in view) or None (cannot
tell), distance_m is floor metres to the cat, closing_speed_mps is positive when
the cat approaches, bearing_deg is relative to the robot's retreat axis (0 = cat
straight behind the retreat path, +-180 = cat blocking it), confidence is 0..1.

Front-camera limits, by design and not fixable here:
- The camera sees a forward cone only. detected=False means "no cat in this
  camera's view", never "no cat nearby"; source is "front-camera" so the play
  logic can refuse to treat it as a clear retreat path.
- Distance is a monocular pinhole estimate from box height and an assumed cat
  height. Expect tens of percent error until calibrated on the real robot.
- Field of view and resolution defaults are unverified placeholders.

Detectors are pluggable. AnnotationDetector (stdlib) replays labels for
recorded or synthetic clips. Pixel detectors need OpenCV and live in
tiri_parrot.detectors_cv, imported only when selected.
"""
import json
import math
import threading
from dataclasses import dataclass, field
from pathlib import Path

from .arstream import Frame
from .perception import CatObservation  # the play-logic contract, schema 1

SOURCE = "front-camera"


def observation(observed_at, detected, distance_m=None, closing_speed_mps=None, bearing_deg=None,
                confidence=0.0):
    """A play-logic CatObservation from this front camera (source is always front-camera)."""
    return CatObservation(observed_at, detected, distance_m, closing_speed_mps, bearing_deg, confidence, SOURCE)


@dataclass(frozen=True)
class Detection:
    """One detected object. bbox = (x, y, w, h) image fractions, top-left origin."""
    label: str
    confidence: float
    bbox: tuple
    reference_height_m: float | None = None  # real height of what the box covers, if not a whole cat
    track_id: int | None = None  # set by tracking.TrackingEstimator; None for raw detector output

    def __post_init__(self):
        x, y, w, h = self.bbox
        if not (0 <= self.confidence <= 1) or w <= 0 or h <= 0 or x < -1e-6 or y < -1e-6 \
                or x + w > 1 + 1e-6 or y + h > 1 + 1e-6:
            raise ValueError(f"invalid detection {self!r}")

    def to_dict(self, distance_m=None):
        out = {"label": self.label, "confidence": round(self.confidence, 4),
               "bbox": [round(v, 5) for v in self.bbox], "distance_m": distance_m}
        if self.track_id is not None:  # optional, additive field of the detection message
            out["track_id"] = self.track_id
        return out


@dataclass(frozen=True)
class Scene:
    """What else a detector noticed in a picture. Recognition rules use it."""
    light: float | None = None  # mean brightness, 0..1; None when not measured
    others: tuple = ()  # Detections of other things: a person, a television


@dataclass(frozen=True)
class CameraModel:
    """Pinhole model of the robot's front camera. Every default is an unverified placeholder."""
    width: int = 640
    height: int = 480
    hfov_deg: float = 70.0  # UNVERIFIED for the Jumping Sumo; calibrate on the bench
    cat_height_m: float = 0.25  # assumed visible cat height (standing, head included)
    retreat_reverse: bool = True  # robot retreats backwards, so the camera faces the cat

    @property
    def focal_px(self):
        return (self.width / 2) / math.tan(math.radians(self.hfov_deg) / 2)

    def camera_bearing_deg(self, det: Detection):
        """Horizontal angle of the box centre from the optical axis, positive to the right."""
        cx = (det.bbox[0] + det.bbox[2] / 2) * self.width
        return math.degrees(math.atan2(cx - self.width / 2, self.focal_px))

    def retreat_bearing_deg(self, det: Detection):
        b = self.camera_bearing_deg(det)
        if self.retreat_reverse:
            return b
        return (b + 360) % 360 - 180  # camera faces the retreat direction: centre = blocking

    def distance_m(self, det: Detection):
        """(distance, truncated). A box touching the top or bottom edge is cut off: the cat
        is at least that close, so the result is the distance at which a cat fills the
        frame height (an upper bound on the true distance)."""
        height_m = det.reference_height_m or self.cat_height_m
        h_px = det.bbox[3] * self.height
        estimate = self.focal_px * height_m / h_px
        truncated = det.bbox[1] <= 0.01 or det.bbox[1] + det.bbox[3] >= 0.99
        if truncated:
            estimate = min(estimate, self.focal_px * height_m / self.height)
        return estimate, truncated


class Detector:
    """Interface. detect() returns detections, or None when the frame cannot be judged."""
    name = "detector"
    absence_confidence = 0.0  # confidence to report when a judged frame has no cat
    scene = None  # Scene of the picture judged last, if the detector notices such things

    def detect(self, frame: Frame):
        raise NotImplementedError


class AnnotationDetector(Detector):
    """Replays labels: JSONL lines {"frame": i} or {"t": seconds}, plus "objects": [...].

    Objects use the Detection fields (label, confidence default 1, bbox). A frame
    without a label line returns None (cannot tell). Matching is by frame index in
    the clip (the order frames are passed in) or by nearest `t` within `tolerance`.
    """
    name = "annotations"

    def __init__(self, labels, *, tolerance=0.034, absence_confidence=0.95):
        self.by_index, self.by_time = {}, []
        for item in labels:
            objects = tuple(Detection(o.get("label", "cat"), float(o.get("confidence", 1.0)), tuple(o["bbox"]),
                                      o.get("reference_height_m")) for o in item.get("objects", ()))
            if "frame" in item:
                self.by_index[int(item["frame"])] = objects
            elif "t" in item:
                self.by_time.append((float(item["t"]), objects))
            else:
                raise ValueError("label needs 'frame' or 't'")
        self.by_time.sort()
        self.tolerance = tolerance
        self.absence_confidence = absence_confidence
        self._seen = 0
        self._t0 = None

    @classmethod
    def from_file(cls, path, **kwargs):
        with open(path, encoding="utf-8") as fh:
            return cls([json.loads(line) for line in fh if line.strip()], **kwargs)

    def detect(self, frame: Frame):
        index = self._seen
        self._seen += 1
        if self._t0 is None:
            self._t0 = frame.captured_at
        if index in self.by_index:
            return list(self.by_index[index])
        t = frame.captured_at - self._t0
        best = min(self.by_time, key=lambda item: abs(item[0] - t), default=None)
        if best is not None and abs(best[0] - t) <= self.tolerance:
            return list(best[1])
        return None


@dataclass
class CatEstimator:
    """Turns per-frame detections into CatObservations, with conservative temporal rules.

    - Any cat detection at or above `min_detection_confidence` makes detected=True
      immediately (a cat appearing is never debounced).
    - detected=False needs `absent_frames` consecutive judged frames without a cat;
      until then the observation is detected=None.
    - With several cats, the nearest one is reported.
    - closing_speed_mps comes from consecutive distance estimates, smoothed, and stays
      None until `min_speed_samples` frame-to-frame differences exist (one noisy
      monocular difference is not a speed).
    """
    camera: CameraModel = field(default_factory=CameraModel)
    labels: tuple = ("cat",)
    min_detection_confidence: float = 0.4
    absent_frames: int = 3
    truncated_confidence_scale: float = 0.8
    speed_smoothing: float = 0.5
    max_speed_gap_s: float = 0.5
    min_speed_samples: int = 2

    def __post_init__(self):
        self._absent = 0
        self._last = None  # (captured_at, distance)
        self._speed = None
        self._speed_samples = 0

    def update(self, frame: Frame, detections, absence_confidence: float):
        t = frame.captured_at
        if detections is None:
            self._absent = 0
            self._last, self._speed, self._speed_samples = None, None, 0
            return observation(t, None), None
        cats = [d for d in detections if d.label in self.labels and d.confidence >= self.min_detection_confidence]
        if not cats:
            self._absent += 1
            self._last, self._speed, self._speed_samples = None, None, 0
            if self._absent >= self.absent_frames:
                return observation(t, False, confidence=absence_confidence), None
            return observation(t, None), None
        self._absent = 0
        scored = [(self.camera.distance_m(d), d) for d in cats]
        (distance, truncated), det = min(scored, key=lambda item: item[0][0])
        confidence = det.confidence * (self.truncated_confidence_scale if truncated else 1.0)
        if self._last is not None and 0 < t - self._last[0] <= self.max_speed_gap_s:
            raw = (self._last[1] - distance) / (t - self._last[0])
            self._speed = raw if self._speed is None else (
                self.speed_smoothing * raw + (1 - self.speed_smoothing) * self._speed)
            self._speed_samples += 1
        else:
            self._speed, self._speed_samples = None, 0
        self._last = (t, distance)
        speed = self._speed if self._speed_samples >= self.min_speed_samples else None
        result = observation(t, True, round(distance, 3), None if speed is None else round(speed, 3),
                             round(self.camera.retreat_bearing_deg(det), 2), round(confidence, 4))
        return result, det


class VideoPerception:
    """CatPerception source for the play logic: update() per frame, latest(now) non-blocking.

    latest() returns the newest observation with its original capture time; it
    never refreshes timestamps, so the play logic can judge staleness itself.
    """

    def __init__(self, detector: Detector, estimator=None, hub=None):
        """estimator: tracking.TrackingEstimator (default), recognition.RuledEstimator (the
        same plus pluggable rules) or the per-frame CatEstimator."""
        self.detector = detector
        if estimator is None:
            from .tracking import TrackingEstimator  # noqa: PLC0415 - tracking imports this module
            estimator = TrackingEstimator()
        self.estimator = estimator
        self.hub = hub
        self._lock = threading.Lock()
        self._latest = None
        self.frames = 0

    def update(self, frame: Frame) -> CatObservation:
        try:
            detections = self.detector.detect(frame)
        except Exception:  # a crashing detector means "cannot tell", never "no cat"
            detections = None
        extra = {"scene": self.detector.scene} if hasattr(self.estimator, "rules") else {}
        observation, chosen = self.estimator.update(frame, detections, self.detector.absence_confidence, **extra)
        display = getattr(self.estimator, "display_detections", None)
        with self._lock:
            if self._latest is None or observation.observed_at >= self._latest.observed_at:
                self._latest = observation
            self.frames += 1
        if self.hub is not None:
            shown = display() if display is not None and detections is not None else (detections or [])
            self.hub.publish(frame, shown, observation, self.estimator.camera)
        return observation

    def latest(self, now=None):
        with self._lock:
            return self._latest


def analyze(frames, detector: Detector, estimator=None, hub=None):
    """Runs frames through a detector; yields CatObservations in order."""
    perception = VideoPerception(detector, estimator, hub)
    for frame in frames:
        yield perception.update(frame)


def load_labels(path):
    return AnnotationDetector.from_file(Path(path))
