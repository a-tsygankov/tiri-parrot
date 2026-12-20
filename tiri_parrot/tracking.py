"""Multi-frame cat tracking. Standard library only.

TrackingEstimator is a drop-in replacement for vision.CatEstimator: same
update(frame, detections, absence_confidence) -> (CatObservation, Detection)
signature, same CatObservation contract (schema 1, source "front-camera").
What it adds over the per-frame estimator:

- Identity. Each cat gets a track (id, filtered box, filtered distance and
  closing speed). Speed is measured along one track, so two cats in view no
  longer produce a fake speed when the nearest one changes.
- Smoothing. Box and distance go through alpha-beta filters (constant
  velocity), which is steadier than raw frame-to-frame differences.
- Short gaps. A detector that misses the cat for a frame or two does not make
  the observation drop to unknown at once: the track coasts for at most
  `max_coast_s`, its confidence decays with time since the last hit, and the
  reported distance is held (not extrapolated) and never farther than the last
  measured one.
- Gating. A detection joins a track only if it overlaps the predicted box or
  sits near it, and its height is within `max_size_ratio` of the prediction, so
  a stray box cannot drag a track's distance.
- Weak detections. A detection between `low_confidence` and
  `min_detection_confidence` can extend an existing track but never starts one.
- Track confidence. Repeated hits raise a track's confidence (noisy-OR with a
  per-hit decay, capped). The values are uncalibrated starting points; with the
  defaults a cat scored 0.6 on every frame settles near 0.83 and one scored 0.4
  near 0.69. Coasting confidence halves roughly every 0.2 s.

Rules kept from the per-frame estimator (docs/VIDEO.md):
- A new cat detection at or above `min_detection_confidence` gives detected=True
  on that very frame. Appearance is never debounced.
- detected=False needs `absent_frames` consecutive judged frames without any cat
  detection and no live track. Until then the observation is detected=None,
  unless a track is coasting.
- A frame the detector cannot judge (None) gives detected=None. Tracks are kept
  but not updated, so they age and expire on their own.
- The nearest track is reported (nearest is the safe choice). Tracks whose boxes
  mostly overlap it (`same_cat_overlap`, of the smaller box) are taken as the same
  cat seen twice by the detector: the observation keeps the nearest distance but
  takes the strongest confidence (and that track's speed) of the group.

Nothing here is calibrated against the real camera or Tiri.
"""
import math
from dataclasses import dataclass, field

from .arstream import Frame
from .vision import CameraModel, Detection, observation


def iou(a, b):
    """Intersection over union of two (x, y, w, h) boxes."""
    ax1, ay1, bx1, by1 = a[0] + a[2], a[1] + a[3], b[0] + b[2], b[1] + b[3]
    iw = min(ax1, bx1) - max(a[0], b[0])
    ih = min(ay1, by1) - max(a[1], b[1])
    if iw <= 0 or ih <= 0:
        return 0.0
    inter = iw * ih
    return inter / (a[2] * a[3] + b[2] * b[3] - inter)


def overlap_of_smaller(a, b):
    """Intersection area divided by the smaller box's area (1 = one box inside the other)."""
    iw = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    ih = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    if iw <= 0 or ih <= 0:
        return 0.0
    return iw * ih / max(min(a[2] * a[3], b[2] * b[3]), 1e-9)


def center_distance(a, b):
    """Centre distance of two boxes divided by the larger box diagonal (0 = same centre)."""
    dx = (a[0] + a[2] / 2) - (b[0] + b[2] / 2)
    dy = (a[1] + a[3] / 2) - (b[1] + b[3] / 2)
    scale = max(math.hypot(a[2], a[3]), math.hypot(b[2], b[3]), 1e-6)
    return math.hypot(dx, dy) / scale


class AlphaBeta:
    """Alpha-beta (g-h) filter: a steady-state constant-velocity Kalman filter for one value."""

    def __init__(self, value, alpha, beta):
        self.value, self.rate, self.alpha, self.beta = value, 0.0, alpha, beta
        self.updates = 0

    def predict(self, dt):
        return self.value + self.rate * dt

    def update(self, measured, dt):
        if dt <= 0:  # same timestamp: average the measurement in, keep the rate
            self.value += self.alpha * (measured - self.value)
            return
        predicted = self.predict(dt)
        residual = measured - predicted
        self.value = predicted + self.alpha * residual
        self.rate += self.beta * residual / dt
        self.updates += 1


@dataclass
class Track:
    id: int
    born_at: float
    last_hit: float
    box: list  # AlphaBeta for x, y, w, h
    range_m: AlphaBeta
    confidence: float
    detection_confidence: float
    measured_m: float
    truncated: bool
    hits: int = 1
    reference_height_m: float | None = None
    hit_this_frame: bool = True

    def predicted_box(self, now):
        dt = max(0.0, now - self.last_hit)
        x, y, w, h = (f.predict(dt) for f in self.box)
        w, h = max(w, 1e-3), max(h, 1e-3)
        return (x, y, w, h)

    def current_box(self):
        """Filtered box clipped to the image, as Detection fractions."""
        x, y, w, h = (f.value for f in self.box)
        x0, y0 = min(max(x, 0.0), 0.999), min(max(y, 0.0), 0.999)
        x1, y1 = min(max(x + w, x0 + 1e-3), 1.0), min(max(y + h, y0 + 1e-3), 1.0)
        return (x0, y0, x1 - x0, y1 - y0)


@dataclass
class TrackingEstimator:
    """Per-frame detections -> tracks -> one CatObservation for the nearest cat. See module doc."""
    camera: CameraModel = field(default_factory=CameraModel)
    labels: tuple = ("cat",)
    min_detection_confidence: float = 0.4  # may start a track and report a cat at once
    low_confidence: float = 0.2  # may only extend an existing track
    absent_frames: int = 3
    truncated_confidence_scale: float = 0.8
    min_iou: float = 0.1
    max_center_distance: float = 0.6  # gate for small, fast boxes that no longer overlap
    max_size_ratio: float = 1.6  # box height may change at most this much from the prediction
    same_cat_overlap: float = 0.7  # tracks whose boxes overlap this much (of the smaller box) are one cat
    max_coast_s: float = 0.4
    coast_half_life_s: float = 0.2
    hit_decay: float = 0.7  # weight of past evidence in the noisy-OR track confidence
    max_track_confidence: float = 0.95
    box_alpha: float = 0.6
    box_beta: float = 0.2
    range_alpha: float = 0.5
    range_beta: float = 0.15
    speed_min_hits: int = 3  # two frame-to-frame differences, as in CatEstimator
    max_speed_gap_s: float = 0.5

    def __post_init__(self):
        if not 0 <= self.low_confidence <= self.min_detection_confidence <= 1:
            raise ValueError("need 0 <= low_confidence <= min_detection_confidence <= 1")
        if self.max_coast_s < 0 or self.coast_half_life_s <= 0 or not 0 <= self.hit_decay < 1:
            raise ValueError("invalid coasting or confidence parameters")
        self.tracks: list[Track] = []
        self._next_id = 1
        self._absent = 0
        self._last_t = None
        self.target_id = None

    # ------------------------------------------------------------------ helpers

    def _distance(self, box, reference_height_m):
        det = Detection("cat", 1.0, box, reference_height_m)
        return self.camera.distance_m(det)

    def _coast_confidence(self, track, now):
        age = max(0.0, now - track.last_hit)
        return track.confidence * 0.5 ** (age / self.coast_half_life_s)

    def _associate(self, detections, now):
        """Greedy matching by IoU (or centre distance) against predicted boxes."""
        pairs = []
        for ti, track in enumerate(self.tracks):
            predicted = track.predicted_box(now)
            for di, det in enumerate(detections):
                ratio = det.bbox[3] / predicted[3]
                if not 1 / self.max_size_ratio <= ratio <= self.max_size_ratio:
                    continue  # a different object (or a stray box), not this cat at a new range
                overlap = iou(predicted, det.bbox)
                near = center_distance(predicted, det.bbox)
                if overlap >= self.min_iou or near <= self.max_center_distance:
                    pairs.append((overlap - 0.1 * near, ti, di))
        pairs.sort(reverse=True)
        used_t, used_d, matches = set(), set(), []
        for _score, ti, di in pairs:
            if ti in used_t or di in used_d:
                continue
            used_t.add(ti)
            used_d.add(di)
            matches.append((self.tracks[ti], detections[di]))
        return matches, used_d

    def _hit(self, track, det, now):
        dt = now - track.last_hit
        for f, measured in zip(track.box, det.bbox):
            f.update(measured, dt)
        distance, truncated = self.camera.distance_m(det)
        track.range_m.update(distance, dt)
        if truncated:  # a cut-off box bounds the distance from above
            track.range_m.value = min(track.range_m.value, distance)
        prior = track.confidence * self.hit_decay
        track.confidence = min(self.max_track_confidence, 1 - (1 - prior) * (1 - det.confidence))
        track.detection_confidence = det.confidence
        track.measured_m, track.truncated = distance, truncated
        track.reference_height_m = det.reference_height_m
        track.last_hit = now
        track.hits += 1
        track.hit_this_frame = True

    def _spawn(self, det, now):
        distance, truncated = self.camera.distance_m(det)
        track = Track(self._next_id, now, now, [AlphaBeta(v, self.box_alpha, self.box_beta) for v in det.bbox],
                      AlphaBeta(distance, self.range_alpha, self.range_beta), det.confidence, det.confidence,
                      distance, truncated, reference_height_m=det.reference_height_m)
        self._next_id += 1
        self.tracks.append(track)

    # --------------------------------------------------------------------- API

    def reset(self):
        self.__post_init__()

    def update(self, frame: Frame, detections, absence_confidence: float):
        now = frame.captured_at
        if self._last_t is not None and now < self._last_t:  # clock went backwards: start over
            self.tracks = []
        self._last_t = now
        for track in self.tracks:
            track.hit_this_frame = False
        self.tracks = [t for t in self.tracks if now - t.last_hit <= self.max_coast_s]

        if detections is None:  # cannot judge this frame: unknown, tracks age on their own
            self._absent = 0
            self.target_id = None
            return observation(now, None), None

        cats = [d for d in detections if d.label in self.labels and d.confidence >= self.low_confidence]
        strong = [d for d in cats if d.confidence >= self.min_detection_confidence]
        matches, used = self._associate(cats, now)
        for track, det in matches:
            self._hit(track, det, now)
        for di, det in enumerate(cats):
            if di not in used and det.confidence >= self.min_detection_confidence:
                self._spawn(det, now)

        if strong or matches:
            self._absent = 0
        else:
            self._absent += 1
        if not self.tracks:
            self.target_id = None
            if self._absent >= self.absent_frames:
                return observation(now, False, confidence=absence_confidence), None
            return observation(now, None), None

        def report_distance(track):
            if track.hit_this_frame:
                return track.range_m.value
            # Coasting: hold the last estimate, never farther than the last measurement.
            # No extrapolation: a filter rate that overshoots would invent a nearer cat.
            return min(track.range_m.value, track.measured_m)

        def report_confidence(track):
            if track.hit_this_frame:
                # A brand new track reports the detection's own confidence; it cannot
                # be more certain than the single frame that made it.
                value = track.confidence if track.hits > 1 else track.detection_confidence
            else:
                value = self._coast_confidence(track, now)
            return value * (self.truncated_confidence_scale if track.truncated else 1.0)

        def speed_of(track):
            if track.hits >= self.speed_min_hits and track.range_m.updates >= self.speed_min_hits - 1 \
                    and now - track.last_hit <= self.max_speed_gap_s:
                return -track.range_m.rate
            return None

        target = min(self.tracks, key=lambda t: (report_distance(t), t.id))
        self.target_id = target.id
        distance = max(report_distance(target), 0.01)
        # Detectors often return a second, partial box on the same cat (a head, or the
        # body without the tail). Tracks whose boxes mostly overlap the nearest one are
        # taken as the same cat: the nearest distance stands, the confidence is the
        # strongest of the group, and speed comes from the strongest track that has one.
        box = target.current_box()
        group = [t for t in self.tracks if t is target or overlap_of_smaller(box, t.current_box()) >= self.same_cat_overlap]
        strongest = max(group, key=report_confidence)
        confidence = report_confidence(strongest)
        speed = speed_of(target)
        if speed is None or strongest is not target:
            with_speed = [t for t in sorted(group, key=report_confidence, reverse=True) if speed_of(t) is not None]
            speed = speed_of(with_speed[0]) if with_speed else speed
        chosen = Detection("cat", round(min(1.0, confidence), 4), box, target.reference_height_m, target.id)
        result = observation(now, True, round(distance, 3), None if speed is None else round(speed, 3),
                             round(self.camera.retreat_bearing_deg(chosen), 2), round(min(1.0, confidence), 4))
        return result, chosen

    def display_detections(self):
        """Tracks updated on the last frame, as Detections with track ids (for the video panel)."""
        out = []
        for track in self.tracks:
            if track.hit_this_frame:
                conf = track.confidence if track.hits > 1 else track.detection_confidence
                out.append(Detection("cat", round(min(1.0, conf), 4), track.current_box(),
                                     track.reference_height_m, track.id))
        return out


def snapshot(tracker: TrackingEstimator):
    """Plain-dict view of live tracks, for logs and tests."""
    return [{"id": t.id, "hits": t.hits, "confidence": round(t.confidence, 4),
             "distance_m": round(t.range_m.value, 3), "closing_speed_mps": round(-t.range_m.rate, 3),
             "box": [round(v, 4) for v in t.current_box()], "coasting": not t.hit_this_frame}
            for t in tracker.tracks]


__all__ = ["AlphaBeta", "Track", "TrackingEstimator", "center_distance", "iou", "overlap_of_smaller", "snapshot"]
