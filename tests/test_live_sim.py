"""Live simulator: engine, local API and iPhone listener, with a scripted detector. No camera, no robot."""
import http.client
import importlib.util
import json
import ssl
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from tiri_parrot import live_sim
from tiri_parrot.live_sim import BadRequest, LiveSim, LocalServer, make_phone_server, own_rules
from tiri_parrot.recognition import REGISTRY
from tiri_parrot.synthetic import render_scene
from tiri_parrot.vision import Detection, Detector

JPEG = render_scene(64, 48, None)


class ScriptedDetector(Detector):
    """Reports a cat whose box is `height` of the frame high, or nothing."""
    absence_confidence = 0.7

    def __init__(self):
        self.height = None
        self.error = None

    def detect(self, frame):
        if self.error:
            raise self.error
        return [] if self.height is None else [Detection("cat", 0.9, (0.4, 0.3, 0.2, self.height))]


class Rig:
    def __init__(self, data_dir="unused", **settings):
        self.now = 100.0
        self.detector = ScriptedDetector()
        self.sim = LiveSim(clock=lambda: self.now, loader=lambda name: self.detector, status=lambda name: None,
                           data_dir=data_dir)
        self.sim.configure(settings)

    def distance_height(self, distance_m):
        """Box height that the default camera settings turn into `distance_m`."""
        import math
        focal = 32 / math.tan(math.radians(65.0 / 2))
        return focal * 0.25 / distance_m / 48

    def run(self, seconds, start_m=None, end_m=None):
        """10 camera frames and 20 ticks a second while the cat walks from start to end."""
        steps = round(seconds * 20)
        states = []
        for i in range(steps):
            self.now += 0.05
            if i % 2 == 0:
                self.detector.height = None if start_m is None else \
                    self.distance_height(start_m + (end_m - start_m) * i / steps)
                self.sim.submit(JPEG, "browser")
                self.sim.analyse_next(0)
            self.sim.tick()
            if self.sim.decision:
                states.append(self.sim.decision.state.value)
        return states


class EngineTests(unittest.TestCase):
    def test_distance_matches_the_camera_settings(self):
        rig = Rig()
        rig.run(1, 2.0, 2.0)
        self.assertAlmostEqual(rig.sim.state()["observation"]["distance_m"], 2.0, places=1)

    def test_approaching_cat_makes_the_robot_retreat_on_screen_only(self):
        rig = Rig()
        rig.run(1, 2.4, 2.4)
        rig.sim.start()
        states = rig.run(4, 2.4, 1.5)
        self.assertIn("retreat", states)
        state = rig.sim.state()
        self.assertGreater(state["robot"]["offset_m"], 0)
        self.assertAlmostEqual(state["observation"]["distance_m"],
                               state["camera_distance_m"] + state["robot"]["offset_m"], places=2)

    def test_catch_then_cat_steps_back_plays_again(self):
        rig = Rig()
        rig.run(1, 2.4, 2.4)
        rig.sim.start()
        self.assertEqual(rig.run(5, 2.4, 0.6)[-1], "caught")
        self.assertNotIn(rig.run(4, 0.6, 2.4)[-1], ("caught", "fault"))
        self.assertEqual(rig.sim.sessions, 1)

    def test_losing_the_cat_stops_and_restarts_when_it_returns(self):
        rig = Rig()
        rig.run(1, 2.4, 2.4)
        rig.sim.start()
        rig.run(1, 2.4, 2.4)
        self.assertEqual(rig.run(1)[-1], "fault")
        self.assertEqual(rig.sim.decision.stop_cause, "unknown-cat")
        rig.run(3)
        self.assertEqual(rig.sim.state()["play"]["refusal"], "unknown-cat")
        self.assertNotEqual(rig.run(2, 2.4, 2.4)[-1], "fault")
        self.assertEqual(rig.sim.sessions, 2)

    def test_no_restart_when_switched_off(self):
        rig = Rig(auto_restart=False)
        rig.run(1, 2.4, 2.4)
        rig.sim.start()
        rig.run(1, 2.4, 2.4)
        rig.run(1)
        self.assertEqual(rig.run(4, 2.4, 2.4)[-1], "fault")

    def test_room_camera_may_say_there_is_no_cat(self):
        rig = Rig(view="room-camera")
        rig.run(1, 2.4, 2.4)
        rig.sim.start()
        rig.run(1, 2.4, 2.4)
        # Losing a track passes through a few "cannot tell" frames, which stop play even here.
        self.assertIn("fault", rig.run(1.5))
        self.assertEqual(rig.run(3)[-1], "observe")

    def test_frozen_camera_stops_the_robot(self):
        rig = Rig()
        rig.run(1, 2.4, 2.4)
        rig.sim.start()
        rig.run(1, 2.4, 2.4)
        for _ in range(24):
            rig.now += 0.05
            rig.sim.tick()
        self.assertEqual(rig.sim.decision.stop_cause, "stale-observation")

    def test_no_room_left_blocks_the_path(self):
        rig = Rig(room_m=0.0)
        rig.run(1, 2.4, 2.4)
        rig.sim.start()
        self.assertNotIn("retreat", rig.run(4, 2.4, 1.6))
        self.assertEqual(rig.sim.offset_m, 0)

    def test_calibration_makes_the_measured_distance_right(self):
        rig = Rig()
        with self.assertRaises(BadRequest):
            rig.sim.calibrate(2.0)
        rig.run(1, 2.0, 2.0)
        rig.sim.calibrate(3.0)
        rig.run(1, 2.0, 2.0)
        self.assertAlmostEqual(rig.sim.state()["observation"]["distance_m"], 3.0, places=1)

    def test_detector_crash_is_unknown_not_absent(self):
        rig = Rig(view="room-camera")
        rig.detector.error = RuntimeError("boom")
        rig.run(1)
        self.assertEqual(rig.sim.state()["cat_status"], "unknown")

    def test_missing_model_is_reported(self):
        sim = LiveSim(status=lambda name: "needs a download")
        self.assertFalse(sim.analyse_next(0))
        self.assertEqual(sim.state()["detector_error"], "needs a download")

    def test_other_camera_and_bad_input_are_ignored(self):
        rig = Rig()
        self.assertFalse(rig.sim.submit(JPEG, "phone"))
        with self.assertRaises(BadRequest):
            rig.sim.submit(b"not a picture", "browser")
        for bad in ({"mode": "chase"}, {"max_age_s": 99}, {"max_age_s": True}, {"max_age_s": float("nan")},
                    {"owner": 1}, {"speed": 1}, []):
            with self.subTest(bad), self.assertRaises(BadRequest):
                rig.sim.configure(bad)

    def test_mark_saves_picture_and_result(self):
        with tempfile.TemporaryDirectory() as folder:
            rig = Rig(data_dir=folder)
            rig.run(0.5, 2.0, 2.0)
            name = rig.sim.mark("missed", rig.sim.sequence)
            self.assertEqual((Path(folder) / "marks" / f"{name}.jpg").read_bytes(), JPEG)
            record = json.loads((Path(folder) / "marks" / f"{name}.json").read_text("utf-8"))
            self.assertEqual(record["verdict"], "missed")
            with self.assertRaises(BadRequest):
                rig.sim.mark("missed", 9999)

    def test_every_model_starts_with_its_own_rules_until_the_user_chooses(self):
        own, fixed = own_rules("rfdetr-nano"), REGISTRY.settings()
        rules = lambda sim: REGISTRY.pick(sim.settings)
        sim = LiveSim(status=lambda name: None, use_own_rules=True)
        self.assertEqual((sim.settings["detector"], rules(sim)), ("rfdetr-nano", own))
        self.assertTrue(sim.estimator.rules)
        sim.configure({"detector": "rtdetr"})
        self.assertEqual((rules(sim), sim.estimator.rules), (fixed, ()))
        sim.configure({"detector": "rfdetr-nano"})
        self.assertEqual(rules(sim), own)
        sim.configure({"rule_on_average_seconds": 2.0})
        sim.configure({"detector": "yolox-tiny"})
        self.assertEqual(rules(sim), own | {"rule_on_average_seconds": 2.0})
        self.assertEqual(rules(LiveSim(status=lambda name: None)), fixed)  # replays bring their own

    def test_the_started_simulator_uses_the_rules_of_its_model(self):
        for name in ("rfdetr-nano", "rtdetr"):
            with patch.object(live_sim, "LocalServer", side_effect=InterruptedError) as server, self.assertRaises(InterruptedError):
                live_sim.main(["--detector", name])
            sim = server.call_args.args[1]
            self.assertEqual((sim.settings["detector"], REGISTRY.pick(sim.settings)), (name, own_rules(name)))


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.rig = Rig()
        self.server = LocalServer(0, self.rig.sim)
        self.start(self.server)
        self.port = self.server.server_address[1]

    def start(self, server):
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

    def ask(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        self.addCleanup(conn.close)
        conn.request(method, path, body, headers or {})
        reply = conn.getresponse()
        return reply.status, reply.read()

    def test_frame_in_state_and_picture_out(self):
        status, reply = self.ask("POST", "/api/frame", JPEG)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(reply), {"used": True, "long_side": 640, "recording": False, "auto_days": None, "replaying": False})
        self.rig.detector.height = 0.3
        self.assertTrue(self.rig.sim.analyse_next(0))
        self.assertEqual(self.ask("GET", "/api/frame.jpg?seq=1"), (200, JPEG))
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        self.addCleanup(conn.close)
        conn.request("GET", "/api/state")
        line = conn.getresponse().readline()
        self.assertEqual(len(json.loads(line.removeprefix(b"data: "))["detections"]), 1)
        self.server.stopping.set()

    def test_other_sites_are_refused(self):
        for headers in ({"Host": "evil.example"}, {"Origin": "https://evil.example"}):
            with self.subTest(headers):
                self.assertEqual(self.ask("POST", "/api/play", "{}", headers)[0], 403)

    def test_bad_requests(self):
        for path, body in (("/api/settings", "[]"), ("/api/settings", "{"), ("/api/settings", '{"mode": "x"}'),
                           ("/api/frame", b"junk")):
            with self.subTest(path=path, body=body):
                self.assertEqual(self.ask("POST", path, body)[0], 400)
        for path in ("/api/nothing", "/../README.md", "/dist/sim/../../package.json", "/api/sounds/../x.wav"):
            with self.subTest(path):
                self.assertEqual(self.ask("GET", path)[0], 404)

    @unittest.skipUnless(importlib.util.find_spec("cryptography") and importlib.util.find_spec("segno"),
                         "needs requirements-sim.txt")
    def test_phone_listener_only_takes_frames_with_the_key(self):
        with tempfile.TemporaryDirectory() as folder:
            phone = make_phone_server(0, self.rig.sim, folder, ["127.0.0.1"], host="127.0.0.1")
            self.start(phone)
            self.rig.sim.configure({"source": "phone"})
            context = ssl.create_default_context(cafile=Path(folder) / "phone-cert.pem")

            def ask(method, path, body=None, headers=None):
                conn = http.client.HTTPSConnection("127.0.0.1", phone.server_address[1], timeout=5, context=context)
                self.addCleanup(conn.close)
                conn.request(method, path, body, headers or {})
                return conn.getresponse().status

            key = {"X-Tiri-Key": phone.key}
            self.assertEqual(ask("GET", "/"), 200)
            self.assertEqual(ask("GET", "/api/state"), 404)
            self.assertEqual(ask("POST", "/api/frame", JPEG), 403)
            self.assertEqual(ask("POST", "/api/play", "{}", key), 404)
            self.assertEqual(ask("POST", "/api/frame", JPEG, key), 200)
            self.assertIsNotNone(self.rig.sim.pending)
            self.assertIsNone(self.rig.sim.phone_version)
            for sent, shown in (("0.8.0+abc123", "0.8.0+abc123"), ("<b>", None)):
                ask("POST", "/api/frame", JPEG, key | {"X-Tiri-Version": sent})
                self.assertEqual(self.rig.sim.phone_version, shown)
            self.assertTrue(self.rig.sim.phone_sending())
            self.assertEqual(ask("POST", "/api/stopped", "", key), 200)
            self.assertFalse(self.rig.sim.phone_sending())


if __name__ == "__main__":
    unittest.main()
