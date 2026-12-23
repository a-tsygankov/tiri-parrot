import json
import http.client
import threading
import time
import unittest
from unittest.mock import patch

from tiri_parrot import arstream, bench, robot_camera
from tiri_parrot.fake_camera import CameraFakeSumo
from tiri_parrot.fake_robot import LoopbackSumo
from tiri_parrot.live_sim import BadRequest, LiveSim, LocalServer
from tiri_parrot.robot_camera import CameraLink, NotOnRobotWifi, RobotCamera, own_address
from tiri_parrot.synthetic import approach_track, render_scene

PICTURES = [render_scene(160, 120, blob) for blob in approach_track(4)]


def wait(condition, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.01)
    return False


class CameraTests(unittest.TestCase):
    """RobotCamera against a fake robot behind real TCP and UDP sockets on this computer."""

    def setUp(self):
        self.sim = LiveSim(status=lambda name: "not needed", data_dir="unused")
        self.fake = CameraFakeSumo(PICTURES, fps=30.0, fragment_size=300, battery_percent=54)
        self.sumo = LoopbackSumo(robot=self.fake)
        self.addCleanup(self.sumo.close)
        self.camera = self.connect_to(self.sumo.discovery_port)

    def connect_to(self, port):
        camera = RobotCamera(self.sim, "127.0.0.1", "127.0.0.1", discovery_port=port, allow_loopback=True,
                             silence_s=0.4, retry_s=0.1)
        self.addCleanup(camera.close)
        return camera

    def test_pictures_arrive_and_the_robot_gets_no_wheel_command(self):
        self.assertEqual(self.camera.state()["state"], "off")
        self.camera.start()
        self.assertTrue(wait(lambda: self.camera.state()["pictures"] >= 5))
        state = self.camera.state()
        self.assertEqual((state["state"], state["battery"], state["problem"]), ("live", 54, None))
        self.assertIn(self.sim.pending[0].jpeg, PICTURES)
        self.assertGreater(self.sim.state()["rates"]["camera_fps"], 5)
        self.sim.start()  # play is on: the virtual robot may move, the real one must not hear of it
        for _ in range(5):
            self.sim.tick()
        self.camera.stop()
        self.assertEqual(self.camera.state()["state"], "off")
        self.assertEqual((self.fake.pcmd_received, set(self.fake.enable_commands)), (0, {1}))

    def test_a_silent_robot_is_reported_and_connected_again(self):
        self.camera.start()
        self.assertTrue(wait(lambda: self.camera.state()["state"] == "live"))
        self.sumo.drop.set()
        self.assertTrue(wait(lambda: self.camera.state()["state"] == "lost"))
        self.assertIn("silent", self.camera.state()["problem"])
        self.sumo.drop.clear()
        self.assertTrue(wait(lambda: self.camera.state()["state"] == "live"))
        self.assertIsNone(self.camera.state()["problem"])

    def test_connected_without_pictures_is_said(self):
        self.fake.jpegs, self.fake.loop, self.fake.frames_sent = PICTURES[:1], False, 1
        self.camera.start()
        self.assertTrue(wait(lambda: self.camera.state()["problem"]))
        self.assertEqual(self.camera.state()["state"], "waiting")
        self.assertIn("no pictures", self.camera.state()["problem"])

    def test_choosing_another_camera_disconnects(self):
        self.camera.start()
        self.assertTrue(wait(lambda: self.camera.state()["state"] == "live"))
        self.sim.configure({"source": "browser"})
        self.assertTrue(wait(lambda: self.camera.state()["state"] == "off"))

    def test_choosing_another_camera_ends_the_retries(self):
        self.sumo.close()
        self.camera.start()
        self.assertTrue(wait(lambda: self.camera.state()["state"] == "lost", 10))
        self.sim.configure({"source": "phone"})
        self.assertTrue(wait(lambda: self.camera.state()["state"] == "off", 10))

    def test_the_link_refuses_to_send_commands(self):
        link = CameraLink("127.0.0.1", "127.0.0.1", self.sumo.discovery_port, allow_loopback=True)
        self.addCleanup(link.close)
        link.enable_stream(True)
        jump = bench.HEADER.pack(4, 11, 0, 15) + bytes((3, 2, 3, 0)) + bytes(4)
        two = arstream.video_enable_frame(True, 0) + bench.encode_pcmd(bench.ZERO, 0)
        for frame in (bench.encode_pcmd(bench.ZERO, 0), bench.encode_pcmd(bench.WheelCommand(5, 0), 0), jump, two):
            with self.subTest(frame), self.assertRaises(ValueError):
                link.send(frame)

    def test_the_page_can_connect_and_disconnect(self):
        server = LocalServer(0, self.sim, robot=self.camera)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()

        def ask(body):
            conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
            self.addCleanup(conn.close)
            conn.request("POST", "/api/robot-camera", json.dumps(body))
            return conn.getresponse().status

        self.assertEqual(ask({"on": True}), 200)
        self.assertEqual(self.sim.settings["source"], "robot")
        self.assertTrue(wait(lambda: self.camera.state()["state"] == "live"))
        self.assertEqual(ask({"on": False}), 200)
        self.assertEqual(self.camera.state()["state"], "off")


class AddressTests(unittest.TestCase):
    def test_only_the_robots_own_network_will_do(self):
        for own, ok in (("192.168.2.2", True), ("192.168.1.20", False), ("192.168.2.1", False)):
            with self.subTest(own), patch.object(robot_camera.socket, "socket") as made:
                made.return_value.__enter__.return_value.getsockname.return_value = (own, 1)
                if ok:
                    self.assertEqual(own_address("192.168.2.1"), own)
                else:
                    with self.assertRaises(NotOnRobotWifi):
                        own_address("192.168.2.1")

    def test_only_private_addresses(self):
        with self.assertRaises(ValueError):
            RobotCamera(None, "8.8.8.8")


class LensTests(unittest.TestCase):
    """The robot's camera has its own field of view, and is never spoiled a second time."""

    def setUp(self):
        self.sim = LiveSim(status=lambda name: None, data_dir="unused")

    def test_each_camera_keeps_its_own_view(self):
        self.sim.configure({"fov_deg": 60.0, "view": "room-camera"})
        self.sim.configure({"source": "robot"})
        self.assertEqual((self.sim.settings["fov_deg"], self.sim.settings["view"]), (70.0, "front-camera"))
        self.sim.configure({"fov_deg": 80.0})
        self.sim.configure({"source": "phone"})
        self.assertEqual((self.sim.settings["fov_deg"], self.sim.settings["view"]), (60.0, "room-camera"))
        self.sim.configure({"source": "robot"})
        self.assertEqual(self.sim.settings["fov_deg"], 80.0)

    def test_the_imitation_is_off(self):
        self.sim.settings = self.sim.settings | {"parrot": True}
        self.sim.configure({"source": "robot"})
        self.assertFalse(self.sim.settings["parrot"])
        with self.assertRaises(BadRequest):
            self.sim.configure({"parrot": True})

    def test_not_during_a_replay(self):
        self.sim.replaying = True
        with self.assertRaises(BadRequest):
            self.sim.configure({"source": "robot"})
        self.assertEqual(self.sim.settings["source"], "browser")


if __name__ == "__main__":
    unittest.main()
