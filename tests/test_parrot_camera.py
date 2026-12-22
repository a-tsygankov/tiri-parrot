"""Imitated robot camera. Picture tests need OpenCV; the Wi-Fi part does not."""
import importlib.util
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from tests.test_live_sim import Rig
from tiri_parrot.live_sim import BadRequest
from tiri_parrot.parrot_camera import LIMITS, PRESETS, Degrader, Link, Look, to_source

HAS_CV = importlib.util.find_spec("cv2") is not None
PERFECT = Look(fov_deg=65.0, blur_px=0.0, poor_light=0.0, jpeg_quality=95.0, delay_ms=0.0, loss=0.0)


def drive(link, look, seconds, camera_fps=30):
    arrived = []
    for i in range(round(seconds * camera_fps)):
        now = i / camera_fps
        link.send(i, now, look)
        arrived += link.receive(now)
    return arrived


class LinkTests(unittest.TestCase):
    def test_frame_rate_is_capped(self):
        self.assertAlmostEqual(len(drive(Link(), PERFECT, 20)) / 20, 15, delta=1)

    def test_loss_matches_the_setting_and_comes_in_bursts(self):
        look = replace(PERFECT, loss=0.2)
        got = [item for _, item in drive(Link(1), look, 400, camera_fps=15)]
        self.assertAlmostEqual(1 - len(got) / 6000, 0.2, delta=0.04)
        gaps = [b - a - 1 for a, b in zip(got, got[1:]) if b - a > 1]
        self.assertGreater(sum(gaps) / len(gaps), 2)

    def test_delay_holds_pictures_back(self):
        link = Link()
        link.send("a", 10.0, replace(PERFECT, delay_ms=200))
        self.assertEqual(link.receive(10.1), [])
        self.assertAlmostEqual(link.next_arrival(), 10.2)
        self.assertEqual([item for _, item in link.receive(10.3)], ["a"])

    def test_presets_are_within_limits(self):
        for name, look in PRESETS.items():
            for field, (low, high) in LIMITS.items():
                with self.subTest(preset=name, field=field):
                    self.assertTrue(low <= getattr(look, field) <= high)


@unittest.skipUnless(HAS_CV, "needs requirements-vision.txt")
class PictureTests(unittest.TestCase):
    def setUp(self):
        import cv2
        import numpy as np
        self.cv2, self.np = cv2, np
        self.scene = np.full((720, 1280, 3), 128, np.uint8)
        self.scene[260:460, 590:690] = 255  # 100 x 200, centred
        self.jpeg = cv2.imencode(".jpg", self.scene)[1].tobytes()

    def look(self, look, moving=False, fov=65.0):
        parrot, clean = Degrader(1)(self.jpeg, look, fov, moving)
        read = lambda data: self.cv2.imdecode(self.np.frombuffer(data, self.np.uint8), self.cv2.IMREAD_COLOR)
        return read(parrot), read(clean)

    def box_height(self, image):
        return int((image[:, image.shape[1] // 2].min(axis=1) > 200).sum())

    def test_sizes(self):
        parrot, clean = self.look(PRESETS["lamp light"])
        self.assertEqual((parrot.shape, clean.shape), ((480, 640, 3), (360, 640, 3)))

    def test_object_size_follows_the_field_of_view(self):
        self.assertAlmostEqual(self.box_height(self.look(PERFECT)[0]), 100, delta=3)  # same view, half the pixels
        self.assertAlmostEqual(self.box_height(self.look(replace(PERFECT, fov_deg=100.0))[0]), 53, delta=3)
        self.assertAlmostEqual(self.box_height(self.look(replace(PERFECT, fov_deg=40.0))[0]), 175, delta=4)

    def test_a_wider_lens_than_the_source_leaves_black_borders(self):
        parrot = self.look(replace(PERFECT, fov_deg=100.0))[0]
        self.assertLess(parrot[:, :60].max(), 10)

    def test_blur_light_and_compression_each_make_it_worse(self):
        def error(look, moving=False):
            clean = self.look(PERFECT)[0].astype(int)
            return float(abs(self.look(look, moving)[0].astype(int) - clean).mean())
        self.assertGreater(error(replace(PERFECT, blur_px=6.0)), error(PERFECT))
        self.assertGreater(error(replace(PERFECT, blur_px=6.0), moving=True), error(replace(PERFECT, blur_px=6.0)))
        self.assertGreater(error(replace(PERFECT, poor_light=0.8)), error(replace(PERFECT, poor_light=0.2)))
        small = Degrader(1)(self.jpeg, replace(PERFECT, poor_light=0.5, jpeg_quality=20.0), 65.0)[0]
        large = Degrader(1)(self.jpeg, replace(PERFECT, poor_light=0.5, jpeg_quality=80.0), 65.0)[0]
        self.assertLess(len(small), len(large) / 2)

    def test_unreadable_picture(self):
        self.assertIsNone(Degrader()(b"no", PERFECT, 65.0))


@unittest.skipUnless(HAS_CV, "needs requirements-vision.txt")
class SimulatorTests(unittest.TestCase):
    def rig(self, folder="unused", **settings):
        look = {f"parrot_{k}": getattr(PERFECT, k) for k in LIMITS}
        return Rig(folder, parrot=True, **(look | settings))

    def test_play_uses_the_robot_picture_and_both_are_scored(self):
        rig = self.rig()
        rig.run(4, 2.0, 2.0)
        state = rig.sim.state()
        self.assertEqual((state["frame"]["width"], state["frame"]["height"]), (640, 480))
        score = state["comparison"]
        self.assertGreaterEqual(score["pictures"], 3)
        self.assertEqual(score["clean_found"], score["pictures"])
        self.assertEqual(score["parrot_found"], score["pictures"])
        self.assertIsNotNone(rig.sim.clean_frame(score["seq"]))
        self.assertAlmostEqual(state["camera_distance_m"], 2.0, places=1)

    def test_changing_the_camera_restarts_the_score(self):
        rig = self.rig()
        rig.run(2, 2.0, 2.0)
        rig.sim.configure({"parrot_blur_px": 3})
        self.assertEqual(rig.sim.state()["comparison"]["pictures"], 0)

    def test_switching_off_goes_back_to_the_camera_picture(self):
        rig = self.rig()
        rig.run(1, 2.0, 2.0)
        rig.sim.configure({"parrot": False})
        rig.run(1, 2.0, 2.0)
        self.assertEqual(rig.sim.state()["frame"]["width"], 64)

    def test_total_loss_stops_play(self):
        rig = self.rig()
        rig.run(1, 2.4, 2.4)
        rig.sim.start()
        self.assertNotEqual(rig.run(1, 2.4, 2.4)[-1], "fault")
        rig.sim.link.send = lambda *args: False
        rig.run(1.3, 2.4, 2.4)
        self.assertEqual(rig.sim.decision.stop_cause, "stale-observation")

    def test_marks_keep_the_clean_picture_too(self):
        with tempfile.TemporaryDirectory() as folder:
            rig = self.rig(folder)
            rig.run(1, 2.0, 2.0)
            name = rig.sim.mark("missed", rig.sim.sequence)
            self.assertTrue((Path(folder) / "marks" / f"{name}-clean.jpg").is_file())

    def test_boxes_find_their_place_on_the_original_picture(self):
        import cv2
        import numpy
        for width, height in ((1280, 720), (720, 1280)):
            for fov in (50.0, 70.0):
                with self.subTest(width=width, fov=fov):
                    source = numpy.zeros((height, width, 3), numpy.uint8)
                    x, y, w, h = width // 2 - 60, height // 2 + 20, 100, 60
                    source[y:y + h, x:x + w] = 255
                    jpeg = cv2.imencode(".jpg", source)[1].tobytes()
                    made, _clean = Degrader(0)(jpeg, replace(PERFECT, fov_deg=fov), 65.0, False)
                    seen = cv2.imdecode(numpy.frombuffer(made, numpy.uint8), cv2.IMREAD_GRAYSCALE)
                    bx, by, bw, bh = cv2.boundingRect((seen > 128).astype(numpy.uint8))
                    sh, sw = seen.shape
                    back = to_source((bx / sw, by / sh, bw / sw, bh / sh), fov, 65.0, width, height)
                    for got, want in zip(back, (x / width, y / height, w / width, h / height)):
                        self.assertAlmostEqual(got, want, delta=0.01)

    def test_out_of_range_values_are_refused(self):
        for bad in ({"parrot_loss": 1.0}, {"parrot_fov_deg": 10}, {"parrot": 1}):
            with self.subTest(bad), self.assertRaises(BadRequest):
                self.rig().sim.configure(bad)


if __name__ == "__main__":
    unittest.main()
