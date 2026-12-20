"""M3 control app server: local REST + WebSocket over the prey play logic in simulation.

`python -m tiri_parrot.control_server` serves the TypeScript UI from ui/ and the
API described in docs/CONTROL-APP.md on 127.0.0.1. Each session is a
play.PlaySession (seeded prey behavior behind play.PlayGate, which wraps
core.SafetyArbiter) fed by a simulated world. There is no code path to a real
robot, no velocity or raw command endpoint, and no jump/posture/animation call.
Stop needs no token and always latches. Arming needs the token; the owner
deadman is a WebSocket heartbeat and its release latches a stop. `--video demo`
loops a synthetic clip through video_hub.VideoHub for the video panel; it is
display only and does not feed the behavior. Standard library only. This is a
supervision console prototype, not a safety certification.
"""
import argparse
import base64
import hashlib
import hmac
import json
import math
import mimetypes
import os
import random
import secrets
import signal
import socket
import struct
import subprocess
import threading
import time
from collections import deque
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import __version__
from .cf_access import AccessDenied, AccessVerifier
from .perception import SCHEMA_VERSION as OBSERVATION_SCHEMA, CatObservation
from .play import GateLimits, Interlocks, PlaySession, PreyState
from .play_modes import DEFAULT_MODE, MODES, mode_config
from .sound_cues import AplayBackend, AudioBackend, NullBackend, SoundDirector
from .sounds import make_library
from .video_hub import CONTENT_TYPE as MJPEG_CONTENT_TYPE, VideoHub

SCHEMA = 1
TICK_SECONDS = 0.05
STATUS_PERIOD = 0.1
DEADMAN_MAX_AGE = 0.3  # seconds since the last held heartbeat
PREFLIGHT_SECONDS = 10.0  # time allowed to engage the deadman (and pass play preflight) after arming
REARM_SECONDS = 10.0  # a rearm request waits this long for the deadman and a clear cat
MIN_BATTERY_PERCENT = 30
EVENT_LIMIT = 200
FAULT_KINDS = ("link-loss", "stale-camera", "cat-near", "cat-hidden", "blocked-path", "low-battery")
LIMITS = GateLimits()
UI_DIR = Path(__file__).resolve().parent.parent / "ui"
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MJPEG_PATH = "/api/v1/video.mjpeg"
SOUND_PATH = "/api/v1/sounds/"  # + <clip>.wav, allowlisted clips only
SOUND_BACKENDS = ("browser", "aplay", "none")
SESSIONS_PATH = "/api/v1/sessions/"  # + <session id>.jsonl
UI_VERSION_FILE = "dist/version.json"  # written by ui/tools/stamp.mjs --finish, last step of the UI build


def server_build(env=None):
    """Build id of this server: TIRI_BUILD, else the git commit of the checkout, else "dev"."""
    env = os.environ if env is None else env
    raw = (env.get("TIRI_BUILD") or "").strip()
    if not raw:
        try:
            raw = subprocess.run(["git", "-c", "safe.directory=*", "rev-parse", "--short=12", "HEAD"], cwd=Path(__file__).resolve().parent,
                                 capture_output=True, text=True, timeout=5, check=True).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            raw = ""
    raw = raw[:40]
    return raw if raw and all(c.isalnum() or c in "._-" for c in raw) else "dev"


# --------------------------------------------------------------------------- world

class SimWorld:
    """Seeded stand-in for robot telemetry and perception. Values are illustrative."""

    def __init__(self, seed=0, battery_pct=90.0):
        self.rng = random.Random(seed)
        self.battery_pct = float(battery_pct)
        self.cat_distance_m = 2.6
        self.closing_speed_mps = 0.0
        self.observed_at = None
        self.measured_speed = 0.0
        self.faults = set()
        self._phase = self.rng.uniform(0, 6.28)

    def step(self, now, dt, commanded_speed):
        drain = 0.01 + 0.2 * abs(commanded_speed)
        self.battery_pct = max(0.0, self.battery_pct - drain * dt)
        # first-order lag toward the commanded speed (about 0.1 s)
        alpha = min(1.0, dt / 0.1) if dt > 0 else 0.0
        self.measured_speed += (commanded_speed - self.measured_speed) * alpha
        if dt > 0:
            # A cat that drifts toward and away from the robot on a slow cycle,
            # with noise; a retreating robot adds distance. Illustrative only.
            self._phase += dt * 2 * 3.14159 / 25.0
            drift = -0.18 * math.sin(self._phase)
            before = self.cat_distance_m
            d = before + (drift + self.measured_speed) * dt + self.rng.gauss(0.0, 0.05) * dt ** 0.5
            self.cat_distance_m = min(3.5, max(0.9, d))
            closing = (before - self.cat_distance_m) / dt
            self.closing_speed_mps += (closing - self.closing_speed_mps) * min(1.0, dt / 0.5)
        if "stale-camera" not in self.faults:
            self.observed_at = now

    @property
    def connected(self):
        return "link-loss" not in self.faults

    @property
    def reported_battery(self):
        return min(self.battery_pct, 20.0) if "low-battery" in self.faults else self.battery_pct

    @property
    def cat_distance(self):
        return 0.5 if "cat-near" in self.faults else self.cat_distance_m

    @property
    def retreat_clear(self):
        return "blocked-path" not in self.faults


class SimCatPerception:
    """perception.CatPerception over SimWorld; source "sim" (a whole-room view)."""

    def __init__(self, world):
        self.world = world

    def latest(self, now):
        w = self.world
        if w.observed_at is None:
            return None
        if "cat-hidden" in w.faults:
            return CatObservation(w.observed_at, None, confidence=0.0, source="sim")
        return CatObservation(w.observed_at, True, round(w.cat_distance, 3), round(w.closing_speed_mps, 3),
                              0.0, 0.95, "sim")


# --------------------------------------------------------------------------- sound

class BrowserBackend:
    """sound_cues.AudioBackend that plays nothing on the server: each cue becomes a
    `sound` event, and UI clients that opted in play the allowlisted WAV themselves."""

    def __init__(self, emit):
        self.emit = emit

    def play(self, clip, gain):
        self.emit("sound", {"action": "play", "clip": clip.name, "gain": round(gain, 3),
                            "url": f"{SOUND_PATH}{clip.name}.wav"})

    def stop(self):
        self.emit("sound", {"action": "stop"})


# ---------------------------------------------------------------------- controller

class Controller:
    """All session state; thread-safe. `clock` returns monotonic seconds."""

    def __init__(self, seed=0, battery_pct=90.0, clock=time.monotonic, wall=time.time, video=None,
                 sound="browser", robot=None):
        self.clock, self.wall = clock, wall
        # None: simulator only. A robot_bridge.BenchRobot: frames go to a real robot on a
        # stand; link and battery interlocks come from it; the cat stays simulated.
        self.robot = robot
        self.session_log = None  # session_log.SessionLog when the server keeps logs
        self.mode = DEFAULT_MODE  # game mode of the current or last session
        self.lock = threading.RLock()
        self.sound_library = make_library(1)  # the allowlist served at SOUND_PATH
        if isinstance(sound, AudioBackend):
            self.sound_backend, self.sound_backend_name = sound, type(sound).__name__
        elif sound == "browser":
            self.sound_backend, self.sound_backend_name = BrowserBackend(self._emit), "browser"
        elif sound == "aplay":
            self.sound_backend, self.sound_backend_name = AplayBackend(), "aplay"
        elif sound == "none":
            self.sound_backend, self.sound_backend_name = NullBackend(), "none"
        else:
            raise ValueError("sound must be browser, aplay, none or an AudioBackend")
        self.sound_muted = True  # owner choice; muted at every server start
        self.director = None
        self.last_cue = None
        self.world = SimWorld(seed, battery_pct)
        self.perception = SimCatPerception(self.world)
        self.video = video  # VideoSource or None
        self.seed = seed
        self.sessions_started = 0
        self.events = deque(maxlen=EVENT_LIMIT)
        self.listeners = set()
        self.seq = 0
        self.session_id = None
        self.session_seed = None
        self.phase = "idle"  # idle | preflight | running | ended
        self.preflight_deadline = None
        self.arm_refusal = None
        self.rearm_deadline = None
        self.play = None  # PlaySession
        self.decision = None  # latest play.Decision
        self.latched = False
        self.reason = None
        self.commanded = 0.0
        self.deadman = {}  # connection id -> monotonic time of last held heartbeat
        self.last_tick = None
        self._last_state = None
        self._emit("server-start", {"source": self.source})

    # -- events
    def _emit(self, kind, detail=None):
        self.seq += 1
        event = {"schema": SCHEMA, "seq": self.seq, "t": round(self.wall(), 3),
                 "mono": round(self.clock(), 3), "session": self.session_id,
                 "kind": kind, "detail": detail or {}}
        self.events.append(event)
        for listener in list(self.listeners):
            listener(event)
        return event

    @property
    def source(self):
        return "simulator" if self.robot is None else self.robot.source

    def attach_log(self, log):
        """Write every event from now on to `log` (a session_log.SessionLog)."""
        with self.lock:
            self.session_log = log
            for event in self.events:  # what happened before the log was attached (server start)
                log.on_event(event)
            self.listeners.add(log.on_event)

    def recent_events(self, limit=50):
        with self.lock:
            return list(self.events)[-max(0, min(limit, EVENT_LIMIT)):]

    # -- interlocks
    def owner_held(self, now):
        return any(now - t <= DEADMAN_MAX_AGE for t in self.deadman.values())

    def link_ok(self, now):
        return self.world.connected and (self.robot is None or self.robot.connected(now))

    def battery(self):
        """Battery percent the interlock uses, or None when unknown."""
        if self.robot is not None:
            return self.robot.battery_percent
        return self.world.reported_battery

    def interlocks(self, now):
        w = self.world
        battery = self.battery()
        return Interlocks(connected=self.link_ok(now), owner_held=self.owner_held(now),
                          battery_ok=battery is not None and battery >= MIN_BATTERY_PERCENT,
                          retreat_clear=w.retreat_clear)

    def set_deadman(self, conn_id, held):
        with self.lock:
            now = self.clock()
            if held:
                self.deadman[conn_id] = now
            else:
                self.deadman.pop(conn_id, None)
            if held and self.phase == "preflight" and not self.latched:
                self._try_arm(now)

    def _try_arm(self, now):
        refusal = self.play.arm(now, self.interlocks(now))
        if refusal is None:
            self.phase = "running"
            self.arm_refusal = None
            self._emit("deadman-engaged", {})
        elif refusal != self.arm_refusal:
            self.arm_refusal = refusal
            self._emit("arm-refused", {"reason": refusal})

    # -- commands
    @property
    def active(self):
        return self.phase in ("preflight", "running") and not self.latched

    @property
    def caught(self):
        return self.decision is not None and self.decision.state == PreyState.CAUGHT and self.phase == "running"

    def start(self, mode_name=None):
        """Arm a session in a game mode (play_modes.MODES); None or "prey" is the default mode."""
        with self.lock:
            name = DEFAULT_MODE if mode_name in (None, "prey") else mode_name
            if not isinstance(name, str) or name not in MODES:
                raise ApiError(400, "bad-mode", "mode must be omitted, \"prey\" or one of: " + ", ".join(MODES))
            config = mode_config(name, LIMITS)
            if self.active:
                raise ApiError(409, "session-active", "end or stop the current session first")
            now = self.clock()
            stamp = datetime.fromtimestamp(self.wall(), timezone.utc).strftime("%Y%m%d-%H%M%S")
            self.session_id = f"s-{stamp}-{secrets.token_hex(2)}"
            self.session_seed = self.seed + self.sessions_started
            self.sessions_started += 1
            self.play = PlaySession(self.perception, self.session_seed, session_id=self.session_id,
                                    config=config, limits=LIMITS)
            self.mode = name
            if self.director is not None:
                self.director.mute()
            self.director = SoundDirector(self.sound_library, self.sound_backend, self.session_seed)
            if not self.sound_muted:
                self.director.unmute()
            self.decision = None
            self.phase = "preflight"
            self.preflight_deadline = now + PREFLIGHT_SECONDS
            self.arm_refusal = None
            self.rearm_deadline = None
            self.latched = False
            self.reason = None
            self.commanded = 0.0
            self.deadman.clear()  # a hold from before arming does not count
            self._last_state = None
            self._emit("session-start", {"seed": self.session_seed, "source": self.source, "mode": name})

    def stop(self, reason="emergency-stop", source="api"):
        with self.lock:
            self.commanded = 0.0
            if self.robot is not None:
                self.robot.stop(reason)  # zero frames now, not at the next tick
            if self.play is not None and self.phase in ("preflight", "running"):
                self.play.emergency_stop()
            self._silence()
            if not self.latched or self.reason == "catch-envelope":
                self.latched = True
                self.reason = reason
            self._emit("stop", {"reason": reason, "source": source})

    def end(self):
        with self.lock:
            if self.phase in ("preflight", "running"):
                if self.play is not None:
                    self.play.end()
                self._silence()
                self.commanded = 0.0
                if self.robot is not None:
                    self.robot.stop("owner-ended")
                self.phase = "ended"
                if not self.latched or self.reason == "catch-envelope":
                    self.latched = False
                    self.reason = "owner-ended"
                self._emit("session-end", {"reason": self.reason})

    def rearm(self):
        """Owner asks to continue after a catch. The request waits up to REARM_SECONDS
        for the deadman to be held and the cat to be clear, so a mouse user can click
        the button and then hold to play."""
        with self.lock:
            if not self.caught or self.reason != "catch-envelope":
                raise ApiError(409, "not-caught", "rearm is only possible after a catch")
            now = self.clock()
            self.rearm_deadline = now + REARM_SECONDS
            self._emit("rearm-requested", {})
            self._try_rearm(now)

    def _try_rearm(self, now):
        if self.play.rearm_after_catch(now, self.interlocks(now)):
            self.rearm_deadline = None
            self.latched = False
            self.reason = None
            self._emit("rearm", {})
        elif now >= self.rearm_deadline:
            self.rearm_deadline = None
            self._emit("rearm-expired", {})

    def set_fault(self, kind, active):
        with self.lock:
            if kind not in FAULT_KINDS:
                raise ApiError(400, "bad-fault", "unknown fault kind")
            if active is not True and active is not False:
                raise ApiError(400, "bad-fault", "active must be a boolean")
            (self.world.faults.add if active else self.world.faults.discard)(kind)
            self._emit("fault", {"kind": kind, "active": active})

    # -- sound
    def set_sound(self, muted):
        with self.lock:
            if muted is not True and muted is not False:
                raise ApiError(400, "bad-sound", "muted must be a boolean")
            self.sound_muted = muted
            if self.director is not None:
                (self.director.mute if muted else self.director.unmute)()
            self._emit("sound-setting", {"muted": muted})

    def _silence(self):
        if self.director is not None and self.director.playing:
            self.director._stop()  # stop playback now; the owner's mute choice is unchanged

    def _cue(self, decision):
        if self.director is None:
            return
        cue = self.director.on_decision(decision)
        if cue.action != "none" or cue.reason.startswith("backend-error"):
            self.last_cue = {"action": cue.action, "clip": cue.clip, "state": cue.state, "reason": cue.reason}
        if cue.reason.startswith("backend-error") and not self.sound_muted:
            self.sound_muted = True  # the director failed quiet; show it as muted
            self._emit("sound-setting", {"muted": True, "reason": cue.reason})

    def sound_wav(self, name):
        clip = self.sound_library.get(name)
        return None if clip is None else clip.wav_bytes()

    # -- control loop
    def tick(self):
        with self.lock:
            now = self.clock()
            dt = 0.0 if self.last_tick is None else max(0.0, now - self.last_tick)
            self.last_tick = now
            if self.phase == "preflight" and not self.latched:
                if self.owner_held(now):
                    self._try_arm(now)
                if self.phase == "preflight" and now >= self.preflight_deadline:
                    self.latched = True
                    self.reason = "deadman-not-engaged" if self.arm_refusal is None else self.arm_refusal
                    self.play.emergency_stop()
                    self._emit("stop", {"reason": self.reason, "source": "server"})
            if self.rearm_deadline is not None:
                if self.caught and self.reason == "catch-envelope":
                    self._try_rearm(now)
                else:
                    self.rearm_deadline = None
            self.commanded = 0.0
            if self.phase == "running" and self.play is not None:
                was_latched = self.latched
                d = self.play.tick(now, self.interlocks(now))
                self.decision = d
                self._cue(d)
                if d.latched:
                    if not was_latched or (self.reason == "catch-envelope" and d.stop_cause != "catch-envelope"):
                        self.latched = True
                        self.reason = d.stop_cause
                        self._emit("stop", {"reason": self.reason, "source": "play-gate"})
                    if d.state == PreyState.ENDED:
                        self.phase = "ended"
                        self.latched = False
                        self._emit("session-end", {"reason": self.reason})
                else:
                    self.commanded = d.allowed.speed_mps
            self._drive_robot(now)
            self.world.step(now, dt, self.commanded)
            state = self._behavior_state()
            if state != self._last_state:
                self._emit("state-change", {"from": self._last_state, "to": state})
                self._last_state = state

    def _drive_robot(self, now):
        """One frame to the real robot per tick; a bench-gate latch stops the session."""
        if self.robot is None:
            return
        if self.phase != "running" or self.latched:
            self.robot.idle()
            return
        reason = self.robot.tick(self.commanded, self.owner_held(now))
        if reason is not None:
            self.commanded = 0.0
            self.latched = True
            self.reason = f"robot-gate-{reason}"
            if self.play is not None:
                self.play.emergency_stop()
            self._silence()
            self._emit("stop", {"reason": self.reason, "source": "robot-gate"})

    def _behavior_state(self):
        if self.phase == "idle":
            return "idle"
        if self.phase == "ended":
            return "ended"
        if self.phase == "preflight":
            return "fault" if self.latched else "preflight"
        if self.decision is None:
            return "idle"
        if self.decision.state == PreyState.CAUGHT and self.reason != "catch-envelope":
            return "fault"  # stopped by the owner or a fault after the catch
        return self.decision.state.value

    def status(self):
        with self.lock:
            now = self.clock()
            w = self.world
            d = self.decision
            age = None if w.observed_at is None else round(now - w.observed_at, 3)
            locks = self.interlocks(now)
            battery = self.battery() if locks.connected else None
            obs = self.perception.latest(now)
            cat_known = obs is not None and obs.detected is True
            preflight_left = None
            if self.phase == "preflight" and not self.latched:
                preflight_left = round(max(0.0, self.preflight_deadline - now), 2)
            if self.latched:
                safety_state = "latched"
            elif self.phase in ("preflight", "running"):
                safety_state = "armed"
            else:
                safety_state = "idle"
            return {
                "schema": SCHEMA,
                "server_time": round(self.wall(), 3),
                "monotonic": round(now, 3),
                "source": self.source,
                "robot": {
                    "connected": locks.connected,
                    "battery_pct": None if battery is None else round(battery, 1),
                    "battery_ok": battery is not None and battery >= MIN_BATTERY_PERCENT,
                    "commanded_speed_mps": round(self.commanded, 3),
                    "measured_speed_mps": self._measured_speed(locks.connected),
                    "bench": None if self.robot is None else self.robot.bench_status(),
                },
                "safety": {
                    "state": safety_state,
                    "latched": self.latched,
                    "reason": self.reason,
                    "owner_held": locks.owner_held,
                    "interlocks": {
                        "owner": locks.owner_held,
                        "link": locks.connected,
                        "battery": locks.battery_ok,
                        "fresh_observation": age is not None and age <= LIMITS.max_age_s,
                        "path_clear": locks.retreat_clear,
                    },
                },
                "behavior": {
                    "mode": self.mode if self.phase != "idle" else None,
                    "state": self._behavior_state(),
                    "intent_reason": d.proposed.reason if d else None,
                    "proposed": {"speed_mps": d.proposed.speed_mps, "reason": d.proposed.reason} if d else None,
                    "allowed": {"speed_mps": d.allowed.speed_mps, "reason": d.allowed.reason} if d else None,
                    "can_rearm": self.caught and self.reason == "catch-envelope",
                    "rearm_pending_s": None if self.rearm_deadline is None else round(max(0.0, self.rearm_deadline - now), 2),
                },
                "perception": {
                    "cat_status": d.cat.status.value if d else ("present" if cat_known else "unknown"),
                    "cat_distance_m": round(obs.distance_m, 2) if cat_known else None,
                    "closing_speed_mps": round(obs.closing_speed_mps or 0.0, 2) if cat_known else None,
                    "observation_age_s": age,
                    "retreat_clear": w.retreat_clear,
                    "source": "sim",
                },
                "session": {
                    "id": self.session_id,
                    "seed": self.session_seed,
                    "elapsed_s": round(d.t, 2) if d and self.phase != "preflight" else None,
                    "limit_s": LIMITS.session_s,
                    "preflight_deadline_s": preflight_left,
                    "arm_refusal": self.arm_refusal if self.phase == "preflight" else None,
                },
                "video": self.video_info(),
                "sound": {"muted": self.sound_muted, "backend": self.sound_backend_name,
                          "last_cue": self.last_cue},
                "faults": sorted(w.faults),
            }

    def _measured_speed(self, connected):
        if not connected:
            return None
        if self.robot is not None:
            return self.robot.measured_speed_mps
        return round(self.world.measured_speed, 3)

    def video_info(self):
        if self.video is None:
            return {"available": False, "url": None, "format": None, "source": None}
        return {"available": self.video.hub.latest_frame() is not None, "url": MJPEG_PATH,
                "format": "mjpeg", "source": self.video.source}

    def run(self, stop_event):
        while not stop_event.is_set():
            self.tick()
            stop_event.wait(TICK_SECONDS)


# --------------------------------------------------------------------------- video

class DemoVideo:
    """Loops a synthetic approach clip into a VideoHub at ~10 fps. Display only:
    its detections are drawn on the video panel but never reach the behavior."""

    source = "synthetic-demo"

    def __init__(self, hub=None, fps=10.0, frames=36, width=320, height=240):
        self.hub = hub or VideoHub()
        self.fps, self.frames, self.width, self.height = fps, frames, width, height

    def run(self, stop_event):
        from .arstream import Frame
        from .synthetic import approach_track, render_scene
        from .vision import CameraModel, Detection
        track = approach_track(self.frames)
        clip = []
        for blob in track:  # pure-Python JPEG encoding: about 20 ms a frame, done once
            if stop_event.is_set():
                return
            dets = [] if blob is None else [Detection("cat", 0.9, (blob.x, blob.y, blob.w, blob.h))]
            clip.append((render_scene(self.width, self.height, blob), dets))
        camera = CameraModel(width=self.width, height=self.height)
        n = 0
        while not stop_event.is_set():
            jpeg, dets = clip[n % len(clip)]
            frame = Frame(jpeg, time.monotonic(), n, None, self.width, self.height)
            self.hub.publish(frame, dets, None, camera)
            n += 1
            stop_event.wait(1.0 / self.fps)


class ApiError(Exception):
    def __init__(self, status, code, detail):
        super().__init__(detail)
        self.status, self.code, self.detail = status, code, detail


# ----------------------------------------------------------------------- websocket

def ws_accept_key(key):
    return base64.b64encode(hashlib.sha1((key + WS_GUID).encode("ascii")).digest()).decode("ascii")


def ws_encode(payload, opcode=0x1):
    header = bytearray([0x80 | opcode])
    n = len(payload)
    if n < 126:
        header.append(n)
    elif n < 65536:
        header += bytes([126]) + struct.pack("!H", n)
    else:
        header += bytes([127]) + struct.pack("!Q", n)
    return bytes(header) + payload


def ws_read_frame(rfile, max_len=65536):
    """Read one client frame. Returns (opcode, payload) or None on EOF/protocol error."""
    head = rfile.read(2)
    if len(head) < 2:
        return None
    opcode, masked, n = head[0] & 0x0F, head[1] & 0x80, head[1] & 0x7F
    if not head[0] & 0x80 or not masked:  # no fragmentation; clients must mask
        return None
    if n == 126:
        n = struct.unpack("!H", rfile.read(2))[0]
    elif n == 127:
        n = struct.unpack("!Q", rfile.read(8))[0]
    if n > max_len:
        return None
    mask = rfile.read(4)
    data = rfile.read(n)
    if len(mask) < 4 or len(data) < n:
        return None
    return opcode, bytes(b ^ mask[i % 4] for i, b in enumerate(data))


# -------------------------------------------------------------------------- server

class Handler(BaseHTTPRequestHandler):
    server_version = "tiri-control/1"
    protocol_version = "HTTP/1.1"

    @property
    def ctl(self):
        return self.server.controller

    def log_message(self, fmt, *args):  # keep the console readable
        if self.server.verbose:
            super().log_message(fmt, *args)

    # -- helpers
    def _send_json(self, status, body):
        data = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _error(self, err):
        self._send_json(err.status, {"error": err.code, "detail": err.detail})

    def _require_access(self):
        """Behind Cloudflare Access, every request but health must carry a valid
        Access token. STOP needs no arming token, but it does need Access."""
        verifier = self.server.access
        if verifier is None:
            return
        try:
            verifier.verify(verifier.token_from(self.headers))
        except AccessDenied as exc:
            self.close_connection = True  # any request body is left unread
            raise ApiError(403, "access-denied", f"Cloudflare Access sign-in required ({exc})") from None

    def _authorized(self):
        auth = self.headers.get("Authorization", "")
        return auth.startswith("Bearer ") and hmac.compare_digest(auth[7:].encode(), self.server.token.encode())

    def _body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > 4096:
            raise ApiError(400, "too-large", "body too large")
        raw = self.rfile.read(length) if length else b""
        if not raw:
            return {}
        try:
            body = json.loads(raw)
        except ValueError:
            raise ApiError(400, "bad-json", "body is not JSON") from None
        if not isinstance(body, dict):
            raise ApiError(400, "bad-json", "body must be an object")
        return body

    # -- routes
    def do_GET(self):
        url = urlsplit(self.path)
        path = url.path
        try:
            if path != "/api/v1/health":
                self._require_access()
            if path == "/api/v1/health":
                return self._send_json(200, {"ok": True, "schema": SCHEMA, "source": self.ctl.source})
            if path == "/api/v1/status":
                return self._send_json(200, self.ctl.status())
            if path == "/api/v1/version":
                return self._send_json(200, {
                    "server": {"version": __version__, "build": self.server.build},
                    "api_schema": SCHEMA,
                    "observation_schema": OBSERVATION_SCHEMA,
                    "ui": self.server.deployed_ui(),
                })
            if path == "/api/v1/events":
                q = parse_qs(url.query)
                try:
                    limit = int(q.get("limit", ["50"])[0])
                except ValueError:
                    raise ApiError(400, "bad-limit", "limit must be an integer") from None
                return self._send_json(200, {"events": self.ctl.recent_events(limit)})
            if path == "/api/v1/modes":
                return self._send_json(200, {"default": DEFAULT_MODE, "modes": [
                    {"name": m.name, "summary": m.summary, "scenario_ids": list(m.scenario_ids),
                     "default": m.name == DEFAULT_MODE} for m in MODES.values()]})
            if path == "/api/v1/sessions":
                log = self.ctl.session_log
                return self._send_json(200, {"enabled": log is not None,
                                             "sessions": [] if log is None else log.sessions()})
            if path.startswith(SESSIONS_PATH) and path.endswith(".jsonl"):
                return self._session_file(path[len(SESSIONS_PATH):-len(".jsonl")])
            if path == "/api/v1/video":
                return self._send_json(200, self.ctl.video_info())
            if path == MJPEG_PATH:
                return self._mjpeg()
            if path.startswith(SOUND_PATH) and path.endswith(".wav"):
                data = self.ctl.sound_wav(path[len(SOUND_PATH):-4])
                if data is None:
                    raise ApiError(404, "not-found", "no such clip")
                self.send_response(200)
                self.send_header("Content-Type", "audio/wav")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "max-age=3600")
                self.end_headers()
                self.wfile.write(data)
                return None
            if path == "/api/v1/ws":
                return self._websocket()
            if path.startswith("/api/"):
                raise ApiError(404, "not-found", "no such endpoint")
            return self._static(path)
        except ApiError as err:
            self._error(err)

    def do_POST(self):
        path = urlsplit(self.path).path
        try:
            self._require_access()
            body = self._body()
            if path == "/api/v1/stop":  # always allowed: it can only make things safer
                source = body.get("source") if isinstance(body.get("source"), str) else "api"
                self.ctl.stop("emergency-stop", source[:32])
                return self._send_json(200, self.ctl.status())
            if path in ("/api/v1/session", "/api/v1/session/end", "/api/v1/session/rearm", "/api/v1/sim/fault",
                        "/api/v1/sound"):
                if not self._authorized():
                    raise ApiError(401, "unauthorized", "missing or wrong token")
                if path == "/api/v1/session":
                    self.ctl.start(body.get("mode"))  # optional; a play_modes name or "prey"
                elif path == "/api/v1/session/end":
                    self.ctl.end()
                elif path == "/api/v1/session/rearm":
                    self.ctl.rearm()
                elif path == "/api/v1/sound":
                    self.ctl.set_sound(body.get("muted"))
                else:
                    self.ctl.set_fault(body.get("kind"), body.get("active"))
                return self._send_json(200, self.ctl.status())
            raise ApiError(404, "not-found", "no such endpoint")
        except ApiError as err:
            self._error(err)

    def _session_file(self, session_id):
        log = self.ctl.session_log
        target = None if log is None else log.path_for(session_id)
        if target is None:
            raise ApiError(404, "not-found", "no such session log")
        data = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.send_header("Content-Disposition", f'attachment; filename="tiri-{session_id}.jsonl"')
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def _mjpeg(self):
        video = self.ctl.video
        if video is None:
            raise ApiError(404, "no-video", "no video source; start the server with --video demo")
        self.send_response(200)
        self.send_header("Content-Type", MJPEG_CONTENT_TYPE)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        try:
            for chunk in video.hub.mjpeg_chunks(timeout=2.0, stop=self.server.stopping.is_set):
                self.wfile.write(chunk)
                self.wfile.flush()
        except OSError:
            pass  # viewer went away

    def _static(self, path):
        if path in ("", "/"):
            path = "/index.html"
        extra = {}
        if path == "/version.json":  # deployed UI release; checked network-only by the app
            path = "/" + UI_VERSION_FILE
        if path == "/sw.js":  # served from the root so its scope covers the whole app
            path = "/dist/sw.js"
            extra["Service-Worker-Allowed"] = "/"
        root = self.server.ui_dir.resolve()
        target = (root / path.lstrip("/")).resolve()
        if root not in target.parents or not target.is_file() or "node_modules" in target.parts:
            raise ApiError(404, "not-found", "no such file")
        if target.name == "index.html" and not (root / "dist" / "main.js").is_file():
            data = (b"<!doctype html><meta charset=utf-8><title>Tiri control</title>"
                    b"<p>UI not built. Run <code>cd ui &amp;&amp; npm ci &amp;&amp; npm run build</code>."
                    b"<form method=post action=/api/v1/stop><button>STOP</button></form>")
            ctype = "text/html; charset=utf-8"
        else:
            data = target.read_bytes()
            ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            if target.suffix == ".js":
                ctype = "text/javascript"
            elif target.suffix == ".webmanifest":
                ctype = "application/manifest+json"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        # The version manifest must never be served from any cache; the rest revalidates.
        self.send_header("Cache-Control", "no-store" if target.name == "version.json" else "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        for name, value in extra.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)

    def _websocket(self):
        key = self.headers.get("Sec-WebSocket-Key")
        if self.headers.get("Upgrade", "").lower() != "websocket" or not key:
            raise ApiError(400, "not-websocket", "expected a WebSocket upgrade")
        origin = self.headers.get("Origin")
        host = self.headers.get("Host")
        if origin and host and urlsplit(origin).netloc != host:
            raise ApiError(403, "bad-origin", "cross-origin WebSocket refused")
        self.send_response(HTTPStatus.SWITCHING_PROTOCOLS)
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", ws_accept_key(key))
        self.end_headers()
        self.wfile.flush()
        self.close_connection = True
        WsSession(self).run()


class WsSession:
    def __init__(self, handler):
        self.handler = handler
        self.ctl = handler.ctl
        self.sock = handler.connection
        self.send_lock = threading.Lock()
        self.closed = threading.Event()
        self.authenticated = False
        self.conn_id = id(self)

    def send(self, obj, opcode=0x1):
        payload = obj if isinstance(obj, bytes) else json.dumps(obj).encode("utf-8")
        with self.send_lock:
            try:
                self.sock.sendall(ws_encode(payload, opcode))
            except OSError:
                self.closed.set()

    def on_event(self, event):
        self.send({"type": "event", "event": event})

    def reader(self):
        try:
            while not self.closed.is_set():
                frame = ws_read_frame(self.handler.rfile)
                if frame is None:
                    break
                opcode, payload = frame
                if opcode == 0x8:
                    self.send(payload[:2], 0x8)
                    break
                if opcode == 0x9:
                    self.send(payload, 0xA)
                    continue
                if opcode != 0x1:
                    continue
                self.on_message(payload)
        except (OSError, ValueError, struct.error):
            pass
        finally:
            self.closed.set()

    def on_message(self, payload):
        try:
            msg = json.loads(payload)
        except ValueError:
            return
        if not isinstance(msg, dict):
            return
        kind = msg.get("type")
        if kind == "stop":
            self.ctl.stop("emergency-stop", "ui-ws")
        elif kind == "hello":
            token = msg.get("token")
            self.authenticated = isinstance(token, str) and hmac.compare_digest(
                token.encode(), self.handler.server.token.encode())
            self.send({"type": "hello-ack", "authenticated": self.authenticated})
        elif kind == "deadman" and self.authenticated:
            self.ctl.set_deadman(self.conn_id, msg.get("held") is True)

    def run(self):
        with self.ctl.lock:
            self.ctl.listeners.add(self.on_event)
        thread = threading.Thread(target=self.reader, daemon=True)
        thread.start()
        try:
            last_detection_t = None
            while not self.closed.is_set():
                self.send({"type": "status", "status": self.ctl.status()})
                video = self.ctl.video
                if video is not None:
                    msg = video.hub.latest_detection_message()
                    if msg is not None and msg.get("frame_t") != last_detection_t:
                        last_detection_t = msg.get("frame_t")
                        self.send(msg)
                self.closed.wait(STATUS_PERIOD)
        finally:
            with self.ctl.lock:
                self.ctl.listeners.discard(self.on_event)
            self.ctl.set_deadman(self.conn_id, False)  # a closed socket is a released deadman
            try:
                self.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


class ControlServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, controller, token, verbose=False, ui_dir=UI_DIR, access=None):
        super().__init__(address, Handler)
        self.access = access  # cf_access.AccessVerifier or None
        self.controller, self.token, self.verbose = controller, token, verbose
        self.ui_dir = Path(ui_dir)
        self.build = server_build()
        self.stopping = threading.Event()
        self._workers = [threading.Thread(target=controller.run, args=(self.stopping,), daemon=True)]
        if controller.video is not None:
            self._workers.append(threading.Thread(target=controller.video.run, args=(self.stopping,), daemon=True))

    def deployed_ui(self):
        """The UI release in the served directory ({"ui", "build"}), or None if not built."""
        try:
            data = json.loads((self.ui_dir / UI_VERSION_FILE).read_text("utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(data, dict) or not isinstance(data.get("ui"), str):
            return None
        return {k: data[k] for k in ("ui", "build") if isinstance(data.get(k), str)}

    def start_loop(self):
        for thread in self._workers:
            thread.start()

    def server_close(self):
        self.stopping.set()
        super().server_close()


def load_token(path):
    """Read the command token from `path`, creating it (mode 0600) on first run.

    A persistent token lets a bookmarked URL keep working across restarts. The
    file lives outside the repository (for example /var/lib/tiri-control/token).
    """
    path = Path(path)
    try:
        token = path.read_text(encoding="utf-8").strip()
        if len(token) >= 16:
            return token
    except FileNotFoundError:
        pass
    token = secrets.token_urlsafe(18)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(token + "\n")
    return token


def _env(name, default):
    return os.environ.get(f"TIRI_{name}", default)


def build_parser():
    parser = argparse.ArgumentParser(
        description="Tiri control app server (simulation by default; --robot bench for a robot on a stand). Options can also be set "
                    "with TIRI_HOST, TIRI_PORT, TIRI_SEED, TIRI_VIDEO, TIRI_SOUND, TIRI_TOKEN_FILE, TIRI_UI_DIR, TIRI_LOG_DIR, "
                    "TIRI_ACCESS_TEAM, TIRI_ACCESS_AUD, TIRI_ACCESS_EMAILS and TIRI_PUBLIC_URL.")
    parser.add_argument("--host", default=_env("HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(_env("PORT", "8765")))
    parser.add_argument("--seed", type=int, default=int(_env("SEED", "0")))
    parser.add_argument("--battery", type=float, default=90.0, help="starting simulated battery percent")
    token = parser.add_mutually_exclusive_group()
    token.add_argument("--token", default=None, help="fixed command token (tests); random by default")
    token.add_argument("--token-file", default=_env("TOKEN_FILE", None),
                       help="read the token from this file, creating it (0600) if missing")
    parser.add_argument("--video", choices=("none", "demo"), default=_env("VIDEO", "none"),
                        help="demo: loop a synthetic clip in the video panel (display only)")
    parser.add_argument("--sound", choices=SOUND_BACKENDS, default=_env("SOUND", "browser"),
                        help="browser: cues go to UI clients that opt in; aplay: play on this host; none")
    parser.add_argument("--log-dir", default=_env("LOG_DIR", None),
                        help="keep each session's events as JSON lines in this directory (newest 200 sessions)")
    parser.add_argument("--ui-dir", default=_env("UI_DIR", str(UI_DIR)), help="directory holding index.html and dist/")
    parser.add_argument("--access-team", default=_env("ACCESS_TEAM", None),
                        help="Cloudflare Access team name: require a valid Access token on every request but health")
    parser.add_argument("--access-aud", default=_env("ACCESS_AUD", None), help="Access application AUD tag")
    parser.add_argument("--access-emails", default=_env("ACCESS_EMAILS", ""),
                        help="optional comma-separated emails allowed in addition to the Access policy")
    parser.add_argument("--public-url", default=_env("PUBLIC_URL", None),
                        help="URL to print for the owner, e.g. https://tiri.example.com")
    bench = parser.add_argument_group(
        "bench robot (wheels off the floor only; command-line flags only, never from the environment)")
    bench.add_argument("--robot", choices=("sim", "bench"), default="sim",
                       help="bench: send the play gate's commands to a real Jumping Sumo on a stand, within the "
                            "bench limits; the cat stays simulated. Default sim.")
    bench.add_argument("--robot-ip", default=None, help="robot address on the isolated adapter, e.g. 192.168.2.1")
    bench.add_argument("--robot-bind", default=None, help="this host's address on that adapter, e.g. 192.168.2.2")
    bench.add_argument("--wheels-off-floor", action="store_true",
                       help="required with --robot bench: the robot is on a stand, wheels clear, no cat in the room")
    parser.add_argument("--verbose", action="store_true")
    return parser


def robot_limits():
    from .bench import MAX_SPEED_PERCENT
    from .robot_bridge import PULSE_CAP_SECONDS
    return f"{MAX_SPEED_PERCENT}% speed, {PULSE_CAP_SECONDS} s bursts, no turning"


def build_robot(args, link_factory=None):
    """None for the simulator; a BenchRobot after every bench condition is met."""
    if args.robot == "sim":
        if args.robot_ip or args.robot_bind or args.wheels_off_floor:
            raise SystemExit("--robot-ip, --robot-bind and --wheels-off-floor need --robot bench")
        return None
    if not args.wheels_off_floor:
        raise SystemExit("--robot bench needs --wheels-off-floor: robot on a stand, wheels clear, cat out of the room")
    if not args.robot_ip or not args.robot_bind:
        raise SystemExit("--robot bench needs --robot-ip and --robot-bind")
    from .bench import UdpLink
    from .robot_bridge import BenchRobot
    try:
        link = (link_factory or UdpLink)(args.robot_ip, args.robot_bind)
    except (OSError, ValueError) as exc:
        raise SystemExit(f"robot link failed: {type(exc).__name__}: {exc}") from None
    return BenchRobot(link)


def build_access(args):
    if not args.access_team and not args.access_aud:
        return None
    if not (args.access_team and args.access_aud):
        raise SystemExit("--access-team and --access-aud go together")
    verifier = AccessVerifier(args.access_team, args.access_aud, args.access_emails.split(","))
    if not verifier.refresh(force=True):
        print(f"WARNING: could not fetch Cloudflare Access keys yet ({verifier.last_error}); "
              "requests are refused until they load.", flush=True)
    return verifier


def main(argv=None):
    args = build_parser().parse_args(argv)
    access = build_access(args)
    if args.host not in ("127.0.0.1", "localhost", "::1"):
        print(f"WARNING: listening on {args.host}; the app has no TLS and the token travels in clear text. "
              "Keep it on a trusted LAN.")
    if args.token:
        token = args.token
    elif args.token_file:
        token = load_token(args.token_file)
    else:
        token = secrets.token_urlsafe(18)
    video = DemoVideo() if args.video == "demo" else None
    robot = build_robot(args)
    controller = Controller(seed=args.seed, battery_pct=args.battery, video=video, sound=args.sound, robot=robot)
    session_log = None
    if args.log_dir:
        from .session_log import SessionLog
        try:
            session_log = SessionLog(args.log_dir)
        except OSError as exc:
            print(f"WARNING: session log off, cannot use {args.log_dir}: {exc}", flush=True)
        else:
            controller.attach_log(session_log)
    server = ControlServer((args.host, args.port), controller, token, args.verbose, ui_dir=args.ui_dir, access=access)
    server.start_loop()

    def _terminate(signum, frame):  # systemd and docker stop send SIGTERM
        raise KeyboardInterrupt

    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _terminate)
    host = "127.0.0.1" if args.host in ("0.0.0.0", "::") else args.host
    base = (args.public_url or f"http://{host}:{server.server_address[1]}").rstrip("/")
    if robot is None:
        print(f"Simulation only. Open {base}/#token={token}", flush=True)
    else:
        print(f"BENCH ROBOT at {args.robot_ip}: wheels off the floor, simulated cat, at most "
              f"{robot_limits()}. Open {base}/#token={token}", flush=True)
    if access is not None:
        print(f"Cloudflare Access required ({access.domain}); direct requests without it are refused.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        controller.stop("emergency-stop", "server-shutdown")
        server.server_close()
        if robot is not None:
            with controller.lock:  # no tick may use the link while it closes
                robot.close()
        if session_log is not None:
            session_log.flush()
            session_log.close()
        print("Stopped (latched emergency-stop).", flush=True)


if __name__ == "__main__":
    main()
