"""Offline evaluation of cat observation estimators on synthetic ground truth. Standard library only.

A scenario is a list of frames, each a list of ground-truth Blobs (image
fractions) for the cats in view. NoisyDetector turns ground truth into what a
real detector might return: jittered boxes, uneven confidences, missed frames
(in bursts) and stray false positives. evaluate() runs an estimator over the
result and scores it the way the play logic sees it: an observation counts as
"present" only if perception.classify() says so at the play logic's
min_confidence.

These numbers compare estimators against each other on made-up noise. They
are not a measure of performance on the robot's camera or on Tiri; the noise
levels are guesses until labelled robot footage exists.
"""
import math
import random
from dataclasses import dataclass

from .arstream import Frame
from .perception import CatStatus, classify
from .synthetic import Blob, approach_track
from .vision import CameraModel, CatEstimator, Detection, Detector, VideoPerception

PLAY_MIN_CONFIDENCE = 0.6  # play.PlayLimits.min_confidence default


def _lerp(a: Blob, b: Blob, u: float) -> Blob:
    return Blob(*(p + (q - p) * u for p, q in zip((a.x, a.y, a.w, a.h), (b.x, b.y, b.w, b.h))))


def _clip(blob: Blob) -> Blob:
    x, y = max(0.0, blob.x), max(0.0, blob.y)
    return Blob(x, y, min(blob.w, 1.0 - x), min(blob.h, 1.0 - y))


def scenario(name: str, frames: int = 45):
    """Ground truth per frame: list of Blobs. Names: approach, crossing, retreat, two-cats."""
    if name == "approach":
        return [[] if b is None else [b] for b in approach_track(frames)]
    if name == "crossing":  # walks across the view at a steady distance
        return [[_clip(Blob(-0.05 + 0.9 * i / (frames - 1), 0.40, 0.16, 0.22))] for i in range(frames)]
    if name == "retreat":  # comes close, pauses, backs off
        near, far = Blob(0.32, 0.22, 0.34, 0.6), Blob(0.45, 0.42, 0.10, 0.13)
        third = frames // 3
        out = []
        for i in range(frames):
            if i < third:
                u = i / third
            elif i < 2 * third:
                u = 1.0
            else:
                u = 1 - (i - 2 * third) / max(1, frames - 2 * third - 1)
            h = 1 / (1 / far.h + (1 / near.h - 1 / far.h) * u)
            out.append([_lerp(far, near, (h - far.h) / (near.h - far.h))])
        return out
    if name == "two-cats":  # a far cat closes in and becomes the nearest; the other stays put
        steady = Blob(0.08, 0.40, 0.14, 0.20)
        start, end = Blob(0.70, 0.45, 0.07, 0.09), Blob(0.55, 0.15, 0.30, 0.55)
        out = []
        for i in range(frames):
            t = i / (frames - 1)
            h = 1 / (1 / start.h + (1 / end.h - 1 / start.h) * t)
            out.append([steady, _lerp(start, end, (h - start.h) / (end.h - start.h))])
        return out
    raise ValueError(f"unknown scenario {name!r}")


SCENARIOS = ("approach", "crossing", "retreat", "two-cats")


@dataclass
class NoiseModel:
    miss: float = 0.15  # chance a visible cat is missed on a frame
    miss_repeat: float = 0.4  # chance the next frame is missed too (bursts)
    jitter: float = 0.05  # box noise, fraction of the box size (1 sigma)
    confidence_mean: float = 0.62
    confidence_sd: float = 0.12
    false_positive: float = 0.05  # chance of one stray cat box per frame
    false_confidence_mean: float = 0.42


class NoisyDetector(Detector):
    """Replays ground truth through a NoiseModel, seeded. Frame index = call order."""
    name = "noisy-truth"
    absence_confidence = 0.7

    def __init__(self, truth, noise: NoiseModel = NoiseModel(), seed=0):
        self.truth, self.noise, self.rng = truth, noise, random.Random(seed)
        self._index = 0
        self._missing = set()

    def detect(self, frame):
        n, rng = self.noise, self.rng
        blobs = self.truth[self._index] if self._index < len(self.truth) else []
        self._index += 1
        out, still_missing = [], set()
        for k, b in enumerate(blobs):
            p = n.miss_repeat if k in self._missing else n.miss
            if rng.random() < p:
                still_missing.add(k)
                continue
            x, y = b.x + rng.gauss(0, n.jitter) * b.w, b.y + rng.gauss(0, n.jitter) * b.h
            w, h = b.w * (1 + rng.gauss(0, n.jitter)), b.h * (1 + rng.gauss(0, n.jitter))
            box = _box(x, y, w, h)
            if box:
                conf = min(0.99, max(0.05, rng.gauss(n.confidence_mean, n.confidence_sd)))
                out.append(Detection("cat", conf, box))
        self._missing = still_missing
        if rng.random() < n.false_positive:
            w, h = rng.uniform(0.05, 0.2), rng.uniform(0.05, 0.2)
            box = _box(rng.uniform(0, 1 - w), rng.uniform(0.2, 1 - h), w, h)
            conf = min(0.99, max(0.05, rng.gauss(n.false_confidence_mean, 0.08)))
            if box:
                out.append(Detection("cat", conf, box))
        return out


def _box(x, y, w, h):
    x0, y0 = max(0.0, x), max(0.0, y)
    x1, y1 = min(1.0, x + w), min(1.0, y + h)
    if x1 - x0 < 1e-3 or y1 - y0 < 1e-3:
        return None
    return (x0, y0, x1 - x0, y1 - y0)


def _truth_distance(camera, blobs):
    if not blobs:
        return None
    return min(camera.distance_m(Detection("cat", 1.0, (b.x, b.y, b.w, b.h)))[0] for b in blobs)


def evaluate(truth, estimator, detector, *, fps=15.0, camera=None, min_confidence=PLAY_MIN_CONFIDENCE):
    """Scores one run. Returns a dict of rates and errors (see module doc)."""
    camera = camera or estimator.camera
    perception = VideoPerception(detector, estimator)
    status, dist_err, far_err, speed_err = [], [], [], []
    false_present = cat_frames = present = flips = 0
    previous = None
    truth_d = [_truth_distance(camera, blobs) for blobs in truth]
    for i, blobs in enumerate(truth):
        obs = perception.update(Frame(b"", i / fps, i, None, camera.width, camera.height))
        s = classify(obs, min_confidence, ())
        status.append(s)
        if not blobs:
            false_present += s == CatStatus.PRESENT
            previous = None
            continue
        cat_frames += 1
        is_present = s == CatStatus.PRESENT
        present += is_present
        if previous is not None and previous != is_present:
            flips += 1
        previous = is_present
        if is_present:
            d = truth_d[i]
            dist_err.append(abs(obs.distance_m - d) / d)
            far_err.append((obs.distance_m - d) / d)  # positive = reported farther than truth
            if obs.closing_speed_mps is not None and i >= 2 and truth_d[i - 2] is not None:
                true_speed = (truth_d[i - 2] - d) * fps / 2
                speed_err.append(abs(obs.closing_speed_mps - true_speed))
    no_cat = len(truth) - cat_frames

    def mean(xs):
        return round(sum(xs) / len(xs), 4) if xs else None

    def pct(xs, q):
        if not xs:
            return None
        xs = sorted(xs)
        return round(xs[min(len(xs) - 1, math.ceil(q * len(xs)) - 1)], 4)

    return {"frames": len(truth), "cat_frames": cat_frames,
            "present_rate": round(present / cat_frames, 4) if cat_frames else None,
            "false_present_rate": round(false_present / no_cat, 4) if no_cat else None,
            "present_flips": flips,
            "distance_rel_err_mean": mean(dist_err), "distance_farther_p95": pct(far_err, 0.95),
            "speed_abs_err_mean": mean(speed_err), "speed_samples": len(speed_err)}


def compare(scenarios=SCENARIOS, *, seeds=20, noise: NoiseModel = NoiseModel(), frames=45, fps=15.0,
            camera: CameraModel = CameraModel(width=320, height=240)):
    """Mean metrics per scenario for the per-frame and the tracking estimator, same noise per seed."""
    from .tracking import TrackingEstimator  # noqa: PLC0415
    estimators = {"per-frame": lambda: CatEstimator(camera), "tracking": lambda: TrackingEstimator(camera)}
    report = {}
    for name in scenarios:
        truth = scenario(name, frames)
        report[name] = {}
        for label, make in estimators.items():
            runs = [evaluate(truth, make(), NoisyDetector(truth, noise, seed), fps=fps, camera=camera)
                    for seed in range(seeds)]
            summary = {}
            for key in runs[0]:
                values = [r[key] for r in runs if r[key] is not None]
                if key in ("frames", "cat_frames"):
                    summary[key] = runs[0][key]
                elif key == "distance_farther_p95":
                    summary[key] = max(values) if values else None  # worst run
                else:
                    summary[key] = round(sum(values) / len(values), 4) if values else None
            report[name][label] = summary
    return report
