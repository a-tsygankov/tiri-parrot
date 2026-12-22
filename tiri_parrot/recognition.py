"""Pluggable cat recognition rules. Standard library only.

    detector -> TrackingEstimator -> rules -> CatObservation -> play logic and its safety gate

Without rules a cat counts once the tracker is `sure_confidence` (60 %) sure, always the
same limit. A rule looks at the current picture together with what came before and moves
that limit for one box: down ("a cat was here a moment ago, 25 % is enough") or up ("this
is a television"). RuledEstimator has the interface of tracking.TrackingEstimator, so the
simulator, its reruns and the robot's VideoPerception run exactly the same rules.

What a rule can and cannot do:
- A box that passes only because a rule lowered the limit gives an observation with
  `rule` set. perception.classify() calls that LIKELY, never PRESENT: the game goes on,
  but the robot stands still until it is sure again. play.GateLimits limits how long.
- When rules disagree the strictest limit wins: the highest raised one beats all lowered ones.
- A likely cat is never used as evidence for the next one. Only pictures that were clear
  by themselves are remembered, so weak ones cannot talk each other up.
- A picture the detector could not judge stays unknown; rules are not asked.

Adding a rule: subclass Rule as a frozen dataclass, describe every number with number(),
implement limit(), and decorate it with @REGISTRY.add. Its settings (`rule_<id>`,
`rule_<id>_<number>`), saving, the simulator page, replays and the command line follow
from that, see plugins.py.

The numbers are first guesses. They have not been tuned on enough footage of Tiri.
"""
import math
from collections import deque
from dataclasses import dataclass, replace

from .plugins import Part, Registry, number
from .tracking import TrackingEstimator, iou, overlap_of_smaller
from .vision import Detection, Scene, observation

HISTORY_S = 5.0  # pictures older than this are forgotten; sure sightings are kept longer
SCREENS = frozenset({"tv", "laptop", "cell phone"})


@dataclass(frozen=True)
class Past:
    """An earlier picture."""
    t: float
    cats: tuple  # Detections labelled as a cat, however weak
    scene: Scene


@dataclass(frozen=True)
class Sighting:
    """The last clear picture of the cat."""
    t: float
    confidence: float  # of the model, in that picture alone
    box: tuple
    distance_m: float


@dataclass(frozen=True)
class Look:
    """What a rule may look at. `box` is None when asking about a picture without a box:
    could the cat still be where it was?"""
    t: float
    box: tuple | None
    confidence: float
    scene: Scene
    sure: Sighting | None
    past: tuple  # Past, oldest first, without the current picture
    known: bool = False  # the rules have agreed to this cat before, and the tracker still follows it

    @property
    def since_sure(self):
        return math.inf if self.sure is None else self.t - self.sure.t


@dataclass(frozen=True)
class Rule(Part):
    def limit(self, look: Look) -> float | None:
        """How sure the model must be of this box, or None when the rule does not apply."""
        return None

    def confirmed(self, look: Look) -> bool:
        """Asked about a cat that is sure enough: may it count as sure already? False makes it wait.
        look.confidence is that of this picture alone, look.known says that the rules agreed to this cat before."""
        return True


REGISTRY = Registry("recognition", "rule")


def near(a, b, reach):
    """Box centres at most `reach` apart, as a share of the picture in each direction."""
    return (abs(a[0] + a[2] / 2 - b[0] - b[2] / 2) <= reach
            and abs(a[1] + a[3] / 2 - b[1] - b[3] / 2) <= reach)


def in_a_row(look, pictures, confidence, reach):
    """Whether each of the last `pictures` pictures shows a cat at least this sure, near the one after it."""
    box, t = look.box, look.t
    for past in reversed(look.past[-pictures:]):
        steady = [d for d in past.cats if d.confidence >= confidence and near(d.bbox, box, reach)]
        if not steady or t - past.t > 1.0:
            return False
        box, t = max(steady, key=lambda d: iou(d.bbox, box)).bbox, past.t
    return len(look.past) >= pictures


# ---------------------------------------------------------------------- the rules

@REGISTRY.add
@dataclass(frozen=True)
class JustSeen(Rule):
    id = "just_seen"
    title = "The cat was here a moment ago"
    detail = "After a clear picture of the cat, a much weaker one nearby still counts. It probably turned or jumped."
    seconds: float = number(1.0, 0.1, 5.0, "For how long (s)", 0.1)
    before: float = number(0.75, 0.6, 0.95, "The clear picture was at least this sure")
    confidence: float = number(0.25, 0.2, 0.6, "Now enough")

    def limit(self, look):
        if look.box is None or look.since_sure > self.seconds or look.sure.confidence < self.before:
            return None
        # a jump can cross much of the picture, and the farther back the more of it
        return self.confidence if near(look.box, look.sure.box, 0.3 + 0.5 * look.since_sure) else None


@REGISTRY.add
@dataclass(frozen=True)
class WeakStreak(Rule):
    id = "weak_streak"
    title = "Weak but steady in a dark room"
    detail = "In poor light, several weak finds in a row at the same place count, if the cat was seen clearly before."
    pictures: float = number(3, 2, 10, "Pictures in a row", 1)
    confidence: float = number(0.3, 0.2, 0.6, "Each at least this sure")
    light: float = number(0.35, 0.05, 1.0, "Dark means brightness below (1 = any light)")
    minutes: float = number(10, 0.5, 120, "Cat seen clearly in the last (min)", 0.5)

    def limit(self, look):
        if look.box is None or look.since_sure > self.minutes * 60:
            return None
        if self.light < 1 and (look.scene.light is None or look.scene.light >= self.light):
            return None
        return self.confidence if in_a_row(look, round(self.pictures) - 1, self.confidence, 0.2) else None


@REGISTRY.add
@dataclass(frozen=True)
class ShortGap(Rule):
    id = "short_gap"
    title = "Lost for a blink"
    detail = "When the model finds nothing right after a clear picture, the cat is taken to be where it was."
    seconds: float = number(0.4, 0.1, 2.0, "For how long (s)", 0.1)

    def limit(self, look):
        return 0.0 if look.box is None and look.since_sure <= self.seconds else None


@REGISTRY.add
@dataclass(frozen=True)
class OtherThing(Rule):
    id = "other_thing"
    title = "It looks more like something else"
    detail = "On a screen, or where the model sees a person or an object more clearly than a cat, weak finds do not count."
    confidence: float = number(0.6, 0.4, 1.0, "Then the cat must be this sure")

    def limit(self, look):
        for other in look.scene.others if look.box is not None else ():
            inside = overlap_of_smaller(look.box, other.bbox) >= 0.8 \
                and look.box[2] * look.box[3] < other.bbox[2] * other.bbox[3]
            same = other.confidence > look.confidence and iou(look.box, other.bbox) >= 0.5
            if same or (inside and other.label in SCREENS):
                return self.confidence
        return None


@REGISTRY.add
@dataclass(frozen=True)
class WholePicture(Rule):
    id = "whole_picture"
    title = "The box covers most of the picture"
    detail = "Weak finds that large are usually the room, not a cat."
    share: float = number(0.5, 0.2, 1.0, "Share of the picture")
    confidence: float = number(0.6, 0.4, 1.0, "Then the cat must be this sure")

    def limit(self, look):
        large = look.box is not None and look.box[2] * look.box[3] >= self.share
        return self.confidence if large else None


@REGISTRY.add
@dataclass(frozen=True)
class NextPicture(Rule):
    id = "next_picture"
    title = "Ask the next picture"
    detail = "A new find, or a weak picture of a known cat, is only likely until the next picture shows the cat too. If it does not, the find is dropped."
    pictures: float = number(1, 1, 5, "Pictures that must agree", 1)
    confidence: float = number(0.4, 0.2, 0.9, "Each at least this sure")

    def confirmed(self, look):
        return look.confidence >= self.confidence and (look.known or in_a_row(look, round(self.pictures), self.confidence, 0.3))


REGISTRY.presets |= {"Fixed 60 %": REGISTRY.settings(), "Fixed 60 %, confirmed": REGISTRY.settings(on=["next_picture"]),
                     "Flexible": REGISTRY.settings(on=[p for p in REGISTRY.parts if p != "next_picture"]),
                     "Flexible, confirmed": REGISTRY.settings(on=REGISTRY.parts)}


# ---------------------------------------------------------------------- running them

@dataclass(frozen=True)
class Verdict:
    """How the rules judged the newest picture."""
    limit: float  # how sure the model had to be
    confidence: float  # how sure it was: the tracker for a sure cat, else the box itself
    accepted: str | None = None  # the rule without which this would not count
    blocked: str | None = None  # the rule that raised the limit out of reach
    waits: str | None = None  # the rule that wants to see the cat again first

    def to_dict(self):
        return {"limit": round(self.limit, 3), "confidence": round(self.confidence, 3),
                "accepted": self.accepted, "blocked": self.blocked, "waits": self.waits}


class RuledEstimator:
    """TrackingEstimator plus rules. Without rules the observations are exactly the tracker's."""

    def __init__(self, tracker=None, rules=(), *, sure_confidence=0.6):
        self.tracker = TrackingEstimator() if tracker is None else tracker
        self.rules, self.sure_confidence = tuple(rules), sure_confidence
        self._forget()

    def _forget(self):
        self.past = deque()
        self.sure = None
        self.waiting = None  # the rule that has not confirmed the newest find yet
        self.confirmed = set()  # ids of the tracks that every rule agreed to
        self.verdict = None

    def reset(self):
        self.tracker.reset()
        self._forget()

    # the parts of the tracker that others use
    camera = property(lambda self: self.tracker.camera, lambda self, value: setattr(self.tracker, "camera", value))
    tracks = property(lambda self: self.tracker.tracks)
    target_id = property(lambda self: self.tracker.target_id)

    def display_detections(self):
        return self.tracker.display_detections()

    def _judge(self, look):
        """(limit, rule that lowered it, rule that raised it) for one box."""
        limit, lowered, raised = self.sure_confidence, None, None
        found = [(value, r.id) for r in self.rules if (value := r.limit(look)) is not None]
        low = min((x for x in found if x[0] < self.sure_confidence), default=None)
        high = max((x for x in found if x[0] >= self.sure_confidence), default=None)
        if low is not None:
            limit, lowered = low
        if high is not None:
            limit, raised = high
        return limit, lowered, raised

    def update(self, frame, detections, absence_confidence, scene=None):
        obs, chosen = self.tracker.update(frame, detections, absence_confidence)
        scene = Scene() if scene is None else scene
        now = frame.captured_at
        self.verdict = None
        if self.past and now < self.past[-1].t or self.sure is not None and now < self.sure.t:
            self._forget()  # the clock went backwards, as in the tracker
        if detections is None:
            return obs, chosen
        cats = tuple(d for d in detections if d.label in self.tracker.labels)
        obs, chosen = self._apply(now, obs, chosen, cats, scene)
        self.past.append(Past(now, cats, scene))
        while self.past[0].t < now - HISTORY_S:
            self.past.popleft()
        return obs, chosen

    def _apply(self, now, obs, chosen, cats, scene):
        past = tuple(self.past)

        def judge(box, confidence):
            return self._judge(Look(now, box, confidence, scene, self.sure, past))

        if obs.detected and obs.confidence >= self.sure_confidence:
            limit, _, raised = judge(chosen.bbox, obs.confidence)
            limit = max(limit, self.sure_confidence)
            if obs.confidence < limit:
                self.verdict = Verdict(limit, obs.confidence, blocked=raised)
                return observation(now, None), None
            tracks = [t for t in self.tracker.tracks if overlap_of_smaller(t.current_box(), chosen.bbox) >= 0.5]
            finds = [t.detection_confidence for t in tracks if t.hit_this_frame]
            if finds:  # the confidence of this picture by itself, without what tracking adds
                look = Look(now, chosen.bbox, max(finds), scene, self.sure, past, any(t.id in self.confirmed for t in tracks))
                self.waiting = next((r.id for r in self.rules if not r.confirmed(look)), None)
            agreed = tracks if self.waiting is None else []
            self.confirmed = {t.id for t in self.tracker.tracks if t.id in self.confirmed or t in agreed}
            if self.waiting is not None:
                # a find that is waiting holds the robot still; a picture without it drops it
                if not finds:
                    return self._weak(now, observation(now, None), chosen, cats, scene, past, judge)
                self.verdict = Verdict(limit, obs.confidence, waits=self.waiting)
                return replace(obs, rule=self.waiting), chosen
            # The tracker stays sure through a few weak pictures. Only a picture that is clear by itself is remembered.
            clear = max(finds, default=0.0)
            if clear >= self.sure_confidence:
                self.sure = Sighting(now, clear, chosen.bbox, obs.distance_m)
            self.verdict = Verdict(self.sure_confidence, obs.confidence)
            return obs, chosen
        return self._weak(now, obs, chosen, cats, scene, past, judge)

    def _weak(self, now, obs, chosen, cats, scene, past, judge):
        """Nothing sure in this picture: does a rule let a weak find count?"""
        blocked, accepted = None, []
        for cat in sorted(cats, key=lambda d: -d.confidence):
            limit, lowered, raised = judge(cat.bbox, cat.confidence)
            if raised is not None:
                blocked = blocked or Verdict(limit, cat.confidence, blocked=raised)
            elif lowered is not None and cat.confidence >= limit:
                accepted.append((cat, Verdict(limit, cat.confidence, accepted=lowered)))
        if accepted:
            cat, self.verdict = accepted[0]
            # nearest is the safe choice among boxes on the same place
            distance = min(self.camera.distance_m(d)[0] for d, _ in accepted
                           if overlap_of_smaller(d.bbox, cat.bbox) >= self.tracker.same_cat_overlap)
            likely = observation(now, True, round(distance, 3), None, round(self.camera.retreat_bearing_deg(cat), 2),
                                 round(cat.confidence, 4))
            return replace(likely, rule=self.verdict.accepted), cat
        limit, lowered, raised = judge(None, 0.0)
        if lowered is not None and raised is None and limit <= 0:
            self.verdict = Verdict(limit, 0.0, accepted=lowered)
            held = Detection("cat", 0.0, self.sure.box)
            # the observation keeps what the tracker still believes, or nothing once it gave up
            likely = observation(now, True, self.sure.distance_m, None, round(self.camera.retreat_bearing_deg(held), 2),
                                 obs.confidence if obs.detected else 0.0)
            return replace(likely, rule=lowered), held
        best = max((d.confidence for d in cats), default=0.0)
        self.verdict = blocked or Verdict(self.sure_confidence, max(best, obs.confidence if obs.detected else 0.0))
        return obs, chosen


__all__ = ["REGISTRY", "Look", "Past", "Rule", "RuledEstimator", "Sighting", "Verdict", "near"]
