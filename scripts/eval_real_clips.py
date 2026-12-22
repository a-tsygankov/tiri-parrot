"""Scores a detector plus both estimators on a folder of real cat clips (local data only).

    python scripts/eval_real_clips.py CLIP_DIR --detector rtdetr [--jobs 4] > results.jsonl
    python scripts/eval_real_clips.py --summary results.jsonl

One JSON line per clip: frames, frames with a cat box >= 0.4, and for the per-frame
and tracking estimators the share of frames the play logic would classify as
"present" at confidence 0.6, present/not flips, and track count. With --rules also
tracking plus those recognition rules, and the share that is only "likely". Needs
requirements-vision.txt and the detector's weights (python -m tiri_parrot.video
fetch-model --name ...). Never commit the clips or per-clip results.
"""
import argparse
import json
import os
import statistics
import sys
import time
import zlib
from multiprocessing import Pool
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

DETECTOR = None
RULES = ()  # recognition rules, see tiri_parrot/recognition.py
LOOK = None  # parrot_camera.Look: score the clips as the robot's camera would show them


def _make(name):
    import cv2  # noqa: PLC0415
    cv2.setNumThreads(1)
    from tiri_parrot import detectors_cv  # noqa: PLC0415
    if name == "rtdetr":
        return detectors_cv.RtDetrDetector(threads=1)
    return detectors_cv.YoloxDetector(detectors_cv.MODELS[name][2])


def _init(name, look=None, rules=()):
    global DETECTOR, LOOK, RULES
    LOOK, RULES = look, rules
    DETECTOR = _make(name)


def as_parrot(frames, seed):
    """Clips are taken as filmed with the robot's field of view: only picture quality and loss differ.
    A square clip gets black borders to fill 640x480."""
    from dataclasses import replace  # noqa: PLC0415
    from tiri_parrot.parrot_camera import HEIGHT, WIDTH, Degrader, Link  # noqa: PLC0415
    degrade, link, out = Degrader(seed), Link(seed), []
    for frame in frames:
        if link.send(frame, frame.captured_at, LOOK):
            jpeg, _clean = degrade(frame.jpeg, LOOK, LOOK.fov_deg)
            out.append(replace(frame, jpeg=jpeg, width=WIDTH, height=HEIGHT))
    return out


def score(path):
    from tiri_parrot import detectors_cv  # noqa: PLC0415
    from tiri_parrot.perception import CatStatus, classify  # noqa: PLC0415
    from tiri_parrot.recognition import RuledEstimator  # noqa: PLC0415
    from tiri_parrot.tracking import TrackingEstimator  # noqa: PLC0415
    from tiri_parrot.vision import CameraModel, CatEstimator  # noqa: PLC0415
    frames = list(detectors_cv.read_video(path))
    if not frames:
        return {"clip": path.name, "error": "no frames"}
    if LOOK is not None:
        frames = as_parrot(frames, zlib.crc32(path.name.encode()))
        if not frames:
            return {"clip": path.name, "error": "every frame lost"}
    started = time.perf_counter()
    raw, scenes = [], []
    for frame in frames:
        raw.append(DETECTOR.detect(frame))
        scenes.append(DETECTOR.scene)
    out = {"clip": path.name, "frames": len(frames),
           "ms_per_frame": round((time.perf_counter() - started) * 1000 / len(frames), 1),
           "raw_cat_ge04": sum(1 for r in raw if r and any(d.confidence >= 0.4 for d in r))}
    camera = CameraModel(width=frames[0].width, height=frames[0].height)
    estimators = [("per-frame", CatEstimator(camera)), ("tracking", TrackingEstimator(camera))]
    if RULES:
        estimators.append(("rules", RuledEstimator(TrackingEstimator(camera), RULES)))
    for name, est in estimators:
        present, likely, flips, previous, ids = 0, 0, 0, None, set()
        for frame, detections, scene in zip(frames, raw, scenes):
            more = (scene,) if name == "rules" else ()
            obs, _ = est.update(frame, detections, DETECTOR.absence_confidence, *more)
            status = classify(obs, 0.6, ())
            likely += status == CatStatus.LIKELY
            is_present = status == CatStatus.PRESENT
            present += is_present
            flips += previous is not None and previous != is_present
            previous = is_present
            ids.update(t.id for t in getattr(est, "tracks", ()))
        out[name] = {"present": round(present / len(frames), 3), "flips": flips, "tracks": len(ids)}
        if name == "rules":
            out[name]["likely"] = round(likely / len(frames), 3)
    return out


def summary(path):
    rows = [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]
    rows = [r for r in rows if "error" not in r]
    n = sum(r["frames"] for r in rows)
    result = {"clips": len(rows), "frames": n, "raw_cat_ge04": round(sum(r["raw_cat_ge04"] for r in rows) / n, 3)}
    for name in ("per-frame", "tracking"):
        result[name] = {"present": round(sum(r[name]["present"] * r["frames"] for r in rows) / n, 3),
                        "flips_per_clip": round(statistics.mean(r[name]["flips"] for r in rows), 2)}
    if all("rules" in r for r in rows):
        result["rules"] = {k: round(sum(r["rules"][k] * r["frames"] for r in rows) / n, 3) for k in ("present", "likely")}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("clips", nargs="?", help="folder of video files")
    parser.add_argument("--detector", choices=("yolox-nano", "yolox-tiny", "rtdetr"), default="yolox-nano")
    parser.add_argument("--parrot", metavar="PRESET", help="imitate the robot's camera: a preset of "
                        "tiri_parrot.parrot_camera, such as 'lamp light'")
    parser.add_argument("--rules", help="also score recognition rules: Flexible, or a file saved by the simulator")
    parser.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
    parser.add_argument("--summary", help="summarise an earlier results file instead")
    args = parser.parse_args()
    if args.summary:
        print(json.dumps(summary(args.summary), indent=1))
        return 0
    if not args.clips:
        parser.error("give a clip folder or --summary")
    from tiri_parrot.parrot_camera import PRESETS  # noqa: PLC0415
    if args.parrot and args.parrot not in PRESETS:
        parser.error(f"--parrot must be one of: {', '.join(PRESETS)}")
    from tiri_parrot.recognition import REGISTRY  # noqa: PLC0415
    try:
        rules = REGISTRY.make(REGISTRY.load(args.rules)) if args.rules else ()
    except ValueError as exc:
        parser.error(str(exc))
    from tiri_parrot.detectors_cv import VIDEO_SUFFIXES  # noqa: PLC0415
    paths = sorted(p for p in Path(args.clips).iterdir() if p.suffix.lower() in VIDEO_SUFFIXES)
    with Pool(args.jobs, _init, (args.detector, PRESETS.get(args.parrot), rules)) as pool:
        for result in pool.imap(score, paths):
            print(json.dumps(result), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
