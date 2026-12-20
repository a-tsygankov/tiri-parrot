"""Scores a detector plus both estimators on a folder of real cat clips (local data only).

    python scripts/eval_real_clips.py CLIP_DIR --detector rtdetr [--jobs 4] > results.jsonl
    python scripts/eval_real_clips.py --summary results.jsonl

One JSON line per clip: frames, frames with a cat box >= 0.4, and for the per-frame
and tracking estimators the share of frames the play logic would classify as
"present" at confidence 0.6, present/not flips, and track count. Needs
requirements-vision.txt and the detector's weights (python -m tiri_parrot.video
fetch-model --name ...). Never commit the clips or per-clip results.
"""
import argparse
import json
import os
import statistics
import sys
import time
from multiprocessing import Pool
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

DETECTOR = None


def _make(name):
    import cv2  # noqa: PLC0415
    cv2.setNumThreads(1)
    from tiri_parrot import detectors_cv  # noqa: PLC0415
    if name == "rtdetr":
        return detectors_cv.RtDetrDetector(threads=1)
    return detectors_cv.YoloxDetector(detectors_cv.MODELS[name][2])


def _init(name):
    global DETECTOR
    DETECTOR = _make(name)


def score(path):
    from tiri_parrot import detectors_cv  # noqa: PLC0415
    from tiri_parrot.perception import CatStatus, classify  # noqa: PLC0415
    from tiri_parrot.tracking import TrackingEstimator  # noqa: PLC0415
    from tiri_parrot.vision import CameraModel, CatEstimator  # noqa: PLC0415
    frames = list(detectors_cv.read_video(path))
    if not frames:
        return {"clip": path.name, "error": "no frames"}
    started = time.perf_counter()
    raw = [DETECTOR.detect(f) for f in frames]
    out = {"clip": path.name, "frames": len(frames),
           "ms_per_frame": round((time.perf_counter() - started) * 1000 / len(frames), 1),
           "raw_cat_ge04": sum(1 for r in raw if r and any(d.confidence >= 0.4 for d in r))}
    camera = CameraModel(width=frames[0].width, height=frames[0].height)
    for name, est in (("per-frame", CatEstimator(camera)), ("tracking", TrackingEstimator(camera))):
        present, flips, previous, ids = 0, 0, None, set()
        for frame, detections in zip(frames, raw):
            obs, _ = est.update(frame, detections, DETECTOR.absence_confidence)
            is_present = classify(obs, 0.6, ()) == CatStatus.PRESENT
            present += is_present
            flips += previous is not None and previous != is_present
            previous = is_present
            ids.update(t.id for t in getattr(est, "tracks", ()))
        out[name] = {"present": round(present / len(frames), 3), "flips": flips, "tracks": len(ids)}
    return out


def summary(path):
    rows = [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]
    rows = [r for r in rows if "error" not in r]
    n = sum(r["frames"] for r in rows)
    result = {"clips": len(rows), "frames": n, "raw_cat_ge04": round(sum(r["raw_cat_ge04"] for r in rows) / n, 3)}
    for name in ("per-frame", "tracking"):
        result[name] = {"present": round(sum(r[name]["present"] * r["frames"] for r in rows) / n, 3),
                        "flips_per_clip": round(statistics.mean(r[name]["flips"] for r in rows), 2)}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("clips", nargs="?", help="folder of video files")
    parser.add_argument("--detector", choices=("yolox-nano", "yolox-tiny", "rtdetr"), default="yolox-nano")
    parser.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
    parser.add_argument("--summary", help="summarise an earlier results file instead")
    args = parser.parse_args()
    if args.summary:
        print(json.dumps(summary(args.summary), indent=1))
        return 0
    if not args.clips:
        parser.error("give a clip folder or --summary")
    from tiri_parrot.detectors_cv import VIDEO_SUFFIXES  # noqa: PLC0415
    paths = sorted(p for p in Path(args.clips).iterdir() if p.suffix.lower() in VIDEO_SUFFIXES)
    with Pool(args.jobs, _init, (args.detector,)) as pool:
        for result in pool.imap(score, paths):
            print(json.dumps(result), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
