"""Reasons for missed cats. The parts that change pictures need OpenCV and are skipped without it."""
import tempfile
import time
import unittest
from pathlib import Path

from tests.test_live_sim import Rig
from tiri_parrot import sim_why
from tiri_parrot.arstream import Frame
from tiri_parrot.parrot_camera import to_source
from tiri_parrot.sim_recordings import Library, Recorder
from tiri_parrot.sim_replay import Cancelled, Studio
from tiri_parrot.vision import Detection, Detector

try:
    import cv2
    import numpy
except ImportError:  # optional dependency
    cv2 = None

CAT = (0.4, 0.4, 0.2, 0.2)


def tries(**confidence):
    return {k: {"confidence": v, "box": None} for k, v in confidence.items()}


class CauseTests(unittest.TestCase):
    def test_reasons_in_their_order(self):
        dog = [{"label": "dog", "confidence": 0.6, "box": CAT, "instead": True}]
        for want, args in (
            (None, (0.4, {}, dog, CAT, 0.01)),
            ("parrot", (0.1, tries(parrot=0.7, brighter=0.9), dog, CAT, 0.1)),
            ("dark", (0.1, tries(sharper=0.9), dog, CAT, 0.1)),
            ("small", (0.1, tries(sharper=0.9), dog, (0.4, 0.4, 0.05, 0.05), 0.5)),
            ("edge", (0.1, tries(sharper=0.9), dog, (0.8, 0.4, 0.2, 0.2), 0.5)),
            ("sharper", (0.1, tries(sharper=0.9, closer=0.8), dog, CAT, 0.5)),
            ("confused", (0.35, tries(sharper=0.45, turned=0.55), dog, CAT, 0.5)),  # too little gained
            ("close-call", (0.35, tries(sharper=0.45), [], CAT, 0.5)),
            ("unclear", (0.1, {}, [dog[0] | {"instead": False}], None, 0.5)),
        ):
            with self.subTest(want):
                self.assertEqual(sim_why.cause(*args), want)

    def test_missed_between_two_finds(self):
        def results(*found):
            return [{"picture_t": i * 0.25, "found": f, "boxes": [[i / 10, 0, 0.1, 0.1, 0.9]] if f else []} for i, f in enumerate(found)]
        self.assertEqual(sim_why.between(results(1, 0, 0, 1), 2), [0.3, 0, 0.1, 0.1])
        self.assertIsNone(sim_why.between(results(1, 0, 0, 0, 0, 0, 1), 1))  # away for longer
        self.assertIsNone(sim_why.between(results(1, 0, 0), 1))

    def test_adding_up_the_parts(self):
        row = {"picture_t": 1.0, "cause": "dark", "proof": "best", "confidence": 0.1, "instead": None}
        why = {"not_found": 5, "looked": 4, "missed": 2, "rows": [row, row | {"cause": "confused", "instead": "dog"}]}
        total = sim_why.add_up([(0.0, why), (30.0, why | {"rows": [row]})])
        self.assertEqual((total["not_found"], total["missed"], total["explained"]), (10, 4, 3))
        self.assertEqual(total["causes"], [{"cause": "dark", "count": 2, "times": [1.0, 31.0], "instead": []},
                                           {"cause": "confused", "count": 1, "times": [1.0], "instead": ["dog"]}])
        self.assertIsNone(sim_why.add_up([]))
        self.assertEqual(sim_why.spread(list(range(10)), 5), [0, 2, 4, 6, 8])


class BrightBlob(Detector):
    """Finds the brightest patch as a cat, the surer the brighter: 0.3 at a third of white."""
    absence_confidence = 0.7

    def candidates(self, image):
        grey = image.max(axis=2)
        height, width = grey.shape
        x, y, w, h = cv2.boundingRect((grey > max(30, int(grey.max()) * 0.8)).astype(numpy.uint8))
        if not w or w * h > 0.5 * width * height:
            return []
        box = (x / width, y / height, w / width, h / height)
        return [Detection("cat", float(grey.max()) / 255 * 0.9, box), Detection("dog", 0.3, box)]


@unittest.skipIf(cv2 is None, "OpenCV not installed (pip install -r requirements-vision.txt)")
class PictureTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.library = Library(self.folder, owner=True)
        self.settings = dict(Rig().sim.settings)

    def scene(self, level, width=360, height=640):
        image = numpy.zeros((height, width, 3), numpy.uint8)
        image[int(height * 0.4):int(height * 0.6), int(width * 0.4):int(width * 0.6)] = level
        return cv2.imencode(".jpg", image)[1].tobytes()

    def record(self, found, level=lambda i: 80, seconds=2.0):
        recorder = Recorder(self.library, self.settings, clip_seconds=1.0)
        for i in range(round(seconds * 10)):
            recorder.frame(Frame(self.scene(level(i)), i / 10, i, None, 360, 640))
            recorder.trace("result", i / 10, {
                "picture_t": i / 10, "ms": 9, "found": found(i), "best": 0.8 if found(i) else 0.0, "target": None,
                "boxes": [[*CAT, 0.8]] if found(i) else [], "status": "present" if found(i) else "unknown",
                "confidence": 0.8, "distance_m": 1.0, "closing_speed_mps": None, "tracks": 1})
        recorder.stop()
        self.assertIsNone(recorder.problem)
        return recorder.id

    def test_changed_pictures_lead_back_to_the_same_place(self):
        image = numpy.zeros((640, 360, 3), numpy.uint8)
        image[256:320, 90:162] = 200  # 0.25, 0.4, 0.2, 0.1
        for cat in (None, (0.25, 0.4, 0.2, 0.1)):
            for name, picture, place in sim_why.versions(image, cat):
                found = [d for d in BrightBlob().candidates(picture)]
                if found and not (name == "closer" and cat is None):  # a cut-out may hold half of it
                    with self.subTest(name=name, cat=cat):
                        self.assertTrue(sim_why.same_place(place(found[0].bbox), (0.25, 0.4, 0.2, 0.1)))
        turned, place = sim_why._turned(image, 90)
        self.assertEqual(turned.shape[:2], (360, 640))
        for got, want in zip(place(BrightBlob().candidates(turned)[0].bbox), (0.25, 0.4, 0.2, 0.1)):
            self.assertAlmostEqual(got, want, delta=0.01)

    def test_parrot_place_and_back(self):
        settings = self.settings | {"parrot": True}
        box = (0.3, 0.4, 0.3, 0.2)
        there = sim_why._on_parrot(box, settings, numpy.zeros((640, 360, 3)))
        for got, want in zip(to_source(there, settings["parrot_fov_deg"], settings["fov_deg"], 360, 640), box):
            self.assertAlmostEqual(got, want)

    def test_one_picture_for_every_model(self):
        name = self.record(lambda i: i != 5)

        def load(model):
            if model == "gone":
                raise ValueError("not installed")
            return BrightBlob()
        why = sim_why.explain_picture(self.library, f"{name}-000", 5, "live", load, ("one", "gone"))
        one, gone = why["models"]
        self.assertEqual(gone, {"model": "gone", "problem": "not installed"})
        self.assertEqual((why["cat"]["by"], why["parrot"]), ("nearby", False))
        self.assertAlmostEqual(one["confidence"], 0.28, delta=0.03)
        self.assertGreater({t["name"]: t["confidence"] for t in one["tries"]}["brighter"], 0.6)
        self.assertEqual(one["cause"], "brighter")
        self.assertEqual([(o["label"], o["instead"]) for o in one["others"]], [("dog", True)])
        with self.assertRaises(ValueError):
            sim_why.explain_picture(self.library, f"{name}-000", 99, "live", load, ("one",))
        with self.assertRaises(ValueError):
            sim_why.explain_picture(self.library, f"{name}-000", 5, "yolox-nano-00000000", load, ("one",))

    def test_parrot_camera_is_blamed_when_the_original_works(self):
        class PortraitOnly(BrightBlob):
            def candidates(self, image):  # nothing on the Parrot camera's 640x480
                return super().candidates(image) if image.shape == (640, 360, 3) else []
        self.settings |= {"parrot": True}
        name = self.record(lambda i: i != 5, level=lambda i: 200)
        why = sim_why.explain_picture(self.library, f"{name}-000", 5, "live", lambda n: PortraitOnly(), ("one",))
        self.assertTrue(why["parrot"])
        self.assertEqual(why["models"][0]["cause"], "parrot")
        self.assertTrue(sim_why.same_place(why["cat"]["box"], CAT))

    def test_a_whole_run_is_added_up_stored_and_deleted_with_it(self):
        name = self.record(lambda i: i not in (4, 5, 13), level=lambda i: 80 if i != 13 else 10)
        rig = Rig()
        studio = Studio(rig.sim, library=self.library, loader=lambda n: BrightBlob())
        before = studio.detail(name)["runs"][0]
        self.assertEqual((before["why"], before["min_confidence"]), (None, 0.6))
        studio.why_all(name, "live")
        with self.assertRaises(ValueError):
            studio.why_all(name, "live-no")
        for _ in range(200):
            if not studio.job["running"]:
                break
            time.sleep(0.05)
        self.assertEqual((studio.job["error"], studio.job["run"], studio.job["why"]), (None, "live", True))
        why = studio.detail(name)["runs"][0]["why"]
        self.assertEqual((why["not_found"], why["missed"], why["explained"]), (3, 3, 3))
        self.assertEqual([(c["cause"], c["count"], c["times"]) for c in why["causes"]], [("brighter", 2, [0.4, 0.5]), ("dark", 1, [1.3])])
        with self.assertRaises(Cancelled):
            sim_why.summarize_run(self.library, name, "live", lambda n: BrightBlob(), cancelled=lambda: True)
        self.library.delete(name)
        self.assertEqual([p.name for p in self.folder.glob("r-*")], [])


class RequestTests(unittest.TestCase):
    def test_bad_requests_are_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            studio = Studio(Rig().sim, library=Library(Path(folder), owner=True))
            for bad in (("r-20260101-000000-000", "1", "live"), ("r-20260101-000000-000", True, "live"), ("../x", 0, "live"), (None, 0, None)):
                with self.subTest(bad), self.assertRaises(ValueError):
                    studio.why(*bad)
            with self.assertRaises(ValueError):
                studio.why_all("r-20260101-000000", "live")
