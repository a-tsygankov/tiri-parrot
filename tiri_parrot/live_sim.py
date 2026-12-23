"""Live simulator: a real camera watches the cat, a virtual robot reacts on screen.

    python -m tiri_parrot.live_sim            # http://127.0.0.1:8770, camera from the browser
    python -m tiri_parrot.live_sim --phone    # plus an HTTPS page the iPhone opens to be the camera

Frames come from a browser page (laptop webcam, an iPhone exposed as a webcam, a
video file), straight from an iPhone's Safari, or from the real robot's own camera
(robot_camera.py, only after Connect on the page). They run through the same code
the robot will use: a detectors_cv detector, tracking.TrackingEstimator and
play.PlaySession behind its safety gate. The robot itself is virtual: it moves
only on screen, and its movement is added to the measured cat distance. Nothing here
can move a real robot: the camera connection refuses to send commands. See
docs/LIVE-SIM.md.

The HTTP side is standard library. Detectors need requirements-vision.txt;
--phone also needs requirements-sim.txt (certificate and QR code).
"""
import argparse
import hmac
import importlib.util
import json
import math
import mimetypes
import re
import secrets
import socket
import ssl
import threading
import time
from collections import deque
from dataclasses import asdict, replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import parrot_camera
from .arstream import Frame, jpeg_info
from .diagnostics import endpoint
from .perception import classify
from .play import GateLimits, Interlocks, PlaySession, PreyState
from .play_modes import DEFAULT_MODE, MODES, mode_config
from .plugins import Profiles
from .recognition import REGISTRY, RuledEstimator
from .robot_camera import ROBOT, RobotCamera
from .sim_replay import Studio
from .sound_cues import NullBackend, SoundDirector
from .sounds import make_library
from .tracking import TrackingEstimator, snapshot as track_snapshot
from .vision import CameraModel

ROOT = Path(__file__).resolve().parent.parent
UI_DIR = ROOT / "ui"
DATA_DIR = ROOT / "local" / "sim"
TICK_SECONDS = 0.05
STATE_PERIOD = 0.1
MAX_FRAME_BYTES = 2 * 1024 * 1024
ROBOT_MAX_AGE_S = GateLimits().max_age_s  # what the real gate allows; the simulator may relax it
FOUND = TrackingEstimator().min_detection_confidence  # a box this sure counts as finding the cat
COMPARE_SHARE = 5  # with the Parrot camera on, at most 1/5 of the time goes to the clean picture
RESTART_SECONDS = 1.5  # a stop stays on screen this long before a new session is tried
SOURCES = ("browser", "phone", "robot")
VIEWS = ("front-camera", "room-camera")
VERDICTS = ("missed", "false", "good")
VERSION = re.compile(r"^[0-9A-Za-z.+_-]{1,60}$")
SHARED_FILES = ("dist/build-info.js", "dist/update.js", "dist/version.json")  # both pages need them
DETECTORS = ("rfdetr-nano", "rtdetr", "yolox-tiny", "yolox-nano")  # the first one installed is the default
OWN_RULES = {"rfdetr-nano": "Averaged, short (RF-DETR Nano)"}  # the set a model starts with, others with none


def own_rules(name):
    return REGISTRY.presets[OWN_RULES[name]] if name in OWN_RULES else REGISTRY.settings()


def detector_status(name):
    """None when `name` can be loaded, else what is missing."""
    missing = [m for m in ("cv2", "numpy") if importlib.util.find_spec(m) is None]
    if not missing:
        from .detectors_cv import MODELS, ONNXRUNTIME
        if name in ONNXRUNTIME and importlib.util.find_spec("onnxruntime") is None:
            missing = ["onnxruntime"]
    if missing:
        return "needs pip install -r requirements-vision.txt"
    if not (ROOT / MODELS[name][2]).is_file():
        return f"needs python -m tiri_parrot.video fetch-model --name {name}"
    return None


def load_detector(name):
    from .detectors_cv import MODELS, make_detector
    return make_detector(name, ROOT / MODELS[name][2])


class BadRequest(ValueError):
    pass


def ui_release():
    """Version of the built pages on disk, such as "0.8.0+1a2b3c4d5e6f", or None."""
    try:
        release = json.loads((UI_DIR / "dist" / "version.json").read_text("utf-8"))
        return f"{release['ui']}+{release['build']}"
    except (OSError, ValueError, KeyError, TypeError):
        return None


# (minimum, maximum) of every numeric setting
NUMBERS = {"fov_deg": (20.0, 130.0), "cat_height_m": (0.05, 0.8), "max_age_s": (0.1, 2.0), "room_m": (0.0, 10.0)}
NUMBERS |= {f"parrot_{name}": limits for name, limits in parrot_camera.LIMITS.items()}
NUMBERS |= REGISTRY.numbers()
SWITCHES = ("parrot", "auto_restart", "sound", "link", "owner", "battery", "path", *REGISTRY.switches())


class LiveSim:
    """All simulator state; thread-safe. One thread detects, another ticks the play logic."""

    def __init__(self, *, detector=None, seed=0, clock=time.monotonic, loader=load_detector,
                 status=detector_status, data_dir=DATA_DIR, use_own_rules=False):
        # use_own_rules: start with the rules of the model, and change them with it. Off for replays, which bring theirs.
        self.clock, self.loader, self.detector_status = clock, loader, status
        self.data_dir = Path(data_dir)
        self.rule_sets = Profiles(self.data_dir / "settings", REGISTRY)
        self.cond = threading.Condition(threading.RLock())
        self.seed, self.sessions = seed, 0
        self.started = clock()
        available = [n for n in DETECTORS if status(n) is None]
        self.settings = {
            "source": "browser", "view": "front-camera", "mode": DEFAULT_MODE,
            "detector": detector or (available[0] if available else DETECTORS[0]),
            "fov_deg": 65.0, "cat_height_m": 0.25, "max_age_s": 1.0, "room_m": 2.0,
            "auto_restart": True, "sound": False, "link": True, "owner": True, "battery": True, "path": True,
            "parrot": False}
        self.settings |= {f"parrot_{k}": v for k, v in asdict(parrot_camera.Look()).items()}
        # The robot's camera is another lens than yours; each keeps its own values while the other is used.
        self.other_lens = {"view": "front-camera", "fov_deg": self.settings["parrot_fov_deg"]}
        self.use_own_rules = use_own_rules
        # every rule off: a cat counts from 60 %
        self.settings |= own_rules(self.settings["detector"]) if use_own_rules else REGISTRY.settings()
        # perception
        self.pending = None  # (newest frame not yet analysed, clean JPEG or None)
        self.degrade = parrot_camera.Degrader(seed)
        self.link = parrot_camera.Link(seed)
        self.delivered = deque(maxlen=30)  # arrival times after the simulated Wi-Fi
        self.comparison = self._no_comparison()
        self.clean_jpeg = None
        self.compare_at = 0.0
        self.received = {s: deque(maxlen=30) for s in (*SOURCES, "replay")}  # arrival times
        self.replaying = False  # pictures come from a recording; the cameras are ignored
        self.phone_start = 0  # changes with every start of the camera: sent by the page, else the stops are counted
        self.phone_version = None  # of the page on the iPhone, as it said with its last picture
        self.recorder = None  # gets every original picture and trace line, see sim_recordings.Recorder
        self.numbers = 0
        self.detector, self.detector_name, self.detector_error = None, None, None
        self.estimator = RuledEstimator(rules=REGISTRY.make(self.settings), sure_confidence=GateLimits().min_confidence)
        self.camera_key = None
        self.installed = (-math.inf, [])  # (checked at, detector problems)
        self.observation = None  # as measured by the camera
        self.analysed = deque(maxlen=12)  # (sequence, frame, detections, observation, clean JPEG or None, when it was taken)
        self.finished = deque(maxlen=30)  # completion times
        self.detect_ms = None
        self.sequence = 0
        # play
        self.playing = False
        self.play = None
        self.decision = None
        self.refusal = None
        self.retry_at = 0.0
        self.offset_m = 0.0  # how far the virtual robot has retreated
        self.last_tick = None
        self.ages = deque(maxlen=200)  # observation age at the last 10 s of ticks
        self.events = deque(maxlen=60)
        self.event_count = 0
        self.library = make_library(1)
        self.director = None
        self.cue = {"n": 0, "action": "stop", "clip": None, "gain": 0.0}

    def event(self, kind, text):
        self.event_count += 1
        self.events.append({"n": self.event_count, "t": round(self.clock() - self.started, 2),
                            "kind": kind, "text": text})
        self.trace("log", event=kind, text=text)

    def trace(self, kind, **data):
        """What happened, for the recording. Call with the lock held."""
        if self.recorder is not None:
            self.recorder.trace(kind, self.clock(), data)

    def source(self):
        return "replay" if self.replaying else self.settings["source"]

    @staticmethod
    def _no_comparison():
        return {"seq": 0, "boxes": [], "pictures": 0, "clean_found": 0, "parrot_found": 0,
                "clean_confidence": 0.0, "parrot_confidence": 0.0}  # confidences are sums

    def look(self):
        return parrot_camera.Look(**{k: self.settings[f"parrot_{k}"] for k in parrot_camera.LIMITS})

    # -- frames
    def submit(self, jpeg, source, captured_at=None):
        """Take a frame from a camera. Only the newest one waits; older ones are dropped.
        captured_at: when it began to arrive, if that was earlier than now."""
        now = self.clock() if captured_at is None else captured_at
        info = jpeg_info(jpeg)
        if info is None:
            raise BadRequest("not a complete JPEG")
        with self.cond:
            self.received[source].append(now)
            if source != self.source():
                return False
            if self.recorder is not None:  # the original picture, before the Parrot camera spoils it
                self.recorder.frame(Frame(jpeg, now, self.numbers, None, info[0], info[1]))
            if self.settings["parrot"]:
                self.link.send(jpeg, now, self.look())
            else:
                self.numbers += 1
                self.pending = (Frame(jpeg, now, self.numbers, None, info[0], info[1]), None)
            self.cond.notify_all()
            return True

    def _next_frame(self, timeout):
        """(frame, clean JPEG or None) to analyse, waiting up to `timeout`; None when there is none.
        Call with the lock held."""
        if not self.settings["parrot"]:
            self.cond.wait_for(lambda: self.pending is not None or self.settings["parrot"], timeout)
            item, self.pending = self.pending, None
            return item
        arrival = self.link.next_arrival()
        if arrival is None or arrival > self.clock():
            self.cond.wait(timeout if arrival is None else min(timeout, arrival - self.clock()))
        arrived = self.link.receive(self.clock())
        self.delivered.extend(t for t, _ in arrived)
        if not arrived or not self.settings["parrot"]:
            return None
        look, fov = self.look(), self.settings["fov_deg"]
        moving = self.decision is not None and self.decision.allowed.speed_mps > 0
        # Stamped on arrival, like arstream does for the real robot: Wi-Fi delay does not
        # count as age there either, the robot simply reacts late.
        arrived_at, jpeg = arrived[-1]
        self.numbers += 1
        number = self.numbers
        self.cond.release()  # about 20 ms of picture work; let the play logic run
        try:
            made = self.degrade(jpeg, look, fov, moving)
        finally:
            self.cond.acquire()
        if made is None:
            return None
        return Frame(made[0], arrived_at, number, None, parrot_camera.WIDTH, parrot_camera.HEIGHT), made[1]

    def _camera(self, frame):
        s = self.settings
        fov = s["parrot_fov_deg"] if s["parrot"] else s["fov_deg"]
        key = (frame.width, frame.height, fov, s["cat_height_m"])
        if key != self.camera_key:
            # fov_deg is across the long side, so turning the phone does not change it
            focal = max(frame.width, frame.height) / 2 / math.tan(math.radians(fov) / 2)
            hfov = math.degrees(2 * math.atan(frame.width / 2 / focal))
            self.estimator.camera = CameraModel(frame.width, frame.height, hfov, s["cat_height_m"])
            self.estimator.reset()
            self.camera_key = key

    def _load(self, name):
        problem = self.detector_status(name)
        detector = None
        if problem is None:
            try:
                detector = self.loader(name)
            except Exception as exc:  # a broken model must not end the detector thread
                problem = f"{type(exc).__name__}: {exc}"
        with self.cond:
            self.detector, self.detector_name, self.detector_error = detector, name, problem
            self.estimator.reset()
            self.event("detector", f"{name} ready" if problem is None else f"{name}: {problem}")

    def analyse_next(self, timeout=0.2):
        """One step of the detector thread. True when a frame was analysed."""
        with self.cond:
            name = self.settings["detector"]
        if name != self.detector_name:
            self._load(name)
        with self.cond:
            if self.detector is None:
                self.cond.wait(timeout)
                self.pending = None
                return False
            detector, settings = self.detector, self.settings
            item = self._next_frame(timeout)
            if item is None or self.settings is not settings:  # reconfigured meanwhile: drop it
                return False
            frame, clean = item
        begin = self.clock()
        scene = None
        try:
            detections = detector.detect(frame)
            scene = detector.scene
        except Exception as exc:  # cannot tell, never "no cat"
            detections = None
            with self.cond:
                self.event("detector", f"frame failed: {type(exc).__name__}")
                self.trace("error", text=type(exc).__name__)
        with self.cond:
            if self.settings["parrot"] != settings["parrot"]:  # switched while detecting: the wrong lens
                return False
            self._camera(frame)
            self.observation, _ = self.estimator.update(frame, detections, detector.absence_confidence, scene)
            self.sequence += 1
            # the Parrot camera's Wi-Fi delay lies between taking the picture and its arrival
            taken = frame.captured_at - (settings["parrot_delay_ms"] / 1000 if settings["parrot"] else 0.0)
            self.analysed.append((self.sequence, frame, detections or [], self.observation, clean, taken))
            now = self.clock()
            self.finished.append(now)
            ms = (now - begin) * 1000
            self.detect_ms = ms if self.detect_ms is None else self.detect_ms * 0.8 + ms * 0.2
            self._trace_result(taken, ms, settings, scene, detections is not None)
            compare = clean is not None and detections is not None and now >= self.compare_at
            sequence = self.sequence
        if compare:
            self._compare(detector, settings, sequence, clean, detections)
        return True

    @staticmethod
    def found(detections):
        return any(d.confidence >= FOUND for d in detections)

    def _trace_result(self, taken, ms, settings, scene, judged):
        limits, obs = self.limits(), self.latest()
        _n, frame, detections, _obs, clean, _taken = self.analysed[-1]
        target = next((t for t in self.estimator.tracks if t.id == self.estimator.target_id), None)

        def place(box):  # boxes are stored for the original picture, also when recognition saw the Parrot's
            if clean is not None:
                box = parrot_camera.to_source(box, settings["parrot_fov_deg"], settings["fov_deg"], *jpeg_info(clean)[:2])
            return [round(v, 4) for v in box]
        best = max((d.confidence for d in detections), default=0.0)
        self.trace("result", picture_t=taken, ms=round(ms), found=self.found(detections), best=round(best, 3),
                   boxes=[place(d.bbox) + [round(d.confidence, 3)] for d in detections],
                   target=None if target is None else place(target.current_box()),
                   status=classify(obs, limits.min_confidence, limits.absence_sources).value,
                   confidence=round(obs.confidence, 3), distance_m=obs.distance_m,
                   closing_speed_mps=obs.closing_speed_mps, bearing_deg=obs.bearing_deg,
                   offset_m=round(self.offset_m, 3), tracks=len(self.estimator.tracks),
                   judged=judged, light=None if scene is None else scene.light,
                   others=[[d.label, *place(d.bbox), round(d.confidence, 3)] for d in (scene.others if scene else ())],
                   verdict=None if self.estimator.verdict is None else self.estimator.verdict.to_dict())

    def _compare(self, detector, settings, sequence, clean, parrot_detections):
        """Run the same model on the clean version of the picture just analysed, and keep score."""
        begin = self.clock()
        info = jpeg_info(clean)
        try:
            found = detector.detect(Frame(clean, begin, sequence, None, info[0], info[1]))
        except Exception:  # the Parrot picture went through; leave this pair out
            return
        if found is None:
            return
        with self.cond:
            now = self.clock()
            self.compare_at = now + max(1.0, (COMPARE_SHARE - 1) * (now - begin))
            if self.settings is not settings:
                return
            clean_best = max((d.confidence for d in found), default=0.0)
            parrot_best = max((d.confidence for d in parrot_detections), default=0.0)
            c = self.comparison
            self.clean_jpeg = clean
            self.comparison = {
                "seq": sequence,
                "boxes": [{"box": [round(v, 4) for v in d.bbox], "confidence": round(d.confidence, 3)} for d in found],
                "pictures": c["pictures"] + 1,
                "clean_found": c["clean_found"] + (clean_best >= FOUND),
                "parrot_found": c["parrot_found"] + (parrot_best >= FOUND),
                "clean_confidence": round(c["clean_confidence"] + clean_best, 3),
                "parrot_confidence": round(c["parrot_confidence"] + parrot_best, 3)}

    def clean_frame(self, sequence):
        with self.cond:
            return self.clean_jpeg if self.comparison["seq"] == sequence else None

    def frame(self, sequence):
        with self.cond:
            return next((f.jpeg for n, f, *_ in self.analysed if n == sequence), None)

    # -- play
    def latest(self, now=None):
        """perception.CatPerception: the camera's observation as the virtual robot would see it."""
        obs = self.observation
        if obs is None:
            return None
        obs = replace(obs, source=self.settings["view"])
        if obs.distance_m is None:
            return obs
        return replace(obs, distance_m=round(obs.distance_m + self.offset_m, 3))

    def limits(self):
        return replace(GateLimits(), max_age_s=self.settings["max_age_s"])

    def interlocks(self):
        s = self.settings
        return Interlocks(connected=s["link"], owner_held=s["owner"], battery_ok=s["battery"],
                          retreat_clear=s["path"] and self.offset_m < s["room_m"])

    def _new_session(self, now):
        s = self.settings
        limits = self.limits()
        play = PlaySession(self, self.seed + self.sessions, session_id=f"live-{self.sessions + 1}",
                           config=mode_config(s["mode"], limits), limits=limits)
        refusal = play.arm(now, self.interlocks())
        if refusal is not None:
            if refusal != self.refusal:
                self.event("waiting", refusal)
            self.refusal = refusal
            return
        self.sessions += 1
        self.refusal, self.play, self.decision = None, play, None
        self.director = SoundDirector(self.library, NullBackend(), self.seed + self.sessions)
        self.event("session", f"session {self.sessions} started ({s['mode']})")

    def tick(self):
        with self.cond:
            now = self.clock()
            dt = 0.0 if self.last_tick is None else max(0.0, now - self.last_tick)
            self.last_tick = now
            if self.observation is not None and self._fps(self.received[self.source()], now) > 0:
                self.ages.append(now - self.observation.observed_at)
            if not self.playing:
                return
            over = self.play is None or (self.play.gate.latched and self.play.state != PreyState.CAUGHT)
            if over and now >= self.retry_at:
                self._new_session(now)
            if self.play is None:
                return
            if self.play.state == PreyState.CAUGHT and self.settings["auto_restart"]:
                if self.play.rearm_after_catch(now, self.interlocks()):
                    self.event("session", "cat moved away, playing again")
            before, was_latched = self.decision, self.play.gate.latched
            d = self.decision = self.play.tick(now, self.interlocks())
            self.offset_m += d.allowed.speed_mps * dt
            if before is None or before.state != d.state:
                self.event("state", f"{d.state.value}: {d.stop_cause or d.proposed.reason}")
                self.trace("decision", state=d.state.value, stop_cause=d.stop_cause, reason=d.proposed.reason)
            if d.latched and not was_latched and d.state != PreyState.CAUGHT:
                self.retry_at = now + RESTART_SECONDS if self.settings["auto_restart"] else math.inf
            self.director.muted = not self.settings["sound"]
            cue = self.director.on_decision(d)
            if cue.action != "none":
                self.cue = {"n": self.cue["n"] + 1, "action": cue.action, "clip": cue.clip, "gain": cue.gain}

    # -- commands
    def start(self):
        with self.cond:
            self.playing, self.play, self.decision, self.refusal = True, None, None, None
            self.offset_m, self.retry_at = 0.0, 0.0
            self.event("session", "play switched on")

    def stop(self):
        with self.cond:
            if self.playing:
                self.event("session", "play switched off")
            self.playing, self.play, self.decision, self.refusal = False, None, None, None
            self.cue = {"n": self.cue["n"] + 1, "action": "stop", "clip": None, "gain": 0.0}

    def put_back(self):
        with self.cond:
            self.offset_m = 0.0

    def configure(self, changes):
        if not isinstance(changes, dict):
            raise BadRequest("settings must be an object")
        choices = {"source": SOURCES, "view": VIEWS, "mode": tuple(MODES), "detector": DETECTORS}
        clean = {}
        for key, value in changes.items():
            if key in choices:
                if value not in choices[key]:
                    raise BadRequest(f"{key} must be one of {', '.join(choices[key])}")
            elif key in NUMBERS:
                lo, hi = NUMBERS[key]
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not lo <= value <= hi:
                    raise BadRequest(f"{key} must be between {lo:g} and {hi:g}")
                value = float(value)
            elif key in SWITCHES:
                if not isinstance(value, bool):
                    raise BadRequest(f"{key} must be true or false")
            else:
                raise BadRequest(f"unknown setting {key}")
            clean[key] = value
        if clean.get("parrot") and importlib.util.find_spec("cv2") is None:
            raise BadRequest("the Parrot camera needs pip install -r requirements-vision.txt")
        with self.cond:
            before = self.settings
            to_robot = clean.get("source", before["source"]) == "robot"
            if to_robot != (before["source"] == "robot"):
                if self.replaying:
                    raise BadRequest("stop the replay first")
                lens, self.other_lens = self.other_lens, {k: before[k] for k in self.other_lens}
                clean = lens | clean
            if to_robot:
                if clean.get("parrot"):
                    raise BadRequest("these pictures already come from the Parrot's camera")
                clean["parrot"] = False
            if self.use_own_rules and "detector" in clean and REGISTRY.pick(before) == own_rules(before["detector"]):
                clean = own_rules(clean["detector"]) | clean  # rules the user chose stay
            changed = {k for k in clean if clean[k] != before[k]}
            if not changed:
                return
            self.settings = before | clean  # a new object: work in progress can tell it is out of date
            if any(k.startswith("parrot") for k in changed) or changed & {"source", "detector", "fov_deg"}:
                self.comparison, self.clean_jpeg, self.compare_at = self._no_comparison(), None, 0.0
            if changed & {"source", "parrot"}:
                self._forget_pictures()
            if changed & {"mode", "max_age_s"} and self.playing:  # these are fixed inside a session
                self.play, self.decision, self.retry_at = None, None, 0.0
            if changed & set(REGISTRY.settings()):
                self.estimator.rules = REGISTRY.make(self.settings)
            if "auto_restart" in changed and clean["auto_restart"]:
                self.retry_at = 0.0
            self.trace("settings", **self.settings)
            self.cond.notify_all()

    def _forget_pictures(self):
        self.link.waiting.clear()
        self.delivered.clear()
        self.pending, self.observation = None, None
        self.estimator.reset()

    def phone_sending(self, within=5.0):
        with self.cond:
            times = self.received["phone"]
            return bool(times) and self.clock() - times[-1] <= within

    def phone_stopped(self):
        """The iPhone page said that its camera is off."""
        with self.cond:
            self.received["phone"].clear()
            if isinstance(self.phone_start, int):
                self.phone_start += 1

    def cut(self):
        """The next picture has nothing to do with the last one: start tracking and play afresh."""
        with self.cond:
            self._forget_pictures()
            self.play, self.decision, self.refusal, self.retry_at = None, None, None, 0.0
            self.offset_m = 0.0

    def calibrate(self, distance_m):
        """The cat in view is `distance_m` from the camera: scale the cat height to match."""
        if isinstance(distance_m, bool) or not isinstance(distance_m, (int, float)) or not 0.2 <= distance_m <= 10:
            raise BadRequest("distance must be between 0.2 and 10 m")
        with self.cond:
            track = next((t for t in self.estimator.tracks if t.id == self.estimator.target_id), None)
            if track is None or not track.hit_this_frame:
                raise BadRequest("no cat in view right now")
            if track.truncated:
                raise BadRequest("the whole cat must be in view, not cut off at the top or bottom")
            height = self.settings["cat_height_m"] * distance_m / track.range_m.value
            lo, hi = NUMBERS["cat_height_m"]
            if not lo <= height <= hi:
                raise BadRequest(f"that would make the cat {height:.2f} m tall; check the distance and the box")
            self.settings = self.settings | {"cat_height_m": round(height, 3)}
            self.trace("settings", **self.settings)
            self.event("calibrated", f"cat height {height:.2f} m at {distance_m:g} m")

    def mark(self, verdict, sequence):
        """Save an analysed frame with the owner's verdict, for tuning recognition later."""
        if verdict not in VERDICTS:
            raise BadRequest(f"verdict must be one of {', '.join(VERDICTS)}")
        with self.cond:
            item = next((i for i in self.analysed if i[0] == sequence), None)
            if item is None:
                raise BadRequest("that frame is gone; try again")
            _n, frame, detections, obs, clean, _taken = item
            record = {"verdict": verdict, "detector": self.detector_name, "width": frame.width,
                      "height": frame.height, "detections": [d.to_dict() for d in detections],
                      "observation": obs.to_dict(), "settings": dict(self.settings)}
            self.event("marked", {"missed": "missed cat", "false": "not a cat", "good": "correct"}[verdict])
        folder = self.data_dir / "marks"
        folder.mkdir(parents=True, exist_ok=True)
        name = f"{time.strftime('%Y%m%d-%H%M%S')}-{sequence}-{verdict}"
        (folder / f"{name}.jpg").write_bytes(frame.jpeg)
        if clean is not None:
            (folder / f"{name}-clean.jpg").write_bytes(clean)
        (folder / f"{name}.json").write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8")
        return name

    # -- state for the page
    @staticmethod
    def _fps(times, now):
        recent = [t for t in times if now - t <= 2.0]
        if len(recent) < 2 or recent[-1] == recent[0]:
            return 0.0
        return round((len(recent) - 1) / (recent[-1] - recent[0]), 1)

    def _detectors(self, now):
        if now - self.installed[0] > 5.0:  # touches the disk; the page asks ten times a second
            self.installed = (now, [{"name": n, "problem": self.detector_status(n)} for n in DETECTORS])
        return self.installed[1]

    def state(self):
        with self.cond:
            now, s = self.clock(), self.settings
            limits, config = self.limits(), mode_config(s["mode"])
            obs = self.latest()
            sequence, frame, detections, *_ = self.analysed[-1] if self.analysed else (0, None, [], None)
            camera = self.estimator.camera
            age = None if obs is None else round(now - obs.observed_at, 3)
            status = classify(obs, limits.min_confidence, limits.absence_sources).value
            d = self.decision
            ages = sorted(self.ages)
            return {
                "t": round(now - self.started, 3),
                "settings": dict(s),
                "frame": None if frame is None else {"seq": sequence, "width": frame.width, "height": frame.height},
                "rates": {"camera_fps": self._fps(self.delivered if s["parrot"] else self.received[self.source()], now),
                          "detector_fps": self._fps(self.finished, now),
                          "detect_ms": None if self.detect_ms is None else round(self.detect_ms),
                          "age_p95_s": round(ages[int(len(ages) * 0.95)], 3) if ages else None,
                          "too_old_share": round(sum(a > ROBOT_MAX_AGE_S for a in ages) / len(ages), 3)
                          if ages else None},
                "comparison": self.comparison,
                "presets": parrot_camera.presets(),
                "detectors": self._detectors(now),
                "detector_error": self.detector_error if self.detector_name == s["detector"] else "loading",
                "detections": [{"box": [round(v, 4) for v in x.bbox], "confidence": round(x.confidence, 3),
                                "distance_m": round(camera.distance_m(x)[0], 2)} for x in detections],
                "tracks": track_snapshot(self.estimator),
                "target_id": self.estimator.target_id,
                "camera_distance_m": None if self.observation is None else self.observation.distance_m,
                "observation": None if obs is None else {**obs.to_dict(), "age_s": age},
                "cat_status": status,
                "verdict": None if self.estimator.verdict is None else self.estimator.verdict.to_dict(),
                "play": {"on": self.playing, "session": self.sessions if self.play else None,
                         "refusal": self.refusal, "decision": None if d is None else d.to_dict(),
                         "session_s": limits.session_s},
                "robot": {"offset_m": round(self.offset_m, 3), "speed_mps": d.allowed.speed_mps if d else 0.0},
                "interlocks": self.interlocks().to_dict(),
                "config": asdict(config),
                "limits": {"catch_envelope_m": limits.catch_envelope_m, "min_confidence": limits.min_confidence,
                           "max_age_s": limits.max_age_s, "robot_max_age_s": ROBOT_MAX_AGE_S,
                           "release_distance_m": limits.release_distance_m},
                "events": list(self.events)[-25:],
                "cue": dict(self.cue),
            }

    def run(self, stopping):
        def detect():
            while not stopping.is_set():
                self.analyse_next()
        threading.Thread(target=detect, daemon=True).start()
        while not stopping.is_set():
            self.tick()
            stopping.wait(TICK_SECONDS)


# ------------------------------------------------------------------------- servers

class BaseHandler(BaseHTTPRequestHandler):
    server_version = "tiri-live-sim/1"
    protocol_version = "HTTP/1.1"
    timeout = 30

    def log_message(self, fmt, *args):
        pass

    def reply(self, status, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if status >= 400:  # a refused body may be unread
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        self.wfile.write(data)

    def body(self, limit):
        try:
            size = int(self.headers.get("Content-Length", ""))
        except ValueError:
            raise BadRequest("Content-Length needed") from None
        if not 0 <= size <= limit:
            raise BadRequest("request too large")
        data = self.rfile.read(size)
        if len(data) != size:
            raise BadRequest("incomplete request")
        return data

    def static(self, relative):
        root = UI_DIR.resolve()
        target = (root / relative).resolve()
        if root not in target.parents or not target.is_file():
            if relative.startswith("dist/"):
                return self.reply(404, {"error": "page not built: cd ui && npm ci && npm run build"})
            return self.reply(404, {"error": "no such file"})
        ctype = "text/javascript" if target.suffix == ".js" else mimetypes.guess_type(target.name)[0]
        return self.reply(200, target.read_bytes(), ctype or "application/octet-stream")

    def take_frame(self, jpeg, source):
        sim = self.server.sim
        used = sim.submit(jpeg, source)
        # the Parrot camera needs something better than its own resolution to start from
        # and a recording must be good enough to replay with it switched on
        recorder = sim.recorder  # another thread may take it away
        recording = recorder is not None
        self.reply(200, {"used": used, "long_side": 1280 if sim.settings["parrot"] or recording else 640,
                         "recording": recording, "auto_days": recorder.library.limits["auto_days"] if recording and recorder.auto else None,
                         "replaying": sim.replaying})


class LocalHandler(BaseHandler):
    """The simulator page and its API, for browsers on this computer only."""

    def allowed(self):
        """Loopback names only (no DNS rebinding) and no requests from other sites."""
        host = self.headers.get("Host", "")
        origin = self.headers.get("Origin")
        return (urlsplit("//" + host).hostname in ("127.0.0.1", "localhost")
                and (origin is None or origin == f"http://{host}"))

    def do_GET(self):
        if not self.allowed():
            return self.reply(403, {"error": "open the simulator at 127.0.0.1"})
        url = urlsplit(self.path)
        path, sim = url.path, self.server.sim
        if path == "/":
            return self.static("sim/index.html")
        if path in ("/sim/sim.css", "/icons/icon-192.png", *(f"/{name}" for name in SHARED_FILES)) or (path.startswith("/dist/sim/") and path.endswith(".js")):
            return self.static(path.lstrip("/"))
        if path == "/api/state":
            return self.stream()
        if path in ("/api/frame.jpg", "/api/clean.jpg"):
            seq = parse_qs(url.query).get("seq", [""])[0]
            find = sim.frame if path == "/api/frame.jpg" else sim.clean_frame
            jpeg = find(int(seq)) if seq.isdecimal() else None
            return self.reply(404, {"error": "frame gone"}) if jpeg is None else self.reply(200, jpeg, "image/jpeg")
        if path.startswith("/api/sounds/"):
            clip = sim.library.get(path.removeprefix("/api/sounds/").removesuffix(".wav"))
            return self.reply(404, {"error": "no such sound"}) if clip is None \
                else self.reply(200, clip.wav_bytes(), "audio/wav")
        if path == "/api/recordings":
            return self.reply(200, self.server.studio.library.listing())
        if path.startswith("/api/recordings/"):
            return self.recording(path, {k: v[0] for k, v in parse_qs(url.query).items()})
        if path == "/api/rules":
            return self.reply(200, sim.rule_sets.listing())
        if path == "/api/phone":
            phone = self.server.phone
            return self.reply(200, None if phone is None else {"links": phone.links, "qr": phone.qr})
        return self.reply(404, {"error": "no such page"})

    def recording(self, path, query):
        studio = self.server.studio
        try:
            if path == "/api/recordings/detail":
                return self.reply(200, studio.detail(query.get("id")))
            if path == "/api/recordings/picture.jpg" and query.get("i", "").isdecimal():
                jpeg = studio.library.picture(query.get("clip"), int(query["i"]))
                if jpeg is not None:
                    return self.reply(200, jpeg, "image/jpeg")
        except ValueError as exc:
            return self.reply(404, {"error": str(exc)})
        return self.reply(404, {"error": "no such picture"})

    def do_POST(self):
        path, sim, studio = urlsplit(self.path).path, self.server.sim, self.server.studio
        try:
            body = self.body(MAX_FRAME_BYTES)  # read first: refusing with it unread resets the connection
            if not self.allowed():
                return self.reply(403, {"error": "cross-site request refused"})
            if path == "/api/frame":
                return self.take_frame(body, "browser")
            data = json.loads(body or b"{}")
            if not isinstance(data, dict):
                raise BadRequest("expected an object")
            result = {}
            if path == "/api/settings":
                sim.configure(data)
            elif path == "/api/rules/save":  # what is set on the page now, under a name
                sim.rule_sets.save(data.get("name"), sim.settings)
                result = sim.rule_sets.listing()
            elif path == "/api/rules/load":
                sim.configure(sim.rule_sets.get(data.get("name")))
            elif path == "/api/rules/delete":
                sim.rule_sets.delete(data.get("name"))
                result = sim.rule_sets.listing()
            elif path == "/api/play":
                sim.start() if data.get("on") is True else sim.stop()
            elif path == "/api/robot-camera":
                self.server.robot.start() if data.get("on") is True else self.server.robot.stop()
            elif path == "/api/put-back":
                sim.put_back()
            elif path == "/api/calibrate":
                sim.calibrate(data.get("distance_m"))
            elif path == "/api/mark":
                result = {"saved": studio.verdict(data.get("verdict"), data.get("seq"))}
            elif path == "/api/record":
                studio.record() if data.get("on") is True else studio.stop_recording(by_owner=True)
            elif path == "/api/keep-moment":
                studio.keep_moment(data.get("all") is True)
            elif path == "/api/replay":
                studio.replay(data["id"], data.get("from", 0), data.get("repeat") is True) if data.get("id") \
                    else studio.stop_replay()
            elif path == "/api/rerun":
                studio.rerun(data["id"], data.get("model"), data.get("every") is True, data.get("current") is True,
                             data.get("rules"), data.get("reuse")) \
                    if data.get("id") else studio.stop_rerun()
            elif path == "/api/why":
                result = studio.why(data.get("clip"), data.get("i"), data.get("run"))
            elif path == "/api/why-all":
                studio.why_all(data.get("id"), data.get("run"))
            elif path == "/api/recordings/delete-run":
                studio.library.delete_run(data.get("id"), data.get("run"))
            elif path == "/api/recordings/keep":
                studio.library.keep(data.get("id"), data.get("keep") is True)
            elif path == "/api/recordings/delete":
                studio.library.delete(data.get("id"))
            elif path == "/api/recordings/limits":
                studio.library.set_limits(data)
            else:
                return self.reply(404, {"error": "no such command"})
            return self.reply(200, result)
        except ValueError as exc:  # BadRequest and malformed JSON
            return self.reply(400, {"error": str(exc)})

    def stream(self):
        """Server-sent events: the whole state ten times a second."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        try:
            while not self.server.stopping.wait(STATE_PERIOD):
                state = self.server.sim.state() | self.server.studio.state() | {"robot_camera": self.server.robot.state()}
                self.wfile.write(b"data: " + json.dumps(state).encode("utf-8") + b"\n\n")
                self.wfile.flush()
        except OSError:
            pass  # the page was closed


class PhoneHandler(BaseHandler):
    """The camera page for the iPhone. Reachable from the home network, so it offers
    nothing but the page itself and, with the key from the QR code, sending frames."""

    FILES = {"/": "sim/phone.html", "/sim/sim.css": "sim/sim.css", "/dist/sim/phone.js": "dist/sim/phone.js",
             "/dist/sim/capture.js": "dist/sim/capture.js", "/dist/sim/version.js": "dist/sim/version.js"}
    FILES |= {f"/{name}": name for name in SHARED_FILES}

    def do_GET(self):
        relative = self.FILES.get(urlsplit(self.path).path)
        return self.reply(404, {"error": "no such page"}) if relative is None else self.static(relative)

    def do_POST(self):
        key = self.headers.get("X-Tiri-Key", "")
        try:
            body = self.body(MAX_FRAME_BYTES)
            if not hmac.compare_digest(key.encode(), self.server.key.encode()):
                return self.reply(403, {"error": "scan the QR code again"})
            path = urlsplit(self.path).path
            if path == "/api/stopped":
                self.server.sim.phone_stopped()
                return self.reply(200, {})
            if path != "/api/frame":
                return self.reply(404, {"error": "no such command"})
            version = self.headers.get("X-Tiri-Version", "")
            self.server.sim.phone_version = version if VERSION.match(version) else None
            start = self.headers.get("X-Tiri-Start", "")
            if VERSION.match(start):
                self.server.sim.phone_start = start
            return self.take_frame(body, "phone")
        except ValueError as exc:
            return self.reply(400, {"error": str(exc)})


class LocalServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port, sim, phone=None, studio=None, robot=None):
        super().__init__(("127.0.0.1", port), LocalHandler)
        self.sim, self.phone = sim, phone
        self.studio = Studio(sim) if studio is None else studio
        self.robot = RobotCamera(sim) if robot is None else robot  # connects only when asked to
        self.stopping = threading.Event()


class PhoneServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port, sim, context, addresses, host="0.0.0.0"):
        super().__init__((host, port), PhoneHandler)
        self.sim, self.context = sim, context
        self.key = secrets.token_urlsafe(12)
        self.links = [f"https://{a}:{self.server_address[1]}/#{self.key}" for a in addresses]
        self.qr = qr_svg(self.links[0])

    def finish_request(self, request, client_address):
        # Handshake in the connection's own thread, so a silent client cannot block the others.
        request.settimeout(10)
        with self.context.wrap_socket(request, server_side=True) as secure:
            self.RequestHandlerClass(secure, client_address, self)

    def handle_error(self, request, client_address):
        pass  # phones drop connections while they ask about the certificate


def qr_svg(text):
    import segno
    return segno.make(text, error="m").svg_inline(scale=5, dark="#12141a", light="#ffffff")


def lan_addresses():
    """This computer's private IPv4 addresses, the one on the default route first."""
    import ipaddress
    found = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("192.0.2.1", 9))  # documentation address; a UDP connect sends nothing
            found.append(probe.getsockname()[0])
        except OSError:
            pass
    try:
        found += [i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)]
    except OSError:
        pass
    return [a for a in dict.fromkeys(found)
            if ipaddress.ip_address(a).is_private and not ipaddress.ip_address(a).is_loopback]


def certificate(folder, addresses):
    """Paths of a self-signed certificate for `addresses`, made once and reused while they stay the same."""
    import datetime
    import ipaddress
    import os
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
    folder = Path(folder)
    cert_path, key_path = folder / "phone-cert.pem", folder / "phone-key.pem"
    now = datetime.datetime.now(datetime.timezone.utc)
    wanted = {ipaddress.ip_address(a) for a in addresses}
    if cert_path.is_file() and key_path.is_file():
        old = x509.load_pem_x509_certificate(cert_path.read_bytes())
        names = old.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        if set(names.get_values_for_type(x509.IPAddress)) == wanted \
                and old.not_valid_after_utc > now + datetime.timedelta(days=1):
            return cert_path, key_path
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Tiri live simulator")])
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(hours=1)).not_valid_after(now + datetime.timedelta(days=365))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(a) for a in sorted(wanted)]), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .sign(key, hashes.SHA256()))
    folder.mkdir(parents=True, exist_ok=True)
    fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                   serialization.NoEncryption()))
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    return cert_path, key_path


def make_phone_server(port, sim, folder=DATA_DIR, addresses=None, host="0.0.0.0"):
    addresses = lan_addresses() if addresses is None else addresses
    if not addresses:
        raise SystemExit("--phone: this computer has no home network address")
    try:
        cert, key = certificate(folder, addresses)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, key)
        return PhoneServer(port, sim, context, addresses, host)
    except ImportError as exc:
        raise SystemExit(f"--phone needs {exc.name}: pip install -r requirements-sim.txt") from None


def main(argv=None):
    parser = argparse.ArgumentParser(description="Live simulator: real camera, virtual robot. Never moves a real one.")
    parser.add_argument("--port", type=int, default=8770)
    parser.add_argument("--phone", action="store_true",
                        help="also serve an HTTPS page on the home network so an iPhone can be the camera")
    parser.add_argument("--phone-port", type=int, default=8771)
    parser.add_argument("--detector", choices=DETECTORS, default=None, help="default: the best one installed")
    parser.add_argument("--robot-ip", type=endpoint, default=ROBOT,
                        help="the real robot, if you use its camera (default: %(default)s)")
    parser.add_argument("--robot-bind", type=endpoint, default=None,
                        help="this computer's address on the robot's Wi-Fi (default: found by itself)")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--open", action="store_true", help="open the page in the default browser")
    args = parser.parse_args(argv)
    sim = LiveSim(detector=args.detector, seed=args.seed, use_own_rules=True)
    phone = make_phone_server(args.phone_port, sim) if args.phone else None
    server = LocalServer(args.port, sim, phone, robot=RobotCamera(sim, args.robot_ip, args.robot_bind))
    if phone is not None:
        sim.configure({"source": "phone"})
        threading.Thread(target=phone.serve_forever, daemon=True).start()
        print("iPhone camera page (or scan the code in the simulator):", *phone.links, sep="\n  ", flush=True)
    threading.Thread(target=sim.run, args=(server.stopping,), daemon=True).start()
    threading.Thread(target=server.studio.run, args=(server.stopping,), daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"Simulator with a virtual robot: {url}  (Ctrl+C to quit)", flush=True)
    if args.open:
        import webbrowser
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Stopped.")
    finally:
        server.stopping.set()
        server.robot.close()
        server.studio.close()
        server.server_close()
        if phone is not None:
            phone.shutdown()
            phone.server_close()


if __name__ == "__main__":
    main()
