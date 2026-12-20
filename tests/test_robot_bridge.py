"""Bench bridge: control server -> real-robot frames, against the fake robot only."""
import math
import time
import unittest

from tiri_parrot import bench
from tiri_parrot import control_server as cs
from tiri_parrot.bench import UdpLink
from tiri_parrot.fake_robot import FakeSumo, LoopbackSumo, SimLink
from tiri_parrot.robot_bridge import PULSE_CAP_SECONDS, BenchRobot, speed_to_percent


class FakeClock:
    def __init__(self, t=100.0):
        self.t = t

    def __call__(self):
        return self.t


def make(seed=1):
    clock = FakeClock()
    sumo = FakeSumo(watchdog_seconds=None)  # worst case: the robot keeps its last command
    link = SimLink(sumo, clock)
    robot = BenchRobot(link, clock)
    ctl = cs.Controller(seed=seed, clock=clock, wall=lambda: 1_797_000_000.0 + clock.t, robot=robot)
    ctl.tick()
    return ctl, clock, sumo, link


def run_for(ctl, clock, seconds, hold=None, each=None):
    for _ in range(int(round(seconds / cs.TICK_SECONDS))):
        clock.t += cs.TICK_SECONDS
        if hold is not None:
            ctl.set_deadman(hold, True)
        ctl.tick()
        if each is not None:
            each()


class SpeedMappingTests(unittest.TestCase):
    def test_play_speeds_map_to_capped_percent(self):
        self.assertEqual(speed_to_percent(0.0), 0)
        self.assertEqual(speed_to_percent(0.1), 5)
        self.assertEqual(speed_to_percent(-0.1), -5)
        self.assertEqual(speed_to_percent(5.0), bench.MAX_SPEED_PERCENT)
        self.assertEqual(speed_to_percent(-5.0), -bench.MAX_SPEED_PERCENT)
        self.assertEqual(speed_to_percent(math.nan), 0)
        self.assertEqual(speed_to_percent("fast"), 0)

    def test_burst_cap_stays_under_the_bench_pulse_limit(self):
        self.assertLess(PULSE_CAP_SECONDS + bench.COMMAND_PERIOD, bench.MAX_PULSE_SECONDS)


class ControllerBridgeTests(unittest.TestCase):
    def test_status_reports_the_robot_and_idle_sends_zero_only(self):
        ctl, clock, sumo, _ = make()
        run_for(ctl, clock, 1.0)
        s = ctl.status()
        self.assertEqual(s["source"], "robot-bench")
        self.assertTrue(s["robot"]["connected"])
        self.assertEqual(s["robot"]["battery_pct"], 80)
        self.assertGreaterEqual(sumo.pcmd_received, 20)
        self.assertFalse(any(speed for _t, speed, _turn, _c in sumo.transitions))
        self.assertEqual(s["robot"]["bench"], {"command_percent": 0, "motor_percent": 0, "posture": None,
                                               "alert": None, "event_kinds": 2, "gate_reason": None})

    def test_play_moves_within_bench_limits_and_bursts_are_cut(self):
        ctl, clock, sumo, _ = make()
        ctl.start()
        moving_since = []

        def watch():
            self.assertLessEqual(abs(sumo.speed), bench.MAX_SPEED_PERCENT)
            self.assertEqual(sumo.turn, 0)
            if sumo.moving:
                moving_since.append(moving_since[-1] if moving_since and moving_since[-1] is not None else clock.t)
                self.assertLessEqual(clock.t - moving_since[-1], PULSE_CAP_SECONDS + 1e-9)
            else:
                moving_since.append(None)

        run_for(ctl, clock, 20.0, hold="a", each=watch)
        self.assertTrue(any(speed for _t, speed, _turn, _c in sumo.transitions), "play never moved the robot")
        s = ctl.status()
        self.assertFalse(s["safety"]["latched"] and s["safety"]["reason"].startswith("robot-gate"), s["safety"])

    def drive_until_moving(self, ctl, clock, sumo):
        ctl.start()
        for _ in range(int(30 / cs.TICK_SECONDS)):
            clock.t += cs.TICK_SECONDS
            ctl.set_deadman("a", True)
            ctl.tick()
            if sumo.moving:
                return
        self.fail("robot never moved")

    def test_deadman_release_zeroes_the_robot_on_the_next_tick(self):
        ctl, clock, sumo, _ = make()
        self.drive_until_moving(ctl, clock, sumo)
        ctl.set_deadman("a", False)
        clock.t += cs.TICK_SECONDS
        ctl.tick()
        self.assertFalse(sumo.moving)
        self.assertTrue(ctl.status()["safety"]["latched"])

    def test_stop_zeroes_the_robot_immediately(self):
        ctl, clock, sumo, _ = make()
        self.drive_until_moving(ctl, clock, sumo)
        ctl.stop("emergency-stop", "api")  # no tick in between
        self.assertFalse(sumo.moving)
        run_for(ctl, clock, 0.5)
        self.assertFalse(sumo.moving)

    def test_end_zeroes_the_robot(self):
        ctl, clock, sumo, _ = make()
        self.drive_until_moving(ctl, clock, sumo)
        ctl.end()
        self.assertFalse(sumo.moving)

    def test_link_loss_latches_and_blocks_arming(self):
        ctl, clock, sumo, link = make()
        self.drive_until_moving(ctl, clock, sumo)
        link.dropped = True
        run_for(ctl, clock, bench.LINK_MAX_AGE + 0.2, hold="a")
        s = ctl.status()
        self.assertTrue(s["safety"]["latched"])
        self.assertFalse(s["robot"]["connected"])
        self.assertFalse(s["safety"]["interlocks"]["link"])
        ctl.start()
        run_for(ctl, clock, 0.5, hold="a")
        self.assertEqual(ctl.status()["behavior"]["state"], "preflight")  # refused while the link is down

    def test_bench_session_limit_latches_with_a_named_reason(self):
        ctl, clock, sumo, _ = make()
        self.drive_until_moving(ctl, clock, sumo)
        run_for(ctl, clock, bench.SESSION_SECONDS + 1.0, hold="a")
        s = ctl.status()
        self.assertTrue(s["safety"]["latched"])
        self.assertEqual(s["safety"]["reason"], "robot-gate-timeout")
        self.assertFalse(sumo.moving)

    def test_low_robot_battery_refuses_to_arm(self):
        clock = FakeClock()
        sumo = FakeSumo(watchdog_seconds=None, battery_percent=20)
        robot = BenchRobot(SimLink(sumo, clock), clock)
        ctl = cs.Controller(seed=1, clock=clock, robot=robot)
        ctl.start()
        run_for(ctl, clock, 1.0, hold="a")
        self.assertEqual(ctl.status()["behavior"]["state"], "preflight")
        self.assertFalse(sumo.moving)


class CommandLineTests(unittest.TestCase):
    def args(self, *argv):
        return cs.build_parser().parse_args(list(argv))

    def test_simulator_is_the_default_and_bench_flags_need_bench(self):
        self.assertIsNone(cs.build_robot(self.args()))
        with self.assertRaises(SystemExit):
            cs.build_robot(self.args("--wheels-off-floor"))

    def test_bench_needs_every_condition(self):
        for argv in (["--robot", "bench", "--robot-ip", "192.168.2.1", "--robot-bind", "192.168.2.2"],
                     ["--robot", "bench", "--wheels-off-floor", "--robot-ip", "192.168.2.1"]):
            with self.assertRaises(SystemExit):
                cs.build_robot(self.args(*argv), link_factory=lambda ip, bind: self.fail("no link expected"))

    def test_bench_mode_is_never_taken_from_the_environment(self):
        import os
        old = dict(os.environ)
        try:
            os.environ["TIRI_ROBOT"] = "bench"
            self.assertEqual(self.args().robot, "sim")
        finally:
            os.environ.clear()
            os.environ.update(old)

    def test_bench_builds_a_robot_with_the_given_link(self):
        made = []
        robot = cs.build_robot(self.args("--robot", "bench", "--wheels-off-floor", "--robot-ip", "192.168.2.1",
                                         "--robot-bind", "192.168.2.2"),
                               link_factory=lambda ip, bind: made.append((ip, bind)) or bench.RobotLink())
        self.assertEqual(made, [("192.168.2.1", "192.168.2.2")])
        self.assertEqual(robot.source, "robot-bench")


class LoopbackTests(unittest.TestCase):
    """Real UDP and TCP discovery on 127.0.0.1 against the fake robot."""

    def test_stop_reaches_the_robot_over_udp(self):
        fake = LoopbackSumo(watchdog_seconds=None)
        try:
            link = UdpLink("127.0.0.1", "127.0.0.1", fake.discovery_port, allow_loopback=True)
            robot = BenchRobot(link)
            ctl = cs.Controller(seed=1, robot=robot)
            ctl.start()
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline and not fake.robot.moving:
                ctl.set_deadman("a", True)
                ctl.tick()
                time.sleep(cs.TICK_SECONDS)
            self.assertTrue(fake.robot.moving, ctl.status()["safety"])
            ctl.stop("emergency-stop", "api")
            time.sleep(0.2)
            self.assertFalse(fake.robot.moving)
            robot.close()
        finally:
            fake.close()


if __name__ == "__main__":
    unittest.main()
