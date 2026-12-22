"""Tries recognition rules on what models found in labelled films, without running the models again.

    python scripts/rule_lab.py score FOLDER "Flexible" my-set.json --model rtdetr
    python scripts/rule_lab.py search FOLDER --model rtdetr --tries 400 --out results/
    python scripts/rule_lab.py pick FOLDER --model rtdetr --out results/
    python scripts/rule_lab.py trace FOLDER "Flexible" --model rtdetr --out trace.jsonl

FOLDER holds truth.json and one <model>-<look>.jsonl per model and picture quality, see
docs/RECOGNITION.md ("Rule lab"). Rules are chosen on films of the split "tune" and judged
on those of the split "hold". The rules themselves run exactly as in the robot's pipeline.
"""
import argparse
import json
import os
import random
import sys
import zlib
from collections import Counter, defaultdict
from dataclasses import dataclass, fields
from functools import lru_cache
from multiprocessing import Pool
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tiri_parrot.arstream import Frame  # noqa: E402
from tiri_parrot.perception import classify  # noqa: E402
from tiri_parrot.recognition import REGISTRY, RuledEstimator  # noqa: E402
from tiri_parrot.tracking import TrackingEstimator, overlap_of_smaller  # noqa: E402
from tiri_parrot.vision import CameraModel, Detection, Scene  # noqa: E402

LOOKS = ("clean", "lamp_light", "dim_evening")
FLOOR = float(os.environ.get("RULE_LAB_FLOOR", 0.2))  # what the detectors report in the simulator and on the robot
# What a picture is worth. A likely cat makes the robot wait: less useful than a sure one, and less bad when wrong.
EVERY = int(os.environ.get("RULE_LAB_EVERY", 1))  # 2: every second picture only, as a slower computer would analyse
POINTS = {"sure_right": 1.0, "likely_right": 0.6, "sure_wrong": -2.0, "likely_wrong": -0.6}


@dataclass
class Film:
    name: str
    kind: str
    split: str
    camera: CameraModel
    rows: list  # (t, cats, scene, truth); truth: None unknown, else (boxes that must be found, boxes that may be)

    @property
    def group(self):
        return "cat" if self.kind in ("clip", "still-cat") else "none"


@lru_cache(maxsize=None)
def films(folder, model, look):
    truth = json.loads((Path(folder) / "truth.json").read_text("utf-8"))
    out = []
    for line in open(Path(folder) / f"{model}-{look}.jsonl", encoding="utf-8"):
        f = json.loads(line)
        known = truth[f["film"]].get("looks", {}).get(look) or truth[f["film"]]["pictures"]
        rows = []
        for t, _n, light, cats, others in f["rows"][::EVERY]:
            boxes = tuple(Detection(a, c, tuple(b)) for a, c, b in cats if c >= FLOOR)
            rows.append((t, boxes, Scene(light, tuple(Detection(a, c, tuple(b)) for a, c, b in others)), known[f"{t:.3f}"]))
        out.append(Film(f["film"], f["kind"], f["split"], CameraModel(width=f["w"], height=f["h"]), rows))
    return out


def play(film, before, rules):
    """(row, status, box, verdict) per picture. `before` is a film shown first, so that rules with a memory have one."""
    estimator = RuledEstimator(TrackingEstimator(film.camera), rules)
    start = -(before.rows[-1][0] + 0.125) if before else 0.0
    todo = [(start + r[0], r, False) for r in before.rows] if before else []
    for n, (t, row, scored) in enumerate(todo + [(r[0], r, True) for r in film.rows]):
        frame = Frame(b"", 1000 + t, n, None, film.camera.width, film.camera.height)
        obs, box = estimator.update(frame, row[1], 0.7, row[2])
        if scored:
            yield row, classify(obs, 0.6, ()).value, box, estimator.verdict


def judge(row, status, box):
    """(is there a cat, sure or likely, right or wrong), or None when the truth is not known."""
    truth = row[3]
    if truth is None:
        return None
    must, may = truth
    counted = {"present": "sure", "likely": "likely"}.get(status)
    right = counted and any(overlap_of_smaller(box.bbox, b) >= 0.5 for b in must + may)
    if not must and may and not (counted and not right):
        return None  # only a tip of the cat to be seen: neither a miss nor a success
    return bool(must), counted, bool(right)


def score(folder, model, rules, split, looks=LOOKS):
    """Shares per look and in all. Every kind of film and every look weighs the same."""
    made, kinds, more = REGISTRY.make(rules), {}, Counter()
    delays = defaultdict(list)
    for look in looks:
        every = [f for f in films(folder, model, look) if f.split == split]
        cats = [f for f in every if f.kind == "clip"]
        for film in every:
            before = cats[zlib.crc32(film.name.encode()) % len(cats)] if film.group == "none" else None
            last, first_seen, first = None, None, {}
            for row, status, box, _v in play(film, before, made):
                got = judge(row, status, box)
                if got is None:
                    last = None
                    continue
                cat, counted, right = got
                # few pictures of a cat film are without one; they join the films made the same way
                kind = film.kind if cat or film.group == "none" else {"clip": "room", "still-cat": "still-none"}[film.kind]
                n = kinds.setdefault((look, kind), Counter())
                n["cat" if cat else "none"] += 1
                if counted:
                    n[f"{counted}_{'right' if right else 'wrong'}{'' if cat else '_none'}"] += 1
                if cat:
                    first_seen = row[0] if first_seen is None else first_seen
                    if right:
                        first.setdefault("counted", row[0] - first_seen)
                        if counted == "sure":
                            first.setdefault("sure", row[0] - first_seen)
                    more["lost"] += last is True and not right
                    more["cat"] += 1
                last = right if cat else None
            if first_seen is not None:
                for what in ("counted", "sure"):
                    delays[what].append(first.get(what, 6.0))  # never: as if found at the end
    share = lambda keys, a, b: [sum(n[k] for k in a) / n[b] for key, n in kinds.items() if key in keys and n[b]]
    mean = lambda x: sum(x) / len(x) if x else 0.0

    def of(keys):
        out = {k: mean(share(keys, [k], "cat")) for k in ("sure_right", "likely_right", "sure_wrong", "likely_wrong")}
        out |= {f"{k}_none": mean(share(keys, [f"{k}_none"], "none")) for k in ("sure_wrong", "likely_wrong")}
        out["points"] = sum(POINTS[k] * out[k] for k in POINTS) + sum(POINTS[k] * out[f"{k}_none"] for k in ("sure_wrong", "likely_wrong"))
        return {k: round(v, 4) for k, v in out.items()}
    result = of(set(kinds)) | {"lost_per_100": round(100 * more["lost"] / max(1, more["cat"]), 2),
                               "delay_counted": round(mean(delays["counted"]), 2), "delay_sure": round(mean(delays["sure"]), 2)}
    return result | {"looks": {look: of({k for k in kinds if k[0] == look}) for look in looks},
                     "kinds": {k: of({x for x in kinds if x[1] == k}) for k in {x[1] for x in kinds}}}


def short(settings):
    """Only the rules that are on, readable: just_seen(seconds=1, ...)."""
    return ", ".join(f"{r.id}({', '.join(f'{f.name}={getattr(r, f.name):g}' for f in fields(r))})" for r in REGISTRY.make(settings)) or "none"


def false_share(got):
    """Share of the pictures without a cat that count nevertheless."""
    return got["sure_wrong_none"] + got["likely_wrong_none"]


def simpler(settings, start, test, worth):
    """Leaves out every rule, and puts back every number, that does not earn `worth` points."""
    points, plain = start, REGISTRY.settings()
    for key in sorted(settings, key=lambda k: not isinstance(settings[k], bool)):
        if settings[key] == plain[key]:
            continue
        less = settings | {key: plain[key]}
        got = test(less)
        if got is not None and got >= points - worth:
            settings, points = less, got
    return settings


BUDGETS = (0.0, 0.01, 0.02, 0.05)  # how many more pictures without a cat may count than with the fixed limit


def pick(folder, model, out, jobs):
    """For each budget the best set found, made simpler, and what it does on the films kept aside."""
    rows = [json.loads(line) for line in open(Path(out) / f"{model}-search.jsonl", encoding="utf-8")]
    fixed = score(folder, model, REGISTRY.settings(), "tune")
    chosen = {}
    for budget in BUDGETS:
        limit = false_share(fixed) + budget + 1e-9
        best = max((r for r in rows if false_share(r["tune"]) <= limit), key=lambda r: r["tune"]["points"])

        def test(settings, limit=limit):
            got = score(folder, model, settings, "tune")
            return got["points"] if false_share(got) <= limit else None
        chosen[f"at most {budget * 100:g} points more false"] = simpler(best["settings"], best["tune"]["points"], test, 0.002)
    sets = REGISTRY.presets | chosen
    with Pool(jobs) as pool, open(Path(out) / f"{model}-picked.jsonl", "w", encoding="utf-8") as log:
        todo = [(folder, model, s, split) for s in sets.values() for split in ("tune", "hold")]
        got = [g for _, g in pool.map(_job, todo)]
        for n, (name, settings) in enumerate(sets.items()):
            row = {"model": model, "name": name, "rules": short(settings), "settings": settings, "tune": got[2 * n], "hold": got[2 * n + 1]}
            log.write(json.dumps(row) + "\n")
            yield row


def _job(args):
    folder, model, settings, split = args
    return settings, score(folder, model, settings, split)


def a_try(rng, keep=None):
    """Random settings, or a neighbour of `keep`."""
    limits, out = REGISTRY.numbers(), dict(keep or REGISTRY.settings(on=[p for p in REGISTRY.parts if rng.random() < 0.5]))
    steps = {n["name"]: n["step"] for p in REGISTRY.describe() for n in p["numbers"]}
    names = [k for k in limits if keep is None or rng.random() < 0.2]
    for k in names:
        low, high = limits[k]
        value = rng.uniform(low, high) if keep is None else out[k] + rng.gauss(0, 0.15) * (high - low)
        out[k] = round(min(high, max(low, round(value / steps[k]) * steps[k])), 4)
    if keep is not None and rng.random() < 0.3:
        switch = rng.choice(REGISTRY.switches())
        out[switch] = not out[switch]
    return REGISTRY.check(out)


def search(folder, model, tries, seed, jobs, out):
    rng = random.Random(seed)
    path = Path(out) / f"{model}-search.jsonl"
    seen, best = set(), []
    with Pool(jobs) as pool, open(path, "w", encoding="utf-8") as log:
        def run(todo, stage):
            fresh = []
            for s in todo:
                key = short(s)
                if key not in seen:
                    seen.add(key)
                    fresh.append(s)
            for settings, got in pool.imap_unordered(_job, [(folder, model, s, "tune") for s in fresh]):
                best.append((got["points"], short(settings), settings, got))
                log.write(json.dumps({"stage": stage, "rules": short(settings), "settings": settings, "tune": got}) + "\n")
                log.flush()
            best.sort(key=lambda x: (-x[0], len(x[1])))
        run(list(REGISTRY.presets.values()) + [REGISTRY.settings(on=[p]) for p in REGISTRY.parts], "known")
        run([a_try(rng) for _ in range(tries)], "random")
        for turn in range(4):
            top = [b[2] for b in best[:12]]
            run([a_try(rng, rng.choice(top)) for _ in range(tries // 4)], f"near {turn + 1}")
    return best


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("what", choices=("score", "search", "pick", "trace"))
    parser.add_argument("folder")
    parser.add_argument("rules", nargs="*", help="built-in names or saved files")
    parser.add_argument("--model", required=True)
    parser.add_argument("--split", choices=("tune", "hold"), default="hold")
    parser.add_argument("--tries", type=int, default=400)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
    parser.add_argument("--out", default=".")
    args = parser.parse_args()
    if args.what == "search":
        Path(args.out).mkdir(parents=True, exist_ok=True)
        for points, name, _s, got in search(args.folder, args.model, args.tries, args.seed, args.jobs, args.out)[:10]:
            print(f"{points:.3f}  sure {got['sure_right']:.3f} likely {got['likely_right']:.3f}  {name}")
        return 0
    if args.what == "pick":
        for row in pick(args.folder, args.model, args.out, args.jobs):
            for split in ("tune", "hold"):
                g = row[split]
                print(f"{split} {g['points']:.3f}  sure {g['sure_right']:.3f}  likely {g['likely_right']:.3f}  false sure {g['sure_wrong_none']:.3f}"
                      f"  false likely {g['likely_wrong_none']:.3f}  lost {g['lost_per_100']:.1f}  {row['name']}" + (f": {row['rules']}" if split == "tune" else ""))
        return 0
    for name in args.rules:
        settings = REGISTRY.load(name)
        if args.what == "score":
            print(json.dumps({"rules": name, "is": short(settings), args.split: score(args.folder, args.model, settings, args.split)}))
            continue
        with open(args.out, "a", encoding="utf-8") as log:
            for look in LOOKS:
                every = [f for f in films(args.folder, args.model, look) if f.split == args.split]
                cats = [f for f in every if f.kind == "clip"]
                for film in every:
                    before = cats[zlib.crc32(film.name.encode()) % len(cats)] if film.group == "none" else None
                    for row, status, box, verdict in play(film, before, REGISTRY.make(settings)):
                        log.write(json.dumps({"rules": name, "model": args.model, "look": look, "film": film.name, "t": row[0], "status": status,
                                              "box": box and [round(v, 3) for v in box.bbox], "judged": judge(row, status, box),
                                              "found": [[round(d.confidence, 3), *(round(v, 3) for v in d.bbox)] for d in row[1]],
                                              "verdict": verdict and verdict.to_dict()}) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
