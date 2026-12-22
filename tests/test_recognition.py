"""Pluggable recognition rules: the parts themselves, saved settings, the "likely" level in play, and replays."""
import contextlib
import csv
import io
import json
import tempfile
import threading
import unittest
from dataclasses import dataclass, replace
from pathlib import Path

from tests.test_live_sim import JPEG, Rig
from tests.test_play import OK, Fixed, armed
from tests.test_sim_recordings import Folder, box, picture
from tiri_parrot import sim_replay, video
from tiri_parrot.arstream import Frame
from tiri_parrot.parrot_camera import from_source, to_source
from tiri_parrot.perception import CatObservation, CatStatus, classify
from tiri_parrot.play import GateLimits, PreyState
from tiri_parrot.plugins import Part, Profiles, Registry, number
from tiri_parrot.recognition import REGISTRY, RuledEstimator
from tiri_parrot.sim_recordings import Recorder, summarize
from tiri_parrot.sim_replay import Studio, replay_rules, rerun
from tiri_parrot.tracking import TrackingEstimator
from tiri_parrot.vision import Detection, Detector, Scene, VideoPerception

DARK, BRIGHT = Scene(0.1), Scene(0.6)
PLACE = (0.4, 0.4, 0.2, 0.2)


def cat(confidence, place=PLACE):
    return Detection("cat", confidence, place)


def judge(rules, steps, dt=0.1):
    """(status, rule) per step. A step is (detections or None, scene) or only the detections."""
    made = rules if isinstance(rules, tuple) else REGISTRY.make(REGISTRY.settings(on=rules))
    estimator = RuledEstimator(rules=made)
    out = []
    for i, step in enumerate(steps):
        found, scene = step if isinstance(step, tuple) else (step, None)
        obs, _ = estimator.update(Frame(b"", 10 + i * dt, i, None, 640, 480), found, 0.7, scene)
        out.append((classify(obs, 0.6, ()).value, obs.rule))
    return out


class RuleTests(unittest.TestCase):
    def test_no_rules_change_nothing(self):
        steps = [[cat(0.9)], [cat(0.4)], [cat(0.3)], [], None, [cat(0.5, (0.1, 0.1, 0.2, 0.2))], [cat(0.7)], [], [], [], []]
        plain, ruled = TrackingEstimator(), RuledEstimator()
        for i, found in enumerate(steps):
            frame = Frame(b"", i / 10, i, None, 640, 480)
            self.assertEqual(ruled.update(frame, found, 0.7, DARK), plain.update(frame, found, 0.7))

    def test_a_weak_picture_right_after_a_clear_one_is_likely(self):
        elsewhere = (0.1, 0.1, 0.15, 0.25)  # the cat jumped: the tracker starts anew
        self.assertEqual(judge(["just_seen"], [[cat(0.9)], [cat(0.4, elsewhere)]])[1], ("likely", "just_seen"))
        self.assertEqual(judge([], [[cat(0.9)], [cat(0.4, elsewhere)]])[1][0], "unknown")
        for name, steps, dt in (("too weak", [[cat(0.9)], [cat(0.22, elsewhere)]], 0.5),
                                ("too late", [[cat(0.9)], [cat(0.4, elsewhere)]], 1.1),
                                ("not clear before", [[cat(0.7)], [cat(0.4, elsewhere)]], 0.1),
                                ("never seen", [[], [cat(0.4)]], 0.1),
                                ("too far away", [[cat(0.9, (0.0, 0.0, 0.1, 0.1))], [cat(0.4, (0.85, 0.85, 0.1, 0.1))]], 0.1)):
            with self.subTest(name):
                self.assertEqual(judge(["just_seen"], steps, dt)[1][0], "unknown")

    def test_weak_pictures_in_a_row_count_in_a_dark_room_where_the_cat_was(self):
        weak, gone = ([cat(0.35)], DARK), ([], DARK)
        seen = [([cat(0.9)], DARK)] + [gone] * 8
        got = judge(["weak_streak"], seen + [weak] * 4)
        self.assertEqual([s for s, _ in got[-4:]], ["unknown", "unknown", "likely", "likely"])
        self.assertEqual(got[-1][1], "weak_streak")
        for name, steps in (("bright room", seen + [([cat(0.35)], BRIGHT)] * 4), ("light not measured", seen + [[cat(0.35)]] * 4),
                            ("cat never seen", [gone] * 8 + [weak] * 4), ("a gap", seen + [weak, weak, gone, weak]),
                            ("jumping about", seen + [([cat(0.35, (x, 0.4, 0.1, 0.1))], DARK) for x in (0.0, 0.5, 0.0, 0.5)]),
                            ("too weak", seen + [([cat(0.25)], DARK)] * 4)):
            with self.subTest(name):
                self.assertNotIn("likely", [s for s, _ in judge(["weak_streak"], steps)])

    def test_a_likely_cat_is_no_evidence_for_the_next_one(self):
        # one clear picture, then weak ones for two seconds: only the first second is covered
        got = [s for s, _ in judge(["just_seen", "short_gap"], [[cat(0.9)]] + [[cat(0.26)]] * 20)]
        self.assertEqual(got[-9:], ["unknown"] * 9)
        self.assertEqual(got[8], "likely")

    def test_a_short_gap_is_bridged_and_a_long_one_is_not(self):
        got = judge(["short_gap"], [[cat(0.62)], [], [], [], [], [], []])
        self.assertIn(("likely", "short_gap"), got[1:5])
        self.assertEqual([s for s, _ in got[5:]], ["unknown", "unknown"])
        self.assertNotIn("likely", [s for s, _ in judge(["short_gap"], [[], [], []])])

    def test_a_new_find_waits_for_the_next_picture(self):
        waits, sure = ("likely", "next_picture"), ("present", None)
        self.assertEqual(judge(["next_picture"], [[cat(0.9)], [cat(0.9)], [cat(0.9)]]), [waits, sure, sure])
        self.assertEqual(judge(["next_picture"], [[cat(0.9)], [cat(0.3)], [cat(0.9)], [cat(0.9)]])[2:], [waits, sure])
        # a weak picture of a confirmed cat waits too: tracking alone would call it sure. The next clear one ends that.
        self.assertEqual(judge(["next_picture"], [[cat(0.9)]] * 3 + [[cat(0.3)], [cat(0.9)]])[-2:], [waits, sure])
        self.assertEqual(judge([], [[cat(0.9)]] * 3 + [[cat(0.3)]])[-1], sure)
        self.assertEqual(judge(["next_picture"], [[cat(0.9)]] * 3 + [[cat(0.3)], []])[-1][0], "unknown")
        self.assertEqual(judge(["next_picture"], [[cat(0.9)]] * 3 + [[]] * 8 + [[cat(0.9)]])[-1], waits)

    def test_a_find_that_the_next_picture_does_not_show_is_dropped(self):
        elsewhere = (0.0, 0.0, 0.1, 0.1)
        self.assertEqual(judge(["next_picture"], [[cat(0.9)], []])[1][0], "unknown")
        self.assertEqual(judge([], [[cat(0.9)], []])[1][0], "present")
        self.assertEqual(judge(["next_picture"], [[cat(0.9)], [cat(0.9, elsewhere)]])[1][0], "likely")
        # and it is not remembered as the place where the cat was
        steps = [[cat(0.9)]] + [[]] * 6 + [[cat(0.4)]]
        self.assertEqual(judge(["just_seen"], steps)[-1], ("likely", "just_seen"))
        self.assertEqual(judge(["next_picture", "just_seen", "short_gap"], steps)[1:], [("unknown", None)] * 7)

    def test_a_false_find_that_stays_is_confirmed(self):
        """The known limit of the rule: a table that looks like a cat twice passes."""
        self.assertEqual(judge(["next_picture"], [[cat(0.7)], [cat(0.7)]])[1], ("present", None))

    def test_counts_what_the_next_picture_said(self):
        def line(status, waits=None):
            return {"kind": "result", "status": status, "ms": 1, "found": False, "verdict": {"waits": waits}}
        lines = [line("likely", "next_picture"), line("present"), line("likely", "next_picture"), line("unknown"), line("likely", "next_picture")]
        got = summarize(lines, [])
        self.assertEqual((got["confirmed"], got["unconfirmed"], got["likely"]), (1, 1, 3))

    def test_an_average_needs_no_clear_picture_before(self):
        # (tracking alone is sure of the second 45 % at one place, so these stay under what may start a track)
        low = lambda c: self.numbers(rule_on_average_average=0.3)([[cat(c)]] * 4)
        self.assertEqual([s for s, _ in low(0.35)], ["unknown", "unknown", "likely", "likely"])
        self.assertEqual([s for s, _ in low(0.25)], ["unknown"] * 4)
        gaps = self.numbers(rule_on_average_average=0.3)([[cat(0.35)], [], [cat(0.35)], [], [cat(0.35)]])
        self.assertEqual([s for s, _ in gaps], ["unknown"] * 5)  # a picture without a find counts as 0

    def test_another_thing_there_counts_against_the_average(self):
        steps = [([cat(0.35)], Scene(0.5, (Detection("dog", 0.3, PLACE),)))] * 4
        self.assertEqual(self.numbers(rule_on_average_average=0.3)(steps)[-1][0], "likely")
        self.assertEqual(self.numbers(rule_on_average_average=0.3, rule_on_average_against=0.5)(steps)[-1][0], "unknown")

    def test_the_averaged_sets(self):
        strict, sensitive = (REGISTRY.make(REGISTRY.presets[f"Averaged, {name}"]) for name in ("strict (RT-DETR)", "sensitive (YOLOX)"))
        seen = lambda rules, steps: [s for s, _ in judge(rules, steps)]
        weak, dog = [[cat(0.25)]] * 4, [([cat(0.25)], Scene(0.5, (Detection("dog", 0.4, PLACE),)))] * 4
        self.assertEqual(seen(strict, weak), ["unknown", "unknown", "likely", "likely"])
        self.assertEqual(seen(sensitive, weak), ["unknown", "likely", "likely", "likely"])
        self.assertEqual((seen(strict, dog)[-1], seen(sensitive, dog)[-1]), ("unknown", "likely"))
        # two finds of 45 % are sure with the plain tracker, only likely here; 60 % in one picture is still sure
        self.assertEqual((seen([], [[cat(0.45)]] * 2)[-1], seen(sensitive, [[cat(0.45)]] * 2)[-1]), ("present", "likely"))
        self.assertEqual((seen(strict, [[cat(0.7)]]), seen(sensitive, [[cat(0.7)]])), (["present"], ["present"]))

    def test_other_tracking_numbers_only_make_likely_cats(self):
        """Two finds of 45 % are sure by tracking alone. With less weight on the past they are not; with a lower start 30 % are likely."""
        self.assertEqual([s for s, _ in judge([], [[cat(0.45)]] * 3)], ["unknown", "present", "present"])
        self.assertEqual([s for s, _ in self.numbers(rule_tracking=True, rule_tracking_carry=0.0)([[cat(0.45)]] * 3)], ["unknown"] * 3)
        got = self.numbers(rule_tracking=True, rule_tracking_start=0.2, rule_tracking_carry=0.95)([[cat(0.35)]] * 4)
        self.assertEqual(got[-1], ("likely", "tracking"))
        estimator = RuledEstimator(rules=REGISTRY.make({"rule_tracking": True, "rule_tracking_carry": 0.0}))
        self.assertEqual(estimator.tracker.hit_decay, 0.0)
        estimator.rules = ()
        self.assertEqual((estimator.tracker.hit_decay, estimator.plain), (0.7, None))

    @staticmethod
    def numbers(**settings):
        """judge() with other numbers; the rules named in them are on."""
        on = [p for p in REGISTRY.parts if any(k.startswith(f"rule_{p}") for k in settings)]
        rules = REGISTRY.make(REGISTRY.settings(on=on) | settings)
        return lambda steps: judge(rules, steps)

    def test_a_lower_limit_for_a_modest_model(self):
        self.assertEqual(judge(["lower_limit"], [[cat(0.5)]]), [("likely", "lower_limit")])
        self.assertEqual(judge(["lower_limit"], [[cat(0.45)], []]), [("unknown", None)] * 2)

    def test_a_careful_rule_can_ask_for_less_than_a_sure_cat(self):
        rules = {"rule_lower_limit": True, "rule_lower_limit_confidence": 0.25, "rule_other_thing": True, "rule_other_thing_confidence": 0.4}
        with_dog = lambda c: [([cat(c)], Scene(0.5, (Detection("dog", 0.7, PLACE),)))]
        for confidence, scene, wanted in ((0.3, True, "unknown"), (0.45, True, "likely"), (0.3, False, "likely")):
            with self.subTest(confidence=confidence, dog=scene):
                self.assertEqual(self.numbers(**rules)(with_dog(confidence) if scene else [[cat(confidence)]])[0][0], wanted)

    def test_poor_light_needs_more(self):
        self.assertEqual([s for s, _ in judge(["poor_light"], [([cat(0.65)], DARK)])], ["unknown"])
        self.assertEqual(judge(["poor_light"], [([cat(0.65)], BRIGHT)] * 3), judge([], [([cat(0.65)], BRIGHT)] * 3))
        self.assertEqual(judge(["poor_light", "lower_limit"], [([cat(0.55)], DARK)])[0][0], "unknown")  # raising wins

    def test_the_trace_says_what_changed_and_why(self):
        def trace(rules, steps):
            estimator, out = RuledEstimator(rules=REGISTRY.make(REGISTRY.settings(on=rules))), []
            for i, found in enumerate(steps):
                estimator.update(Frame(b"", i / 10, i, None, 640, 480), found, 0.7, DARK)
                out.append(estimator.verdict.to_dict())
            return out
        elsewhere = (0.1, 0.1, 0.15, 0.25)
        clear, weak = trace(["just_seen"], [[cat(0.9)], [cat(0.4, elsewhere)]])
        self.assertEqual((clear["before"], clear["after"], clear["votes"]), ("present", "present", []))
        self.assertEqual((weak["before"], weak["after"], weak["accepted"]), ("unknown", "likely", "just_seen"))
        self.assertEqual(weak["votes"], [["just_seen", 0.4, 0.25]])
        self.assertEqual(weak["facts"], {"light": 0.1, "since_clear": 0.1, "clear": 0.9})
        self.assertEqual(trace(["next_picture"], [[cat(0.9)]])[0]["votes"], [["next_picture", 0.9, "wait"]])
        self.assertNotIn("before", trace([], [[cat(0.9)]])[0])  # without rules nothing to tell

    def test_a_picture_that_cannot_be_judged_stays_unknown(self):
        self.assertEqual(judge(list(REGISTRY.parts), [([cat(0.9)], DARK), None])[1], ("unknown", None))

    def test_raising_rules_win(self):
        face, screen = (0.45, 0.45, 0.1, 0.1), Detection("tv", 0.5, (0.3, 0.3, 0.4, 0.4))
        steps = [[cat(0.9)], ([cat(0.4, face)], Scene(0.1, (screen,)))]
        # half a second apart, so that the tracker has let go
        self.assertEqual(judge(["just_seen"], steps, 0.5)[1][0], "likely")
        self.assertEqual(judge(["just_seen", "other_thing"], steps, 0.5)[1][0], "unknown")
        person = Scene(0.1, (Detection("person", 0.8, face),))
        self.assertEqual(judge(["just_seen", "other_thing"], [[cat(0.9)], ([cat(0.4, face)], person)], 0.5)[1][0], "unknown")
        room = (0.0, 0.05, 0.95, 0.9)
        self.assertEqual(judge(["just_seen", "whole_picture"], [[cat(0.9)], [cat(0.4, room)]], 0.5)[1][0], "unknown")

    def test_a_raised_limit_also_stops_a_sure_cat(self):
        settings = REGISTRY.settings(on=["whole_picture"]) | {"rule_whole_picture_confidence": 0.9}
        estimator = RuledEstimator(rules=REGISTRY.make(settings))
        obs, _ = estimator.update(Frame(b"", 1.0, 0, None, 640, 480), [cat(0.8, (0.0, 0.05, 0.9, 0.9))], 0.7)
        self.assertIsNone(obs.detected)
        self.assertEqual(estimator.verdict.blocked, "whole_picture")

    def test_the_clock_going_back_forgets_the_cat(self):
        estimator = RuledEstimator(rules=REGISTRY.make(REGISTRY.presets["Flexible"]))
        estimator.update(Frame(b"", 100.0, 0, None, 640, 480), [cat(0.9)], 0.7, DARK)
        obs, _ = estimator.update(Frame(b"", 50.0, 1, None, 640, 480), [cat(0.35)], 0.7, DARK)
        self.assertIsNone(obs.rule)

    def test_the_robot_pipeline_hands_over_the_scene(self):
        class Eyes(Detector):
            def detect(self, frame):
                self.scene = DARK
                return [cat(0.35 if frame.frame_number else 0.9)]
        rules = REGISTRY.make(REGISTRY.settings(on=["weak_streak"]) | {"rule_weak_streak_pictures": 2.0})
        perception = VideoPerception(Eyes(), RuledEstimator(rules=rules))
        seen = [perception.update(Frame(b"", i / 1.5, i, None, 640, 480)).rule for i in range(4)]
        self.assertIn("weak_streak", seen)


class SettingsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.sets = Profiles(temporary.name, REGISTRY)

    def test_another_kind_of_logic_can_use_the_same_plugs(self):
        games = Registry("game", "game")

        @games.add
        @dataclass(frozen=True)
        class Tease(Part):
            id, title, detail = "tease", "Tease", "Wait for the cat to settle."
            seconds: float = number(2.0, 1.0, 5.0, "Wait (s)")

        self.assertEqual(games.settings(), {"game_tease": False, "game_tease_seconds": 2.0})
        self.assertEqual(games.make({"game_tease": True, "game_tease_seconds": 3.0, "rule_just_seen": True}), (Tease(3.0),))
        self.assertEqual(games.describe()[0]["numbers"][0]["name"], "game_tease_seconds")
        with self.assertRaises(ValueError):
            games.add(Tease)

    def test_bad_settings_are_refused(self):
        for bad in ([], {"x": 1}, {"rule_just_seen": 1}, {"rule_just_seen_seconds": 99}, {"rule_just_seen_seconds": True},
                    {"rule_just_seen_seconds": float("nan")}, {"rule_just_seen_seconds": "1"}):
            with self.subTest(bad), self.assertRaises(ValueError):
                REGISTRY.check(bad)
        self.assertEqual(REGISTRY.check({"rule_just_seen": True}), REGISTRY.settings(on=["just_seen"]))

    def test_every_default_lies_in_its_range(self):
        for preset in REGISTRY.presets.values():
            self.assertEqual(REGISTRY.check(preset), preset)

    def test_save_load_and_delete(self):
        mine = REGISTRY.presets["Flexible"] | {"rule_just_seen_seconds": 2.0}
        path = self.sets.save("Dark evening", mine | {"mode": "mouse"})  # settings of other kinds stay out
        self.assertEqual(self.sets.get("Dark evening"), mine)
        self.assertEqual(REGISTRY.load(str(path)), mine)
        self.assertEqual(self.sets.name_of(mine), "Dark evening")
        self.sets.save("dark EVENING", REGISTRY.presets["Flexible"])  # the same file, also on Windows
        self.assertEqual(list(self.sets.saved()), ["dark EVENING"])
        self.sets.delete("Dark evening")
        self.assertEqual(self.sets.saved(), {})
        for action in (self.sets.delete, self.sets.get):
            with self.assertRaises(ValueError):
                action("Dark evening")

    def test_names(self):
        for bad in ("", "../x", "a/b", "<b>", " x", "x ", "x" * 41, "flexible", "Fixed 60 %", None, 5):
            with self.subTest(bad), self.assertRaises(ValueError):
                self.sets.save(bad, REGISTRY.settings())
        self.sets.save("Тири вечером, 40 %", REGISTRY.settings())
        self.assertEqual(list(self.sets.saved()), ["Тири вечером, 40 %"])

    def test_broken_and_foreign_files_are_left_out(self):
        good = self.sets.save("Mine", REGISTRY.settings())
        data = json.loads(good.read_text("utf-8"))
        for n, bad in enumerate(("{", "[]", json.dumps(data | {"kind": "other"}), json.dumps(data | {"schema": 2}),
                                 json.dumps(data | {"name": "<script>"}), json.dumps(data | {"settings": {"x": 1}}))):
            (good.parent / f"{n}.json").write_text(bad, "utf-8")
        self.assertEqual(list(self.sets.saved()), ["Mine"])

    def test_numbers_of_rules_that_are_off_do_not_matter(self):
        self.assertEqual(self.sets.name_of(REGISTRY.settings() | {"rule_just_seen_seconds": 3.0}), "Fixed 60 %")


class LikelyFixed(Fixed):
    rule = None

    def latest(self, now):
        return replace(super().latest(now), rule=self.rule)


class LikelyPlayTests(unittest.TestCase):
    """A likely cat keeps the game alive for a moment, but nothing moves because of it."""

    def test_classify(self):
        obs = CatObservation(1.0, True, 2.0, 0.0, 0.0, 0.3, "front-camera", rule="just_seen")
        self.assertEqual(classify(obs, 0.6, ()), CatStatus.LIKELY)
        self.assertEqual(classify(replace(obs, confidence=0.99), 0.6, ()), CatStatus.LIKELY)
        self.assertEqual(classify(replace(obs, rule=None), 0.6, ()), CatStatus.UNKNOWN)
        self.assertEqual(classify(replace(obs, distance_m=None), 0.6, ()), CatStatus.UNKNOWN)
        self.assertEqual(classify(replace(obs, detected=None), 0.6, ()), CatStatus.UNKNOWN)
        self.assertEqual(classify(replace(obs, detected=False), 0.6), CatStatus.UNKNOWN)
        self.assertEqual(CatObservation.from_dict(obs.to_dict()), obs)
        self.assertNotIn("rule", replace(obs, rule=None).to_dict())

    def play(self, seconds, *, rule, start, session, cat):
        cat.rule = rule
        cat.confidence = 0.9 if rule is None else 0.3
        return [session.tick(start + i / 20, OK) for i in range(1, round(seconds * 20) + 1)]

    def test_stands_still_goes_on_and_gives_up(self):
        session, cat = armed(LikelyFixed(distance=1.8, closing=0.3))
        moving = self.play(5, rule=None, start=0.0, session=session, cat=cat)
        self.assertTrue(any(d.allowed.speed_mps > 0 for d in moving))
        likely = self.play(4.5, rule="just_seen", start=5.0, session=session, cat=cat)
        self.assertEqual({d.allowed.speed_mps for d in likely}, {0.0})
        self.assertEqual({d.stop_cause for d in likely}, {None})
        again = self.play(6, rule=None, start=9.5, session=session, cat=cat)
        self.assertTrue(any(d.allowed.speed_mps > 0 for d in again))
        long = self.play(7, rule="just_seen", start=15.5, session=session, cat=cat)
        self.assertEqual((long[-1].state, long[-1].stop_cause), (PreyState.FAULT, "unknown-cat"))
        self.assertAlmostEqual(next(d.t for d in long if d.stop_cause), 20.5, delta=0.2)

    def test_too_close_still_stops(self):
        session, cat = armed(LikelyFixed(distance=2.0))
        cat.distance = 0.5
        self.assertEqual(self.play(0.1, rule="short_gap", start=0.0, session=session, cat=cat)[-1].stop_cause, "catch-envelope")

    def test_cannot_start_the_game(self):
        from tiri_parrot.play import PlaySession
        cat = LikelyFixed()
        cat.rule = "weak_streak"
        self.assertEqual(PlaySession(cat, 1).arm(0.0, OK), "unknown-cat")

    def test_cannot_end_a_catch(self):
        session, cat = armed(LikelyFixed(distance=2.0))
        cat.distance = 0.5
        self.play(1, rule=None, start=0.0, session=session, cat=cat)
        cat.distance = 3.0
        likely = self.play(8, rule="just_seen", start=1.0, session=session, cat=cat)
        self.assertEqual({d.allowed.speed_mps for d in likely}, {0.0})
        self.assertEqual(likely[-1].state, PreyState.CAUGHT)

    def test_limit_is_capped(self):
        for bad in (-1, 11, float("nan")):
            with self.subTest(bad), self.assertRaises(ValueError):
                GateLimits(max_likely_s=bad).validate()


class WeakDetector(Detector):
    """Reads the box height and, after 'sure=', how sure to be, from the picture. Dark, with a television."""
    absence_confidence = 0.7

    def detect(self, frame):
        self.scene = Scene(0.2, (Detection("tv", 0.5, (0.0, 0.0, 0.2, 0.2)),))
        height, sure = (float(frame.jpeg.split(mark)[1][:6]) for mark in (b"cat=", b"sure="))
        return [Detection("cat", sure, (0.4, 0.3, 0.2, height))] if sure else []


def weak_picture(height, sure):
    text = b"cat=%.4f sure=%.4f" % (height, sure)
    return JPEG[:2] + b"\xff\xfe" + (len(text) + 2).to_bytes(2, "big") + text + JPEG[2:]


class ReplayTests(Folder):
    """New rules on old recordings, without the model."""

    def film(self, seconds=12):
        """Clear, then 30 % for a second, and so on, with nothing at all now and then."""
        recorder = Recorder(self.library, self.settings, clip_seconds=5)
        for i in range(seconds * 10):
            sure = 0.0 if i % 40 in (5, 6) else 0.9 if i % 20 < 10 else 0.3
            recorder.frame(Frame(weak_picture(box(2.0), sure), i / 10, i, None, 64, 48))
        recorder.stop()
        return recorder.id

    def results(self, name, run):
        return [x for c in self.library.get(name) for x in self.library.trace(c, run) if x["kind"] == "result"]

    def test_the_same_as_running_the_model_again(self):
        name, flexible = self.film(), REGISTRY.presets["Flexible"]
        load = lambda _: WeakDetector()
        plain = rerun(self.library, name, "rtdetr", detect_ms=50, loader=load)
        full = rerun(self.library, name, "rtdetr", detect_ms=50, loader=load, rules=("Flexible", flexible))
        made = replay_rules(self.library, name, ("Flexible", flexible), plain)
        pick = lambda run: [(x["picture_t"], x["status"], x["confidence"], x["verdict"]) for x in self.results(name, run)]
        self.assertEqual(pick(made), pick(full))
        self.assertGreater(sum(x["status"] == "likely" for x in self.results(name, made)), 10)
        self.assertEqual(sum(x["status"] == "likely" for x in self.results(name, plain)), 0)
        found = {r["id"]: r for r in self.library.runs(self.library.get(name))}
        self.assertEqual((found[made]["rules"], found[made]["reused"], found[made]["blind"]), ("Flexible", plain, False))
        self.assertEqual(found[made]["changed"]["rule_just_seen"], [False, True])
        self.assertLess(found[made]["summary"]["lost"], found[plain]["summary"]["lost"])
        # back to the fixed limit: as before
        back = replay_rules(self.library, name, ("Fixed 60 %", REGISTRY.settings()), made)
        self.assertEqual(pick(back), pick(plain))
        self.assertEqual(self.library.busy.total(), 0)

    def test_live_results_with_the_parrot_camera_switched_on_midway(self):
        self.settings |= {"parrot_fov_deg": 70.0, "fov_deg": 65.0, "parrot_delay_ms": 0.0}
        seen = (0.4, 0.35, 0.2, 0.3)
        recorder = Recorder(self.library, self.settings, clip_seconds=30)
        for i in range(40):
            parrot = i >= 20
            if i == 20:
                recorder.trace("settings", 1.95, self.settings | {"parrot": True})
            recorder.frame(Frame(picture(0.2), i / 10, i, None, 640, 480))
            place = [round(v, 4) for v in (to_source(seen, 70.0, 65.0, 640, 480) if parrot else seen)]
            recorder.trace("result", i / 10 + 0.05, {
                "picture_t": i / 10, "ms": 50, "found": True, "best": 0.9, "boxes": [[*place, 0.9]], "target": place,
                "status": "present", "confidence": 0.9, "distance_m": 1.0, "closing_speed_mps": 0.0, "bearing_deg": 0.0,
                "offset_m": 0.0, "tracks": 1})
        recorder.stop()
        self.assertIsNone(recorder.problem)
        made = replay_rules(self.library, recorder.id, ("Flexible", REGISTRY.presets["Flexible"]))
        lines = self.results(recorder.id, made)
        self.assertEqual(len(lines), 40)
        for line, want in ((lines[10], seen), (lines[35], to_source(seen, 70.0, 65.0, 640, 480))):
            for a, b in zip(line["target"], want, strict=True):
                self.assertAlmostEqual(a, b, delta=0.002)
        # no brightness was stored then, and the run says so
        self.assertTrue(self.library.runs(self.library.get(recorder.id))[1]["blind"])

    def test_box_goes_to_the_parrot_picture_and_back(self):
        place = (0.4, 0.35, 0.2, 0.3)
        back = from_source(to_source(place, 70.0, 65.0, 1280, 720), 70.0, 65.0, 1280, 720)
        for a, b in zip(back, place, strict=True):
            self.assertAlmostEqual(a, b, places=6)
        self.assertIsNone(from_source((0.0, 0.4, 0.05, 0.1), 30.0, 90.0, 640, 480))

    def test_command_line(self):
        name = self.film(5)
        run = rerun(self.library, name, "rtdetr", detect_ms=50, loader=lambda _: WeakDetector())
        saved = Profiles(self.folder.parent / f"{self.folder.name}-sets", REGISTRY).save("Mine", REGISTRY.presets["Flexible"])
        self.addCleanup(saved.unlink)
        for choice in ("Flexible", str(saved)):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                sim_replay.main(["--folder", str(self.folder), "rules", name, choice, "--run", run])
            self.assertIn("likely in", out.getvalue())
        library = sim_replay.Library(self.folder)
        made = next(r["id"] for r in library.runs(library.get(name)) if r.get("reused"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            sim_replay.main(["--folder", str(self.folder), "trace", name, "--run", made])
        rows = list(csv.DictReader(io.StringIO(out.getvalue())))
        changed = [r for r in rows if r["before"] != r["after"]]
        self.assertTrue(changed and all(r["rule"] and r["votes"] and r["after"] == "likely" for r in changed))
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            sim_replay.main(["--folder", str(self.folder), "rules", name, "nothing"])

    def test_analyze_uses_the_same_rules(self):
        clip, labels = self.folder / "jpegs", self.folder / "labels.jsonl"
        clip.mkdir()
        for i in range(6):
            (clip / f"{i:03}.jpg").write_bytes(JPEG)
        rows = [{"frame": i, "objects": [{"confidence": 0.9 if i == 0 else 0.3, "bbox": [0.4 - 0.3 * (i > 0), 0.4, 0.2, 0.2]}]}
                for i in range(6)]
        labels.write_text("\n".join(map(json.dumps, rows)), "utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            video.main(["analyze", str(clip), "--labels", str(labels), "--summary", "--rules", "Flexible"])
        self.assertGreater(json.loads(out.getvalue())["likely"], 0)
        for more in (["--rules", "nothing"], ["--rules", "Flexible", "--estimator", "per-frame"]):
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                video.main(["analyze", str(clip), "--labels", str(labels), *more])


class SimulatorTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.rig = Rig(data_dir=temporary.name)

    def look(self, sure):
        class Eyes(Detector):
            def detect(self, frame):
                self.scene = DARK
                return [cat(sure)] if sure else []
        self.rig.sim.detector = self.rig.detector = Eyes()
        self.rig.now += 0.1
        self.rig.sim.submit(JPEG, "browser")
        self.rig.sim.analyse_next(0)
        return self.rig.sim.state()

    def test_rules_can_be_switched_while_it_runs(self):
        self.assertEqual(self.look(0.9)["cat_status"], "present")
        for _ in range(6):
            state = self.look(0)
        self.assertNotEqual(state["cat_status"], "likely")
        self.rig.sim.configure({"rule_just_seen": True})
        state = self.look(0.3)
        self.assertEqual((state["cat_status"], state["verdict"]["accepted"]), ("likely", "just_seen"))
        json.dumps(state)

    def test_http(self):
        import http.client
        from tiri_parrot.live_sim import LocalServer
        server = LocalServer(0, self.rig.sim, studio=Studio(self.rig.sim))
        self.addCleanup(server.studio.close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def ask(path, body=None):
            conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
            self.addCleanup(conn.close)
            conn.request("GET" if body is None else "POST", path, None if body is None else json.dumps(body))
            reply = conn.getresponse()
            return reply.status, json.loads(reply.read())
        listing = ask("/api/rules")[1]
        self.assertEqual([p["id"] for p in listing["parts"]], list(REGISTRY.parts))
        self.assertEqual(ask("/api/rules/load", {"name": "Flexible"})[0], 200)
        self.assertEqual(len(self.rig.sim.estimator.rules), 5)
        self.assertEqual(ask("/api/settings", {"rule_just_seen_seconds": 2})[0], 200)
        self.assertEqual(list(ask("/api/rules/save", {"name": "Mine"})[1]["saved"]), ["Mine"])
        self.assertEqual(ask("/api/rules/load", {"name": "Fixed 60 %"})[0], 200)
        self.assertEqual(self.rig.sim.estimator.rules, ())
        self.assertEqual(ask("/api/rules/load", {"name": "Mine"})[0], 200)
        self.assertEqual(self.rig.sim.settings["rule_just_seen_seconds"], 2.0)
        self.assertEqual(ask("/api/rules/delete", {"name": "Mine"})[1]["saved"], {})
        for path, body in (("save", {}), ("save", {"name": "../x"}), ("save", {"name": "Flexible"}), ("load", {"name": "Mine"}),
                           ("load", {"name": ["x"]}), ("delete", {"name": "Fixed 60 %"})):
            with self.subTest(path=path, body=body):
                self.assertEqual(ask(f"/api/rules/{path}", body)[0], 400)
        self.assertEqual(ask("/api/settings", {"rule_just_seen": 1})[0], 400)


if __name__ == "__main__":
    unittest.main()
