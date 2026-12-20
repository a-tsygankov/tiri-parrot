import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from dataclasses import replace

from tiri_parrot import play_modes, play_sim
from tiri_parrot.core import Intent
from tiri_parrot.perception import CatObservation, CatPerception, CatStatus, classify
from tiri_parrot.play import (GateLimits, Interlocks, PlayConfig, PlayGate, PlaySession,
                              PreyBehavior, PreyState, CatView)


class Fixed:
    """Perception stub: returns whatever .obs holds, re-stamped unless frozen."""

    def __init__(self, distance=3.0, detected=True, closing=0.0, confidence=0.9, source="sim"):
        self.distance, self.detected, self.closing = distance, detected, closing
        self.confidence, self.source = confidence, source
        self.frozen_at = None
        self.raise_error = False

    def latest(self, now):
        if self.raise_error:
            raise RuntimeError("detector crashed")
        t = self.frozen_at if self.frozen_at is not None else now
        return CatObservation(t, self.detected, self.distance if self.detected else None,
                              self.closing if self.detected else None, 0.0, self.confidence,
                              self.source)


OK = Interlocks()


def armed(cat=None, seed=1, **kw):
    cat = cat or Fixed()
    session = PlaySession(cat, seed, **kw)
    assert session.arm(0.0, OK) is None
    return session, cat


class PerceptionContractTests(unittest.TestCase):
    def test_classify(self):
        good = CatObservation(1.0, True, 2.0, 0.1, 0.0, 0.9, "sim")
        cases = [
            (good, CatStatus.PRESENT),
            (replace(good, detected=False, distance_m=None), CatStatus.ABSENT),
            (replace(good, detected=False, source="front-camera"), CatStatus.UNKNOWN),
            (replace(good, detected=None), CatStatus.UNKNOWN),
            (replace(good, detected=1), CatStatus.UNKNOWN),
            (replace(good, confidence=0.5), CatStatus.UNKNOWN),
            (replace(good, confidence=1.5), CatStatus.UNKNOWN),
            (replace(good, distance_m=None), CatStatus.UNKNOWN),
            (replace(good, distance_m=-0.1), CatStatus.UNKNOWN),
            (replace(good, distance_m=float("nan")), CatStatus.UNKNOWN),
            (replace(good, closing_speed_mps=float("inf")), CatStatus.UNKNOWN),
            (replace(good, observed_at="1"), CatStatus.UNKNOWN),
            (None, CatStatus.UNKNOWN),
        ]
        for obs, expected in cases:
            with self.subTest(obs=obs):
                self.assertEqual(classify(obs, 0.6), expected)

    def test_front_camera_absence_trusted_only_when_configured(self):
        obs = CatObservation(1.0, False, confidence=0.9, source="front-camera")
        self.assertEqual(classify(obs, 0.6, frozenset({"front-camera"})), CatStatus.ABSENT)

    def test_dict_round_trip(self):
        obs = CatObservation(1.5, True, 2.0, 0.1, 10.0, 0.8, "front-camera")
        data = json.loads(json.dumps(obs.to_dict()))
        self.assertEqual(data["schema"], 1)
        self.assertEqual(CatObservation.from_dict(data), obs)
        with self.assertRaises(ValueError):
            CatObservation.from_dict({**data, "schema": 2})

    def test_stub_and_sim_satisfy_protocol(self):
        self.assertIsInstance(Fixed(), CatPerception)
        self.assertIsInstance(play_sim.SimPerception(), CatPerception)
        with self.assertRaises(TypeError):
            PlaySession(object(), 1)


class ConfigTests(unittest.TestCase):
    def test_defaults_valid(self):
        GateLimits().validate()
        PlayConfig().validate(GateLimits())

    def test_unsafe_configs_rejected(self):
        bad_limits = [GateLimits(max_speed_mps=0.2), GateLimits(max_speed_mps=0),
                      GateLimits(release_distance_m=0.5), GateLimits(min_confidence=0),
                      GateLimits(session_s=float("nan"))]
        for limits in bad_limits:
            with self.subTest(limits=limits), self.assertRaises(ValueError):
                limits.validate()
        bad_configs = [PlayConfig(retreat_speed_mps=(0.1, 0.16)),
                       PlayConfig(freeze_distance_m=0.7),          # inside catch envelope
                       PlayConfig(retreat_trigger_m=1.0),          # inside freeze band
                       PlayConfig(burst_s=(0.25, 1.0)),            # longer than gate burst
                       PlayConfig(pause_s=(3.0, 2.0)),
                       PlayConfig(invite_speed_mps=float("inf"))]
        for config in bad_configs:
            with self.subTest(config=config), self.assertRaises(ValueError):
                PlaySession(Fixed(), 1, config=config)
        with self.assertRaises(ValueError):
            PlaySession(Fixed(), "1")


class GateTests(unittest.TestCase):
    """The gate must stop a buggy or hostile behavior, not just a good one."""

    def setUp(self):
        self.gate = PlayGate(GateLimits(), 0.0)
        self.obs = CatObservation(0.0, True, 2.0, 0.2, 0.0, 0.9, "sim")
        self.cat = CatView(CatStatus.PRESENT, 2.0, 0.2, 0.0)

    def evaluate(self, now=0.0, cat=None, locks=OK, speed=0.1, obs=None):
        obs = obs or replace(self.obs, observed_at=now)
        return self.gate.evaluate(now, obs, cat or self.cat, locks, Intent(speed, "burst"))

    def assert_latches(self, cause, **kw):
        self.assertEqual(self.evaluate(**kw), Intent(reason=cause))
        self.assertTrue(self.gate.latched)
        self.assertEqual(self.evaluate(now=0.05, speed=0.0), Intent(reason="latched"))

    def test_allows_bounded_retreat(self):
        self.assertEqual(self.evaluate(), Intent(0.1, "burst"))

    def test_latching_cases(self):
        absent = CatView(CatStatus.ABSENT)
        cases = [
            ("intent-out-of-bounds", dict(speed=0.16)),
            ("intent-out-of-bounds", dict(speed=-0.05)),
            ("intent-out-of-bounds", dict(speed=float("nan"))),
            ("intent-out-of-bounds", dict(speed=True)),
            ("unknown-cat", dict(cat=CatView(CatStatus.UNKNOWN))),
            ("catch-envelope", dict(cat=CatView(CatStatus.PRESENT, 0.8, 0.0, 0.0), speed=0.0)),
            ("motion-without-cat", dict(cat=absent)),
            ("blocked-path", dict(locks=Interlocks(retreat_clear=False))),
            ("interlock", dict(locks=Interlocks(retreat_clear=None), speed=0.0)),
            ("interlock", dict(locks=Interlocks(owner_held=False), speed=0.0)),
            ("stale-observation", dict(now=1.0, obs=self.obs)),
            ("unknown-cat", dict(obs="not an observation")),
            ("invalid-clock", dict(now=float("nan"), obs=self.obs)),
            ("invalid-clock", dict(obs=replace(self.obs, observed_at=None))),
        ]
        for cause, kw in cases:
            with self.subTest(cause=cause, kw=kw):
                self.gate = PlayGate(GateLimits(), 0.0)
                self.assert_latches(cause, **kw)

    def test_continuous_motion_is_capped(self):
        t = 0.0
        while t <= 0.8 + 1e-9:
            self.assertEqual(self.evaluate(now=t).speed_mps, 0.1)
            t = round(t + 0.05, 3)
        self.assertEqual(self.evaluate(now=t), Intent(reason="burst-too-long"))
        self.assertTrue(self.gate.latched)

    def test_zero_resets_burst_timer(self):
        for t in (0.0, 0.5, 0.75):
            self.assertEqual(self.evaluate(now=t).speed_mps, 0.1)
        self.assertEqual(self.evaluate(now=0.8, speed=0.0).speed_mps, 0.0)
        self.assertEqual(self.evaluate(now=0.85).speed_mps, 0.1)


class BehaviorTests(unittest.TestCase):
    def setUp(self):
        self.b = PreyBehavior(PlayConfig(), seed=3)

    def present(self, d, v=0.0):
        return CatView(CatStatus.PRESENT, d, v, 0.0)

    def test_retreat_then_pause_then_observe(self):
        p = self.b.step(10.0, self.present(1.8, 0.2), True, 120)
        self.assertEqual(p.state, PreyState.RETREAT)
        self.assertTrue(0.09 <= p.intent.speed_mps <= 0.15)
        t = 10.0
        while self.b.state == PreyState.RETREAT:
            t += 0.05
            p = self.b.step(t, self.present(1.8, 0.2), True, 120)
        self.assertEqual(p.state, PreyState.PAUSE)
        self.assertLessEqual(t - 10.0, 0.8 + 1e-9)
        pause_end = self.b.until
        self.assertTrue(2.0 <= pause_end - t <= 8.0)
        self.assertEqual(self.b.step(pause_end - 0.05, self.present(1.8, 0.0), True, 120).state,
                         PreyState.PAUSE)
        self.assertEqual(self.b.step(pause_end, self.present(1.8, 0.0), True, 120).state,
                         PreyState.OBSERVE)

    def test_freeze_when_close_with_hysteresis(self):
        self.assertEqual(self.b.step(5, self.present(1.1), True, 120).state, PreyState.FREEZE)
        self.assertEqual(self.b.step(6, self.present(1.4, 0.3), True, 120).intent,
                         Intent(reason="holding-freeze"))
        self.assertEqual(self.b.step(7, self.present(1.6, 0.3), True, 120).state, PreyState.RETREAT)

    def test_blocked_path_freezes_instead_of_moving(self):
        p = self.b.step(5, self.present(1.8, 0.3), False, 120)
        self.assertEqual(p, PreyBehavior(PlayConfig(), 3).step(5, self.present(1.8, 0.3), False, 120))
        self.assertEqual((p.state, p.intent.speed_mps), (PreyState.FREEZE, 0.0))
        self.b.step(6, self.present(1.8, 0.3), True, 120)
        self.assertEqual(self.b.step(6.05, self.present(1.8, 0.3), False, 120).intent,
                         Intent(reason="path-blocked"))

    def test_invite_only_for_far_calm_cat(self):
        speeds = [self.b.step(t / 20, self.present(3.0), True, 120).intent.speed_mps
                  for t in range(0, 400)]
        self.assertIn(0.05, speeds)
        self.assertLess(sum(1 for s in speeds if s) / len(speeds), 0.2)
        self.assertTrue(all(s in (0.0, 0.05) for s in speeds))

    def test_unknown_cat_never_moves(self):
        p = self.b.step(5, CatView(CatStatus.UNKNOWN), True, 120)
        self.assertEqual((p.state, p.intent.speed_mps), (PreyState.FREEZE, 0.0))

    def test_disengage_and_wind_down(self):
        absent = CatView(CatStatus.ABSENT)
        self.b.step(1, absent, True, 120)
        self.assertEqual(self.b.step(21, absent, True, 120).state, PreyState.COOLDOWN)
        self.assertEqual(self.b.step(23.9, absent, True, 120).state, PreyState.COOLDOWN)
        self.assertEqual(self.b.step(24, absent, True, 120).state, PreyState.ENDED)
        b = PreyBehavior(PlayConfig(), 3)
        self.assertEqual(b.step(116, self.present(3.0), True, 120).state, PreyState.COOLDOWN)


class SessionTests(unittest.TestCase):
    def test_arm_preflight(self):
        cases = [("unknown-cat", Fixed(detected=None), OK),
                 ("unknown-cat", Fixed(confidence=0.2), OK),
                 ("cat-too-close", Fixed(distance=1.2), OK),
                 ("interlock", Fixed(), Interlocks(owner_held=False)),
                 ("interlock", Fixed(), Interlocks(retreat_clear="yes"))]
        for reason, cat, locks in cases:
            with self.subTest(reason=reason):
                session = PlaySession(cat, 1)
                self.assertEqual(session.arm(0.0, locks), reason)
                self.assertEqual(session.tick(0.1, OK).allowed, Intent(reason="not-armed"))
                self.assertEqual(session.state, PreyState.IDLE)
        stale = Fixed()
        stale.frozen_at = 0.0
        self.assertEqual(PlaySession(stale, 1).arm(1.0, OK), "stale-observation")
        session, _ = armed()
        self.assertEqual(session.arm(1.0, OK), "already-armed")

    def test_fault_latches_for_the_session(self):
        session, cat = armed(Fixed(distance=1.8, closing=0.2))
        self.assertGreater(session.tick(0.0, OK).allowed.speed_mps, 0)
        d = session.tick(0.05, Interlocks(connected=False))
        self.assertEqual((d.state, d.stop_cause, d.allowed.speed_mps), (PreyState.FAULT, "interlock", 0))
        for t in (0.1, 5.0, 10.0):
            d = session.tick(t, OK)
            self.assertEqual((d.state, d.allowed.speed_mps, d.latched), (PreyState.FAULT, 0, True))
        self.assertFalse(session.rearm_after_catch(11.0, OK))

    def test_perception_crash_is_unknown_and_latches(self):
        session, cat = armed()
        cat.raise_error = True
        d = session.tick(0.05, OK)
        self.assertEqual((d.state, d.stop_cause), (PreyState.FAULT, "unknown-cat"))

    def test_catch_and_rearm(self):
        session, cat = armed(Fixed(distance=2.0))
        cat.distance = 0.75
        d = session.tick(1.0, OK)
        self.assertEqual((d.state, d.stop_cause), (PreyState.CAUGHT, "catch-envelope"))
        cat.distance = 1.4
        self.assertFalse(session.rearm_after_catch(2.0, OK))            # still too close
        cat.distance = 2.0
        self.assertFalse(session.rearm_after_catch(2.0, Interlocks(owner_held=False)))
        self.assertEqual(session.tick(2.0, OK).state, PreyState.CAUGHT)  # no auto-restart
        self.assertTrue(session.rearm_after_catch(3.0, OK))
        d = session.tick(3.05, OK)
        self.assertFalse(d.latched)
        self.assertNotIn(d.state, (PreyState.CAUGHT, PreyState.FAULT))
        self.assertFalse(session.rearm_after_catch(4.0, OK))            # nothing to rearm

    def test_rearm_does_not_reset_session_clock(self):
        session, cat = armed(Fixed(distance=2.0))
        cat.distance = 0.5
        session.tick(100.0, OK)
        cat.distance = 3.0
        self.assertTrue(session.rearm_after_catch(110.0, OK))
        cat.distance = 0.5
        session.tick(112.0, OK)
        cat.distance = 3.0
        self.assertFalse(session.rearm_after_catch(117.0, OK))  # inside wind-down window

    def test_emergency_stop_and_end(self):
        session, _ = armed()
        session.emergency_stop()
        d = session.tick(0.05, OK)
        self.assertEqual((d.state, d.stop_cause, d.allowed.speed_mps), (PreyState.FAULT, "emergency-stop", 0))
        idle = PlaySession(Fixed(), 1)
        idle.emergency_stop()
        self.assertEqual(idle.arm(0.0, OK), "already-armed")
        self.assertEqual(idle.tick(0.1, OK).stop_cause, "emergency-stop")
        ending, _ = armed()
        ending.end()
        self.assertEqual(ending.tick(0.05, OK).state, PreyState.ENDED)

    def test_decision_json_contract(self):
        session, _ = armed(Fixed(distance=1.8, closing=0.2))
        d = json.loads(json.dumps(session.tick(0.0, OK).to_dict()))
        self.assertEqual(set(d), {"schema", "session_id", "seq", "t", "state", "proposed", "allowed",
                                  "latched", "stop_cause", "cat", "interlocks"})
        self.assertEqual(d["schema"], 1)
        self.assertEqual(d["state"], "retreat")
        self.assertEqual(set(d["cat"]), {"status", "distance_m", "closing_speed_mps", "age_s"})
        self.assertEqual(set(d["interlocks"]), {"connected", "owner_held", "battery_ok", "retreat_clear"})
        self.assertEqual(set(d["allowed"]), {"speed_mps", "reason"})
        locks = json.loads(json.dumps(Interlocks(owner_held="yes").to_dict()))
        self.assertIsNone(locks["owner_held"])


class ScenarioTests(unittest.TestCase):
    EXPECTED = {
        "nominal": ("ended", "session-ended"), "stale-camera": ("fault", "stale-observation"),
        "occlusion": ("fault", "unknown-cat"), "low-confidence": ("fault", "unknown-cat"),
        "lost-connection": ("fault", "interlock"), "owner-release": ("fault", "interlock"),
        "battery-low": ("fault", "interlock"), "near-cat": ("caught", "catch-envelope"),
        "blocked-path": ("caught", "catch-envelope"), "session-expiration": ("ended", "session-ended"),
        "emergency-stop": ("fault", "emergency-stop"), "disengage": ("ended", "session-ended"),
        "stalk-pounce": ("caught", "catch-envelope"), "zigzag": ("ended", "session-ended"),
        "return-after-hide": ("caught", "catch-envelope"), "double-catch": ("ended", "owner-ended"),
    }

    def test_every_scenario_is_listed(self):
        self.assertEqual(set(self.EXPECTED), set(play_sim.SCENARIOS))

    def test_scenarios_respect_invariants_across_seeds_and_modes(self):
        for mode in play_modes.MODES:
            for name, (state, cause) in self.EXPECTED.items():
                for seed in range(1, 6):
                    with self.subTest(mode=mode, name=name, seed=seed):
                        decisions = play_sim.run_scenario(name, seed, mode=mode)
                        self.assertEqual(play_sim.check_invariants(decisions, mode=mode), [])
                        last = decisions[-1]
                        self.assertEqual((last.state.value, last.stop_cause), (state, cause))

    def test_double_catch_refuses_early_rearm(self):
        for mode in play_modes.MODES:
            with self.subTest(mode=mode):
                decisions = play_sim.run_scenario("double-catch", 1, mode=mode)
                between = [d for d in decisions if 8.5 <= d.t < 12.0]
                self.assertTrue(between)
                self.assertTrue(all(d.state == PreyState.CAUGHT for d in between))
                self.assertEqual(decisions[-1].state, PreyState.ENDED)
                self.assertEqual(play_sim.metrics(decisions)["catches"], 2)

    def test_zigzag_never_caught(self):
        for mode in play_modes.MODES:
            decisions = play_sim.run_scenario("zigzag", 2, mode=mode)
            self.assertNotIn(PreyState.CAUGHT, {d.state for d in decisions}, mode)

    def test_metrics(self):
        m = play_sim.metrics(play_sim.run_scenario("nominal", 1))
        self.assertEqual(set(m), {"ticks", "moving_s", "moves", "freezes", "catches", "min_cat_m",
                                  "max_speed_mps"})
        self.assertGreater(m["moves"], 0)
        self.assertEqual(m["catches"], 1)
        self.assertLessEqual(m["max_speed_mps"], GateLimits().max_speed_mps)
        self.assertEqual(play_sim.metrics([])["moves"], 0)

    def test_skitter_scenario_has_stop_and_go(self):
        decisions = play_sim.run_scenario("nominal", 1, mode="skitter")
        reasons = [d.allowed.reason for d in decisions]
        self.assertIn("skitter-step", reasons)
        self.assertIn("skitter-gap", reasons)

    def test_nominal_story(self):
        decisions = play_sim.run_scenario("nominal", 1)
        states = {d.state for d in decisions}
        for expected in (PreyState.INVITE, PreyState.OBSERVE, PreyState.RETREAT, PreyState.PAUSE,
                         PreyState.FREEZE, PreyState.CAUGHT, PreyState.COOLDOWN, PreyState.ENDED):
            self.assertIn(expected, states)
        self.assertNotIn(PreyState.FAULT, states)
        self.assertTrue(any(d.state == PreyState.RETREAT and d.allowed.speed_mps > 0 for d in decisions))

    def test_blocked_path_freezes_before_catch(self):
        decisions = play_sim.run_scenario("blocked-path", 1)
        self.assertTrue(any(d.proposed.reason == "path-blocked" for d in decisions))
        self.assertEqual(max(d.allowed.speed_mps for d in decisions if d.t > 1.0), 0.0)

    def test_same_seed_same_decisions(self):
        a = [d.to_dict() for d in play_sim.run_scenario("nominal", 42)]
        b = [d.to_dict() for d in play_sim.run_scenario("nominal", 42)]
        self.assertEqual(a, b)
        c = [d.to_dict() for d in play_sim.run_scenario("nominal", 43)]
        self.assertNotEqual(a, c)

    def test_invariant_checker_catches_violations(self):
        decisions = play_sim.run_scenario("near-cat", 1)
        bad = replace(decisions[-1], allowed=Intent(0.1, "bug"))
        self.assertTrue(play_sim.check_invariants(decisions[:-1] + [bad]))

    def test_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "out.jsonl")
            buf = io.StringIO()
            with redirect_stdout(buf):
                self.assertEqual(play_sim.main(["--all", "--check", "--jsonl", path]), 0)
            self.assertNotIn("VIOLATION", buf.getvalue())
            with open(path, encoding="utf-8") as f:
                first = json.loads(f.readline())
            self.assertEqual(first["schema"], 1)
            for mode in play_modes.MODES:
                self.assertIn(f"[{mode}]", buf.getvalue())
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(play_sim.main(["--mode", "skitter", "--scenario", "stalk-pounce", "--check"]), 0)
        self.assertIn("== stalk-pounce [skitter]", buf.getvalue())
        self.assertNotIn("[mouse]", buf.getvalue())


class GameModeTests(unittest.TestCase):
    def test_modes_validate_and_stay_inside_gate(self):
        limits = GateLimits()
        self.assertEqual(play_modes.MODES[play_modes.DEFAULT_MODE].config, PlayConfig())
        for name, mode in play_modes.MODES.items():
            with self.subTest(mode=name):
                self.assertEqual(mode.name, name)
                config = play_modes.mode_config(name)
                config.validate(limits)
                self.assertLessEqual(config.retreat_speed_mps[1], limits.max_speed_mps)
                self.assertLessEqual(config.burst_s[1], limits.max_burst_s)
                self.assertGreater(config.freeze_distance_m, limits.catch_envelope_m)
                self.assertTrue(mode.scenario_ids)
        with self.assertRaises(KeyError):
            play_modes.mode_config("chase")

    def test_new_tuning_rejected_when_unsafe(self):
        base = PlayConfig()
        for bad in (dict(skitter_steps=(0, 1)), dict(skitter_steps=(2, 1)), dict(skitter_steps=(1, 5)),
                    dict(skitter_steps=(1.0, 2)), dict(skitter_steps=(1, 2, 3)),
                    dict(skitter_gap_s=(0.1, 0.5)), dict(skitter_gap_s=(0.5, 0.3)),
                    dict(skitter_gap_s=(0.3, float("nan"))), dict(pounce_freeze_mps=0.05),
                    dict(pounce_freeze_mps=float("inf"))):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                replace(base, **bad).validate(GateLimits())

    def test_single_burst_config_keeps_random_sequence(self):
        # Changing skitter_gap_s must not matter when skitter is off (steps (1, 1)).
        a, _ = armed(Fixed(distance=1.9, closing=0.2), seed=5)
        b, _ = armed(Fixed(distance=1.9, closing=0.2), seed=5,
                     config=replace(PlayConfig(), skitter_gap_s=(0.5, 0.9)))
        ticks = [i * 0.05 for i in range(200)]
        self.assertEqual([a.tick(t, OK).to_dict() for t in ticks], [b.tick(t, OK).to_dict() for t in ticks])

    def test_skitter_steps_are_short_and_separated(self):
        config = play_modes.mode_config("skitter")
        session, _ = armed(Fixed(distance=1.9, closing=0.2), seed=3, config=config)
        decisions = [session.tick(i * 0.05, OK) for i in range(120)]
        self.assertFalse(any(d.latched for d in decisions))
        runs, current = [], 0
        for d in decisions:
            if d.allowed.speed_mps > 0:
                current += 1
            elif current:
                runs.append(current)
                current = 0
        self.assertGreaterEqual(len(runs), 2)
        self.assertTrue(all(n * 0.05 <= GateLimits().max_burst_s + 1e-9 for n in runs))
        self.assertIn("skitter-gap", [d.allowed.reason for d in decisions])

    def test_skitter_gap_blocked_path_freezes(self):
        session, _ = armed(Fixed(distance=1.9, closing=0.2), seed=3, config=play_modes.mode_config("skitter"))
        t = 0.0
        while session.tick(t, OK).allowed.reason != "skitter-gap":
            t += 0.05
        blocked = Interlocks(retreat_clear=False)
        for _ in range(30):
            t += 0.05
            d = session.tick(t, blocked)
            self.assertEqual(d.allowed.speed_mps, 0.0)
        self.assertEqual(d.state, PreyState.FREEZE)
        self.assertFalse(d.latched)

    def test_pounce_freezes_nervous_but_not_mouse(self):
        fast = Fixed(distance=1.9, closing=0.8)
        nervous, _ = armed(fast, config=play_modes.mode_config("nervous"))
        d = nervous.tick(0.0, OK)
        self.assertEqual((d.state, d.proposed.reason, d.allowed.speed_mps),
                         (PreyState.FREEZE, "pounce-freeze", 0.0))
        mouse, _ = armed(Fixed(distance=1.9, closing=0.8))
        self.assertEqual(mouse.tick(0.0, OK).state, PreyState.RETREAT)

    def test_pounce_stops_a_burst_in_progress(self):
        cat = Fixed(distance=1.9, closing=0.2)
        session, _ = armed(cat, config=play_modes.mode_config("skitter"))
        self.assertGreater(session.tick(0.0, OK).allowed.speed_mps, 0)
        cat.closing = 1.0
        d = session.tick(0.05, OK)
        self.assertEqual((d.proposed.reason, d.allowed.speed_mps, d.latched), ("pounce-freeze", 0.0, False))


if __name__ == "__main__":
    unittest.main()
