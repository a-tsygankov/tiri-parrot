"""Simulator recordings: storage, expiry, marks, replay and comparison. Scripted detector, no camera, no robot."""
import contextlib
import io
import json
import math
import tempfile
import threading
import time
import unittest
from pathlib import Path

from tests.test_live_sim import Rig
from tiri_parrot import sim_replay
from tiri_parrot.arstream import Frame
from tiri_parrot.live_sim import LocalServer
from tiri_parrot.parrot_camera import to_source
from tiri_parrot.sim_recordings import Interest, Library, Recorder
from tiri_parrot.sim_replay import Studio, compare, differences, rerun, runs, simulate
from tiri_parrot.synthetic import render_scene
from tiri_parrot.vision import Detection, Detector

JPEG = render_scene(64, 48, None)
DAY = 86400.0


def picture(height):
    """A picture that carries the cat's box height (JPEG comment), for PaintedDetector."""
    text = b"cat=%.4f" % (height or 0)
    return JPEG[:2] + b"\xff\xfe" + (len(text) + 2).to_bytes(2, "big") + text + JPEG[2:]


class PaintedDetector(Detector):
    absence_confidence = 0.7

    def __init__(self, blind_above=1.0):
        self.blind_above = blind_above  # misses cats that look larger than this

    def detect(self, frame):
        height = float(frame.jpeg.split(b"cat=")[1][:6])
        return [Detection("cat", 0.9, (0.4, 0.3, 0.2, height))] if 0 < height <= self.blind_above else []


def box(distance_m):
    return 32 / math.tan(math.radians(65.0 / 2)) * 0.25 / distance_m / 48


class Folder(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.wall = 1_800_000_000.0
        self.library = Library(self.folder, owner=True, now=lambda: self.wall)
        self.settings = dict(Rig().sim.settings)

    def record(self, seconds, marks=(), start=50.0, clip_seconds=10.0, skip=(), distance=lambda t: 2.0):
        """10 pictures a second. marks: (time, reason, by)."""
        recorder = Recorder(self.library, self.settings, clip_seconds=clip_seconds)
        marks = sorted(marks)
        for i in range(round(seconds * 10)):
            t = i / 10
            if any(a <= t < b for a, b in skip):
                continue
            recorder.frame(Frame(picture(box(distance(t))), start + t, i, None, 64, 48))
            while marks and marks[0][0] <= t:
                at, reason, by = marks.pop(0)
                recorder.mark(start + at, reason, by)
            recorder.flush()
        recorder.stop()
        self.assertIsNone(recorder.problem)
        return recorder.id

    def marks(self, recording):
        return [[m["reason"] for m in c["marks"]] for c in self.library.get(recording)]


class StorageTests(Folder):
    def test_clips_follow_each_other_and_hold_the_original_pictures(self):
        name = self.record(25)
        clips = self.library.get(name)
        self.assertEqual([c["start_s"] for c in clips], [0, 10, 20])
        self.assertEqual(sum(c["frames"] for c in clips), 250)
        got = [f for _, f in sim_replay.pictures(self.library, clips)]
        self.assertEqual(got[0].jpeg, picture(box(2.0)))
        self.assertAlmostEqual(got[-1].captured_at, 24.9, places=2)
        self.assertEqual(len(runs(clips)), 1)

    def test_a_pause_of_the_camera_starts_a_new_clip_and_a_new_run(self):
        clips = self.library.get(self.record(20, skip=[(4, 9)]))
        self.assertEqual([c["start_s"] for c in clips], [0, 9, 19])
        self.assertEqual([len(r) for r in runs(clips)], [1, 2])

    def test_mark_reaches_neighbours_that_hold_its_context(self):
        name = self.record(40, marks=[(12, "caught", "simulator"), (28, "kept", "hand")])
        self.assertEqual(self.marks(name), [["caught"], ["caught", "kept"], ["kept"], ["kept"]])
        self.assertEqual([c["keep"] for c in self.library.get(name)], [False, True, True, True])

    def test_late_mark_goes_to_the_clip_that_holds_the_picture(self):
        recorder = Recorder(self.library, self.settings, clip_seconds=10)
        for i in range(105):
            recorder.frame(Frame(picture(0.2), i / 10, i, None, 64, 48))
        recorder.mark(9.8, "missed", cat=True)  # recognition finished after the clip had changed
        recorder.stop()
        clips = self.library.get(recorder.id)
        self.assertEqual(sim_replay.labels_of(clips), [(9.8, True)])
        self.assertNotIn("context", clips[0]["marks"][0])

    def test_reload_and_recovery_after_a_crash(self):
        name = self.record(12)
        clip = self.folder / f"{name}-001"
        data = json.loads((clip / "clip.json").read_text("utf-8")) | {"open": True, "frames": 0, "duration_s": 0}
        (clip / "clip.json").write_text(json.dumps(data), "utf-8")
        with open(clip / "index.jsonl", "a", encoding="utf-8") as fh:
            fh.write('{"i": 20, "t": 2.0, "off')
        self.assertEqual(len(Library(self.folder).clips), 1)  # a reader leaves an open clip alone
        library = Library(self.folder, owner=True)
        self.assertEqual(library.get(name)[1]["frames"], 20)
        self.assertEqual(len(list(sim_replay.pictures(library, library.get(name)))), 120)

    def test_recordings_of_the_first_version_still_work(self):
        name = self.record(5)
        path = self.folder / f"{name}-000" / "clip.json"
        data = {k: v for k, v in json.loads(path.read_text("utf-8")).items() if k not in ("summary", "auto", "source")}
        path.write_text(json.dumps(data), "utf-8")
        library = Library(self.folder, owner=True)
        library.keep(name, True)
        (entry,) = library.listing()["recordings"]
        self.assertEqual((entry["auto"], entry["source"], entry["clips"][0]["summary"]["analysed"]), (False, "browser", 0))

    def test_old_parrot_boxes_are_moved_to_the_original_picture(self):
        self.settings |= {"parrot": True, "parrot_fov_deg": 70.0, "fov_deg": 65.0}
        seen = [0.62, 0.39, 0.14, 0.61]
        recorder = Recorder(self.library, self.settings, clip_seconds=10)
        for i in range(40):
            recorder.frame(Frame(picture(0.2), i / 10, i, None, 360, 640))
            line = {"picture_t": i / 10, "ms": 9, "found": True, "best": 0.79, "boxes": [seen], "status": "present",
                    "confidence": 0.79, "distance_m": 0.24, "closing_speed_mps": None, "tracks": 1}
            if i == 20:
                recorder.trace("settings", 2.0, self.settings | {"parrot": False})
            recorder.trace("result", i / 10, line if i != 10 else line | {"target": None})
        recorder.stop()
        self.assertIsNone(recorder.problem)
        (clip,) = self.library.get(recorder.id)
        before = (self.folder / clip["id"] / "trace.jsonl").read_bytes()
        boxes = [x["boxes"][0] for x in self.library.trace(clip) if x["kind"] == "result"]
        for got, want in zip(boxes[5], to_source(seen, 70.0, 65.0, 360, 640), strict=True):
            self.assertAlmostEqual(got, want, places=4)
        self.assertAlmostEqual(boxes[5][0] + boxes[5][2], 1.0, places=2)  # the cat at the right edge
        self.assertEqual((boxes[10], boxes[30]), (seen, seen))  # already moved by 0.13.0; Parrot camera off
        self.assertEqual((self.folder / clip["id"] / "trace.jsonl").read_bytes(), before)

    def test_ids_cannot_leave_the_folder(self):
        for bad in ("../x", "", None, "r-20260101-000000-000/..", ["x"]):
            with self.subTest(bad), self.assertRaises(ValueError):
                self.library.delete(bad)


class ExpiryTests(Folder):
    def test_plain_clips_go_first_then_marked_ones_and_kept_ones_stay(self):
        name = self.record(60, marks=[(24, "caught", "simulator"), (55, "kept", "hand")])
        self.assertEqual(self.marks(name), [[], ["caught"], ["caught"], [], ["kept"], ["kept"]])
        self.wall += 6 * DAY
        self.assertEqual(self.library.expire(), [])
        self.wall += 2 * DAY
        self.assertEqual(self.library.expire(), [f"{name}-000", f"{name}-003"])
        self.assertFalse((self.folder / f"{name}-000").exists())
        self.wall += 30 * DAY
        self.assertEqual(self.library.expire(), [f"{name}-001", f"{name}-002"])
        self.wall += 5000 * DAY
        self.assertEqual(self.library.expire(), [])
        self.library.keep(name, False)
        self.assertEqual(len(self.library.expire()), 2)

    def test_limits_apply_to_old_clips_and_survive_a_restart(self):
        self.record(5)
        self.library.set_limits({"plain_days": 1})
        self.assertEqual(Library(self.folder).limits["plain_days"], 1)
        self.wall += 1.5 * DAY
        self.assertEqual(len(self.library.expire()), 1)
        for bad in ({"plain_days": 0}, {"max_gb": True}, {"max_gb": float("nan")}, {"x": 1}, []):
            with self.subTest(bad), self.assertRaises(ValueError):
                self.library.set_limits(bad)

    def test_size_limit_removes_unmarked_before_older_marked(self):
        old = self.record(10, marks=[(5, "caught", "simulator")])
        self.wall += 60
        plain = self.record(10)
        self.wall += 60
        newest = self.record(10)
        size = self.library.used_bytes() / 3
        self.library.limits["max_gb"] = 2.5 * size / 1e9
        self.assertEqual(self.library.expire(), [f"{plain}-000"])
        self.library.limits["max_gb"] = 1.5 * size / 1e9
        self.assertEqual(self.library.expire(), [f"{newest}-000"])
        self.library.keep(old, True)
        self.library.limits["max_gb"] = 0.5 * size / 1e9
        self.assertEqual(self.library.expire(), [])
        with self.assertRaisesRegex(ValueError, "kept by hand"):
            Recorder(self.library, self.settings)

    def test_clip_in_use_or_kept_from_the_command_line_is_not_expired(self):
        a, _ = self.record(5), setattr(self, "wall", self.wall + 5)
        b = self.record(5)
        Library(self.folder).keep(a, True)  # another process; the owner's list is out of date
        self.wall += 100 * DAY
        with sim_replay.Hold(self.library, self.library.get(b)):
            self.assertEqual(self.library.expire(), [])
            with self.assertRaises(ValueError):
                self.library.delete(b)
        self.assertEqual(self.library.expire(), [f"{b}-000"])
        self.library.delete(a)
        self.assertEqual(self.library.listing()["recordings"], [])

    def test_foreign_files_are_never_deleted(self):
        name = self.record(5)
        (self.folder / f"{name}-000" / "notes.txt").write_text("mine", "utf-8")
        self.wall += 8 * DAY
        self.library.expire()
        self.assertEqual([p.read_text("utf-8") for p in self.folder.rglob("notes.txt")], ["mine"])


    def test_a_recording_that_started_by_itself_goes_the_next_day_marked_or_not(self):
        recorder = Recorder(self.library, self.settings, clip_seconds=10, auto=True, source="phone")
        for i in range(250):
            recorder.frame(Frame(picture(0.2), i / 10, i, None, 64, 48))
            recorder.flush()
            if i == 5:
                recorder.mark(0.5, "caught", "simulator")
        recorder.stop()
        self.library.keep(f"{recorder.id}-001", True)
        self.wall += 0.9 * DAY
        self.assertEqual(self.library.expire(), [])
        self.wall += 0.2 * DAY
        self.assertEqual(self.library.expire(), [f"{recorder.id}-000", f"{recorder.id}-002"])
        (entry,) = self.library.listing()["recordings"]
        self.assertEqual((entry["auto"], entry["source"], entry["clips"][0]["expires_at"]), (True, "phone", None))


class InterestTests(unittest.TestCase):
    @staticmethod
    def result(**more):
        return {"found": True, "status": "present", "closing_speed_mps": 0.0, "tracks": 1} | more

    def feed(self, lines):
        interest = Interest()
        return [r for i, (kind, data) in enumerate(lines) for r in interest.feed(kind, i * 0.2, data)]

    def test_reasons(self):
        fast, two = self.result(closing_speed_mps=1.5), self.result(tracks=2)
        for lines, reasons in (
                ([("result", self.result())] * 50, []),
                ([("result", fast)] * 2, []), ([("result", fast)] * 9, ["fast-cat"]),
                ([("result", two)] * 9, ["two-cats"]),
                ([("result", self.result(found=i % 2 == 0)) for i in range(5)], ["unsure"]),
                ([("decision", {"state": "caught", "stop_cause": "catch-envelope"})], ["caught"]),
                ([("decision", {"state": "fault", "stop_cause": "unknown-cat"})], ["lost-cat"]),
                ([("decision", {"state": "retreat", "stop_cause": None})], []),
                ([("error", {"text": "x"})], ["recognition-failed"])):
            with self.subTest(reasons):
                self.assertEqual(self.feed(lines), reasons)


class CompareTests(Folder):
    @staticmethod
    def walk(t):
        """Comes from 2.4 m to 1.2 m in 12 s, then waits."""
        return max(1.2, 2.4 - t / 10)

    def frames(self, seconds):
        return [Frame(picture(box(self.walk(i / 10))), i / 10, i, None, 64, 48) for i in range(seconds * 10)]

    def test_same_input_gives_the_same_trace(self):
        a, b = (simulate(self.frames(15), self.settings, PaintedDetector(), detect_s=0.15, seed=3) for _ in "ab")
        self.assertEqual(a, b)
        self.assertIn("retreat", [x.get("state") for x in a])

    def test_slow_recognition_skips_pictures(self):
        fast = simulate(self.frames(10), self.settings, PaintedDetector(), detect_s=0.05)
        slow = simulate(self.frames(10), self.settings, PaintedDetector(), detect_s=0.45)
        count = lambda trace: sum(x["kind"] == "result" for x in trace)
        self.assertEqual(count(fast), 100)
        self.assertAlmostEqual(count(slow), 10 / 0.45 + 1, delta=1)
        late = [x["t"] - x["picture_t"] for x in slow if x["kind"] == "result"]
        self.assertGreaterEqual(min(late), 0.449)

    def test_comparison_finds_where_a_worse_model_fails(self):
        name = self.record(16, distance=self.walk, marks=[(14, "kept", "hand")])
        self.library.mark(f"{name}-001", {"t": 14.0, "reason": "good", "by": "hand", "cat": True})
        models = {"rtdetr": PaintedDetector(), "yolox-nano": PaintedDetector(blind_above=box(1.5))}
        report = compare(self.library, name, {"detector": "yolox-nano"}, base={"detector": "rtdetr"},
                         detect_ms=50, loader=models.get)
        first, second = report["columns"]["first"], report["columns"]["second"]
        self.assertEqual(report["changed"], {"detector": ["rtdetr", "yolox-nano"]})
        self.assertEqual(first["found_share"], 1.0)
        self.assertAlmostEqual(second["found_share"], 9 / 16, delta=0.03)
        self.assertEqual((first["labels_right"], second["labels_right"], second["labels"]), (1, 0, 1))
        self.assertEqual(second["lost"], 1)
        (gap,) = report["differences"]
        self.assertEqual(gap["found_by"], "first")
        self.assertAlmostEqual(gap["t"], 9, delta=0.3)
        self.assertEqual(self.library.busy.total(), 0)
        json.dumps(report)

    def test_reruns_are_stored_next_to_the_live_results(self):
        name = self.record(16, distance=self.walk)
        sharp, dull = PaintedDetector(), PaintedDetector(blind_above=box(1.5))
        load = {"rtdetr": sharp, "yolox-nano": dull}.get
        shares = []
        every = rerun(self.library, name, "rtdetr", detect_ms=300, loader=load, progress=shares.append)
        live = rerun(self.library, name, "yolox-nano", every=False, detect_ms=300, loader=load)
        self.assertEqual(shares, sorted(shares))
        library = Library(self.folder)  # as after a restart
        clips = library.get(name)
        found = {r["id"]: r for r in library.runs(clips)}
        self.assertEqual(list(found), ["live", every, live])
        self.assertEqual((found[every]["summary"]["analysed"], found[every]["summary"]["found"]), (160, 160))
        self.assertAlmostEqual(found[live]["summary"]["analysed"], 16 / 0.3, delta=3)
        self.assertLess(found[live]["summary"]["found"], found[live]["summary"]["analysed"] * 0.7)
        self.assertTrue(found[every]["summary"]["played"])
        for clip in clips:  # every result lies in the clip that holds its picture
            own = [x["picture_t"] for x in library.trace(clip, every) if x["kind"] == "result"]
            self.assertEqual(len(own), clip["frames"])
            self.assertGreaterEqual(min(own), clip["start_s"])
        best = clips[1]["runs"][every]["summary"]["best"]
        self.assertEqual(library.picture(clips[1]["id"], best["i"]), picture(box(1.2)))
        self.assertEqual(rerun(self.library, name, "rtdetr", detect_ms=300, loader=load), every)  # replaces the first
        self.assertEqual(len(self.library.runs(self.library.get(name))), 3)
        self.library.delete_run(name, every)
        self.assertEqual(len(list(self.folder.glob("*/run-*"))), 2)
        self.assertEqual(self.library.busy.total(), 0)
        self.library.delete(name)
        self.assertEqual(list(self.folder.glob("*r-*")), [])

    def test_a_rerun_follows_settings_changed_while_recording(self):
        recorder = Recorder(self.library, self.settings, clip_seconds=5)
        for i in range(100):
            recorder.frame(Frame(picture(box(2.0)), i / 10, i, None, 64, 48))
            if i == 30:
                recorder.trace("settings", 3.0, self.settings | {"cat_height_m": 0.5})
        recorder.stop()
        run = rerun(self.library, recorder.id, "rtdetr", detect_ms=50, loader=lambda n: PaintedDetector())
        lines = [x for c in self.library.get(recorder.id) for x in self.library.trace(c, run) if x["kind"] == "result"]
        far = [round(x["distance_m"] - x["offset_m"], 1) for x in lines]
        self.assertEqual((far[20], far[60], far[90]), (2.0, 4.0, 4.0))

    def test_every_part_knows_what_the_robot_was_doing(self):
        recorder = Recorder(self.library, self.settings, clip_seconds=5)
        recorder.trace("decision", 0.0, {"state": "observe", "stop_cause": None, "reason": "watching"})
        for i in range(100):
            recorder.frame(Frame(picture(0.2), i / 10, i, None, 64, 48))
            if i == 20:
                recorder.trace("decision", 2.0, {"state": "retreat", "stop_cause": None, "reason": "burst"})
        recorder.flush()
        self.library.delete(f"{recorder.id}-000")
        recorder.keep_all()  # with nothing finished left to keep
        recorder.stop()
        self.assertIsNone(recorder.problem)
        (clip,) = self.library.get(recorder.id)
        self.assertEqual([x["state"] for x in self.library.trace(clip)], ["retreat"])
        self.assertEqual((clip["keep"], clip["summary"]["played"], clip["summary"]["runs"]), (True, True, 0))

    def test_a_cancelled_rerun_leaves_nothing(self):
        name = self.record(3)
        with self.assertRaises(sim_replay.Cancelled):
            rerun(self.library, name, "rtdetr", detect_ms=50, loader=lambda n: PaintedDetector(), cancelled=lambda: True)
        self.assertEqual(list(self.folder.glob("*/run-*")), [])

    def test_unchanged_settings_run_once(self):
        name, loads = self.record(3), []
        report = compare(self.library, name, {}, detect_ms=50, loader=lambda n: loads.append(n) or PaintedDetector())
        self.assertTrue(report["same"])
        self.assertEqual(len(loads), 1)
        self.assertEqual(report["columns"]["first"], report["columns"]["second"])

    def test_differences_ignore_flicker(self):
        trace = lambda found: [{"kind": "result", "picture_t": i / 10, "found": found(i)} for i in range(50)]
        self.assertEqual(differences(trace(lambda i: True), trace(lambda i: i != 7)), [])
        self.assertEqual(differences(trace(lambda i: i < 30), trace(lambda i: i < 20)),
                         [{"t": 2.0, "seconds": 1.0, "found_by": "first"}])

    def test_command_line(self):
        name = self.record(5, marks=[(1, "kept", "hand")])
        sim_replay.main(["--folder", str(self.folder), "unkeep", name])
        self.assertFalse(Library(self.folder).get(name)[0]["keep"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            sim_replay.main(["--folder", str(self.folder), "list"])
        self.assertIn(f"{name}-000", out.getvalue())
        for bad in (["compare", "nothing"], ["compare", name, "--set", "speed=3"], ["compare", name, "--set", "x"]):
            with self.subTest(bad), self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                sim_replay.main(["--folder", str(self.folder), *bad])


class StudioTests(unittest.TestCase):
    """The running simulator, on a real clock."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.rig = Rig(data_dir=temporary.name)
        self.sim = self.rig.sim
        self.sim.clock = time.monotonic
        self.sim.loader = lambda name: PaintedDetector()
        self.studio = Studio(self.sim, loader=lambda name: PaintedDetector())
        self.addCleanup(self.studio.close)
        stopping = threading.Event()
        self.addCleanup(stopping.set)
        threading.Thread(target=self.sim.run, args=(stopping,), daemon=True).start()

    def shoot(self, seconds, distance=2.0):
        for _ in range(round(seconds * 20)):
            self.sim.submit(picture(box(distance)), "browser")
            time.sleep(0.05)

    def wait(self, condition, seconds=10):
        end = time.monotonic() + seconds
        while not condition():
            self.assertLess(time.monotonic(), end, "timed out")
            time.sleep(0.02)

    def test_nothing_is_stored_unless_recording(self):
        self.shoot(0.3)
        self.assertFalse(self.studio.library.folder.exists())

    def test_record_replay_mark_and_compare(self):
        self.sim.configure({"fov_deg": 80.0})
        self.studio.record()
        self.shoot(1.0)
        self.studio.keep_moment()
        with self.assertRaises(ValueError):
            self.studio.replay(self.studio.recorder.id)
        name = self.studio.recorder.id
        self.studio.stop_recording()
        clip = self.studio.library.get(name)[0]
        self.assertTrue(clip["keep"])
        self.assertEqual(clip["settings"]["fov_deg"], 80.0)
        kinds = [x["kind"] for x in self.studio.library.trace(clip)]
        self.assertGreater(kinds.count("result"), 5)

        self.sim.configure({"fov_deg": 50.0})
        self.studio.replay(name, repeat=True)
        self.assertEqual(self.sim.settings["fov_deg"], 80.0)
        self.assertFalse(self.sim.submit(picture(0.1), "browser"))  # the live camera waits
        with self.assertRaises(ValueError):
            self.studio.record()
        before = self.sim.sequence
        self.wait(lambda: self.sim.sequence > before + 3 and self.studio.playing.sent)
        self.assertEqual(self.sim.state()["cat_status"], "present")
        self.studio.verdict("good", self.sim.sequence)
        self.assertEqual(self.studio.library.get(name)[0]["marks"][-1]["reason"], "good")
        self.studio.stop_replay()
        self.assertEqual(self.sim.settings["fov_deg"], 50.0)
        self.assertTrue(self.sim.submit(picture(0.1), "browser"))

        self.sim.configure({"max_age_s": 0.5})
        self.studio.rerun(name, "yolox-nano", every=True, current=True)
        self.wait(lambda: not self.studio.job["running"])
        self.assertIsNone(self.studio.job["error"])
        detail = self.studio.detail(name)
        live, again = detail["runs"]
        self.assertEqual((live["id"], again["id"], again["model"]), ("live", self.studio.job["run"], "yolox-nano"))
        self.assertEqual(again["changed"], {"max_age_s": [1.0, 0.5]})  # the camera's own values stay as recorded
        self.assertEqual(again["summary"]["found"], len(detail["clips"][0]["times"]))
        self.assertEqual(again["scene"]["room_m"], 2.0)
        self.assertIn("offset_m", next(x for x in live["lines"] if x["kind"] == "result"))
        self.assertEqual({x["kind"] for x in again["lines"]}, {"result", "decision", "log"})
        json.dumps([self.sim.state() | self.studio.state(), detail])

    def test_iphone_is_recorded_by_itself_for_a_day(self):
        stopping = threading.Event()
        self.addCleanup(stopping.set)
        threading.Thread(target=self.studio.run, args=(stopping,), daemon=True).start()

        def phone(seconds):
            for _ in range(round(seconds * 20)):
                self.sim.submit(picture(box(2.0)), "phone")
                time.sleep(0.05)
        self.shoot(0.4)
        phone(0.4)
        self.assertIsNone(self.studio.recorder)  # another camera is in use
        self.sim.configure({"source": "phone"})
        phone(0.8)
        recorder = self.studio.recorder
        self.assertTrue(recorder.auto and self.studio.state()["recording"]["auto"])
        self.sim.phone_stopped()
        self.wait(lambda: self.studio.recorder is None and recorder.id in str(self.studio.library.clips))
        clip = self.studio.library.get(recorder.id)[0]
        self.assertEqual((clip["auto"], clip["source"]), (True, "phone"))
        self.assertAlmostEqual(self.studio.library.expires_at(clip) - clip["created"], DAY)

        phone(0.5)  # the owner says no: not again until the camera starts anew
        self.studio.stop_recording(by_owner=True)
        phone(0.5)
        self.assertIsNone(self.studio.recorder)
        time.sleep(5.2)  # the connection was lost for a while: still the same start
        phone(0.5)
        self.assertIsNone(self.studio.recorder)
        self.sim.phone_stopped()
        phone(0.5)
        self.studio.keep_moment(everything=True)
        name = self.studio.recorder.id
        phone(0.3)  # it may have started only just now, without a picture yet
        self.sim.phone_stopped()
        self.wait(lambda: self.studio.recorder is None and name in str(self.studio.library.clips))  # written a moment later
        self.assertTrue(self.studio.library.get(name)[0]["keep"])

        self.studio.library.set_limits({"auto_record": False})
        phone(0.5)
        self.assertIsNone(self.studio.recorder)

    def test_replay_ends_by_itself_and_keeps_a_change_made_meanwhile(self):
        self.studio.record()
        self.shoot(0.5)
        name = self.studio.recorder.id
        self.studio.stop_recording()
        self.sim.configure({"cat_height_m": 0.4, "fov_deg": 50.0})
        self.studio.replay(name)
        self.sim.configure({"cat_height_m": 0.3})
        self.wait(lambda: self.studio.playing is None)
        self.assertEqual((self.sim.settings["cat_height_m"], self.sim.settings["fov_deg"]), (0.3, 50.0))
        self.assertIsNone(self.studio.replay_problem)

    def test_http_commands(self):
        import http.client
        server = LocalServer(0, self.sim, studio=self.studio)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def fetch(path, body=None, method="GET"):
            conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
            self.addCleanup(conn.close)
            conn.request(method, path, body if isinstance(body, (bytes, type(None))) else json.dumps(body))
            reply = conn.getresponse()
            return reply.status, reply.read()

        def ask(path, body=None, method="POST"):
            status, reply = fetch(path, body, method)
            return status, json.loads(reply)
        self.assertEqual(ask("/api/keep-moment", {})[0], 400)
        self.assertEqual(ask("/api/record", {"on": True})[0], 200)
        reply = ask("/api/frame", picture(0.2))[1]
        self.assertEqual((reply["recording"], reply["long_side"]), (True, 1280))
        self.shoot(0.3)
        self.assertEqual(ask("/api/record", {"on": False})[0], 200)
        (recording,) = ask("/api/recordings", method="GET")[1]["recordings"]
        self.assertEqual(ask("/api/recordings/keep", {"id": recording["id"], "keep": True})[0], 200)
        self.assertEqual(ask("/api/recordings/limits", {"plain_days": 3})[0], 200)
        self.assertEqual(ask("/api/replay", {"id": recording["id"], "from": 0.1})[0], 200)
        self.assertEqual(ask("/api/replay", {})[0], 200)
        for path, body in (("/api/replay", {"id": "x"}), ("/api/replay", {"id": recording["id"], "from": "a"}),
                           ("/api/rerun", {"id": "../x", "model": "rtdetr"}),
                           ("/api/rerun", {"id": recording["id"], "model": "x"}),
                           ("/api/recordings/delete-run", {"id": recording["id"], "run": "../x"}),
                           ("/api/recordings/limits", {"auto_record": 1}), ("/api/recordings/delete", {"id": 5}),
                           ("/api/recordings/limits", {"max_gb": -1})):
            with self.subTest(path=path, body=body):
                self.assertEqual(ask(path, body)[0], 400)
        clip = recording["clips"][0]
        path = f"/api/recordings/picture.jpg?clip={clip['id']}&i="
        # which picture is the best one depends on whether the first was analysed before the next arrived
        self.assertIn(fetch(path + str(clip["summary"]["best"]["i"])), [(200, picture(0.2)), (200, picture(box(2.0)))])
        self.assertEqual(fetch(path + "9999")[0], 404)
        self.assertEqual(fetch("/api/recordings/picture.jpg?clip=../x&i=0")[0], 404)
        self.assertEqual(ask(f"/api/recordings/detail?id={recording['id']}", method="GET")[1]["size"], [64, 48])
        self.assertEqual(ask("/api/recordings/detail?id=x", method="GET")[0], 404)
        self.assertEqual(ask("/api/recordings/delete", {"id": recording["id"]})[0], 200)
        self.assertEqual(ask("/api/recordings", method="GET")[1]["recordings"], [])


if __name__ == "__main__":
    unittest.main()
