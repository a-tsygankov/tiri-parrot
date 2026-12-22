"""Replay simulator recordings, and compare settings on exactly the same pictures.

    python -m tiri_parrot.sim_replay list
    python -m tiri_parrot.sim_replay compare r-20261222-031500 --set detector=yolox-nano --set parrot=true
    python -m tiri_parrot.sim_replay keep r-20261222-031500-004

Replaying feeds the recorded pictures into the running simulator at their original
pace, as if the camera were there. Comparing runs the simulator's own code on a
virtual clock without a page: pictures arrive when they did, recognition takes a
fixed time per picture, so the same input always gives the same result. That makes
a kept clip usable as a test case (`compare` with --detect-ms, or simulate()).

The recorded cat does not react to the replayed robot. Recognition numbers are
therefore fair comparisons; the robot's moves only show how it would have begun.
"""
import argparse
import json
import math
import statistics
import threading
import time
from collections import deque
from pathlib import Path

from .recording import read_clip
from .sim_recordings import GAP_SECONDS, Library, Recorder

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

    def __init__(self, frames, settings, detector, detect_s, seed, step):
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
        self.sim.configure({k: v for k, v in settings.items() if k in self.sim.settings} | ALWAYS)
        self.sim.compare_at = math.inf  # the clean-against-Parrot score is a second look nobody needs here

    def advance(self, until):
        while True:
            at = min(self.next_tick, self.next_frame.captured_at if self.next_frame else math.inf)
            if at > until:
                break
            self.now = max(self.now, at)
            if self.next_frame and self.next_frame.captured_at <= at:
                self.sim.submit(self.next_frame.jpeg, "browser")
                self.next_frame = next(self.frames, None)
            else:
                self.sim.tick()
                self.next_tick += TICK_SECONDS
        self.now = until

    def detect(self, frame):
        self.step(self.now)
        found = self.inner.detect(frame)
        self.advance(self.now + self.detect_s)
        return found

    def run(self):
        self.sim.start()
        while True:
            if self.sim.analyse_next(0):
                continue
            arrival = self.sim.link.next_arrival()
            if self.next_frame is None and arrival is None:
                return self.trace.lines
            self.advance(max(self.now, min(self.next_tick, arrival if arrival is not None else math.inf,
                                           self.next_frame.captured_at if self.next_frame else math.inf)))


def simulate(frames, settings, detector, *, detect_s=0.1, seed=0, step=lambda t: None):
    """Trace of the simulator run on `frames` (ascending captured_at). Same input, same trace."""
    return _World(frames, settings, detector, detect_s, seed, step).run()


def labels_of(clips):
    """The owner's verdicts: (time, is there a cat in the picture)."""
    return sorted({(m["t"], m["cat"]) for c in clips for m in c["marks"] if "cat" in m and not m.get("context")})


def metrics(traces, labels=()):
    """One column of the comparison, from one trace per run of clips."""
    results, known_s, total_s, lost, moves = [], 0.0, 0.0, 0, []
    for trace in traces:
        own = [x for x in trace if x["kind"] == "result"]
        for a, b in zip(own, own[1:]):
            gap = min(b["t"] - a["t"], 1.0)
            total_s += gap
            known_s += gap if a["status"] != "unknown" else 0.0
            lost += a["status"] == "present" and b["status"] == "unknown"
        results += own
        moves += [x for x in trace if x["kind"] == "decision"]
    found = [x for x in results if x["found"]]
    stops = {}
    for x in moves:
        if x["stop_cause"] and x["state"] != "caught":
            stops[x["stop_cause"]] = stops.get(x["stop_cause"], 0) + 1
    right = judged = 0
    for t, cat in labels:
        nearest = min(results, key=lambda x: abs(x["picture_t"] - t), default=None)
        if nearest is not None and abs(nearest["picture_t"] - t) <= LABEL_SECONDS:
            judged += 1
            right += nearest["found"] == cat
    return {"pictures": len(results),
            "results_per_s": round(len(results) / total_s, 1) if total_s else None,
            "detect_ms": round(statistics.median(x["ms"] for x in results)) if results else None,
            "found_share": round(len(found) / len(results), 3) if results else None,
            "confidence": round(sum(x["best"] for x in found) / len(found), 3) if found else None,
            "known_share": round(known_s / total_s, 3) if total_s else None,
            "lost": lost, "labels": judged, "labels_right": right,
            "played": bool(moves),
            "runs": sum(x["state"] == "retreat" for x in moves), "caught": sum(x["state"] == "caught" for x in moves),
            "stops": stops}


def differences(a, b, limit=12):
    """Longest stretches where one trace found the cat and the other did not."""
    def spans(trace):
        own = [x for x in trace if x["kind"] == "result"]
        return [(x["picture_t"], x["found"]) for x in own]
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


def compare(library, any_id, changes, *, base=None, detect_ms=None, seed=0, loader=None,
            progress=lambda share: None, cancelled=lambda: False):
    """Recorded settings (plus `base`) against the same plus `changes`, on the same pictures."""
    if loader is None:
        from .live_sim import detector_status, load_detector

        def loader(name):
            problem = detector_status(name)
            if problem:
                raise ValueError(f"{name}: {problem}")
            return load_detector(name)
    clips = library.get(any_id)
    groups = runs(clips)
    total = sum(c["duration_s"] for c in clips) or 1.0
    detectors, seconds = {}, {}

    def ready(name):
        if name not in detectors:
            detectors[name] = loader(name)
            sample = [f for _, (_, f) in zip(range(7), pictures(library, clips))]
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
                traces[side].append(simulate((f for _, f in pictures(library, group)), settings, detector,
                                             detect_s=seconds[settings["detector"]], seed=seed, step=step))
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
                "differences": [] if same else [d for a, b in zip(*traces) for d in differences(a, b)]}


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
        self.lock = threading.RLock()  # taken before the simulator's lock, never after it
        self.recorder = None
        self.record_problem = None
        self.playing = None
        self.replay_problem = None
        self.restore = {}
        self.job = None  # {"id", "progress", "error", "result", "cancel"}

    # -- recording
    def record(self):
        with self.lock:
            if self.playing is not None:
                raise ValueError("stop the replay first; it is recorded already")
            if self.recorder is not None:
                return
            self.record_problem = None
            recorder = Recorder(self.library, self.sim.settings)
            with self.sim.cond:
                recorder.trace("settings", self.sim.clock(), dict(self.sim.settings))
                self.sim.recorder = self.recorder = recorder
                self.sim.event("recording", "recording started")

    def stop_recording(self):
        with self.lock:
            recorder, self.recorder = self.recorder, None
            if recorder is None:
                return
            with self.sim.cond:
                self.sim.recorder = None
                self.sim.event("recording", "recording stopped")
            recorder.stop()
            self.record_problem = recorder.problem
            self.library.expire()

    def keep_moment(self):
        with self.lock:
            if self.recorder is None:
                raise ValueError("start recording first")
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

    # -- comparing
    def compare(self, any_id):
        with self.lock:
            if self.job is not None and self.job["running"]:
                raise ValueError("a comparison is running already")
            clips = self.library.get(any_id)
            settings = {k: v for k, v in self.sim.settings.items() if k not in CAMERA_SETTINGS}
            job = self.job = {"id": clips[0]["recording"], "running": True, "progress": 0.0, "error": None,
                              "result": None, "cancel": threading.Event()}

            def work():
                try:
                    job["result"] = compare(self.library, any_id, settings, loader=self.loader,
                                            progress=lambda share: job.update(progress=round(share, 3)),
                                            cancelled=job["cancel"].is_set)
                except Cancelled:
                    job["error"] = "cancelled"
                except Exception as exc:  # shown on the page; the simulator goes on
                    job["error"] = f"{type(exc).__name__}: {exc}"
                job["running"] = False
            threading.Thread(target=work, name="sim-compare", daemon=True).start()

    def stop_comparing(self):
        with self.lock:
            if self.job is None:
                return
            if self.job["running"]:
                self.job["cancel"].set()
            else:
                self.job = None

    # -- for the page and the main program
    def state(self):
        recorder, replay, job = self.recorder, self.playing, self.job
        return {
            "recording": None if recorder is None else {
                "id": recorder.id, "seconds": round(recorder.seconds, 1), "bytes": recorder.bytes,
                "pictures": recorder.frames, "dropped": recorder.dropped},
            "record_problem": self.record_problem,
            "replay": None if replay is None else {
                "id": replay.id, "t": round(replay.t, 1), "end_s": round(replay.end_s, 1), "repeat": replay.repeat},
            "replay_problem": self.replay_problem,
            "compare": None if job is None else {k: v for k, v in job.items() if k != "cancel"},
            "recordings_revision": self.library.revision}

    def run(self, stopping):
        """Expire old clips now and every ten minutes; notice a recorder that had to stop."""
        due = 0.0
        while not stopping.is_set():
            if time.monotonic() >= due:
                self.library.expire()
                due = time.monotonic() + 600
            if self.recorder is not None and self.recorder.problem is not None:
                self.stop_recording()
            stopping.wait(1.0)

    def close(self):
        self.stop_comparing()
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
    rows = [("cat found", "found_share"), ("average confidence", "confidence"), ("cat position known", "known_share"),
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
