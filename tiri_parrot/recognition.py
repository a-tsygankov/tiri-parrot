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
- When rules disagree the strictest limit wins: that of a careful rule beats all lowered ones.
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
from typing import ClassVar

from .perception import classify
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
    careful: ClassVar[bool] = False  # its limit is the least that is needed, whatever other rules allow

    def limit(self, look: Look) -> float | None:
        """How sure the model must be of this box, or None when the rule does not apply."""
        return None

    def confirmed(self, look: Look) -> bool:
        """Asked about a cat that is sure enough: may it count as sure already? False makes it wait.
        look.confidence is that of this picture alone, look.known says that the rules agreed to this cat before."""
        return True


    def tracking(self) -> dict:
        """Other values for fields of tracking.TrackingEstimator, while the rule is on."""
        return {}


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
    reach: float = number(0.3, 0.05, 1.0, "May have moved by (share of the picture)")

    def limit(self, look):
        if look.box is None or look.since_sure > self.seconds or look.sure.confidence < self.before:
            return None
        # a jump can cross much of the picture, and the farther back the more of it
        return self.confidence if near(look.box, look.sure.box, self.reach + 0.5 * look.since_sure) else None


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
class OnAverage(Rule):
    id = "on_average"
    title = "Sure enough on average"
    detail = "Pictures of the last moments are averaged at one place, those without a find as 0. No clear picture is needed before."
    seconds: float = number(1.0, 0.3, 4.0, "Over how long (s)", 0.1)
    average: float = number(0.4, 0.15, 0.6, "Average needed")
    pictures: float = number(3, 2, 20, "At least this many pictures", 1)
    against: float = number(0.0, 0.0, 1.0, "Counts against it: share of another thing's confidence there")

    def worth(self, confidence, box, scene):
        other = max((o.confidence for o in scene.others if iou(o.bbox, box) >= 0.5), default=0.0) if self.against else 0.0
        return max(0.0, confidence - self.against * other)

    def limit(self, look):
        if look.box is None:
            return None
        box, total, n = look.box, self.worth(look.confidence, look.box, look.scene), 1
        for past in reversed(look.past):
            if look.t - past.t > self.seconds:
                break
            here = [d for d in past.cats if near(d.bbox, box, 0.25)]
            n += 1
            if here:
                best = max(here, key=lambda d: d.confidence)
                box, total = best.bbox, total + self.worth(best.confidence, best.bbox, past.scene)
        return min(look.confidence, 0.59) if n >= self.pictures and total / n >= self.average else None


@REGISTRY.add
@dataclass(frozen=True)
class LowerLimit(Rule):
    id = "lower_limit"
    title = "A lower limit for this model"
    detail = "Some models are rarely very sure, even of a clear cat. From here on a single find counts as likely."
    confidence: float = number(0.5, 0.2, 0.6, "Enough")

    def limit(self, look):
        return None if look.box is None else self.confidence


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
    careful = True
    title = "It looks more like something else"
    detail = "On a screen, or where the model sees a person or an object more clearly than a cat, weak finds do not count."
    confidence: float = number(0.6, 0.4, 1.0, "Then the cat must be this sure")
    share: float = number(1.0, 0.3, 1.0, "The other thing has at least this share of the cat's confidence")

    def limit(self, look):
        for other in look.scene.others if look.box is not None else ():
            inside = overlap_of_smaller(look.box, other.bbox) >= 0.8 \
                and look.box[2] * look.box[3] < other.bbox[2] * other.bbox[3]
            same = other.confidence > look.confidence * self.share and iou(look.box, other.bbox) >= 0.5
            if same or (inside and other.label in SCREENS):
                return self.confidence
        return None


@REGISTRY.add
@dataclass(frozen=True)
class WholePicture(Rule):
    id = "whole_picture"
    careful = True
    title = "The box covers most of the picture"
    detail = "Weak finds that large are usually the room, not a cat."
    share: float = number(0.5, 0.2, 1.0, "Share of the picture")
    confidence: float = number(0.6, 0.4, 1.0, "Then the cat must be this sure")

    def limit(self, look):
        large = look.box is not None and look.box[2] * look.box[3] >= self.share
        return self.confidence if large else None


@REGISTRY.add
@dataclass(frozen=True)
class PoorLight(Rule):
    id = "poor_light"
    careful = True
    title = "Be careful in the dark"
    detail = "In poor light the model sometimes is sure of a cat that is not there, so more is needed."
    light: float = number(0.2, 0.05, 1.0, "Dark means brightness below (1 = any light)")
    confidence: float = number(0.7, 0.6, 0.95, "Then the cat must be this sure")

    def limit(self, look):
        if look.box is None or look.scene.light is None and self.light < 1:
            return None
        return self.confidence if self.light >= 1 or look.scene.light < self.light else None


@REGISTRY.add
@dataclass(frozen=True)
class Tracking(Rule):
    id = "tracking"
    title = "How tracking adds up pictures"
    detail = "Tracking makes several finds of the same cat surer than one. A cat that is sure only because of other numbers here counts as likely."
    start: float = number(0.4, 0.2, 0.6, "A new cat starts from")
    keep: float = number(0.2, 0.2, 0.6, "A known cat goes on from")
    carry: float = number(0.7, 0.0, 0.95, "Weight of the pictures before")
    hold: float = number(0.4, 0.0, 1.5, "Kept without a find for (s)", 0.1)
    fade: float = number(0.2, 0.05, 1.0, "Half as sure after (s)")

    def tracking(self):
        return {"min_detection_confidence": max(self.start, self.keep), "low_confidence": self.keep, "hit_decay": self.carry,
                "max_coast_s": self.hold, "coast_half_life_s": self.fade}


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


# These two stay as they are, so that older results keep their meaning.
FLEXIBLE = ("just_seen", "weak_streak", "short_gap", "other_thing", "whole_picture")
REGISTRY.presets |= {"Fixed 60 %": REGISTRY.settings(), "Fixed 60 %, confirmed": REGISTRY.settings(on=["next_picture"]),
                     "Flexible": REGISTRY.settings(on=FLEXIBLE),
                     "Flexible, confirmed": REGISTRY.settings(on=(*FLEXIBLE, "next_picture"))}

# Found with scripts/rule_lab.py on public footage, not on Tiri; the results are in docs/RECOGNITION.md.
# RT-DETR reports dogs and dark shapes at 20 to 50 %, so it needs the strict one. The YOLOX models are blind rather than wrong.
_AVERAGED = {"rule_on_average_seconds": 2.4, "rule_on_average_average": 0.2, "rule_tracking_start": 0.6}
REGISTRY.presets |= {
    "Averaged, strict (RT-DETR)": REGISTRY.settings(on=["on_average", "tracking"]) | _AVERAGED
    | {"rule_on_average_pictures": 3.0, "rule_on_average_against": 0.8},
    "Averaged, sensitive (YOLOX)": REGISTRY.settings(on=["on_average", "tracking"]) | _AVERAGED
    | {"rule_on_average_pictures": 2.0, "rule_on_average_against": 0.0},
    # RF-DETR Nano is rarely wrong and rarely very sure: two weak finds within a second are enough to call a cat likely.
    "Averaged, short (RF-DETR Nano)": REGISTRY.settings(on=["on_average", "tracking"])
    | {"rule_on_average_seconds": 1.0, "rule_on_average_average": 0.2, "rule_on_average_pictures": 2.0, "rule_tracking_fade": 0.15}}


# ---------------------------------------------------------------------- running them

@dataclass(frozen=True)
class Verdict:
    """How the rules judged the newest picture."""
    limit: float  # how sure the model had to be
    confidence: float  # how sure it was: the tracker for a sure cat, else the box itself
    accepted: str | None = None  # the rule without which this would not count
    blocked: str | None = None  # the rule that raised the limit out of reach
    waits: str | None = None  # the rule that wants to see the cat again first
    before: str | None = None  # the status without any rule
    after: str | None = None  # the status with them
    votes: tuple = ()  # (rule, confidence of the box it was asked about, limit it wants or "wait")
    facts: dict | None = None  # what the rules knew: light, seconds since the last clear picture, how sure that was

    def to_dict(self):
        out = {"limit": round(self.limit, 3), "confidence": round(self.confidence, 3),
               "accepted": self.accepted, "blocked": self.blocked, "waits": self.waits}
        if self.facts is None:  # no rules
            return out
        return out | {"before": self.before, "after": self.after, "votes": [list(v) for v in self.votes], "facts": self.facts}


class RuledEstimator:
    """TrackingEstimator plus rules. Without rules the observations are exactly the tracker's."""

    def __init__(self, tracker=None, rules=(), *, sure_confidence=0.6):
        self.tracker = TrackingEstimator() if tracker is None else tracker
        self.plain = None  # tracking with its own numbers, beside a rule that changes them
        self._own = {k: getattr(self.tracker, k) for k in Tracking().tracking()}
        self.rules, self.sure_confidence = rules, sure_confidence
        self._forget()

    @property
    def rules(self):
        return self._rules

    @rules.setter
    def rules(self, rules):
        self._rules = tuple(rules)
        numbers = {k: v for r in self._rules for k, v in r.tracking().items()}
        if not numbers:
            self.plain = None
        elif self.plain is None:
            self.plain = replace(self.tracker, **self._own)
        for name, value in (self._own | numbers).items():
            setattr(self.tracker, name, value)

    def _forget(self):
        self.past = deque()
        self.sure = None
        self.waiting = None  # the rule that has not confirmed the newest find yet
        self.confirmed = set()  # ids of the tracks that every rule agreed to
        self.verdict = None
        self._votes = []

    def reset(self):
        self.tracker.reset()
        if self.plain is not None:
            self.plain.reset()
        self._forget()

    # the parts of the tracker that others use
    @property
    def camera(self):
        return self.tracker.camera

    @camera.setter
    def camera(self, value):
        for tracker in filter(None, (self.tracker, self.plain)):
            tracker.camera = value

    tracks = property(lambda self: self.tracker.tracks)
    target_id = property(lambda self: self.tracker.target_id)

    def display_detections(self):
        return self.tracker.display_detections()

    def _judge(self, look):
        """(limit, rule that lowered it, rule that raised it) for one box."""
        limit, lowered, raised = self.sure_confidence, None, None
        found = [(value, r.id) for r in self.rules if (value := r.limit(look)) is not None]
        self._votes += [(name, round(look.confidence, 3), round(value, 3)) for value, name in found]
        careful = {r.id for r in self.rules if r.careful}
        low = min((x for x in found if x[1] not in careful and x[0] < self.sure_confidence), default=None)
        high = max((x for x in found if x[1] in careful), default=None)
        if low is not None:
            limit, lowered = low
        if high is not None and (high[0] > limit or high[0] >= self.sure_confidence):
            limit, raised = high
        return limit, lowered, raised

    def update(self, frame, detections, absence_confidence, scene=None):
        obs, chosen = self.tracker.update(frame, detections, absence_confidence)
        plain = obs if self.plain is None else self.plain.update(frame, detections, absence_confidence)[0]
        status = lambda o: classify(o, self.sure_confidence, ()).value
        scene = Scene() if scene is None else scene
        now = frame.captured_at
        self.verdict = None
        if self.past and now < self.past[-1].t or self.sure is not None and now < self.sure.t:
            self._forget()  # the clock went backwards, as in the tracker
        if detections is None:
            return obs, chosen
        cats = tuple(d for d in detections if d.label in self.tracker.labels)
        sure, self._votes = self.sure, []
        obs, chosen = self._apply(now, obs, chosen, cats, scene)
        if self.plain is not None and status(obs) == "present" and status(plain) != "present":
            obs = replace(obs, rule=Tracking.id)
            self.verdict = replace(self.verdict, accepted=Tracking.id)
        if self.rules and self.verdict is not None:
            facts = {"light": scene.light, "since_clear": None if sure is None else round(now - sure.t, 3),
                     "clear": None if sure is None else round(sure.confidence, 3)}
            self.verdict = replace(self.verdict, before=status(plain), after=status(obs), votes=tuple(self._votes), facts=facts)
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
                if self.waiting is not None:
                    self._votes.append((self.waiting, round(look.confidence, 3), "wait"))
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
            if raised is not None and (cat.confidence < limit or limit >= self.sure_confidence):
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
