import io
import socket
import struct
import time
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from unittest import mock

from tiri_parrot import bench
from tiri_parrot.bench import (MAX_PULSE_SECONDS, MAX_SPEED_PERCENT, MAX_TURN_PERCENT, ZERO, BenchDriver,
                               BenchGate, BenchInputs, WheelCommand, decode_pcmd, encode_pcmd)
from tiri_parrot.core import SafetyArbiter
from tiri_parrot.fake_robot import FakeSumo, LoopbackSumo, SimLink, VirtualClock

READY = BenchInputs(now=0.0, link_seen_at=0.0, connected=True, battery_percent=80, wheels_off_floor=True)
TINY = WheelCommand(5, 0)


class EncodingTests(unittest.TestCase):
    def test_zero_frame_bytes(self):
        self.assertEqual(encode_pcmd(ZERO, 0), bytes.fromhex("02 0a 00 0e000000 03000000 00 00 00"))

    def test_tiny_frame_sets_flag_and_signed_values(self):
        frame = encode_pcmd(WheelCommand(-MAX_SPEED_PERCENT, MAX_TURN_PERCENT), 257)
        self.assertEqual(frame, bytes.fromhex("02 0a 01 0e000000 03000000 01 f6 0a"))
        self.assertEqual(decode_pcmd(2, 10, frame[7:]), (1, -10, 10))

    def test_refuses_anything_beyond_bench_limits(self):
        for command in (WheelCommand(MAX_SPEED_PERCENT + 1, 0), WheelCommand(0, -MAX_TURN_PERCENT - 1),
                        WheelCommand(100, 0), WheelCommand(True, 0), WheelCommand(1.0, 0),
                        WheelCommand(None, 0), (5, 0)):
            with self.subTest(command=command), self.assertRaises(ValueError):
                encode_pcmd(command, 0)

    def test_only_pcmd_is_encodable(self):
        for speed in range(-MAX_SPEED_PERCENT, MAX_SPEED_PERCENT + 1):
            for turn in range(-MAX_TURN_PERCENT, MAX_TURN_PERCENT + 1):
                frame = encode_pcmd(WheelCommand(speed, turn), 0)
                self.assertEqual(frame[7:11], bench.PCMD_ID)
                self.assertEqual(frame[:2], b"\x02\x0a")
        self.assertFalse([name for name in dir(bench) if any(w in name.lower() for w in ("jump", "anim", "posture", "raw"))])


class GateTests(unittest.TestCase):
    def armed(self):
        return BenchGate(0.0, allow_motion=True, wheels_off_floor=True)

    def test_uses_shared_arbiter(self):
        self.assertIsInstance(self.armed().arbiter, SafetyArbiter)

    def test_unarmed_session_sends_zero_and_latches_on_motion_request(self):
        for allow, wheels in ((False, False), (True, False), (False, True), (1, True), ("yes", True)):
            with self.subTest(allow=allow, wheels=wheels):
                gate = BenchGate(0.0, allow_motion=allow, wheels_off_floor=wheels)
                self.assertEqual(gate.decide(READY, ZERO), (ZERO, "zero"))
                self.assertEqual(gate.decide(READY, TINY), (ZERO, "motion-not-armed"))
                self.assertEqual(gate.decide(READY, ZERO), (ZERO, "latched"))

    def test_armed_tiny_motion_passes(self):
        self.assertEqual(self.armed().decide(READY, TINY), (TINY, "tiny-motion"))

    def test_faults_latch_zero(self):
        cases = [
            (dict(battery_percent=None), TINY, "interlock"),
            (dict(battery_percent=bench.MIN_BATTERY_PERCENT - 1), TINY, "interlock"),
            (dict(battery_percent=True), TINY, "interlock"),
            (dict(connected=False), TINY, "interlock"),
            (dict(owner_present=None), TINY, "interlock"),
            (dict(link_seen_at=None), TINY, "invalid-clock"),
            (dict(now=bench.LINK_MAX_AGE + 0.01), TINY, "stale-observation"),
            (dict(now=bench.SESSION_SECONDS, link_seen_at=bench.SESSION_SECONDS), TINY, "timeout"),
            (dict(wheels_off_floor=False), TINY, "wheels-on-floor"),
            (dict(wheels_off_floor=1), TINY, "wheels-on-floor"),
            ({}, WheelCommand(MAX_SPEED_PERCENT + 1, 0), "command-out-of-bounds"),
            ({}, WheelCommand(0, 50), "command-out-of-bounds"),
            ({}, "forward", "command-out-of-bounds"),
        ]
        for changes, command, reason in cases:
            with self.subTest(changes=changes, command=command):
                gate = self.armed()
                self.assertEqual(gate.decide(replace(READY, **changes), command), (ZERO, reason))
                later = replace(READY, now=0.01, link_seen_at=0.01) if not changes.get("now") else READY
                self.assertEqual(gate.decide(later, TINY)[0], ZERO)
                self.assertTrue(gate.latched)

    def test_pulse_limit_and_reset_on_zero(self):
        gate = self.armed()
        at = lambda t: replace(READY, now=t, link_seen_at=t)
        self.assertEqual(gate.decide(at(0.0), TINY)[0], TINY)
        self.assertEqual(gate.decide(at(MAX_PULSE_SECONDS), TINY)[0], TINY)
        self.assertEqual(gate.decide(at(MAX_PULSE_SECONDS + 0.05), ZERO), (ZERO, "zero"))
        self.assertEqual(gate.decide(at(0.6), TINY)[0], TINY)  # a new pulse after zero
        self.assertEqual(gate.decide(at(0.6 + MAX_PULSE_SECONDS + 0.01), TINY), (ZERO, "pulse-limit"))
        self.assertEqual(gate.decide(at(1.2), ZERO), (ZERO, "latched"))


class DriverTests(unittest.TestCase):
    def setUp(self):
        self.clock = VirtualClock()
        self.robot = FakeSumo()
        self.link = SimLink(self.robot, self.clock)

    def driver(self, **gate_kwargs):
        driver = BenchDriver(BenchGate(self.clock(), **gate_kwargs), self.link, self.clock)
        self.assertTrue(driver.wait_ready(sleep=self.clock.sleep))
        return driver

    def test_wait_ready_sends_nothing(self):
        self.driver()
        self.assertEqual(self.robot.pcmd_received, 0)
        self.assertEqual(self.link.battery_percent, 80)

    def test_never_ready_without_battery_report(self):
        self.robot.battery_percent = 80
        self.link.dropped = True
        driver = BenchDriver(BenchGate(0.0), self.link, self.clock)
        self.assertFalse(driver.wait_ready(timeout=0.5, sleep=self.clock.sleep))

    def test_one_frame_per_tick_and_explicit_stop(self):
        driver = self.driver(allow_motion=True, wheels_off_floor=True)
        driver.tick(TINY, wheels_off_floor=True)
        self.assertEqual((self.robot.speed, self.robot.pcmd_received), (5, 1))
        driver.stop()
        self.assertEqual((self.robot.speed, self.robot.pcmd_received), (0, 1 + bench.STOP_REPEATS))
        self.assertEqual(driver.tick(TINY, wheels_off_floor=True), (ZERO, "latched"))
        self.assertEqual(self.robot.speed, 0)

    def test_link_loss_latches_zero(self):
        driver = self.driver(allow_motion=True, wheels_off_floor=True)
        driver.tick(TINY, wheels_off_floor=True)
        self.link.dropped = True
        self.clock.sleep(bench.LINK_MAX_AGE + 0.1)
        self.assertEqual(driver.tick(TINY, wheels_off_floor=True), (ZERO, "stale-observation"))

    def test_pings_answered_and_events_acknowledged(self):
        sent = []
        self.link.send = sent.append
        self.link.poll()
        kinds = {(frame[0], frame[1]) for frame in sent}
        self.assertIn((bench.DATA, bench.PONG_BUFFER), kinds)
        self.assertIn((bench.ACK, bench.EVENT_BUFFER + 128), kinds)

    def test_speed_telemetry_is_read(self):
        driver = self.driver(allow_motion=True, wheels_off_floor=True)
        driver.tick(TINY, wheels_off_floor=True)
        self.link.poll()
        self.assertEqual((self.link.motor_speed, self.link.real_speed_cm_s), (5, -32768))

    def test_posture_alert_and_command_inventory_are_recorded(self):
        def frame(payload):
            return bench.HEADER.pack(bench.DATA_WITH_ACK, bench.EVENT_BUFFER, 1, bench.HEADER.size + len(payload)) + payload
        link = bench.RobotLink()
        link.send = lambda frame: None
        link.handle(frame(bench.STANCE_EVENT_ID + struct.pack("<I", 1)), 0.0)
        link.handle(frame(bench.ALERT_CHANGED_ID + struct.pack("<I", 2)), 0.1)
        link.handle(frame(bench.STANCE_EVENT_ID + struct.pack("<I", 9)), 0.2)
        link.handle(frame(bytes((0, 5, 1, 0, 40))), 0.3)
        link.handle(frame(b"\x07"), 0.4)  # too short to name; ignored
        evidence = link.evidence()
        self.assertEqual((evidence["posture_last"], evidence["alert_last"]), ("value-9", "low_battery"))
        self.assertEqual(evidence["received_commands"], {"0.5.1": 1, "3.1.0": 2, "3.1.1": 1})
        self.assertEqual(evidence["battery_percent"], 40)
        link.handle(frame(bench.STANCE_EVENT_ID + struct.pack("<I", 3)), 0.5)
        self.assertEqual(link.posture, "stuck")

    def test_command_inventory_is_bounded(self):
        link = bench.RobotLink()
        link.send = lambda frame: None
        for i in range(bench.MAX_COMMAND_KINDS + 10):
            payload = bytes((9, i % 256, 0, 0))
            link.handle(bench.HEADER.pack(bench.DATA, bench.NAV_BUFFER, 0, bench.HEADER.size + 4) + payload, 0.0)
        self.assertEqual(len(link.received_commands), bench.MAX_COMMAND_KINDS)

    def test_script_always_ends_with_stop(self):
        driver = self.driver(allow_motion=True, wheels_off_floor=True)

        def failing_sleep(seconds):
            self.clock.sleep(seconds)
            if self.robot.moving:
                raise KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            bench.run_script(driver, bench.bench_script(5, 0.3), wheels_off_floor=True, sleep=failing_sleep)
        self.assertFalse(self.robot.moving)
        self.assertEqual(driver.log[-1]["reason"], "script-complete")

    def test_robot_never_sees_more_than_bench_limits(self):
        driver = self.driver(allow_motion=True, wheels_off_floor=True)
        bench.run_script(driver, bench.bench_script(MAX_SPEED_PERCENT, MAX_PULSE_SECONDS), wheels_off_floor=True,
                         sleep=self.clock.sleep)
        self.assertTrue(self.robot.transitions)
        for _at, speed, turn, _cause in self.robot.transitions:
            self.assertLessEqual(abs(speed), MAX_SPEED_PERCENT)
            self.assertLessEqual(abs(turn), MAX_TURN_PERCENT)
        self.assertFalse(self.robot.moving)


class LoopbackLinkTests(unittest.TestCase):
    def test_udp_link_zero_only_session(self):
        sumo = LoopbackSumo()
        try:
            link = bench.UdpLink("127.0.0.1", "127.0.0.1", sumo.discovery_port, allow_loopback=True)
            try:
                driver = BenchDriver(BenchGate(time.monotonic()), link)
                self.assertTrue(driver.wait_ready())
                for _ in range(3):
                    self.assertEqual(driver.tick(ZERO), (ZERO, "zero"))
                    time.sleep(bench.COMMAND_PERIOD)
                self.assertEqual(driver.tick(TINY), (ZERO, "motion-not-armed"))
            finally:
                link.close()
            deadline = time.monotonic() + 2
            while sumo.snapshot()[2] < 4 and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertEqual(sumo.snapshot()[2], 4)
            self.assertFalse(sumo.robot.moving)
        finally:
            sumo.close()

    def test_live_link_requires_private_distinct_addresses(self):
        for robot, bind in (("127.0.0.1", "127.0.0.1"), ("8.8.8.8", "192.168.2.10"),
                            ("192.168.2.1", "192.168.2.1")):
            with self.subTest(robot=robot), self.assertRaises(ValueError):
                bench.UdpLink(robot, bind)


class CliTests(unittest.TestCase):
    def run_main(self, argv, **kwargs):
        out = io.StringIO()
        with redirect_stdout(out):
            code = bench.main(argv, **kwargs)
        return code, out.getvalue()

    def test_default_is_socket_free_zero_only_simulation(self):
        with mock.patch.object(socket, "socket", side_effect=AssertionError("socket used")):
            code, out = self.run_main([])
        self.assertEqual(code, 0)
        self.assertIn('"mode": "simulation"', out)
        self.assertIn('"nonzero_frames": 0', out)

    def test_simulated_tiny_motion(self):
        code, out = self.run_main(["--allow-tiny-motion", "--wheels-off-floor"])
        self.assertEqual(code, 0)
        self.assertIn('"motion_armed": true', out)
        self.assertIn('"final_reason": "script-complete"', out)

    def test_motion_flags_must_be_paired_and_bounded(self):
        for argv in (["--allow-tiny-motion"], ["--wheels-off-floor"], ["--speed", "11"], ["--pulse", "0.6"],
                     ["--live"], ["--live", "--robot", "192.168.2.1"]):
            with self.subTest(argv=argv), redirect_stdout(io.StringIO()), mock.patch("sys.stderr"), \
                    self.assertRaises(SystemExit):
                bench.main(argv)

    def test_live_motion_requires_typed_confirmation_before_any_socket(self):
        argv = ["--live", "--robot", "192.168.2.1", "--bind", "192.168.2.10",
                "--allow-tiny-motion", "--wheels-off-floor"]
        with mock.patch.object(bench, "UdpLink", side_effect=AssertionError("link opened")):
            code, out = self.run_main(argv, input_fn=lambda _prompt: "yes")
        self.assertEqual(code, 1)
        self.assertIn("not-confirmed", out)


class ArbiterTests(unittest.TestCase):
    def test_invalid_construction(self):
        for args in ((float("nan"), 1, 1), (0, 0, 1), (0, 1, -1), (0, True, 1), (0, 1, None)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                SafetyArbiter(*args)

    def test_first_reason_is_kept(self):
        arbiter = SafetyArbiter(0, 10, 1)
        arbiter.stop("first")
        arbiter.stop("second")
        self.assertEqual(arbiter.reason, "first")
        self.assertEqual(arbiter.check(0, 0, connected=True, owner_held=True, battery_ok=True), "latched")


if __name__ == "__main__":
    unittest.main()
