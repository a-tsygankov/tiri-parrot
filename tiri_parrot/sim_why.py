"""Why a model did not find the cat in a recorded picture. Runs on this computer only.

The models cannot say why. This looks at what they do give away, and tries things out:

- near misses: cat boxes far below the normal limit, down to 5 %
- what else the model saw in that place, such as a dog or a chair
- the same picture brighter, sharper, turned, closer, and without the Parrot camera.
  If the cat then appears, that points to the cause.
- plain facts: the picture is dark, the cat is tiny or cut off at the edge.

The cause is a judgement from all of this (see `cause`), not something the model said.

Nobody knows for sure whether a cat was in a picture. It counts as missed when the
owner said so, when the same run found the cat just before and just after, or when
another model or RT-DETR on the original picture found it. A cat that none of them
noticed is not counted. Needs OpenCV and NumPy, except for `cause` and `add_up`.
"""
import math
from collections import Counter

from .parrot_camera import HEIGHT, LIMITS, WIDTH, Degrader, Look, to_source
from .sim_recordings import LIVE
from .sim_replay import LABEL_SECONDS, Cancelled, Hold, labels_of, models, settings_for
from .tracking import TrackingEstimator, iou, overlap_of_smaller

FOUND, WEAK = TrackingEstimator.min_detection_confidence, TrackingEstimator.low_confidence
GAIN = 0.15  # a change of the picture must raise the confidence this much; less may be chance
TURN_GAIN = 0.25  # four turns are tried, so chance has more goes
DARK = 0.2  # three quarters of the cat's surroundings are darker than this share of white
SMALL = 0.08  # share of the picture's height
SURE = 0.5  # another look at the picture must be this sure before it counts as proof of a cat
AROUND_S = 0.75  # found this shortly before and after: the cat was there in between too
MAX_LOOKS, MAX_EXPLAINED = 300, 40  # per summary, spread evenly over the recording
BEST_MODEL = "rtdetr"
CAUSES = ("parrot", "dark", "small", "edge", "brighter", "sharper", "turned", "closer", "confused", "close-call", "unclear")


# ------------------------------------------------------------------ pictures

def seen(jpeg, settings):
    """(picture the model got, original picture, box on the first -> box on the original).
    With the Parrot camera the noise differs from the live run's, the view and light do not."""
    from .detectors_cv import decode
    original = decode(jpeg)
    if original is None:
        raise ValueError("this picture cannot be read")
    if not settings.get("parrot"):
        return original, None, lambda box: box
    look, fov = Look(**{k: settings[f"parrot_{k}"] for k in LIMITS}), settings["fov_deg"]
    height, width = original.shape[:2]
    return decode(Degrader(0)(jpeg, look, fov)[0]), original, lambda box: to_source(box, look.fov_deg, fov, width, height)


def _turned(image, degrees):
    """(turned picture, box there -> box on `image`)"""
    import cv2
    import numpy as np
    height, width = image.shape[:2]
    matrix = cv2.getRotationMatrix2D((width / 2, height / 2), degrees, 1.0)
    cos, sin = abs(matrix[0, 0]), abs(matrix[0, 1])
    w, h = round(height * sin + width * cos), round(height * cos + width * sin)
    matrix[:, 2] += ((w - width) / 2, (h - height) / 2)
    back = cv2.invertAffineTransform(matrix)

    def place(box):
        x, y, bw, bh = box
        corners = np.array([[u * w, v * h, 1] for u in (x, x + bw) for v in (y, y + bh)]) @ back.T
        x0, y0 = np.clip(corners.min(axis=0) / (width, height), 0, 1)
        x1, y1 = np.clip(corners.max(axis=0) / (width, height), 0, 1)
        return (float(x0), float(y0), float(x1 - x0), float(y1 - y0))
    return cv2.warpAffine(image, matrix, (w, h), borderValue=(114, 114, 114)), place


def _part(image, x, y, w, h):
    """(cut-out, box there -> box on `image`); all as shares."""
    height, width = image.shape[:2]
    x0, y0 = int(x * width), int(y * height)
    x1, y1 = max(x0 + 8, math.ceil((x + w) * width)), max(y0 + 8, math.ceil((y + h) * height))
    part = image[y0:y1, x0:x1].copy()
    ph, pw = part.shape[:2]
    return part, lambda b: ((b[0] * pw + x0) / width, (b[1] * ph + y0) / height, b[2] * pw / width, b[3] * ph / height)


def _closer(image, cat):
    """Cut-outs around where the cat is, or, when nobody knows, five that cover the picture."""
    if cat is None:
        return [_part(image, x, y, 0.6, 0.6) for x, y in ((0, 0), (0.4, 0), (0, 0.4), (0.4, 0.4), (0.2, 0.2))]
    w, h = min(1.0, max(0.25, cat[2] * 2)), min(1.0, max(0.25, cat[3] * 2))
    x, y = (min(1 - s, max(0.0, c - s / 2)) for c, s in ((cat[0] + cat[2] / 2, w), (cat[1] + cat[3] / 2, h)))
    return [_part(image, x, y, w, h)]


def versions(image, cat):
    """(name, changed picture, box there -> box on `image`)"""
    import cv2
    import numpy as np
    same = lambda box: box
    levels = cv2.convertScaleAbs(image, alpha=min(12.0, max(1.0, 210 / max(1.0, float(np.percentile(image, 95))))))
    light, a, b = cv2.split(cv2.cvtColor(levels, cv2.COLOR_BGR2LAB))
    light = cv2.createCLAHE(2.0, (8, 8)).apply(light)
    light = (255 * (light / 255.0) ** 0.6).astype(np.uint8)
    yield "brighter", cv2.cvtColor(cv2.merge((light, a, b)), cv2.COLOR_LAB2BGR), same
    yield "sharper", cv2.addWeighted(image, 2.5, cv2.GaussianBlur(image, (0, 0), 2), -1.5, 0), same
    for degrees in (90, -90, 20, -20):
        yield "turned", *_turned(image, degrees)
    for part, place in _closer(image, cat):
        yield "closer", part, place


# ------------------------------------------------------------------ one model

def same_place(a, b):
    return iou(a, b) >= 0.2 or overlap_of_smaller(a, b) >= 0.6


def _best_cat(found, cat):
    """The surest cat, in the place where it is known to be."""
    return next((d for d in found if d.label == "cat" and (cat is None or same_place(d.bbox, cat))), None)


def first_look(detector, image):
    return detector.candidates(image)


def explain(detector, looked, image, original, to_original, cat, brightness):
    """What this model made of the picture. looked: first_look() of it. cat: where the cat is on the
    picture the model got, or None. Boxes in the answer are on the original picture."""
    best = _best_cat(looked, cat)
    confidence = best.confidence if best else 0.0
    others = [{"label": d.label, "confidence": round(d.confidence, 3), "box": _round(to_original(d.bbox)),
               "instead": cat is not None and same_place(d.bbox, cat)} for d in looked if d.label != "cat"][:6]
    tries = {}
    if confidence < FOUND:
        plan = list(versions(image, cat))
        if original is not None:
            plan.insert(0, ("parrot", original, None))
        cat_there = None if cat is None else to_original(cat)
        for name, picture, place in plan:
            found = [d for d in first_look(detector, picture) if d.label == "cat"]
            for d in found:
                box = d.bbox if place is None else to_original(place(d.bbox))
                if cat_there is not None and not same_place(box, cat_there):
                    continue
                if d.confidence > tries.get(name, {"confidence": -1})["confidence"]:
                    tries[name] = {"confidence": round(d.confidence, 3), "box": _round(box)}
            tries.setdefault(name, {"confidence": 0.0, "box": None})
    return {"confidence": round(confidence, 3), "box": _round(to_original(best.bbox)) if best else None,
            "others": others, "tries": [{"name": k, **v} for k, v in tries.items()],
            "cause": cause(confidence, tries, others, None if cat is None else to_original(cat), brightness)}


def _round(box):
    return [round(float(v), 4) for v in box]


def brightness_of(image, region):
    """How bright the brighter quarter of a region begins, as a share of white."""
    import numpy as np
    height, width = image.shape[:2]
    x, y, w, h = region or (0, 0, 1, 1)
    part = image[int(y * height):max(int(y * height) + 1, int((y + h) * height)), int(x * width):max(int(x * width) + 1, int((x + w) * width))]
    return round(float(np.percentile(part.mean(axis=2), 75)) / 255, 3)


def cause(confidence, tries, others, cat, brightness):
    """The likeliest reason, one of CAUSES, or None when the cat was found."""
    if confidence >= FOUND:
        return None
    helped = [(t["confidence"], name) for name, t in tries.items()
              if t["confidence"] >= FOUND and t["confidence"] - confidence >= (TURN_GAIN if name == "turned" else GAIN)]
    if any(name == "parrot" for _, name in helped):
        return "parrot"  # the untouched picture works, so the camera's own look is to blame
    if brightness < DARK:
        return "dark"
    if cat is not None and cat[3] < SMALL:
        return "small"
    if cat is not None and at_edge(cat):
        return "edge"
    if helped:
        return max(helped)[1]
    if any(o["instead"] for o in others):
        return "confused"
    return "close-call" if confidence >= WEAK else "unclear"


def at_edge(box):
    return box[0] <= 0.01 or box[1] <= 0.01 or box[0] + box[2] >= 0.99 or box[1] + box[3] >= 0.99


# ------------------------------------------------------------------ one picture, every model

def settings_at(library, clip, run, t):
    """The settings in force at t (on the clip's own time) for the live run or a rerun."""
    now = clip["settings"]
    for line in library.trace(clip, own_time=True):
        if line["kind"] == "settings" and line["t"] <= t:
            now = {k: v for k, v in line.items() if k not in ("t", "kind")}
    if run != LIVE:
        info = clip.get("runs", {}).get(run)
        if info is None:
            raise ValueError("no such run")
        now = now | {k: v[1] for k, v in info["changed"].items()}
    return settings_for(now, {})


def _results(library, clip, run):
    return [x for x in library.trace(clip, run, own_time=True) if x["kind"] == "result"]


def _nearest_box(library, clip, t):
    """Where any stored result saw the cat within AROUND_S of t."""
    seen_at = [(abs(x["picture_t"] - t), x["boxes"][0][:4]) for run in (LIVE, *clip.get("runs", {}))
               for x in _results(library, clip, run) if x["found"]]
    near = min(seen_at, key=lambda x: x[0], default=None)
    return near[1] if near and near[0] <= AROUND_S else None


def explain_picture(library, clip_id, i, run, load, names):
    """Every model's view of one picture, on the picture that `run` got. load(name) -> detector, or ValueError."""
    clip = library.get(clip_id)[0]
    with Hold(library, [clip]):
        index = library.index(clip["id"])
        jpeg = library.picture(clip["id"], i)
        if jpeg is None:
            raise ValueError("no such picture")
        t = index[i]["t"]
        settings = settings_at(library, clip, run, t)
        nearby = _nearest_box(library, clip, t)
    image, original, place = seen(jpeg, settings)
    ready, out = {}, []
    for name in names:
        try:
            detector = load(name)
            ready[name] = (detector, first_look(detector, image))
        except ValueError as exc:
            ready[name] = str(exc)
    # where the cat is, on the picture the models got: the surest model, else a result close in time
    sure = max(((d.confidence, name, d.bbox) for name, r in ready.items() if isinstance(r, tuple)
                for d in r[1] if d.label == "cat" and d.confidence >= SURE), default=None)
    by, cat = (sure[1], sure[2]) if sure else ("nearby", nearby) if nearby and original is None else (None, None)
    if cat is None and original is not None:  # the Parrot camera may hide it from all of them
        known = nearby
        for name in names if known is None else ():
            if isinstance(ready[name], tuple):
                best = _best_cat(first_look(ready[name][0], original), None)
                if best is not None and best.confidence >= SURE:
                    known, by = best.bbox, name
                    break
        else:
            by = "nearby" if known else None
        cat = None if known is None else _on_parrot(known, settings, original)
    whole = None if original is None else _on_parrot((0, 0, 1, 1), settings, original)  # without the black sides
    light = brightness_of(image, cat or whole)
    for name in names:
        r = ready[name]
        out.append({"model": name, "problem": r} if isinstance(r, str) else
                   {"model": name, **explain(r[0], r[1], image, original, place, cat, light)})
    return {"parrot": original is not None, "brightness": light,
            "cat": None if cat is None else {"box": _round(place(cat)), "by": by}, "models": out}


def _on_parrot(box, settings, original):
    """The place of a box on the original picture, on the Parrot camera's. The opposite of to_source."""
    height, width = original.shape[:2]
    focal = lambda size, fov: size / 2 / math.tan(math.radians(fov) / 2)
    scale = focal(WIDTH, settings["parrot_fov_deg"]) / focal(max(width, height), settings["fov_deg"])
    share = lambda v, size, there: min(1.0, max(0.0, ((v - 0.5) * size * scale + there / 2) / there))
    x0, x1 = share(box[0], width, WIDTH), share(box[0] + box[2], width, WIDTH)
    y0, y1 = share(box[1], height, HEIGHT), share(box[1] + box[3], height, HEIGHT)
    return (x0, y0, x1 - x0, y1 - y0) if x1 > x0 and y1 > y0 else None


# ------------------------------------------------------------------ a whole recording

def spread(items, limit):
    """At most `limit` of them, evenly over the whole list."""
    if len(items) <= limit:
        return list(items)
    return [items[int(k * len(items) / limit)] for k in range(limit)]


def between(results, k):
    """The cat's box when the same run found it just before and just after result k, else None."""
    t = results[k]["picture_t"]
    before = next((x for x in reversed(results[:k]) if x["found"]), None)
    after = next((x for x in results[k + 1:] if x["found"]), None)
    if before is None or after is None or t - before["picture_t"] > AROUND_S or after["picture_t"] - t > AROUND_S:
        return None
    return min((before, after), key=lambda x: abs(x["picture_t"] - t))["boxes"][0][:4]


def summarize_run(library, any_id, run, loader=None, progress=lambda share: None, cancelled=lambda: False):
    """Look for the causes of a run's misses and store them next to its results."""
    clips = [c for c in library.get(any_id) if run == LIVE or run in c.get("runs", {})]
    if not clips:
        raise ValueError("no such run")
    said = {round(t, 2) for t, cat in labels_of(clips) if cat}
    detectors, load = {}, models(loader)

    def ready(name):
        if name not in detectors:
            detectors[name] = load(name)
        return detectors[name]

    with Hold(library, clips):
        blank = []  # (clip, result, evidence of a cat: (who, box or None) or None)
        for clip in clips:
            results = _results(library, clip, run)
            others = {x["picture_t"]: x["boxes"][0][:4] for r in (LIVE, *clip.get("runs", {})) if r != run
                      for x in _results(library, clip, r) if x["found"] and x["best"] >= SURE}
            for k, line in enumerate(results):
                if line["found"]:
                    continue
                t, proof = line["picture_t"], None
                if (box := between(results, k)) is not None:
                    proof = ("between", box)
                elif (at := next((o for o in others if abs(o - t) < 0.002), None)) is not None:
                    proof = ("other", others[at])
                elif any(abs(s - clip["start_s"] - t) <= LABEL_SECONDS / 2 for s in said):
                    proof = ("owner", None)
                blank.append([clip, line, proof])
        looks = spread([b for b in blank if b[2] is None], MAX_LOOKS)
        rows = {c["id"]: [] for c in clips}

        def picture(clip, line):
            index = library.index(clip["id"])
            i = min(range(len(index)), key=lambda n: abs(index[n]["t"] - line["picture_t"]), default=None)
            return None if i is None else library.picture(clip["id"], i)

        def step(share):
            if cancelled():
                raise Cancelled
            progress(share)

        from .detectors_cv import decode
        best = None
        try:
            best = ready(BEST_MODEL) if looks else None
        except ValueError:
            pass  # only the small model is installed: go by the other evidence
        for n, item in enumerate(looks if best is not None else ()):
            step(0.5 * n / len(looks))
            jpeg = picture(item[0], item[1])
            image = None if jpeg is None else decode(jpeg)
            cat = None if image is None else _best_cat(first_look(best, image), None)
            if cat is not None and cat.confidence >= SURE:
                item[2] = ("best", cat.bbox)
        missed = [b for b in blank if b[2] is not None]
        chosen = spread(missed, MAX_EXPLAINED)
        for n, (clip, line, (who, box)) in enumerate(chosen):
            step(0.5 + 0.5 * n / len(chosen))
            jpeg = picture(clip, line)
            if jpeg is None:
                continue
            settings = settings_at(library, clip, run, line["t"])
            detector = ready(settings["detector"] if run == LIVE else clip["runs"][run]["model"])
            image, original, place = seen(jpeg, settings)
            cat = None if box is None else tuple(box) if original is None else _on_parrot(box, settings, original)
            region = cat or (None if original is None else _on_parrot((0, 0, 1, 1), settings, original))
            told = explain(detector, first_look(detector, image), image, original, place, cat, brightness_of(image, region))
            rows[clip["id"]].append({"picture_t": line["picture_t"], "cause": told["cause"] or "close-call", "proof": who,
                                     "confidence": told["confidence"],
                                     "instead": next((o["label"] for o in told["others"] if o["instead"]), None)})
        for clip in clips:
            mine = lambda items: sum(b[0] is clip for b in items)
            library.save_why(clip["id"], run, {"not_found": mine(blank), "looked": mine(looks) if best is not None else 0,
                                               "missed": mine(missed), "rows": rows[clip["id"]]})
        progress(1.0)


def add_up(parts):
    """One summary from the stored ones of a recording's clips: [(start_s, why)]."""
    if not parts:
        return None
    rows = [r | {"picture_t": round(r["picture_t"] + start, 3)} for start, why in parts for r in why["rows"]]
    counted = Counter(r["cause"] for r in rows)
    return {k: sum(why[k] for _, why in parts) for k in ("not_found", "looked", "missed")} | {
        "explained": len(rows),
        "causes": [{"cause": c, "count": n, "times": [r["picture_t"] for r in spread([r for r in rows if r["cause"] == c], 5)],
                    "instead": [k for k, _ in Counter(r["instead"] for r in rows if r["cause"] == c and r["instead"]).most_common(3)]}
                   for c, n in sorted(counted.items(), key=lambda x: (-x[1], CAUSES.index(x[0])))]}
