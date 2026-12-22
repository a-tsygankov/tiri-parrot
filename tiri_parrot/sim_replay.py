"""Replay simulator recordings, rerun recognition on them and compare the results.

    python -m tiri_parrot.sim_replay list
    python -m tiri_parrot.sim_replay compare r-20261222-031500 --set detector=yolox-nano --set parrot=true
    python -m tiri_parrot.sim_replay rerun r-20261222-031500 yolox-nano
    python -m tiri_parrot.sim_replay rules r-20261222-031500 Flexible
    python -m tiri_parrot.sim_replay keep r-20261222-031500-004

Replaying feeds the recorded pictures into the running simulator at their original
pace, as if the camera were there. Replaying the rules takes the boxes a model found then,
weak ones included, and judges them again with other recognition rules; no model runs, so it
takes a moment. Rerunning stores what another model finds next to
the live results, in the same form. All of them and comparing run the simulator's own code on a
virtual clock without a page: pictures arrive when they did, recognition takes a
fixed time per picture, so the same input always gives the same result. That makes
a kept clip usable as a test case (`compare` with --detect-ms, or simulate()).

The recorded cat does not react to the replayed robot. Recognition numbers are
therefore fair comparisons; the robot's moves only show how it would have begun.
"""
import argparse
import csv
import hashlib
import json
import math
import statistics
import sys
import threading
import time
from collections import deque
from contextlib import closing
from dataclasses import asdict
from pathlib import Path

from .arstream import Frame
from .play import GateLimits
from .parrot_camera import HEIGHT, WIDTH, from_source, to_source
from .play_modes import DEFAULT_MODE, mode_config
from .plugins import Profiles
from .recognition import REGISTRY
from .recording import read_clip
from .sim_recordings import GAP_SECONDS, LIVE, Library, Recorder, nearest
from .vision import Detection, Detector, Scene

# These describe the camera, so they always come from the recording.
CAMERA_SETTINGS = ("view", "fov_deg", "cat_height_m")
# Switches for trying out stops by hand; a comparison leaves them on.
ALWAYS = {"source": "browser", "sound": False, "auto_restart": True,
          "link": True, "owner": True, "battery": True, "path": True}
TICK_SECONDS = 0.05  # as live_sim.TICK_SECONDS
LABEL_SECONDS = 0.35  # a marked picture is judged by the nearest result, at most this far away
MIN_DIFFERENCE_S = 0.4
LABELS = ("good", "missed", "false")


class Cancelled(BaseException):
    """Not an Exception, or the simulator would take it for a recognition failure."""


def runs(clips):
    """Groups of clips that follow each other without a hole."""
    out = []
    for clip in clips:
        last = out[-1][-1] if out else None
        if last and clip["part"] == last["part"] + 1 \
                and clip["start_s"] - (last["start_s"] + last["duration_s"]) <= GAP_SECONDS:
            out[-1].append(clip)
        else:
            out.append([clip])
    return out


def pictures(library, clips):
    """(clip, Frame) with captured_at on the recording's own time line."""
    for clip in clips:
        for frame in read_clip(library.path(clip["id"]), start_at=clip["start_s"]):
            yield clip, frame


def first_frames(library, clips, count=7):
    with closing(pictures(library, clips)) as source:
        return [f for _, (_, f) in zip(range(count), source)]


class Hold:
    """Keeps clips from being deleted while they are read."""

    def __init__(self, library, clips):
        self.library, self.ids = library, [c["id"] for c in clips]

    def __enter__(self):
        with self.library.lock:
            self.library.busy.update(self.ids)

    def __exit__(self, *exc):
        with self.library.lock:
            self.library.busy.subtract(self.ids)


# ------------------------------------------------------------------ comparing

class _Trace:
    """Stands in for the recorder: keeps the trace in memory."""

    def __init__(self):
        self.lines = []

    def frame(self, frame):
        pass

    def trace(self, kind, t, data):
        self.lines.append({"t": t, "kind": kind, **data})


class _World:
    """Drives a LiveSim on a virtual clock. It is also the detector the simulator sees:
    while recognition "runs", pictures keep arriving and the play logic keeps ticking."""

    def __init__(self, frames, settings, detector, detect_s, seed, step, schedule):
        from .live_sim import LiveSim
        self.frames = iter(frames)
        self.next_frame = next(self.frames, None)
        self.now = self.next_frame.captured_at if self.next_frame else 0.0
        self.next_tick = self.now
        self.inner, self.detect_s, self.step = detector, detect_s, step
        self.absence_confidence = detector.absence_confidence
        self.sim = LiveSim(detector=settings["detector"], seed=seed, clock=lambda: self.now,
                           loader=lambda name: self, status=lambda name: None)
        self.sim.recorder = self.trace = _Trace()
        self.schedule = deque(schedule)
        self.configure(settings)

    def configure(self, settings):
        self.sim.configure({k: v for k, v in settings.items() if k in self.sim.settings} | ALWAYS)
        self.sim.compare_at = math.inf  # the clean-against-Parrot score is a second look nobody needs here

    def advance(self, until):
        while True:
            at = min(self.next_tick, self.next_frame.captured_at if self.next_frame else math.inf)
            if at > until:
                break
            self.now = max(self.now, at)
            while self.schedule and self.schedule[0][0] <= self.now:
                self.configure(self.schedule.popleft()[1])
            if self.next_frame and self.next_frame.captured_at <= at:
                self.sim.submit(self.next_frame.jpeg, "browser")
                self.next_frame = next(self.frames, None)
            else:
                self.sim.tick()
                self.next_tick += TICK_SECONDS
        self.now = until

    @property
    def scene(self):
        return self.inner.scene

    def detect(self, frame):
        self.step(self.now)
        begin = time.perf_counter()
        found = self.inner.detect(frame)
        self.real_ms = round((time.perf_counter() - begin) * 1000)
        self.advance(self.now + (self.detect_s(self.now) if callable(self.detect_s) else self.detect_s))
        return found

    def run(self):
        self.sim.start()
        while True:
            if self.sim.analyse_next(0):
                if self.detect_s == 0:  # took no virtual time; say what it really took
                    next(x for x in reversed(self.trace.lines) if x["kind"] == "result")["ms"] = self.real_ms
                continue
            arrival = self.sim.link.next_arrival()
            if self.next_frame is None and arrival is None:
                return self.trace.lines
            self.advance(max(self.now, min(self.next_tick, arrival if arrival is not None else math.inf,
                                           self.next_frame.captured_at if self.next_frame else math.inf)))


def simulate(frames, settings, detector, *, detect_s=0.1, seed=0, step=lambda t: None, schedule=()):
    """Trace of the simulator run on `frames` (ascending captured_at). Same input, same trace.
    detect_s: seconds a picture takes, or a function of the time it begins that says so.
    schedule: (time, settings) of later changes."""
    return _World(frames, settings, detector, detect_s, seed, step, schedule).run()


def schedule_of(library, group, changes):
    """The settings changes made while recording, with `changes` on top of each."""
    out = []
    for clip in group:
        out.append((clip["start_s"], settings_for(clip["settings"], changes)))
        out += [(x["t"], settings_for({k: v for k, v in x.items() if k not in ("t", "kind")}, changes))
                for x in library.trace(clip) if x["kind"] == "settings"]
    return out


def labels_of(clips):
    """The owner's verdicts: (time, is there a cat in the picture)."""
    return sorted({(m["t"], m["cat"]) for c in clips for m in c["marks"] if "cat" in m and not m.get("context")})


def metrics(traces, labels=()):
    """One column of the comparison, from one trace per run of clips."""
    results, known_s, likely_s, total_s, lost, moves = [], 0.0, 0.0, 0.0, 0, []
    for trace in traces:
        own = [x for x in trace if x["kind"] == "result"]
        for a, b in zip(own, own[1:]):
            gap = min(b["t"] - a["t"], 1.0)
            total_s += gap
            known_s += gap if a["status"] in ("present", "absent") else 0.0
            likely_s += gap if a["status"] == "likely" else 0.0
            lost += a["status"] in ("present", "likely") and b["status"] == "unknown"
        results += own
        moves += [x for x in trace if x["kind"] == "decision"]
    found = [x for x in results if x["found"]]
    stops = {}
    played, moves = bool(moves), [x for x in moves if not x.get("again")]
    for x in moves:
        if x["stop_cause"] and x["state"] != "caught":
            stops[x["stop_cause"]] = stops.get(x["stop_cause"], 0) + 1
    right = judged = rules_right = 0
    for t, cat in labels:
        closest = min(results, key=lambda x: abs(x["picture_t"] - t), default=None)
        if closest is not None and abs(closest["picture_t"] - t) <= LABEL_SECONDS:
            judged += 1
            right += closest["found"] == cat
            rules_right += (closest["status"] in ("present", "likely")) == cat
    return {"pictures": len(results),
            "results_per_s": round(len(results) / total_s, 1) if total_s else None,
            "detect_ms": round(statistics.median(x["ms"] for x in results)) if results else None,
            "found_share": round(len(found) / len(results), 3) if results else None,
            "confidence": round(sum(x["best"] for x in found) / len(found), 3) if found else None,
            "known_share": round(known_s / total_s, 3) if total_s else None,
            "likely_share": round(likely_s / total_s, 3) if total_s else None,
            "lost": lost, "labels": judged, "labels_right": right, "labels_right_rules": rules_right,
            "played": played,
            "runs": sum(x["state"] == "retreat" for x in moves), "caught": sum(x["state"] == "caught" for x in moves),
            "stops": stops}


def differences(a, b, limit=12, by=lambda x: x["found"]):
    """Longest stretches where one trace found the cat and the other did not. With the same
    model on both sides pass by=accepted, or nothing would ever differ."""
    def spans(trace):
        own = [x for x in trace if x["kind"] == "result"]
        return [(x["picture_t"], by(x)) for x in own]
    a, b = spans(a), spans(b)
    if not a or not b:
        return []
    end = min(a[-1][0], b[-1][0])
    out, i, j, open_ = [], 0, 0, None
    for t in sorted({x[0] for x in a + b if max(a[0][0], b[0][0]) <= x[0] <= end}):
        while i + 1 < len(a) and a[i + 1][0] <= t:
            i += 1
        while j + 1 < len(b) and b[j + 1][0] <= t:
            j += 1
        state = None if a[i][1] == b[j][1] else "first" if a[i][1] else "second"
        if open_ and state != open_[1]:
            out.append((open_[0], t, open_[1]))
            open_ = None
        if state and not open_:
            open_ = (t, state)
    if open_:
        out.append((open_[0], end, open_[1]))
    out = [x for x in out if x[1] - x[0] >= MIN_DIFFERENCE_S]
    longest = sorted(out, key=lambda x: x[0] - x[1])[:limit]
    return [{"t": round(t, 1), "seconds": round(e - t, 1), "found_by": who} for t, e, who in sorted(longest)]


def accepted(line):
    """Whether the cat counted in this result, for sure or because of a rule."""
    return line["status"] in ("present", "likely")


def measure(detector, frames):
    """Median seconds this detector needs for one picture on this computer."""
    times = []
    for i, frame in enumerate(frames):
        begin = time.perf_counter()
        detector.detect(frame)
        if i >= 2:  # the first pictures are slow
            times.append(time.perf_counter() - begin)
    return statistics.median(times) if times else 0.1


def settings_for(recorded, changes):
    return recorded | changes | ALWAYS


def models(loader):
    """Loads each detector once; a missing one is a ValueError that says what to install."""
    if loader is None:
        from .live_sim import detector_status, load_detector

        def loader(name):
            problem = detector_status(name)
            if problem:
                raise ValueError(f"{name}: {problem}")
            return load_detector(name)
    return loader


def rerun(library, any_id, model, changes=None, *, every=True, detect_ms=None, loader=None, rules=None,
          progress=lambda share: None, cancelled=lambda: False):
    """Run recognition and play again with `model` and store the result as another run.

    every: analyse every picture. Otherwise pictures are skipped while the model is
    busy, as live. rules: (name, settings) of recognition rules to use instead of the
    recorded ones. Returns the run's id; the same model and settings replace the last one."""
    clips, current = library.get(any_id), bool(changes)
    changes = dict(changes or {}) | (rules[1] if rules else {})
    total = sum(c["duration_s"] for c in clips) or 1.0
    with Hold(library, clips):
        detector = models(loader)(model)
        sample = first_frames(library, clips)
        seconds = measure(detector, sample) if detect_ms is None else detect_ms / 1000
        recorded = clips[0]["settings"] | REGISTRY.pick(clips[0]["settings"])
        settings = settings_for(recorded, changes | {"detector": model})
        key = hashlib.sha256(json.dumps([every, changes], sort_keys=True).encode()).hexdigest()[:8]
        run = {"id": f"{model}-{key}", "model": model, "every": every, "current": current, "rules": rules and rules[0],
               "parrot": any(settings_for(c["settings"], changes).get("parrot") for c in clips), "detect_ms": round(seconds * 1000), "created": round(library.now(), 1), "made_with": made_with(),
               "changed": {k: [recorded.get(k), v] for k, v in settings.items() if k in changes and recorded.get(k) != v}}
        done, results = 0.0, []
        for group in runs(clips):
            def step(t, before=done, start=group[0]["start_s"]):
                if cancelled():
                    raise Cancelled
                progress(min(1.0, (before + t - start) / total))
            with closing(pictures(library, group)) as source:  # Windows cannot delete a file that is still open
                trace = simulate((f for _, f in source), settings_for(group[0]["settings"], changes | {"detector": model}),
                                 detector, detect_s=0.0 if every else seconds, step=step,
                                 schedule=schedule_of(library, group, changes | {"detector": model}))
            done += sum(c["duration_s"] for c in group)
            results += [(clip, lines) for clip, lines in zip(group, split(trace, [c["start_s"] for c in group]))]
        for clip, lines in results:
            library.save_run(clip["id"], run, lines)
    return run["id"]


def made_with():
    """The software behind a result, so that it can be compared or repeated later."""
    from . import __version__
    from .control_server import server_build
    return f"{__version__}+{server_build()}"


TRACE_COLUMNS = ("recording", "run", "t", "model_best", "before", "after", "rule", "limit", "confidence", "light", "since_clear", "clear",
                 "votes", "status", "distance_m", "target")


def trace_rows(library, any_id, run):
    """One row per analysed picture of a run: what the model found, and which rule changed the result from what to what."""
    for clip in library.get(any_id):
        for line in library.trace(clip, run) if run == LIVE or run in clip.get("runs", {}) else ():
            if line["kind"] != "result":
                continue
            v = line.get("verdict") or {}
            facts = v.get("facts") or {}
            yield dict(zip(TRACE_COLUMNS, (
                clip["recording"], run, round(line["picture_t"], 3), line["best"], v.get("before") or line["status"], v.get("after") or line["status"],
                v.get("accepted") or v.get("blocked") or v.get("waits"), v.get("limit"), v.get("confidence"), line.get("light"),
                facts.get("since_clear"), facts.get("clear"), " ".join(f"{name}:{sure}>{limit}" for name, sure, limit in v.get("votes") or ()),
                line["status"], line["distance_m"], line["target"] and " ".join(map(str, line["target"])))))


class Stored(Detector):
    """Gives back what a model found while recording or in a rerun, instead of running it."""
    absence_confidence = 0.7  # as every model in detectors_cv that can be stored

    def __init__(self, items):
        self.items = items  # (arrival, result line, boxes, others), by arrival
        self.arrivals = [x[0] for x in items]
        self.line = None

    def detect(self, frame):
        _at, self.line, boxes, others = self.items[nearest(self.arrivals, frame.captured_at)]
        self.scene = Scene(self.line.get("light"), others)
        return list(boxes) if self.line.get("judged", True) else None

    def seconds(self, now):
        """Until the result was there, as it was then."""
        return max(0.0, self.line["t"] - now)


def _header(width, height):
    """The smallest thing jpeg_info takes for a picture of this size."""
    return b"\xff\xd8\xff\xc0\x00\x0b\x08" + height.to_bytes(2, "big") + width.to_bytes(2, "big") + b"\x01\x01\x11\x00\xff\xd9"


def _confidences(line):
    """Recordings made before 0.13.0 say only how sure the surest box was. Others get the least a box can have."""
    for n, box in enumerate(line["boxes"]):
        yield box[:4], box[4] if len(box) > 4 else line["best"] if n == 0 else min(line["best"], 0.2)


def replay_rules(library, any_id, rules, source=LIVE, progress=lambda share: None, cancelled=lambda: False):
    """Judge the boxes of a stored run again with other recognition rules and store the result as
    another run, without a model. rules: (name, settings). Returns the new run's id."""
    clips = library.get(any_id)
    info = next((r for r in library.runs(clips) if r["id"] == source), None)
    if info is None:
        raise ValueError("no such run")
    clips = [c for c in clips if source == LIVE or source in c.get("runs", {})]
    then = {k: v[1] for k, v in info["changed"].items()}
    before = clips[0]["settings"] | REGISTRY.pick(clips[0]["settings"]) | then
    key = hashlib.sha256(json.dumps([source, rules[1]], sort_keys=True).encode()).hexdigest()[:8]
    run = {"id": f"{info['model']}-{key}", "model": info["model"], "every": info["every"], "current": info["current"],
           "parrot": info["parrot"], "detect_ms": info["detect_ms"], "created": round(library.now(), 1),
           "rules": rules[0], "reused": source, "made_with": made_with(),
           "changed": {k: v for k, v in info["changed"].items() if k not in rules[1]}
           | {k: [before[k], v] for k, v in rules[1].items() if before[k] != v}}
    out, blind = [], False
    with Hold(library, clips):
        for group in runs(clips):
            if cancelled():
                raise Cancelled
            schedule = schedule_of(library, group, then | rules[1])
            items, frames, places = [], [], {}
            for clip in group:
                index = library.index(clip["id"])
                times = [e["t"] + clip["start_s"] for e in index]
                for line in library.trace(clip, source):
                    if line["kind"] != "result" or not index:
                        continue
                    blind = blind or "light" not in line
                    settings = next((s for t, s in reversed(schedule) if t <= line["picture_t"]), schedule[0][1])
                    shot = index[nearest(times, line["picture_t"])]
                    size, delay, there = (shot["width"], shot["height"]), 0.0, tuple
                    if settings.get("parrot"):  # the model saw the Parrot's picture; boxes are stored for the original
                        lens = (settings["parrot_fov_deg"], settings["fov_deg"], *size)
                        size, delay = (WIDTH, HEIGHT), settings["parrot_delay_ms"] / 1000
                        there = lambda box, lens=lens: from_source(box, *lens)
                    at = line["picture_t"] + delay
                    cats = [Detection("cat", c, b) for box, c in _confidences(line) if (b := there(box)) is not None]
                    others = tuple(Detection(x[0], x[5], b) for x in line.get("others", ()) if (b := there(x[1:5])) is not None)
                    items.append((at, line, cats, others))
                    frames.append(Frame(_header(*size), at, len(frames), None, *size))
                    places[at] = line
            if not items:
                out += [(clip, []) for clip in group]
                continue

            def eyes(settings):
                """The Parrot camera is already in the boxes: only its lens is left."""
                own = {"fov_deg": settings["parrot_fov_deg"]} if settings.get("parrot") else {}
                return settings | own | {"parrot": False}
            stored = Stored(sorted(items, key=lambda x: x[0]))
            trace = simulate(sorted(frames, key=lambda f: f.captured_at), eyes(schedule[0][1]), stored,
                             detect_s=stored.seconds, schedule=[(t, eyes(s)) for t, s in schedule])
            lines = []
            for line in trace:
                if line["kind"] == "settings":
                    continue
                if line["kind"] == "result":
                    old = places[stored.arrivals[nearest(stored.arrivals, line["picture_t"])]]
                    line |= {k: old[k] for k in ("picture_t", "ms", "boxes", "light", "others") if k in old}
                    settings = next((s for t, s in reversed(schedule) if t <= old["picture_t"]), schedule[0][1])
                    if settings.get("parrot") and line["target"]:
                        clip = next(c for c in reversed(group) if c["start_s"] <= old["picture_t"] + 1e-4 or c is group[0])
                        index = library.index(clip["id"])
                        shot = index[nearest([e["t"] + clip["start_s"] for e in index], old["picture_t"])]
                        line["target"] = [round(v, 4) for v in to_source(line["target"], settings["parrot_fov_deg"],
                                                                         settings["fov_deg"], shot["width"], shot["height"])]
                lines.append(line)
            out += list(zip(group, split(lines, [c["start_s"] for c in group])))
            progress(len(out) / len(clips))
        for clip, lines in out:
            library.save_run(clip["id"], run | {"blind": blind}, lines)
    return run["id"]


def split(trace, starts):
    """Trace lines per clip, on each clip's own time. A result belongs to the clip that holds its picture."""
    out = [[] for _ in starts]
    for line in trace:
        at = line.get("picture_t", line["t"]) + 1e-4
        i = max((k for k, start in enumerate(starts) if start <= at), default=0)
        out[i].append(line | {k: round(line[k] - starts[i], 3) for k in ("t", "picture_t") if k in line})
    return out


def compare(library, any_id, changes, *, base=None, detect_ms=None, seed=0, loader=None,
            progress=lambda share: None, cancelled=lambda: False):
    """Recorded settings (plus `base`) against the same plus `changes`, on the same pictures."""
    loader = models(loader)
    clips = library.get(any_id)
    groups = runs(clips)
    total = sum(c["duration_s"] for c in clips) or 1.0
    detectors, seconds = {}, {}

    def ready(name):
        if name not in detectors:
            detectors[name] = loader(name)
            sample = first_frames(library, clips)
            seconds[name] = measure(detectors[name], sample) if detect_ms is None else detect_ms / 1000
        return detectors[name]

    with Hold(library, clips):
        plans = []
        for group in groups:
            first = settings_for(group[0]["settings"], base or {})
            plans.append((group, first, settings_for(first, changes)))
        same = all(a == b for _, a, b in plans)
        traces = [[], []]
        done = 0.0
        for group, *sides in plans:
            length = sum(c["duration_s"] for c in group)
            for side, settings in enumerate(sides):
                if side == 1 and same:
                    continue
                def step(t, before=done, start=group[0]["start_s"]):
                    if cancelled():
                        raise Cancelled
                    progress(min(1.0, (before + t - start) / (total * (1 if same else 2))))
                detector = ready(settings["detector"])
                with closing(pictures(library, group)) as source:
                    traces[side].append(simulate((f for _, f in source), settings, detector,
                                                 detect_s=seconds[settings["detector"]], seed=seed, step=step,
                                                 schedule=schedule_of(library, group, (base or {}) | (changes if side else {})
                                                                      | {"detector": settings["detector"]})))
                done += length
        if same:
            traces[1] = traces[0]
        labels = labels_of(clips)
        original = [[x for c in group for x in library.trace(c)] for group in groups]
        first, second = plans[0][1:]
        return {"id": any_id, "seconds": round(total, 1), "same": same, "holes": len(groups) - 1,
                "parrot_off": not first.get("parrot") and not second["parrot"],
                "changed": {k: [first.get(k), v] for k, v in second.items() if first.get(k) != v},
                "columns": {"original": metrics(original, labels), "first": metrics(traces[0], labels),
                            "second": metrics(traces[1], labels)},
                "differences": [] if same else [d for a, b in zip(*traces) for d in
                                                   differences(a, b, by=accepted if first["detector"] == second["detector"] else lambda x: x["found"])]}


# ------------------------------------------------------------------ in the simulator

class Replay:
    """Feeds recorded pictures into a running simulator at their original pace."""

    def __init__(self, sim, library, any_id, start_s, repeat, ended):
        self.sim, self.library, self.id, self.repeat = sim, library, any_id, repeat
        self.clips = library.get(any_id)
        first, last = self.clips[0], self.clips[-1]
        self.start_s = min(max(start_s, first["start_s"]), last["start_s"] + last["duration_s"])
        self.end_s = last["start_s"] + last["duration_s"]
        self.t = self.start_s
        self.sent = deque(maxlen=300)  # (simulator clock, clip id, recording time)
        self.stopping = threading.Event()
        self.problem = None
        self.ended = ended
        self.thread = threading.Thread(target=self._run, name="sim-replay", daemon=True)

    def _run(self):
        try:
            with Hold(self.library, self.clips):
                while not self.stopping.is_set():
                    self.sent.clear()
                    for group in runs(self.clips):
                        self._play(group)
                    if not self.repeat or not self.sent:
                        break
                    self.start_s = self.clips[0]["start_s"]
        except (OSError, ValueError, KeyError) as exc:
            self.problem = f"the recording cannot be read: {exc}"
        self.ended(self)

    def _play(self, group):
        begin = None
        for clip, frame in pictures(self.library, group):
            if frame.captured_at < self.start_s - 1e-6:
                continue
            if self.stopping.is_set():
                return
            if begin is None:
                self.sim.cut()
                begin = time.monotonic() - frame.captured_at
            if self.stopping.wait(max(0.0, begin + frame.captured_at - time.monotonic())):
                return
            self.t = frame.captured_at
            self.sent.append((self.sim.clock(), clip["id"], frame.captured_at))
            self.sim.submit(frame.jpeg, "replay")

    def where(self, clock_t):
        """(clip id, recording time) of the picture sent nearest to `clock_t`."""
        nearest = min(list(self.sent), key=lambda x: abs(x[0] - clock_t), default=None)
        return None if nearest is None else nearest[1:]


class Studio:
    """Recording, replaying and comparing for the simulator page."""

    def __init__(self, sim, *, library=None, loader=None):
        self.sim, self.loader = sim, loader
        self.library = library or Library(sim.data_dir / "recordings", owner=True)
        self.why_lock, self.why_detectors = threading.Lock(), {}  # one picture is explained at a time
        self.lock = threading.RLock()  # taken before the simulator's lock, never after it
        self.recorder = None
        self.record_problem = None
        self.playing = None
        self.replay_problem = None
        self.restore = {}
        self.jobs = 0
        self.job = None  # the newest rerun: {"n" (counts up), "id", "model", "running", "progress", "error", "run", "cancel"}
        self.declined = None  # the camera start for which the owner stopped the automatic recording
        self._versions = (-math.inf, None)

    # -- recording
    def record(self, auto=False):
        with self.lock:
            if self.playing is not None:
                raise ValueError("stop the replay first; it is recorded already")
            if self.recorder is not None:
                return
            self.record_problem = None
            recorder = Recorder(self.library, self.sim.settings, auto=auto, source=self.sim.source())
            with self.sim.cond:
                recorder.trace("settings", self.sim.clock(), dict(self.sim.settings))
                d = self.sim.decision
                if self.sim.playing and d is not None:
                    recorder.trace("decision", self.sim.clock(),
                                   {"state": d.state.value, "stop_cause": d.stop_cause, "reason": d.proposed.reason})
                self.sim.recorder = self.recorder = recorder
                self.sim.event("recording", "iPhone recording started by itself" if auto else "recording started")

    def follow_phone(self):
        """Record the iPhone from its start to its stop, unless the owner said no."""
        with self.lock:
            sending = self.sim.phone_sending()
            used = sending and self.sim.source() == "phone"
            if not used and self.recorder is not None and self.recorder.auto:
                self.stop_recording()
            if used and self.recorder is None and self.declined != self.sim.phone_start \
                    and self.library.limits["auto_record"]:
                try:
                    self.record(auto=True)
                except ValueError as exc:
                    self.record_problem, self.declined = str(exc), self.sim.phone_start

    def stop_recording(self, by_owner=False):
        with self.lock:
            recorder, self.recorder = self.recorder, None
            if recorder is None:
                return
            self.declined = self.sim.phone_start if by_owner else None
            with self.sim.cond:
                self.sim.recorder = None
                self.sim.event("recording", "recording stopped")
            recorder.stop()
            self.record_problem = recorder.problem
            self.library.expire()

    def keep_moment(self, everything=False):
        with self.lock:
            if self.recorder is None:
                raise ValueError("start recording first")
            if everything:
                self.recorder.keep_all()
            else:
                self.recorder.mark(self.sim.clock(), "kept")

    def verdict(self, verdict, sequence):
        """Save the marked picture as before, and note the verdict in the recording it belongs to."""
        with self.lock:
            with self.sim.cond:
                item = next((i for i in self.sim.analysed if i[0] == sequence), None)
            name = self.sim.mark(verdict, sequence)  # refuses a bad verdict and a picture that is gone
            if item is None:
                return name
            taken, found = item[5], self.sim.found(item[2])
            cat = {"missed": True, "false": False, "good": found}[verdict]
            if self.recorder is not None:
                self.recorder.mark(taken, verdict, cat=cat)
            elif self.playing is not None and self.playing.where(taken) is not None:
                clip, t = self.playing.where(taken)
                self.library.mark(clip, {"t": round(t, 2), "reason": verdict, "by": "hand", "cat": cat}, keep=True)
            return name

    # -- replaying
    def replay(self, any_id, start_s=0.0, repeat=False):
        if isinstance(start_s, bool) or not isinstance(start_s, (int, float)) or not math.isfinite(start_s):
            raise ValueError("from must be a number of seconds")
        with self.lock:
            if self.recorder is not None:
                raise ValueError("stop recording first")
            replay = Replay(self.sim, self.library, any_id, start_s, repeat, self._replay_ended)
            self.stop_replay()
            self.replay_problem = None
            camera = {k: v for k, v in replay.clips[0]["settings"].items() if k in CAMERA_SETTINGS}
            with self.sim.cond:
                self.restore = {k: (self.sim.settings[k], v) for k, v in camera.items()}
                self.sim.configure(camera)
                self.sim.replaying = True
                self.sim.event("replay", "replay started")
            self.playing = replay
            replay.thread.start()

    def stop_replay(self):
        with self.lock:
            replay = self.playing
            if replay is None:
                return
            replay.stopping.set()
            self._leave_replay(replay)

    def _replay_ended(self, replay):
        with self.lock:
            if self.playing is replay:
                self._leave_replay(replay)

    def _leave_replay(self, replay):
        self.playing, self.replay_problem = None, replay.problem
        with self.sim.cond:
            self.sim.replaying = False
            self.sim.cut()
            # back to the live camera's own values, unless they were changed during the replay
            self.sim.configure({k: old for k, (old, used) in self.restore.items() if self.sim.settings[k] == used})
            self.sim.event("replay", "replay ended")

    # -- rerunning recognition
    def rules(self, choice):
        """(name, settings) of recognition rules. choice: None as recorded, True as set on the page, or a name."""
        if choice is None:
            return None
        if choice is True:
            settings = REGISTRY.pick(self.sim.settings)
            return self.sim.rule_sets.name_of(settings) or "Rules on the page", settings
        return choice, self.sim.rule_sets.get(choice)

    def rerun(self, any_id, model, every=True, current=False, rules=None, reuse=None):
        """current: also use the page's other settings instead of the recorded ones.
        rules: see rules(). reuse: a stored run whose boxes are judged again; no model runs."""
        from .live_sim import DETECTORS
        chosen = self.rules(rules)
        if reuse is not None and chosen is None:
            raise ValueError("choose the rules to use")
        if reuse is None and model not in DETECTORS:
            raise ValueError(f"model must be one of {', '.join(DETECTORS)}")
        with self.lock:
            if self.job is not None and self.job["running"]:
                raise ValueError("a rerun or a check is under way already")
            clips = self.library.get(any_id)
            changes = {k: v for k, v in self.sim.settings.items()
                       if k not in CAMERA_SETTINGS and k not in ALWAYS and k != "detector"} if current else {}
            self.jobs += 1
            job = self.job = {"n": self.jobs, "id": clips[0]["recording"], "model": model, "running": True, "progress": 0.0,
                              "error": None, "run": None, "why": False, "reuse": reuse is not None,
                              "cancel": threading.Event()}
            if reuse is not None:
                job["model"] = next((r["model"] for r in self.library.runs(clips) if r["id"] == reuse), None)
                return self._work(job, lambda: replay_rules(self.library, any_id, chosen, reuse, cancelled=job["cancel"].is_set,
                                                            progress=lambda share: job.update(progress=round(share, 3))))
            if chosen is None and current:
                chosen = self.rules(True)
            self._work(job, lambda: rerun(self.library, any_id, model, changes, every=every, loader=self.loader, rules=chosen,
                                          progress=lambda share: job.update(progress=round(share, 3)),
                                          cancelled=job["cancel"].is_set))

    @staticmethod
    def _work(job, task):
        def work():
            try:
                job["run"] = task()
            except Cancelled:
                job["error"] = "cancelled"
            except Exception as exc:  # shown on the page; the simulator goes on
                job["error"] = str(exc) if isinstance(exc, ValueError) else f"{type(exc).__name__}: {exc}"
            job["running"] = False
        threading.Thread(target=work, name="sim-rerun", daemon=True).start()

    # -- why the cat was missed
    def why(self, clip_id, i, run):
        """Every model's view of one picture."""
        from .live_sim import DETECTORS
        from .sim_why import explain_picture
        if not isinstance(i, int) or isinstance(i, bool):
            raise ValueError("i must be a whole number")

        def load(name):
            if name not in self.why_detectors:
                self.why_detectors[name] = models(self.loader)(name)
            return self.why_detectors[name]
        with self.why_lock:
            try:
                return explain_picture(self.library, clip_id, i, run, load, DETECTORS)
            except ImportError as exc:
                raise ValueError("needs pip install -r requirements-vision.txt") from exc

    def why_all(self, any_id, run):
        """Start looking for the causes of all misses of one run."""
        from .sim_why import summarize_run
        with self.lock:
            if self.job is not None and self.job["running"]:
                raise ValueError("a rerun or a check is under way already")
            clips = self.library.get(any_id)
            model = next((r["model"] for r in self.library.runs(clips) if r["id"] == run), None)
            if model is None:
                raise ValueError("no such run")
            self.jobs += 1
            job = self.job = {"n": self.jobs, "id": clips[0]["recording"], "model": model, "running": True, "progress": 0.0,
                              "error": None, "run": None, "why": True, "cancel": threading.Event()}

            def task():
                summarize_run(self.library, any_id, run, self.loader, lambda share: job.update(progress=round(share, 3)),
                              job["cancel"].is_set)
                return run
            self._work(job, task)

    def stop_rerun(self):
        with self.lock:
            if self.job is not None:
                if self.job["running"]:
                    self.job["cancel"].set()
                else:
                    self.job = None

    def detail(self, any_id):
        """Everything the player shows about a recording, except the pictures."""
        from .sim_why import add_up
        clips = self.library.get(any_id)
        with Hold(self.library, clips):
            shown, size = [], None
            for clip in clips:
                index = self.library.index(clip["id"])
                size = size or (index[-1]["width"], index[-1]["height"]) if index else size
                shown.append({"id": clip["id"], "start_s": clip["start_s"], "duration_s": clip["duration_s"],
                              "keep": clip["keep"], "marks": clip["marks"], "expires_at": self.library.expires_at(clip),
                              "times": [round(clip["start_s"] + e["t"], 3) for e in index]})
            out = []
            for run in self.library.runs(clips):
                settings = {"mode": DEFAULT_MODE, "room_m": 2.0} | clips[0]["settings"] | {k: v[1] for k, v in run["changed"].items()}
                lines = [x for c in clips if run["id"] == LIVE or run["id"] in c.get("runs", {})
                         for x in self.library.trace(c, run["id"]) if x["kind"] != "settings"]
                for line in lines:
                    line["t"] = round(line["t"], 3)
                    if "picture_t" in line:
                        line["picture_t"] = round(line["picture_t"], 3)
                whys = [(c["start_s"], self.library.why(c["id"], run["id"])) for c in clips]
                rules = run.get("rules") or self.sim.rule_sets.name_of(settings) or "Own rules"
                out.append(run | {"rules": rules, "lines": lines, "why": add_up([w for w in whys if w[1] is not None]),
                                  "min_confidence": GateLimits().min_confidence, "scene": {
                    "config": asdict(mode_config(settings["mode"])), "room_m": settings["room_m"],
                    "catch_envelope_m": GateLimits().catch_envelope_m}})
        return {"id": clips[0]["recording"], "created": clips[0]["created"], "size": size,
                "auto": bool(clips[0].get("auto")), "source": clips[0].get("source", "browser"), "clips": shown, "runs": out}

    # -- for the page and the main program
    def versions(self):
        """What runs here and on the iPhone, so that an old page or an old checkout shows."""
        from .live_sim import ui_release
        if self._versions[1] is None:
            from . import __version__
            from .control_server import server_build
            self.server_version = f"{__version__}+{server_build()}"
        if time.monotonic() - self._versions[0] > 5.0:
            self._versions = (time.monotonic(), ui_release() or "not built")
        return {"server": self.server_version, "ui": self._versions[1],
                "phone": self.sim.phone_version if self.sim.phone_sending() else None}

    def state(self):
        recorder, replay, job = self.recorder, self.playing, self.job
        return {
            "recording": None if recorder is None else {
                "id": recorder.id, "seconds": round(recorder.seconds, 1), "bytes": recorder.bytes,
                "pictures": recorder.frames, "dropped": recorder.dropped, "auto": recorder.auto,
                "keeping": recorder.keeping},
            "record_problem": self.record_problem,
            "replay": None if replay is None else {
                "id": replay.id, "t": round(replay.t, 1), "end_s": round(replay.end_s, 1), "repeat": replay.repeat},
            "replay_problem": self.replay_problem,
            "versions": self.versions(),
            "rerun": None if job is None else {k: v for k, v in job.items() if k != "cancel"},
            "recordings_revision": self.library.revision}

    def run(self, stopping):
        """Expire old clips now and every ten minutes; notice a recorder that had to stop."""
        due = 0.0
        while not stopping.is_set():
            if time.monotonic() >= due:
                self.library.expire()
                due = time.monotonic() + 600
            if self.recorder is not None and self.recorder.problem is not None:
                self.stop_recording(by_owner=True)  # do not start over against a full disk
            self.follow_phone()
            stopping.wait(0.2)

    def close(self):
        self.stop_rerun()
        self.stop_replay()
        self.stop_recording()


# ------------------------------------------------------------------ command line

def _value(text):
    try:
        return json.loads(text)
    except ValueError:
        return text


def _changes(pairs):
    """--set name=value, checked by the simulator itself."""
    from .live_sim import LiveSim
    out = {}
    for pair in pairs:
        name, sep, value = pair.partition("=")
        if not sep:
            raise ValueError(f"write it as name=value: {pair}")
        out[name] = _value(value)
    LiveSim(status=lambda name: None).configure(out)
    return out


def _print_comparison(report):
    rows = [("cat found", "found_share"), ("average confidence", "confidence"), ("cat position known", "known_share"), ("cat likely", "likely_share"),
            ("times lost", "lost"), ("results a second", "results_per_s"), ("ms a picture", "detect_ms"),
            ("runs", "runs"), ("caught", "caught"), ("stops", "stops")]
    columns = [report["columns"][c] for c in ("original", "first", "second")]
    print(f"{report['id']}: {report['seconds']:g} s, changed: "
          + (", ".join(f"{k} {a} -> {b}" for k, (a, b) in report["changed"].items()) or "nothing"))
    print(f"{'':22}{'when recorded':>16}{'recorded settings':>20}{'changed settings':>18}")
    for title, key in rows:
        cells = []
        for column in columns:
            value = column[key]
            if key in ("runs", "caught", "stops") and not column["played"]:
                value = None
            if key == "stops" and value is not None:
                value = sum(value.values())
            cells.append("-" if value is None else f"{value:.0%}" if key.endswith(("share", "confidence")) else f"{value:g}")
        print(f"{title:22}{cells[0]:>16}{cells[1]:>20}{cells[2]:>18}")
    print(f"{'marked pictures right':22}" + "".join(
        f"{c['labels_right']} of {c['labels']}".rjust(w) for c, w in zip(columns, (16, 20, 18))))
    for d in report["differences"]:
        print(f"  {d['t']:7.1f} s: only the {'recorded' if d['found_by'] == 'first' else 'changed'} settings found the cat"
              f" for {d['seconds']:g} s")


def main(argv=None):
    from .live_sim import DATA_DIR
    parser = argparse.ArgumentParser(description="Recordings of the live simulator. Never contacts a robot.")
    parser.add_argument("--folder", default=str(Path(DATA_DIR) / "recordings"))
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="recordings, their marks and when they expire")
    c = commands.add_parser("compare", help="recorded settings against changed ones, on the same pictures")
    c.add_argument("id", help="a recording or one clip of it")
    c.add_argument("--set", action="append", default=[], metavar="NAME=VALUE", help="a changed setting, repeatable")
    c.add_argument("--base", action="append", default=[], metavar="NAME=VALUE",
                   help="also change the side it is compared with")
    c.add_argument("--detect-ms", type=float, help="pretend recognition takes this long (default: measure it here)")
    c.add_argument("--json", type=Path, help="also write the full report to this file")
    r = commands.add_parser("rerun", help="store what another model finds next to the live results")
    r.add_argument("id")
    r.add_argument("model")
    r.add_argument("--as-live", action="store_true", help="skip pictures while the model is busy")
    u = commands.add_parser("rules", help="judge the stored finds again with other recognition rules; no model needed")
    u.add_argument("id")
    u.add_argument("rules", help="a built-in name such as Flexible, a name saved in the simulator, or a saved file")
    u.add_argument("--run", default=LIVE, help="whose finds to use (default: live)")
    w = commands.add_parser("trace", help="every picture of a run as a CSV table: which rule changed the result, from what to what, and why")
    w.add_argument("id")
    w.add_argument("--run", default=LIVE)
    commands.add_parser("keep", help="never expire").add_argument("id")
    commands.add_parser("unkeep", help="let it expire again").add_argument("id")
    args = parser.parse_args(argv)
    library = Library(args.folder)
    try:
        if args.command == "list":
            for r in library.listing()["recordings"]:
                print(f"{r['id']}  {r['duration_s']:g} s  {r['bytes'] / 1e6:.0f} MB")
                for clip in r["clips"]:
                    until = "kept" if clip["keep"] else time.strftime("until %Y-%m-%d", time.localtime(clip["expires_at"]))
                    marks = ", ".join(dict.fromkeys(m["reason"] for m in clip["marks"]))
                    print(f"  {clip['id']}  from {clip['start_s']:g} s  {until}  {marks}")
        elif args.command == "rerun":
            print(rerun(library, args.id, args.model, every=not args.as_live))
        elif args.command == "trace":
            table = csv.DictWriter(sys.stdout, TRACE_COLUMNS, lineterminator="\n")
            table.writeheader()
            table.writerows(trace_rows(library, args.id, args.run))
        elif args.command == "rules":
            sets = Profiles(Path(args.folder).parent / "settings", REGISTRY)
            known = args.rules in REGISTRY.presets | sets.saved()
            chosen = (args.rules, sets.get(args.rules)) if known else REGISTRY.read(args.rules)
            made = replay_rules(library, args.id, chosen, args.run)
            for run in library.runs(library.get(args.id)):
                if run["id"] in (args.run, made):
                    n = run["summary"]
                    known = "sure or likely not counted (older result)" if n["sure"] is None else \
                        f"sure in {n['sure']}, likely in {n['likely']}"
                    if n["confirmed"] or n["unconfirmed"]:
                        known += f" (waited for the next picture: {n['confirmed']} confirmed, {n['unconfirmed']} not)"
                    print(f"{run['id']:30} {run.get('rules') or 'as recorded':20} {n['analysed']} pictures, {known}, lost {n['lost']} times")
        elif args.command == "compare":
            if args.detect_ms is not None and not 0 <= args.detect_ms <= 10000:
                raise ValueError("--detect-ms must be between 0 and 10000")
            report = compare(library, args.id, _changes(args.set), base=_changes(args.base), detect_ms=args.detect_ms)
            _print_comparison(report)
            if args.json:
                args.json.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
        else:
            library.keep(args.id, args.command == "keep")
    except ValueError as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
