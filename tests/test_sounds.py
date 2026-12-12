import contextlib
import io
import json
import math
import os
import tempfile
import unittest
import wave

from tiri_parrot import sounds
from tiri_parrot.core import Intent
from tiri_parrot.perception import CatStatus
from tiri_parrot.play import CatView, Decision, Interlocks, PreyState
from tiri_parrot.play_sim import SCENARIOS, run_scenario
from tiri_parrot.sound_cues import (DEFAULT_RULES, SILENT_STATES, STOP_STATES, AudioBackend,
                                    CueRule, MemoryBackend, NullBackend, SoundDirector,
                                    cue_timeline)


def goertzel_power(xs, rate, f):
    w = 2 * math.pi * f / rate
    c = 2 * math.cos(w)
    s1 = s2 = 0.0
    for x in xs:
        s1, s2 = x + c * s1 - s2, s1
    return s1 * s1 + s2 * s2 - c * s1 * s2


class ClipTests(unittest.TestCase):
    def test_library_is_within_limits_at_every_rate(self):
        for rate in sounds.SUPPORTED_RATES:
            lib = sounds.make_library(1, rate=rate, variants=2)
            self.assertEqual(len(lib), 2 * len(sounds.KINDS))
            for clip in lib.values():
                self.assertEqual(sounds.check_clip(clip), [], clip.name)
                self.assertAlmostEqual(clip.peak_dbfs(), sounds.DEFAULT_PEAK_DBFS, places=1)

    def test_peak_cannot_exceed_hard_ceiling(self):
        clip = sounds.make_clip("squeak", 1, peak_dbfs=0.0)
        self.assertLessEqual(clip.peak_dbfs(), sounds.HARD_MAX_PEAK_DBFS + 0.01)
        for bad in (float("nan"), float("inf"), "loud"):
            with self.assertRaises(ValueError):
                sounds.make_clip("chirp", 1, peak_dbfs=bad)

    def test_rejects_unknown_kind_rate_and_variant_count(self):
        with self.assertRaises(ValueError):
            sounds.make_clip("bark", 1)
        with self.assertRaises(ValueError):
            sounds.make_clip("chirp", 1, rate=8000)
        with self.assertRaises(ValueError):
            sounds.make_library(1, variants=0)

    def test_deterministic_for_seed(self):
        a = sounds.make_library(7, variants=1)
        b = sounds.make_library(7, variants=1)
        c = sounds.make_library(8, variants=1)
        self.assertEqual({k: v.wav_bytes() for k, v in a.items()},
                         {k: v.wav_bytes() for k, v in b.items()})
        self.assertNotEqual(a["chirp-1"].wav_bytes(), c["chirp-1"].wav_bytes())

    def test_tonal_energy_sits_in_band(self):
        # At 48 kHz there is room above 7 kHz; tonal clips must not use it.
        for kind in ("chirp", "trill", "squeak"):
            clip = sounds.make_clip(kind, 3, rate=48000)
            xs = clip.samples
            inside = max(goertzel_power(xs, 48000, f) for f in range(2000, 7001, 250))
            above = max(goertzel_power(xs, 48000, f) for f in (9000, 12000, 16000, 20000))
            self.assertLess(above, inside * 1e-3, kind)

    def test_check_clip_flags_hard_onset_and_loudness(self):
        n = 1600
        hard = sounds.Clip("x", "chirp", 16000, tuple([0.9] * n))
        problems = " ".join(sounds.check_clip(hard))
        self.assertIn("peak", problems)
        self.assertIn("onset", problems)
        self.assertIn("tail", problems)

    def test_wav_and_manifest(self):
        with tempfile.TemporaryDirectory() as d:
            with contextlib.redirect_stdout(io.StringIO()):
                rc = sounds.main(["--out", d, "--variants", "1", "--check"])
            self.assertEqual(rc, 0)
            with open(os.path.join(d, "manifest.json"), encoding="utf-8") as f:
                manifest = json.load(f)
            self.assertEqual(len(manifest["clips"]), len(sounds.KINDS))
            for e in manifest["clips"]:
                with wave.open(os.path.join(d, e["file"])) as w:
                    self.assertEqual((w.getnchannels(), w.getsampwidth(), w.getframerate()),
                                     (1, 2, 16000))
                    self.assertAlmostEqual(w.getnframes() / 16000, e["duration_s"], places=2)


def decision(state, t, latched=False):
    cat = CatView(CatStatus.PRESENT, 3.0, 0.0, 0.0)
    return Decision("test", 1, t, state, Intent(), Intent(), latched, None, cat, Interlocks())


class DirectorTests(unittest.TestCase):
    def setUp(self):
        self.lib = sounds.make_library(1, variants=1)
        self.backend = MemoryBackend()
        self.director = SoundDirector(self.lib, self.backend, seed=1)

    def test_backends_implement_protocol(self):
        self.assertIsInstance(NullBackend(), AudioBackend)
        self.assertIsInstance(MemoryBackend(), AudioBackend)
        with self.assertRaises(TypeError):
            SoundDirector(self.lib, object(), seed=1)

    def test_muted_by_default(self):
        cue = self.director.on_decision(decision(PreyState.CAUGHT, 1.0))
        self.assertEqual((cue.action, cue.reason), ("none", "muted"))
        self.assertEqual(self.backend.calls, [])

    def test_caught_plays_one_squeak_then_nothing(self):
        self.director.unmute()
        cue = self.director.on_decision(decision(PreyState.CAUGHT, 1.0, latched=True))
        self.assertEqual((cue.action, cue.clip), ("play", "squeak-1"))
        for i in range(1, 200):
            self.assertNotEqual(self.director.on_decision(
                decision(PreyState.CAUGHT, 1.0 + i * 0.05, latched=True)).action, "play")

    def test_stop_states_stop_and_never_play(self):
        self.director.unmute()
        for state in SILENT_STATES:
            self.backend.calls.clear()
            self.director.on_decision(decision(PreyState.CAUGHT, 0.0))
            cue = self.director.on_decision(decision(state, 0.05))
            expected = "stop" if state in STOP_STATES else "none"
            self.assertEqual(cue.action, expected, state)
            for i in range(2, 400):
                self.assertNotEqual(self.director.on_decision(decision(state, i * 0.05)).action,
                                    "play", state)

    def test_latched_fault_stops(self):
        self.director.unmute()
        self.director.on_decision(decision(PreyState.CAUGHT, 0.0))
        cue = self.director.on_decision(decision(PreyState.FAULT, 0.05, latched=True))
        self.assertEqual(cue.action, "stop")
        self.assertEqual(self.backend.calls[-1], ("stop",))

    def test_mute_stops_playback(self):
        self.director.unmute()
        self.director.on_decision(decision(PreyState.CAUGHT, 0.0))
        self.director.mute()
        self.assertEqual(self.backend.calls[-1], ("stop",))

    def test_rate_limits_hold(self):
        d = SoundDirector(self.lib, self.backend, seed=2, min_gap_s=6.0, max_per_minute=6,
                          rules={PreyState.INVITE: CueRule(("chirp",), rate_per_s=50.0)})
        d.unmute()
        plays = [c.t for c in (d.on_decision(decision(PreyState.INVITE, i * 0.05))
                               for i in range(0, 4000)) if c.action == "play"]
        self.assertGreater(len(plays), 5)
        self.assertTrue(all(b - a >= 6.0 for a, b in zip(plays, plays[1:])))
        for p in plays:
            self.assertLessEqual(sum(1 for q in plays if p <= q < p + 60), 6)

    def test_only_allowlisted_clips_play(self):
        self.director.unmute()
        for i in range(2000):
            self.director.on_decision(decision(PreyState.INVITE, i * 0.05))
        names = {c[1] for c in self.backend.calls if c[0] == "play"}
        self.assertTrue(names)
        self.assertTrue(names <= set(self.lib))

    def test_backend_error_mutes(self):
        backend = MemoryBackend(fail=True)
        d = SoundDirector(self.lib, backend, seed=1)
        d.unmute()
        cue = d.on_decision(decision(PreyState.CAUGHT, 0.0))
        self.assertTrue(cue.reason.startswith("backend-error"))
        self.assertTrue(d.muted)

    def test_invalid_config_rejected(self):
        for kwargs in ({"gain": 1.5}, {"gain": float("nan")}, {"min_gap_s": 0.1},
                       {"max_per_minute": 100},
                       {"rules": {PreyState.FREEZE: CueRule(("rustle",), rate_per_s=1)}},
                       {"rules": {PreyState.INVITE: CueRule(("bark",), rate_per_s=1)}}):
            with self.assertRaises(ValueError, msg=kwargs):
                SoundDirector(self.lib, NullBackend(), seed=1, **kwargs)

    def test_invalid_clock_stops(self):
        self.director.unmute()
        cue = self.director.on_decision(decision(PreyState.INVITE, float("nan")))
        self.assertEqual(cue.action, "stop")

    def test_default_rules_never_cover_silent_states(self):
        self.assertFalse(set(DEFAULT_RULES) & SILENT_STATES)


class ScenarioTests(unittest.TestCase):
    def test_every_scenario_respects_sound_rules(self):
        for name in sorted(SCENARIOS):
            for seed in range(1, 4):
                decisions = run_scenario(name, seed)
                cues = cue_timeline(decisions, seed)
                plays = [c for c in cues if c.action == "play"]
                self.assertTrue(all(c.state not in {s.value for s in SILENT_STATES}
                                    for c in plays), name)
                self.assertTrue(all(b.t - a.t >= 6.0 for a, b in zip(plays, plays[1:])), name)
                for d, c in zip(decisions, cues):
                    if d.state == PreyState.FREEZE and c.action == "play":
                        self.fail(f"{name}: played while frozen")

    def test_same_seed_same_cues(self):
        a = cue_timeline(run_scenario("nominal", 4), 4)
        b = cue_timeline(run_scenario("nominal", 4), 4)
        self.assertEqual(a, b)


if __name__ == "__main__":
    unittest.main()
