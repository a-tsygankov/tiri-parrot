"""M3 control app server: local REST + WebSocket over the in-process simulator.

`python -m tiri_parrot.control_server` serves the TypeScript UI from ui/ and the
API described in docs/CONTROL-APP.md on 127.0.0.1. It drives core.Simulator and
a simulated world only. There is no code path to a real robot, no velocity or
raw command endpoint, and no jump/posture/animation call. Stop needs no token
and always latches. Arming needs the token; the owner deadman is a WebSocket
heartbeat and its release latches a stop. Every tick passes through
core.SafetyArbiter (inside core.Simulator). Standard library only. This is a
supervision console prototype, not a safety certification.
"""
import argparse
import base64
import hashlib
import hmac
import json
import mimetypes
import os
import random
import secrets
import socket
import struct
import threading
import time
from collections import deque
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .core import Mode, Observation, Simulator

SCHEMA = 1
TICK_SECONDS = 0.05
STATUS_PERIOD = 0.1
DEADMAN_MAX_AGE = 0.3  # seconds since the last held heartbeat
PREFLIGHT_SECONDS = 10.0  # time allowed to engage the deadman after arming
MIN_BATTERY_PERCENT = 30
EVENT_LIMIT = 200
FAULT_KINDS = ("link-loss", "stale-camera", "cat-near", "blocked-path", "low-battery")
MODES = {"nervous": Mode.NERVOUS, "runaway": Mode.RUNAWAY}
UI_DIR = Path(__file__).resolve().parent.parent / "ui"
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


# --------------------------------------------------------------------------- world

class SimWorld:
    """Seeded stand-in for robot telemetry and perception. Values are illustrative."""

    def __init__(self, seed=0, battery_pct=90.0):
        self.rng = random.Random(seed)
        self.battery_pct = float(battery_pct)
        self.cat_distance_m = 2.0
        self.observed_at = None
        self.measured_speed = 0.0
        self.faults = set()

    def step(self, now, dt, commanded_speed):
        drain = 0.01 + 0.2 * abs(commanded_speed)
        self.battery_pct = max(0.0, self.battery_pct - drain * dt)
        # first-order lag toward the commanded speed (about 0.1 s)
        alpha = min(1.0, dt / 0.1) if dt > 0 else 0.0
        self.measured_speed += (commanded_speed - self.measured_speed) * alpha
        # bounded random walk with a pull toward 1.6 m
        d = self.cat_distance_m + (1.6 - self.cat_distance_m) * 0.05 * dt
        d += self.rng.gauss(0.0, 0.35) * dt ** 0.5
        self.cat_distance_m = min(3.5, max(0.3, d))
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


# ------------------------------------------------------------------------ behavior

_REASON_STATE = {
    "observe": "observe",
    "retreat-burst": "retreat",
    "tiny-retreat": "retreat",
    "freeze-for-catch": "freeze",
}


class Behavior:
    """Adapter between the server and a behavior engine (today core.Simulator).

    The play.py engine from the prey behavior work replaces this adapter; the
    Status fields it fills are listed in docs/CONTROL-APP.md.
    """

    def __init__(self, mode, now):
        self.mode = mode
        self.sim = Simulator(mode, now)
        self.state = "invite"
        self.proposed = {"speed_mps": 0.0, "reason": "idle"}
        self.allowed = dict(self.proposed)

    @property
    def latched(self):
        return self.sim.latched

    @property
    def stop_cause(self):
        return self.sim.arbiter.reason

    def tick(self, obs):
        intent = self.sim.tick(obs)
        self.proposed = {"speed_mps": intent.speed_mps, "reason": intent.reason}
        self.allowed = dict(self.proposed) if not self.sim.latched else {"speed_mps": 0.0, "reason": intent.reason}
        if self.sim.latched:
            self.state = "freeze" if self.sim.arbiter.reason == "freeze-for-catch" else "fault"
        else:
            self.state = _REASON_STATE.get(intent.reason, intent.reason)
        return self.allowed["speed_mps"]

    def emergency_stop(self):
        self.sim.stop("emergency-stop")
        self.allowed = {"speed_mps": 0.0, "reason": "emergency-stop"}
        self.state = "fault"

    def rearm_after_catch(self, now):
        return False  # core.Simulator has no caught state; play.py adds it


# ---------------------------------------------------------------------- controller

class Controller:
    """All session state; thread-safe. `clock` returns monotonic seconds."""

    def __init__(self, seed=0, battery_pct=90.0, clock=time.monotonic, wall=time.time):
        self.clock, self.wall = clock, wall
        self.lock = threading.RLock()
        self.world = SimWorld(seed, battery_pct)
        self.events = deque(maxlen=EVENT_LIMIT)
        self.listeners = set()
        self.seq = 0
        self.session_id = None
        self.session_mode = None
        self.phase = "idle"  # idle | preflight | running | ended
        self.preflight_deadline = None
        self.behavior = None
        self.latched = False
        self.reason = None
        self.commanded = 0.0
        self.deadman = {}  # connection id -> monotonic time of last held heartbeat
        self.last_tick = None
        self._last_state = None
        self._emit("server-start", {"source": "simulator"})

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

    def recent_events(self, limit=50):
        with self.lock:
            return list(self.events)[-max(0, min(limit, EVENT_LIMIT)):]

    # -- deadman
    def owner_held(self, now):
        return any(now - t <= DEADMAN_MAX_AGE for t in self.deadman.values())

    def set_deadman(self, conn_id, held):
        with self.lock:
            now = self.clock()
            if held:
                self.deadman[conn_id] = now
            else:
                self.deadman.pop(conn_id, None)
            if held and self.phase == "preflight" and not self.latched:
                self.phase = "running"
                self.behavior = Behavior(self.session_mode, now)
                self._emit("deadman-engaged", {})

    # -- commands
    @property
    def active(self):
        return self.phase in ("preflight", "running") and not self.latched

    def start(self, mode_name):
        with self.lock:
            if mode_name not in MODES:
                raise ApiError(400, "bad-mode", "mode must be nervous or runaway")
            if self.active:
                raise ApiError(409, "session-active", "end or stop the current session first")
            now = self.clock()
            stamp = datetime.fromtimestamp(self.wall(), timezone.utc).strftime("%Y%m%d-%H%M%S")
            self.session_id = f"s-{stamp}-{secrets.token_hex(2)}"
            self.session_mode = MODES[mode_name]
            self.phase = "preflight"
            self.preflight_deadline = now + PREFLIGHT_SECONDS
            self.behavior = None
            self.latched = False
            self.reason = None
            self.commanded = 0.0
            self.deadman.clear()  # a hold from before arming does not count
            self._last_state = None
            self._emit("session-start", {"mode": mode_name})

    def stop(self, reason="emergency-stop", source="api"):
        with self.lock:
            self.commanded = 0.0
            if self.behavior is not None:
                self.behavior.emergency_stop()
            if not self.latched:
                self.latched = True
                self.reason = reason
            self._emit("stop", {"reason": reason, "source": source})

    def end(self):
        with self.lock:
            if self.phase in ("preflight", "running"):
                if self.behavior is not None and not self.behavior.latched:
                    self.behavior.sim.stop("session-ended")
                self.commanded = 0.0
                self.phase = "ended"
                if not self.latched:
                    self.reason = "session-ended"
                self._emit("session-end", {"reason": self.reason})

    def rearm(self):
        with self.lock:
            now = self.clock()
            ok = (self.behavior is not None and self.behavior.state == "caught"
                  and self.owner_held(now) and self.behavior.rearm_after_catch(now))
            if not ok:
                raise ApiError(409, "not-caught", "rearm is only possible in the caught state with the cat clear and the deadman held")
            self._emit("rearm", {})

    def set_fault(self, kind, active):
        with self.lock:
            if kind not in FAULT_KINDS:
                raise ApiError(400, "bad-fault", "unknown fault kind")
            if active is not True and active is not False:
                raise ApiError(400, "bad-fault", "active must be a boolean")
            (self.world.faults.add if active else self.world.faults.discard)(kind)
            self._emit("fault", {"kind": kind, "active": active})

    # -- control loop
    def tick(self):
        with self.lock:
            now = self.clock()
            dt = 0.0 if self.last_tick is None else max(0.0, now - self.last_tick)
            self.last_tick = now
            if self.phase == "preflight" and not self.latched and now >= self.preflight_deadline:
                self.latched = True
                self.reason = "deadman-not-engaged"
                self._emit("stop", {"reason": self.reason, "source": "server"})
            if self.phase == "running" and not self.latched and self.behavior is not None:
                w = self.world
                obs = Observation(now=now, observed_at=w.observed_at if w.observed_at is not None else float("nan"),
                                  cat_distance_m=w.cat_distance, retreat_clear=w.retreat_clear,
                                  connected=w.connected, owner_held=self.owner_held(now),
                                  battery_ok=w.reported_battery >= MIN_BATTERY_PERCENT)
                self.commanded = self.behavior.tick(obs)
                if self.behavior.latched:
                    self.latched = True
                    self.reason = self.behavior.stop_cause
                    self.commanded = 0.0
                    self._emit("stop", {"reason": self.reason, "source": "arbiter"})
            else:
                self.commanded = 0.0
            self.world.step(now, dt, self.commanded)
            state = self._behavior_state()
            if state != self._last_state:
                self._emit("state-change", {"from": self._last_state, "to": state})
                self._last_state = state

    def _behavior_state(self):
        if self.phase == "idle":
            return "idle"
        if self.phase == "ended":
            return "ended"
        if self.behavior is None:
            return "fault" if self.latched else "preflight"
        return self.behavior.state

    def status(self):
        with self.lock:
            now = self.clock()
            w = self.world
            age = None if w.observed_at is None else round(now - w.observed_at, 3)
            held = self.owner_held(now)
            battery = w.reported_battery if w.connected else None
            b = self.behavior
            elapsed = None
            if b is not None:
                elapsed = round(now - b.sim.started_at, 2)
            preflight_left = None
            if self.phase == "preflight" and not self.latched:
                preflight_left = round(max(0.0, self.preflight_deadline - now), 2)
            return {
                "schema": SCHEMA,
                "server_time": round(self.wall(), 3),
                "monotonic": round(now, 3),
                "source": "simulator",
                "robot": {
                    "connected": w.connected,
                    "battery_pct": None if battery is None else round(battery, 1),
                    "battery_ok": battery is not None and battery >= MIN_BATTERY_PERCENT,
                    "commanded_speed_mps": round(self.commanded, 3),
                    "measured_speed_mps": round(w.measured_speed, 3) if w.connected else None,
                },
                "safety": {
                    "state": "latched" if self.latched else ("armed" if self.active else "idle"),
                    "latched": self.latched,
                    "reason": self.reason,
                    "owner_held": held,
                    "interlocks": {
                        "owner": held,
                        "link": w.connected,
                        "battery": battery is not None and battery >= MIN_BATTERY_PERCENT,
                        "fresh_observation": age is not None and age <= Simulator.MAX_AGE,
                        "path_clear": w.retreat_clear,
                    },
                },
                "behavior": {
                    "mode": self.session_mode.value if self.session_mode and self.phase != "idle" else None,
                    "state": self._behavior_state(),
                    "intent_reason": b.proposed["reason"] if b else None,
                    "proposed": dict(b.proposed) if b else None,
                    "allowed": dict(b.allowed) if b else None,
                },
                "perception": {
                    "cat_distance_m": None if age is None else round(w.cat_distance, 2),
                    "observation_age_s": age,
                    "retreat_clear": w.retreat_clear,
                },
                "session": {
                    "id": self.session_id,
                    "elapsed_s": elapsed,
                    "limit_s": Simulator.SESSION_SECONDS,
                    "preflight_deadline_s": preflight_left,
                },
                "video": video_info(),
                "faults": sorted(w.faults),
            }

    def run(self, stop_event):
        while not stop_event.is_set():
            self.tick()
            stop_event.wait(TICK_SECONDS)


def video_info():
    return {"available": False, "url": None, "format": None}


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
            if path == "/api/v1/status":
                return self._send_json(200, self.ctl.status())
            if path == "/api/v1/events":
                q = parse_qs(url.query)
                try:
                    limit = int(q.get("limit", ["50"])[0])
                except ValueError:
                    raise ApiError(400, "bad-limit", "limit must be an integer") from None
                return self._send_json(200, {"events": self.ctl.recent_events(limit)})
            if path == "/api/v1/video":
                return self._send_json(200, video_info())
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
            body = self._body()
            if path == "/api/v1/stop":  # always allowed: it can only make things safer
                source = body.get("source") if isinstance(body.get("source"), str) else "api"
                self.ctl.stop("emergency-stop", source[:32])
                return self._send_json(200, self.ctl.status())
            if path in ("/api/v1/session", "/api/v1/session/end", "/api/v1/session/rearm", "/api/v1/sim/fault"):
                if not self._authorized():
                    raise ApiError(401, "unauthorized", "missing or wrong token")
                if path == "/api/v1/session":
                    self.ctl.start(body.get("mode"))
                elif path == "/api/v1/session/end":
                    self.ctl.end()
                elif path == "/api/v1/session/rearm":
                    self.ctl.rearm()
                else:
                    self.ctl.set_fault(body.get("kind"), body.get("active"))
                return self._send_json(200, self.ctl.status())
            raise ApiError(404, "not-found", "no such endpoint")
        except ApiError as err:
            self._error(err)

    def _static(self, path):
        if path in ("", "/"):
            path = "/index.html"
        root = UI_DIR.resolve()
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
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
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
            while not self.closed.is_set():
                self.send({"type": "status", "status": self.ctl.status()})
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

    def __init__(self, address, controller, token, verbose=False):
        super().__init__(address, Handler)
        self.controller, self.token, self.verbose = controller, token, verbose
        self._stop = threading.Event()
        self._loop = threading.Thread(target=controller.run, args=(self._stop,), daemon=True)

    def start_loop(self):
        self._loop.start()

    def server_close(self):
        self._stop.set()
        super().server_close()


def main(argv=None):
    parser = argparse.ArgumentParser(description="Tiri control app server (simulation only)")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--battery", type=float, default=90.0, help="starting simulated battery percent")
    parser.add_argument("--token", default=None, help="fixed command token (tests); random by default")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)
    if args.host not in ("127.0.0.1", "localhost", "::1"):
        print(f"WARNING: listening on {args.host}; the app has no TLS and the token travels in clear text.")
    token = args.token or secrets.token_urlsafe(18)
    controller = Controller(seed=args.seed, battery_pct=args.battery)
    server = ControlServer((args.host, args.port), controller, token, args.verbose)
    server.start_loop()
    host = "127.0.0.1" if args.host in ("0.0.0.0", "::") else args.host
    print(f"Simulation only. Open http://{host}:{server.server_address[1]}/#token={token}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        controller.stop("emergency-stop", "server-shutdown")
        server.server_close()


if __name__ == "__main__":
    main()
