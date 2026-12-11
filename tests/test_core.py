import unittest
from dataclasses import replace
from tiri_parrot.core import Intent, Mode, Observation, Simulator

class SimulationTests(unittest.TestCase):
    def setUp(self):
        self.sim = Simulator(Mode.RUNAWAY, 0.0)
        self.obs = Observation(0.0, 0.0, 1.5, True)

    def test_retreat_and_pause(self):
        self.assertEqual(self.sim.tick(self.obs), Intent(0.15, "retreat-burst"))
        self.assertEqual(self.sim.tick(replace(self.obs, now=1, observed_at=1)).speed_mps, 0)

    def test_close_catch_latches(self):
        self.assertEqual(self.sim.tick(replace(self.obs, cat_distance_m=0.8)).reason, "freeze-for-catch")
        self.assertEqual(self.sim.tick(self.obs).reason, "latched")

    def test_fail_closed(self):
        for changes in (dict(connected=False), dict(owner_held=False), dict(battery_ok=False),
                        dict(cat_distance_m=None), dict(cat_distance_m=float("nan")),
                        dict(retreat_clear=False), dict(observed_at=-1), dict(observed_at=1),
                        dict(now=float("nan")), dict(now=-1), dict(now=120, observed_at=120)):
            with self.subTest(changes=changes):
                sim = Simulator(Mode.RUNAWAY, 0)
                self.assertEqual(sim.tick(replace(self.obs, **changes)).speed_mps, 0)
                self.assertTrue(sim.latched)
                self.assertEqual(sim.tick(self.obs).speed_mps, 0)

    def test_nervous_speed(self):
        sim = Simulator(Mode.NERVOUS, 0)
        self.assertEqual(sim.tick(self.obs).speed_mps, 0.05)

    def test_explicit_stop(self):
        self.sim.stop("owner-stop")
        self.assertEqual(self.sim.tick(self.obs).reason, "latched")

    def test_replay_determinism(self):
        events = [replace(self.obs, now=t, observed_at=t) for t in (0, 0.2, 0.7, 4.0)]
        a, b = Simulator(Mode.RUNAWAY, 0), Simulator(Mode.RUNAWAY, 0)
        self.assertEqual([a.tick(e) for e in events], [b.tick(e) for e in events])

if __name__ == "__main__":
    unittest.main()
