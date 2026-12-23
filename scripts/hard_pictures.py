"""Data for the page on which a person judges the pictures that are hardest for the models.

    python scripts/hard_pictures.py find FOLDER --model rtdetr     # what a model sees in every picture
    python scripts/hard_pictures.py build FOLDER                   # all rule sets on it -> FOLDER/data.json

FOLDER holds films.json and frames/<id>/<n>.jpg: short films of 21 pictures, 8 a second, see
docs/RECOGNITION.md ("Pictures judged by a person"). `find` writes finds/<model>.json. Any model
with such a file is on the page after the next `build`; the pictures and their ids stay the same,
so answers given before still count. An optional models.json names models and gives the limit
at which each had the same share of false alarms elsewhere: {id: {"name": ..., "limit": ..., "later": true}};
"later" marks a model that had no part in choosing the pictures. The rules run exactly as in the robot's pipeline.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tiri_parrot.arstream import Frame  # noqa: E402
from tiri_parrot.perception import classify  # noqa: E402
from tiri_parrot.recognition import REGISTRY, OnAverage, RuledEstimator, near  # noqa: E402
from tiri_parrot.tracking import TrackingEstimator, overlap_of_smaller  # noqa: E402
from tiri_parrot.vision import CameraModel, Detection, Scene  # noqa: E402

STEP_S = 0.125
REPORTED = 0.2  # weaker finds are kept for the page, but neither the robot nor the rules get them
JUDGED_FROM = 12  # the picture to judge is one of the later ones, so that rules with a memory have one
NAMES = {"yolox-nano": "YOLOX-Nano", "yolox-tiny": "YOLOX-Tiny", "rtdetr": "RT-DETR"}
SURE, LIKELY = "sure", "likely"
WORDS = {"present": SURE, "likely": LIKELY}


def find(folder, model):
    from tiri_parrot import detectors_cv as cv  # noqa: PLC0415
    kind = cv.RtDetrDetector if model == "rtdetr" else cv.YoloxDetector
    detector = kind(cv.MODELS[model][2], score_threshold=0.05)
    out = {}
    for film in json.loads((folder / "films.json").read_text("utf-8")):
        rows = out[film["id"]] = []
        for n in range(film["pictures"]):
            cats = detector.detect(Frame((folder / "frames" / film["id"] / f"{n}.jpg").read_bytes(), n * STEP_S, n, None, 640, 480))
            rows.append({"light": detector.scene.light, "cats": [pack(d) for d in cats], "others": [pack(d) for d in detector.scene.others]})
    (folder / "finds").mkdir(exist_ok=True)
    (folder / "finds" / f"{model}.json").write_text(json.dumps(out), "utf-8")


def pack(d):
    return [d.label, round(d.confidence, 3), [round(v, 4) for v in d.bbox]]


def average(rule, look_t, box, confidence, scene, past):
    """The number OnAverage compares with its limit; None when there are too few pictures yet."""
    total, n = rule.worth(confidence, box, scene), 1
    for t, cats, before in reversed(past):
        if look_t - t > rule.seconds:
            break
        here = [d for d in cats if near(d.bbox, box, 0.25)]
        n += 1
        if here:
            best = max(here, key=lambda d: d.confidence)
            box, total = best.bbox, total + rule.worth(best.confidence, best.bbox, before)
    return total / n if n >= rule.pictures else None


def play(rows, settings):
    """Per picture: decision, the number that was compared (`have`), the limit for it now (`need`), and why."""
    rules = REGISTRY.make(settings)
    averaged = next((r for r in rules if isinstance(r, OnAverage)), None)
    careful = {r.id for r in rules if r.careful}
    estimator = RuledEstimator(TrackingEstimator(CameraModel(width=640, height=480)), rules)
    past, out = [], []
    for n, row in enumerate(rows):
        t, scene = n * STEP_S, Scene(row["light"], tuple(Detection(a, c, tuple(b)) for a, c, b in row["others"]))
        cats = tuple(Detection(a, c, tuple(b)) for a, c, b in row["cats"] if c >= REPORTED)
        obs, box = estimator.update(Frame(b"", 1000 + t, n, None, 640, 480), cats, 0.7, scene)
        v, says = estimator.verdict, WORDS.get(classify(obs, 0.6, ()).value, "no")
        have, need, why = v.confidence, v.limit, "fixed"
        best = max(cats, key=lambda d: d.confidence, default=None)
        if says == SURE:
            why = "fixed"
        elif v.waits:
            why = "next_picture"
        elif v.accepted and v.accepted != "on_average":
            why = v.accepted
        elif v.blocked:
            why = v.blocked
        elif averaged and best is not None and (mean := average(averaged, t, best.bbox, best.confidence, scene, past)) is not None:
            have, need, why = mean, averaged.average, "on_average"
        elif best is not None:  # a rule lowered the limit, and it was still not enough
            votes = [(limit, name) for name, _c, limit in v.votes or () if limit != "wait"]
            low = min((x for x in votes if x[1] not in careful and x[0] < need), default=None)
            high = max((x for x in votes if x[1] in careful), default=None)
            if low is not None and (high is None or high[0] < need):
                have, need, why = best.confidence, *low
        out.append({"says": says, "have": round(have, 3), "need": round(need, 3), "why": why,
                    "box": box and says != "no" and [round(x, 3) for x in box.bbox] or None})
        past.append((t, cats, scene))
    return out


def loss(row, truth):
    """0 right, 1 wrong; the same scale for a missed cat and a cat that is not there."""
    if not truth:
        return {SURE: 1.0, LIKELY: 0.5}.get(row["says"], 0.0)
    if row["says"] == "no":
        return 1.0
    right = any(overlap_of_smaller(row["box"], b) >= 0.5 for b in truth)
    return (0.0 if row["says"] == SURE else 0.4) if right else 1.0


def build(folder):
    films = json.loads((folder / "films.json").read_text("utf-8"))
    finds = {p.stem: json.loads(p.read_text("utf-8")) for p in sorted((folder / "finds").glob("*.json"))}
    order = [m for m in NAMES if m in finds] + [m for m in finds if m not in NAMES]
    about = json.loads((folder / "models.json").read_text("utf-8")) if (folder / "models.json").exists() else {}
    pictures = []
    for film in films:
        got = {m: {name: play(finds[m][film["id"]], s) for name, s in REGISTRY.presets.items()} for m in order}
        # once chosen the picture stays the same (films.json keeps it), or answers would belong to another one
        if "judged" not in film:
            usable = [n for n in range(JUDGED_FROM, film["pictures"]) if film["truth"][n] is not None]
            if not usable:
                film["judged"] = None
            else:
                losses = lambda n: [loss(rows[n], film["truth"][n]) for sets in got.values() for rows in sets.values()]
                mixed = lambda x: 4 * (sum(x) / len(x)) * (1 - sum(x) / len(x))  # models that disagree say more than all wrong
                film["judged"] = max(usable, key=lambda n: sum(losses(n)) / len(losses(n)) + 0.15 * mixed(losses(n)))
                film["hard"] = round(sum(losses(film["judged"])) / len(losses(film["judged"])), 3)
        n = film["judged"]
        if n is None:
            continue
        models = {}
        for m in order:
            row = finds[m][film["id"]][n]
            cats = sorted(row["cats"], key=lambda c: -c[1])
            models[m] = {"confidence": cats[0][1] if cats else 0, "box": cats[0][2] if cats else None,
                         "others": [[a, c] for a, c, _ in sorted(row["others"], key=lambda c: -c[1])[:3]],
                         "sets": [{**rows[n], "past": [[x["have"], x["need"], x["says"][0]] for x in rows[:n + 1]]} for rows in got[m].values()]}
        pictures.append({k: film[k] for k in ("id", "look", "hard", "credit", "licence", "licence_url")}
                        | {"n": n, "light": row["light"], "label": "cat" if film["truth"][n] else "none", "truth": film["truth"][n], "models": models})
    (folder / "films.json").write_text(json.dumps(films), "utf-8")
    pictures.sort(key=lambda p: -p["hard"])
    data = {"batch": folder.name, "sets": list(REGISTRY.presets), "models": [{"id": m, "name": NAMES.get(m, m)} | about.get(m, {}) for m in order],
            "rules": {k: p.title for k, p in REGISTRY.parts.items()}, "pictures": pictures}
    (folder / "data.json").write_text(json.dumps(data, separators=(",", ":")), "utf-8")
    return pictures


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("what", choices=("find", "build"))
    parser.add_argument("folder", type=Path)
    parser.add_argument("--model")
    args = parser.parse_args()
    if args.what == "find":
        if not args.model:
            parser.error("find needs --model")
        find(args.folder, args.model)
        return 0
    for p in build(args.folder):
        print(p["id"], p["look"], p["label"], p["hard"], {m: (x["confidence"], "".join(s["says"][0] for s in x["sets"])) for m, x in p["models"].items()})
    return 0


if __name__ == "__main__":
    sys.exit(main())
