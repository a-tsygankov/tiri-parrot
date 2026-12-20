import io
import json
import unittest
from contextlib import redirect_stdout

from tiri_parrot import video
from tiri_parrot.arstream import Frame
from tiri_parrot.tracking import AlphaBeta, TrackingEstimator, center_distance, iou, overlap_of_smaller, snapshot
from tiri_parrot.video_hub import VideoHub
from tiri_parrot.vision import CameraModel, CatEstimator, Detection, Detector, VideoPerception
from tiri_parrot.vision_eval import SCENARIOS, NoiseModel, NoisyDetector, compare, evaluate, scenario

CAM = CameraModel(width=320, height=240, hfov_deg=90.0)


def frame(t):
    return Frame(b"", t, None, None, 320, 240)


def cat(x=0.4, y=0.3, w=0.2, h=0.3, confidence=0.7, label="cat"):
    return Detection(label, confidence, (x, y, w, h))


def run(est, steps, dt=1 / 15):
    return [est.update(frame(i * dt), d, 0.7) for i, d in enumerate(steps)]


class GeometryTests(unittest.TestCase):
    def test_iou_and_center_distance(self):
        a = (0.0, 0.0, 0.2, 0.2)
        self.assertAlmostEqual(iou(a, a), 1.0)
        self.assertAlmostEqual(iou(a, (0.1, 0.0, 0.2, 0.2)), 1 / 3)
        self.assertEqual(iou(a, (0.5, 0.5, 0.1, 0.1)), 0.0)
        self.assertEqual(center_distance(a, a), 0.0)
        self.assertGreater(center_distance(a, (0.5, 0.5, 0.2, 0.2)), 1.0)
        self.assertAlmostEqual(overlap_of_smaller(a, (0.05, 0.05, 0.1, 0.1)), 1.0)
        self.assertEqual(overlap_of_smaller(a, (0.5, 0.5, 0.1, 0.1)), 0.0)

    def test_alpha_beta_learns_a_constant_rate(self):
        f = AlphaBeta(0.0, 0.5, 0.2)
        for i in range(1, 40):
            f.update(i * 0.1, 0.1)
        self.assertAlmostEqual(f.rate, 1.0, places=2)
        self.assertAlmostEqual(f.predict(0.1), 4.0, places=2)


class TrackingTests(unittest.TestCase):
    def test_appearance_is_immediate_with_the_detection_confidence(self):
        (obs, chosen), = run(TrackingEstimator(CAM), [[cat(confidence=0.45)]])
        self.assertIs(obs.detected, True)
        self.assertEqual(obs.confidence, 0.45)
        self.assertEqual(obs.source, "front-camera")
        self.assertEqual(chosen.track_id, 1)

    def test_absence_needs_three_judged_frames_and_unknown_frames_stay_unknown(self):
        out = run(TrackingEstimator(CAM), [[], [], [cat(label="dog")], None, [], [], []])
        self.assertEqual([o.detected for o, _ in out], [None, None, False, None, None, None, False])
        self.assertEqual(out[2][0].confidence, 0.7)

    def test_identity_survives_motion_and_repeated_hits_raise_confidence(self):
        est = TrackingEstimator(CAM)
        out = run(est, [[cat(x=0.1 + 0.03 * i, confidence=0.6)] for i in range(8)])
        self.assertEqual({c.track_id for _, c in out}, {1})
        confidences = [o.confidence for o, _ in out]
        self.assertEqual(confidences[0], 0.6)
        self.assertGreater(confidences[-1], 0.8)
        self.assertLessEqual(max(confidences), est.max_track_confidence)

    def test_one_missed_frame_coasts_without_moving_the_cat_farther(self):
        est = TrackingEstimator(CAM)
        steps = [[cat(h=0.2 + 0.02 * i)] for i in range(5)] + [[], [], [], [], [], [], [], [], [], []]
        out = run(est, steps)
        last_hit = out[4][0]
        coast = [o for o, _ in out[5:]]
        self.assertTrue(coast[0].detected)
        self.assertLessEqual(coast[0].distance_m, last_hit.distance_m)
        self.assertLess(coast[0].confidence, last_hit.confidence)
        self.assertLess(coast[1].confidence, coast[0].confidence)
        # 0.4 s of coasting at 15 fps, then "no cat" (the absent count ran during the coast).
        self.assertEqual([o.detected for o in coast], [True] * 6 + [False] * 4)

    def test_weak_detection_extends_a_track_but_never_starts_one(self):
        est = TrackingEstimator(CAM)
        self.assertIsNone(run(est, [[cat(confidence=0.3)]])[0][0].detected)
        est = TrackingEstimator(CAM)
        out = run(est, [[cat()], [cat(confidence=0.3)]])
        self.assertTrue(out[1][0].detected)
        self.assertEqual(snapshot(est)[0]["hits"], 2)

    def test_a_stray_box_of_another_size_does_not_drag_the_track(self):
        est = TrackingEstimator(CAM)
        out = run(est, [[cat(h=0.4)], [cat(h=0.4)], [cat(x=0.45, y=0.4, w=0.05, h=0.08, confidence=0.45)]])
        self.assertEqual(len(est.tracks), 2)
        self.assertAlmostEqual(out[2][0].distance_m, out[1][0].distance_m, places=2)
        self.assertEqual(out[2][1].track_id, 1)  # nearest stays the real cat

    def test_two_cats_keep_ids_and_speed_comes_from_one_track(self):
        est = TrackingEstimator(CAM)
        steps = [[cat(x=0.05, w=0.15, h=0.2), cat(x=0.6, w=0.1, h=0.1 + 0.03 * i)] for i in range(10)]
        out = run(est, steps)
        targets = [c.track_id for _, c in out]
        self.assertEqual(sorted({t["id"] for t in snapshot(est)}), [1, 2])
        self.assertEqual(targets[0], 1)  # the bigger, nearer cat first
        self.assertEqual(targets[-1], 2)  # the approaching cat once it is nearer
        switch = targets.index(2)
        speeds = [o.closing_speed_mps for o, _ in out]
        self.assertTrue(all(s is None or -0.5 < s < 5 for s in speeds), speeds)
        self.assertIsNotNone(speeds[switch])
        self.assertGreater(speeds[-1], 0)

    def test_a_partial_box_on_the_same_cat_keeps_the_strong_confidence(self):
        # Real detectors add a weak, taller box around a cat they already found (seen with
        # RT-DETR on lying cats): the nearer box wins the distance, the confidence stays strong.
        est = TrackingEstimator(CAM)
        body = cat(x=0.1, y=0.35, w=0.8, h=0.1, confidence=0.9)
        out = run(est, [[body]] * 4 + [[body, cat(x=0.0, y=0.3, w=1.0, h=0.3, confidence=0.45)]] * 3)
        obs, chosen = out[-1]
        self.assertEqual(len(est.tracks), 2)
        self.assertEqual(chosen.track_id, 2)  # the taller box is nearer
        self.assertGreater(obs.confidence, 0.8)
        far_apart = TrackingEstimator(CAM)
        obs, _ = run(far_apart, [[cat(x=0.0, w=0.2, h=0.1, confidence=0.9),
                                  cat(x=0.7, w=0.2, h=0.3, confidence=0.45)]])[-1]
        self.assertLess(obs.confidence, 0.6)  # a separate, weakly seen cat is not boosted

    def test_speed_waits_for_three_hits(self):
        out = run(TrackingEstimator(CAM), [[cat(h=0.1 + 0.02 * i)] for i in range(4)])
        self.assertEqual([o.closing_speed_mps for o, _ in out][:2], [None, None])
        self.assertGreater(out[2][0].closing_speed_mps, 0)

    def test_truncated_box_lowers_confidence_and_bounds_distance(self):
        est = TrackingEstimator(CAM)
        obs, _ = run(est, [[cat(y=0.5, h=0.5, confidence=1.0)]])[0]
        self.assertAlmostEqual(obs.confidence, 0.8)
        self.assertAlmostEqual(obs.distance_m, round(CAM.focal_px * CAM.cat_height_m / CAM.height, 3))

    def test_clock_going_backwards_starts_over(self):
        est = TrackingEstimator(CAM)
        est.update(frame(5.0), [cat()], 0.7)
        _, chosen = est.update(frame(1.0), [cat()], 0.7)
        self.assertEqual(chosen.track_id, 2)
        self.assertEqual(len(est.tracks), 1)

    def test_rejects_inconsistent_thresholds(self):
        with self.assertRaises(ValueError):
            TrackingEstimator(low_confidence=0.5, min_detection_confidence=0.4)


class PerceptionIntegrationTests(unittest.TestCase):
    def test_tracking_is_the_default_and_hub_shows_track_ids(self):
        class Fixed(Detector):
            def detect(self, frame):
                return [cat(), cat(x=0.0, y=0.0, w=0.05, h=0.05, confidence=0.1)]

        hub = VideoHub(clock=lambda: 10.0, wall_clock=lambda: 1000.0)
        p = VideoPerception(Fixed(), hub=hub)
        self.assertIsInstance(p.estimator, TrackingEstimator)
        p.update(Frame(b"\xff\xd8", 9.0, 0, None, 320, 240))
        objects = hub.latest_detection_message()["objects"]
        self.assertEqual(len(objects), 1)  # the 0.1 box is below every threshold
        self.assertEqual(objects[0]["track_id"], 1)

    def test_per_frame_estimator_is_still_available(self):
        p = VideoPerception(NoisyDetector([[]]), CatEstimator(CAM))
        self.assertIsNone(p.update(frame(0.0)).detected)


class EvaluationTests(unittest.TestCase):
    def test_scenarios_are_valid_boxes(self):
        for name in SCENARIOS:
            truth = scenario(name, 20)
            self.assertTrue(any(truth))
            for blobs in truth:
                for b in blobs:
                    Detection("cat", 1.0, (b.x, b.y, b.w, b.h))
        with self.assertRaises(ValueError):
            scenario("nope")

    def test_noise_free_detector_is_perfect_for_both(self):
        truth = scenario("crossing", 20)
        clean = NoiseModel(miss=0, jitter=0, false_positive=0, confidence_sd=0, confidence_mean=0.9)
        for est in (CatEstimator(CAM), TrackingEstimator(CAM)):
            r = evaluate(truth, est, NoisyDetector(truth, clean), camera=CAM)
            self.assertEqual(r["present_rate"], 1.0)
            self.assertLess(r["distance_rel_err_mean"], 0.01)

    def test_tracking_beats_per_frame_on_default_noise(self):
        report = compare(("approach", "two-cats"), seeds=6, frames=30)
        for name, row in report.items():
            with self.subTest(name=name):
                self.assertGreater(row["tracking"]["present_rate"], row["per-frame"]["present_rate"] + 0.2)
                self.assertLess(row["tracking"]["present_flips"], row["per-frame"]["present_flips"])
        two = report["two-cats"]
        self.assertLess(two["tracking"]["speed_abs_err_mean"], two["per-frame"]["speed_abs_err_mean"])
        self.assertLess(two["tracking"]["distance_farther_p95"], two["per-frame"]["distance_farther_p95"])

    def test_evaluate_cli(self):
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(video.main(["evaluate", "--scenario", "crossing", "--seeds", "2", "--frames", "10"]), 0)
        report = json.loads(out.getvalue())
        self.assertEqual(set(report["crossing"]), {"per-frame", "tracking"})


if __name__ == "__main__":
    unittest.main()
