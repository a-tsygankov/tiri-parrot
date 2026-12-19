import io
import unittest
from contextlib import redirect_stdout
from unittest import mock

from tiri_parrot import stop_harness
from tiri_parrot.stop_harness import CASES, loopback, simulate


class SimulatedStopTests(unittest.TestCase):
    def test_explicit_stop_is_spin_down_only(self):
        for watchdog in (0.3, None):
            with self.subTest(watchdog=watchdog):
                result = simulate("explicit-stop", watchdog_seconds=watchdog)
                self.assertTrue(result["moving_at_fault"])
                self.assertEqual((result["stop_cause"], result["stop_latency_s"]), ("command", 0.1))
                self.assertEqual(result["host_latch_reason"], "operator-stop")

    def test_silence_stops_only_through_a_watchdog(self):
        for case in ("link-drop", "process-kill"):
            with self.subTest(case=case):
                stopped = simulate(case, watchdog_seconds=0.3)
                self.assertEqual(stopped["stop_cause"], "watchdog")
                self.assertTrue(stopped["within_budget"])
                # The last frame arrived one command period before the fault.
                self.assertAlmostEqual(stopped["stop_latency_s"], 0.3 - 0.05 + 0.1, places=3)
                runaway = simulate(case, watchdog_seconds=None)
                self.assertIsNone(runaway["stop_latency_s"])
                self.assertFalse(runaway["within_budget"])

    def test_slow_watchdog_fails_budget(self):
        self.assertFalse(simulate("process-kill", watchdog_seconds=1.0)["within_budget"])

    def test_deterministic(self):
        for case in CASES:
            with self.subTest(case=case):
                self.assertEqual(simulate(case), simulate(case))

    def test_unknown_case(self):
        with self.assertRaises(ValueError):
            simulate("jump")

    def test_cli_default_is_simulation(self):
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.object(stop_harness, "loopback", side_effect=AssertionError):
            self.assertEqual(stop_harness.main([]), 0)
        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), len(CASES) * len(stop_harness.WATCHDOG_HYPOTHESES))
        self.assertTrue(all('"evidence": "simulation"' in line for line in lines))

    def test_live_kill_requires_flags_and_confirmation(self):
        with redirect_stdout(io.StringIO()), mock.patch("sys.stderr"), self.assertRaises(SystemExit):
            stop_harness.main(["--live-process-kill", "--robot", "192.168.2.1", "--bind", "192.168.2.10"])
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.object(stop_harness, "live_process_kill",
                                                     side_effect=AssertionError("ran")):
            code = stop_harness.main(["--live-process-kill", "--robot", "192.168.2.1", "--bind", "192.168.2.10",
                                      "--wheels-off-floor"], input_fn=lambda _prompt: "")
        self.assertEqual(code, 1)
        self.assertIn("not-confirmed", out.getvalue())


class LoopbackStopTests(unittest.TestCase):
    """Real sockets on 127.0.0.1 and a real killed child process; robot is still fake."""

    def test_process_kill(self):
        with_watchdog = loopback("process-kill", watchdog_seconds=0.3, horizon=1.0)
        self.assertTrue(with_watchdog["moving_at_fault"])
        self.assertNotEqual(with_watchdog["child_exitcode"], 0)
        self.assertEqual(with_watchdog["stop_cause"], "watchdog")
        self.assertLess(with_watchdog["last_command_after_fault_s"], 0.05)
        without = loopback("process-kill", watchdog_seconds=None, horizon=1.0)
        self.assertTrue(without["moving_at_fault"])
        self.assertIsNone(without["stop_latency_s"])

    def test_explicit_stop(self):
        result = loopback("explicit-stop", watchdog_seconds=None, horizon=0.5)
        self.assertTrue(result["moving_at_fault"])
        self.assertEqual(result["stop_cause"], "command")
        self.assertEqual(result["child_exitcode"], 0)


if __name__ == "__main__":
    unittest.main()
