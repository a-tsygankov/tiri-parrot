import base64
import http.client
import json
import os
import socket
import struct
import threading
import time
import unittest
from pathlib import Path

import tiri_parrot
from tiri_parrot import control_server as cs


class FakeClock:
    def __init__(self, t=100.0):
        self.t = t

    def __call__(self):
        return self.t


def make(seed=1, battery=90.0):
    clock = FakeClock()
    ctl = cs.Controller(seed=seed, battery_pct=battery, clock=clock, wall=lambda: 1_797_000_000.0 + clock.t)
    ctl.tick()
    return ctl, clock


def run_for(ctl, clock, seconds, hold=None):
    """Advance in 50 ms ticks; `hold` is a connection id that keeps the deadman held."""
    for _ in range(int(round(seconds / cs.TICK_SECONDS))):
        clock.t += cs.TICK_SECONDS
        if hold is not None:
            ctl.set_deadman(hold, True)
        ctl.tick()


class ControllerTests(unittest.TestCase):
    def test_idle_status_matches_contract(self):
        ctl, _ = make()
        s = ctl.status()
        self.assertEqual(s["schema"], 1)
        self.assertEqual(s["source"], "simulator")
        self.assertEqual(set(s), {"schema", "server_time", "monotonic", "source", "robot", "safety",
                                  "behavior", "perception", "session", "video", "sound", "faults"})
        self.assertEqual(s["sound"], {"muted": True, "backend": "browser", "last_cue": None})
        self.assertEqual(s["safety"]["state"], "idle")
        self.assertEqual(s["behavior"]["state"], "idle")
        self.assertEqual(set(s["safety"]["interlocks"]), {"owner", "link", "battery", "fresh_observation", "path_clear"})
        self.assertEqual(s["video"], {"available": False, "url": None, "format": None, "source": None})
        self.assertEqual(s["perception"]["cat_status"], "present")
        self.assertIsNone(s["robot"]["bench"])
        json.dumps(s)  # serialisable

    def test_arm_waits_for_deadman_then_times_out(self):
        ctl, clock = make()
        ctl.start()
        s = ctl.status()
        self.assertEqual((s["safety"]["state"], s["behavior"]["state"]), ("armed", "preflight"))
        self.assertEqual(s["session"]["preflight_deadline_s"], cs.PREFLIGHT_SECONDS)
        self.assertEqual(s["session"]["seed"], 1)
        run_for(ctl, clock, cs.PREFLIGHT_SECONDS + 0.1)
        s = ctl.status()
        self.assertTrue(s["safety"]["latched"])
        self.assertEqual(s["safety"]["reason"], "deadman-not-engaged")
        self.assertEqual(s["robot"]["commanded_speed_mps"], 0.0)

    def test_play_preflight_refusal_is_shown_and_retried(self):
        ctl, clock = make()
        ctl.set_fault("cat-hidden", True)
        ctl.start()
        run_for(ctl, clock, 0.5, hold="a")
        s = ctl.status()
        self.assertEqual(s["behavior"]["state"], "preflight")
        self.assertEqual(s["session"]["arm_refusal"], "unknown-cat")
        self.assertFalse(s["safety"]["latched"])
        ctl.set_fault("cat-hidden", False)
        run_for(ctl, clock, 0.2, hold="a")
        self.assertNotEqual(ctl.status()["behavior"]["state"], "preflight")
        # a refusal that persists to the deadline becomes the latched reason
        ctl2, clock2 = make()
        ctl2.set_fault("cat-hidden", True)
        ctl2.start()
        run_for(ctl2, clock2, cs.PREFLIGHT_SECONDS + 0.1, hold="a")
        self.assertEqual(ctl2.status()["safety"]["reason"], "unknown-cat")

    def test_game_modes(self):
        ctl, clock = make()
        ctl.start()
        self.assertEqual(ctl.status()["behavior"]["mode"], "mouse")  # "prey"/omitted resolve to the default
        ctl.end()
        ctl.start("skitter")
        self.assertEqual(ctl.status()["behavior"]["mode"], "skitter")
        self.assertEqual(ctl.play.behavior.config.skitter_steps, (2, 4))
        start = [e for e in ctl.recent_events(200) if e["kind"] == "session-start"][-1]
        self.assertEqual(start["detail"]["mode"], "skitter")
        run_for(ctl, clock, 2.0, hold="a")
        self.assertFalse(ctl.status()["safety"]["latched"] and ctl.status()["safety"]["reason"] == "intent-out-of-bounds")
        ctl.end()
        for bad in ("chase", "", 3):
            with self.assertRaises(cs.ApiError) as err:
                ctl.start(bad)
            self.assertEqual((err.exception.status, err.exception.code), (400, "bad-mode"))

    def test_second_arm_is_refused_while_active(self):
        ctl, _ = make()
        ctl.start()
        with self.assertRaises(cs.ApiError) as err:
            ctl.start()
        self.assertEqual(err.exception.status, 409)
        ctl2, _ = make()
        with self.assertRaises(cs.ApiError):
            ctl2.start("chase")  # unknown modes are rejected

    def test_deadman_runs_session_and_release_latches_interlock(self):
        ctl, clock = make()
        ctl.start("prey")
        run_for(ctl, clock, 1.0, hold="a")
        s = ctl.status()
        self.assertFalse(s["safety"]["latched"], s["safety"])
        self.assertIn(s["behavior"]["state"], {"invite", "observe", "retreat", "pause", "freeze"})
        self.assertIsNotNone(s["behavior"]["allowed"])
        self.assertTrue(s["safety"]["owner_held"])
        ctl.set_deadman("a", False)
        run_for(ctl, clock, 0.1)
        s = ctl.status()
        self.assertTrue(s["safety"]["latched"])
        self.assertEqual(s["safety"]["reason"], "interlock")
        self.assertEqual(s["behavior"]["state"], "fault")

    def test_missed_heartbeat_counts_as_release(self):
        ctl, clock = make()
        ctl.start()
        run_for(ctl, clock, 0.5, hold="a")
        run_for(ctl, clock, cs.DEADMAN_MAX_AGE + 0.1)  # no heartbeats
        self.assertEqual(ctl.status()["safety"]["reason"], "interlock")

    def test_hold_before_arming_does_not_count(self):
        ctl, clock = make()
        ctl.set_deadman("a", True)
        ctl.start()
        run_for(ctl, clock, 0.1)
        self.assertEqual(ctl.status()["behavior"]["state"], "preflight")

    def test_stop_without_session_or_token_latches(self):
        ctl, _ = make()
        ctl.stop("emergency-stop", "test")
        s = ctl.status()
        self.assertEqual((s["safety"]["state"], s["safety"]["reason"]), ("latched", "emergency-stop"))

    def test_stop_during_session_latches_until_new_session(self):
        ctl, clock = make()
        ctl.start()
        run_for(ctl, clock, 0.5, hold="a")
        ctl.stop("emergency-stop", "test")
        run_for(ctl, clock, 1.0, hold="a")
        s = ctl.status()
        self.assertEqual(s["safety"]["reason"], "emergency-stop")
        self.assertEqual(s["behavior"]["state"], "fault")
        self.assertEqual(s["robot"]["commanded_speed_mps"], 0.0)
        ctl.start()  # a new session is the only way out
        self.assertFalse(ctl.status()["safety"]["latched"])

    def test_injected_faults_latch_with_their_reason(self):
        cases = {"link-loss": ("interlock", "fault"), "low-battery": ("interlock", "fault"),
                 "stale-camera": ("stale-observation", "fault"), "cat-hidden": ("unknown-cat", "fault"),
                 "cat-near": ("catch-envelope", "caught")}
        for kind, (reason, state) in cases.items():
            with self.subTest(kind=kind):
                ctl, clock = make()
                ctl.start()
                run_for(ctl, clock, 0.5, hold="a")
                self.assertFalse(ctl.status()["safety"]["latched"])
                ctl.set_fault(kind, True)
                run_for(ctl, clock, 0.6, hold="a")
                s = ctl.status()
                self.assertEqual((s["safety"]["reason"], s["behavior"]["state"]), (reason, state))
                self.assertEqual(s["robot"]["commanded_speed_mps"], 0.0)
                self.assertIn(kind, s["faults"])

    def test_blocked_path_freezes_without_motion(self):
        ctl, clock = make()
        ctl.start()
        run_for(ctl, clock, 0.5, hold="a")
        ctl.set_fault("blocked-path", True)
        for _ in range(40):
            run_for(ctl, clock, cs.TICK_SECONDS, hold="a")
            self.assertEqual(ctl.commanded, 0.0)
        self.assertFalse(ctl.status()["safety"]["interlocks"]["path_clear"])

    def test_catch_and_rearm(self):
        ctl, clock = make()
        ctl.start()
        run_for(ctl, clock, 0.5, hold="a")
        with self.assertRaises(cs.ApiError) as err:
            ctl.rearm()
        self.assertEqual(err.exception.code, "not-caught")
        ctl.set_fault("cat-near", True)
        run_for(ctl, clock, 0.2, hold="a")
        s = ctl.status()
        self.assertTrue(s["behavior"]["can_rearm"])
        self.assertEqual((s["behavior"]["state"], s["safety"]["reason"]), ("caught", "catch-envelope"))
        ctl.set_deadman("a", False)  # letting go while caught keeps the catch
        run_for(ctl, clock, 0.5)
        self.assertEqual(ctl.status()["safety"]["reason"], "catch-envelope")
        ctl.rearm()  # cat still close and no hold: the request waits
        run_for(ctl, clock, 0.5)
        s = ctl.status()
        self.assertTrue(s["safety"]["latched"])
        self.assertIsNotNone(s["behavior"]["rearm_pending_s"])
        ctl.set_fault("cat-near", False)
        ctl.world.cat_distance_m = 2.5
        run_for(ctl, clock, 0.3)
        self.assertTrue(ctl.status()["safety"]["latched"])  # still needs the deadman
        run_for(ctl, clock, 0.3, hold="a")
        s = ctl.status()
        self.assertFalse(s["safety"]["latched"], s["safety"])
        self.assertIsNone(s["behavior"]["rearm_pending_s"])
        self.assertNotIn(s["behavior"]["state"], {"caught", "fault"})

    def test_rearm_request_expires(self):
        ctl, clock = make()
        ctl.start()
        run_for(ctl, clock, 0.5, hold="a")
        ctl.set_fault("cat-near", True)
        run_for(ctl, clock, 0.2, hold="a")
        ctl.rearm()
        run_for(ctl, clock, cs.REARM_SECONDS + 0.2, hold="a")  # cat never leaves
        s = ctl.status()
        self.assertEqual(s["safety"]["reason"], "catch-envelope")
        self.assertIsNone(s["behavior"]["rearm_pending_s"])
        self.assertIn("rearm-expired", [e["kind"] for e in ctl.recent_events(200)])

    def test_stop_while_caught_is_a_fault(self):
        ctl, clock = make()
        ctl.start()
        run_for(ctl, clock, 0.5, hold="a")
        ctl.set_fault("cat-near", True)
        run_for(ctl, clock, 0.2, hold="a")
        ctl.stop("emergency-stop", "test")
        run_for(ctl, clock, 0.2, hold="a")
        s = ctl.status()
        self.assertEqual(s["safety"]["reason"], "emergency-stop")
        self.assertFalse(s["behavior"]["can_rearm"])
        self.assertEqual(s["behavior"]["state"], "fault")
        with self.assertRaises(cs.ApiError):
            ctl.rearm()

    def test_bad_fault_arguments(self):
        ctl, _ = make()
        for kind, active in (("meteor", True), ("cat-near", "yes")):
            with self.assertRaises(cs.ApiError):
                ctl.set_fault(kind, active)

    def test_never_moves_while_latched_or_unarmed_and_respects_cap(self):
        ctl, clock = make(seed=7)
        for _ in range(200):
            clock.t += cs.TICK_SECONDS
            ctl.set_deadman("a", True)
            ctl.tick()
            self.assertEqual(ctl.commanded, 0.0)
        ctl.start()
        moved = False
        for _ in range(int(60 / cs.TICK_SECONDS)):
            clock.t += cs.TICK_SECONDS
            ctl.set_deadman("a", True)
            ctl.tick()
            if ctl.latched:
                self.assertEqual(ctl.commanded, 0.0)
            moved |= ctl.commanded > 0
            self.assertLessEqual(ctl.commanded, cs.LIMITS.max_speed_mps)
        self.assertTrue(moved, "a minute of play never produced a retreat")

    def test_session_ends_by_itself(self):
        ctl, clock = make()
        ctl.start()
        run_for(ctl, clock, cs.LIMITS.session_s + 0.5, hold="a")
        s = ctl.status()
        self.assertEqual(s["behavior"]["state"], "ended")
        self.assertEqual(s["safety"]["state"], "idle")
        self.assertEqual(s["robot"]["commanded_speed_mps"], 0.0)
        ctl.start()

    def test_owner_end(self):
        ctl, clock = make()
        ctl.start()
        run_for(ctl, clock, 0.3, hold="a")
        ctl.end()
        run_for(ctl, clock, 0.2, hold="a")
        s = ctl.status()
        self.assertEqual(s["behavior"]["state"], "ended")
        self.assertEqual(s["safety"]["reason"], "owner-ended")
        self.assertEqual(s["safety"]["state"], "idle")
        ctl.start()

    def test_same_seed_same_decisions(self):
        runs = []
        for _ in range(2):
            ctl, clock = make(seed=11)
            ctl.start()
            trace = []
            for _ in range(400):
                run_for(ctl, clock, cs.TICK_SECONDS, hold="a")
                trace.append((ctl.status()["behavior"]["state"], ctl.commanded))
            runs.append(trace)
        self.assertEqual(runs[0], runs[1])

    def test_events_are_ordered_and_bounded(self):
        ctl, clock = make()
        for _ in range(cs.EVENT_LIMIT + 10):
            ctl.stop("emergency-stop", "test")
        events = ctl.recent_events(500)
        self.assertEqual(len(events), cs.EVENT_LIMIT)
        self.assertEqual([e["seq"] for e in events], sorted(e["seq"] for e in events))
        self.assertTrue(all(e["schema"] == 1 for e in events))


def ws_connect(port, origin=None):
    sock = socket.create_connection(("127.0.0.1", port), timeout=5)
    key = base64.b64encode(os.urandom(16)).decode()
    lines = [f"GET /api/v1/ws HTTP/1.1", f"Host: 127.0.0.1:{port}", "Upgrade: websocket",
             "Connection: Upgrade", f"Sec-WebSocket-Key: {key}", "Sec-WebSocket-Version: 13"]
    if origin:
        lines.append(f"Origin: {origin}")
    sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
    rfile = sock.makefile("rb")
    status = rfile.readline().decode()
    headers = {}
    while True:
        line = rfile.readline().decode().strip()
        if not line:
            break
        k, _, v = line.partition(":")
        headers[k.strip().lower()] = v.strip()
    return sock, rfile, status, headers, key


def ws_send(sock, obj):
    payload = json.dumps(obj).encode()
    mask = os.urandom(4)
    header = bytes([0x81, 0x80 | len(payload)]) if len(payload) < 126 else bytes([0x81, 0xFE]) + struct.pack("!H", len(payload))
    sock.sendall(header + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))


def ws_recv(rfile):
    b0, b1 = rfile.read(2)
    n = b1 & 0x7F
    if n == 126:
        n = struct.unpack("!H", rfile.read(2))[0]
    elif n == 127:
        n = struct.unpack("!Q", rfile.read(8))[0]
    return b0 & 0x0F, rfile.read(n)


def ws_recv_until(rfile, pred, limit=200):
    for _ in range(limit):
        op, data = ws_recv(rfile)
        if op == 0x1:
            msg = json.loads(data)
            if pred(msg):
                return msg
    raise AssertionError("expected message not received")


class ServerTests(unittest.TestCase):
    """Real loopback HTTP + WebSocket on an ephemeral port; no robot involved."""

    def setUp(self):
        self.controller = cs.Controller(seed=3)
        self.server = cs.ControlServer(("127.0.0.1", 0), self.controller, "secret-token")
        self.server.start_loop()
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.server_address[1]

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def request(self, method, path, body=None, token=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        conn.request(method, path, json.dumps(body) if body is not None else None, headers)
        res = conn.getresponse()
        data = res.read()
        conn.close()
        return res.status, json.loads(data) if res.getheader("Content-Type", "").startswith("application/json") else data

    def test_modes_endpoint(self):
        status, body = self.request("GET", "/api/v1/modes")
        self.assertEqual(status, 200)
        names = [m["name"] for m in body["modes"]]
        self.assertEqual(body["default"], "mouse")
        self.assertIn("skitter", names)
        self.assertEqual([m["name"] for m in body["modes"] if m["default"]], ["mouse"])
        self.assertTrue(all(isinstance(m["scenario_ids"], list) and m["summary"] for m in body["modes"]))
        status, body = self.request("POST", "/api/v1/session", {"mode": "nervous"}, token="secret-token")
        self.assertEqual((status, body["behavior"]["mode"]), (200, "nervous"))
        self.request("POST", "/api/v1/stop", {})
        status, body = self.request("POST", "/api/v1/session", {"mode": "../etc"}, token="secret-token")
        self.assertEqual((status, body["error"]), (400, "bad-mode"))

    def test_rest_contract(self):
        status, body = self.request("GET", "/api/v1/status")
        self.assertEqual((status, body["schema"]), (200, 1))
        self.assertEqual(self.request("POST", "/api/v1/session", {})[0], 401)
        self.assertEqual(self.request("POST", "/api/v1/session", {}, token="wrong")[0], 401)
        status, body = self.request("POST", "/api/v1/session", {}, token="secret-token")
        self.assertEqual((status, body["behavior"]["state"]), (200, "preflight"))
        status, body = self.request("POST", "/api/v1/session", {}, token="secret-token")
        self.assertEqual((status, body["error"]), (409, "session-active"))
        status, body = self.request("POST", "/api/v1/stop", {})  # no token needed
        self.assertEqual((status, body["safety"]["reason"]), (200, "emergency-stop"))
        status, body = self.request("GET", "/api/v1/events?limit=3")
        self.assertEqual(len(body["events"]), 3)
        self.assertEqual(self.request("GET", "/api/v1/nope")[0], 404)
        self.assertEqual(self.request("POST", "/api/v1/drive", {"speed": 1}, token="secret-token")[0], 404)
        self.assertEqual(self.request("GET", "/../tiri_parrot/core.py")[0], 404)

    def test_websocket_deadman_and_stop(self):
        sock, rfile, status, headers, key = ws_connect(self.port)
        try:
            self.assertIn("101", status)
            self.assertEqual(headers["sec-websocket-accept"], cs.ws_accept_key(key))
            first = ws_recv_until(rfile, lambda m: m["type"] == "status")
            self.assertEqual(first["status"]["schema"], 1)
            # unauthenticated deadman is ignored
            self.request("POST", "/api/v1/session", {"mode": "prey"}, token="secret-token")
            ws_send(sock, {"type": "deadman", "held": True})
            time.sleep(0.2)
            self.assertEqual(self.controller.status()["behavior"]["state"], "preflight")
            ws_send(sock, {"type": "hello", "token": "secret-token"})
            self.assertTrue(ws_recv_until(rfile, lambda m: m["type"] == "hello-ack")["authenticated"])
            for _ in range(6):
                ws_send(sock, {"type": "deadman", "held": True})
                time.sleep(0.05)
            self.assertEqual(self.controller.status()["safety"]["state"], "armed")
            self.assertNotEqual(self.controller.status()["behavior"]["state"], "preflight")
            ws_send(sock, {"type": "stop"})
            event = ws_recv_until(rfile, lambda m: m["type"] == "event" and m["event"]["kind"] == "stop")
            self.assertEqual(event["event"]["detail"]["reason"], "emergency-stop")
        finally:
            sock.close()

    def test_closing_the_socket_releases_the_deadman(self):
        sock, rfile, *_ = ws_connect(self.port)
        ws_send(sock, {"type": "hello", "token": "secret-token"})
        ws_recv_until(rfile, lambda m: m["type"] == "hello-ack")
        self.request("POST", "/api/v1/session", {}, token="secret-token")
        for _ in range(4):
            ws_send(sock, {"type": "deadman", "held": True})
            time.sleep(0.05)
        sock.close()
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and not self.controller.latched:
            time.sleep(0.05)
        self.assertEqual(self.controller.status()["safety"]["reason"], "interlock")

    def test_cross_origin_websocket_refused(self):
        sock, _, status, *_ = ws_connect(self.port, origin="http://evil.example")
        sock.close()
        self.assertIn("403", status)


if __name__ == "__main__":
    unittest.main()


class VideoServerTests(unittest.TestCase):
    """--video demo: synthetic clip through VideoHub, served as MJPEG; display only."""

    def setUp(self):
        self.controller = cs.Controller(seed=3, video=cs.DemoVideo(fps=30, frames=3, width=64, height=48))
        self.server = cs.ControlServer(("127.0.0.1", 0), self.controller, "secret-token")
        self.server.start_loop()
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.port = self.server.server_address[1]
        deadline = time.monotonic() + 10
        while self.controller.video.hub.latest_frame() is None and time.monotonic() < deadline:
            time.sleep(0.05)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def test_status_mjpeg_and_detections(self):
        info = self.controller.status()["video"]
        self.assertEqual(info, {"available": True, "url": cs.MJPEG_PATH, "format": "mjpeg", "source": "synthetic-demo"})
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request("GET", cs.MJPEG_PATH)
        res = conn.getresponse()
        self.assertEqual(res.status, 200)
        self.assertTrue(res.getheader("Content-Type").startswith("multipart/x-mixed-replace"))
        head = res.read(200)
        self.assertIn(b"--tiriframe\r\nContent-Type: image/jpeg", head)
        self.assertIn(b"\xff\xd8", head)  # JPEG start of image
        conn.close()
        sock, rfile, *_ = ws_connect(self.port)
        try:
            msg = ws_recv_until(rfile, lambda m: m["type"] == "detection")
            self.assertEqual(set(msg), {"type", "t", "frame_t", "objects"})
        finally:
            sock.close()
        # the clip never drives behavior: perception stays the simulated world
        self.assertEqual(self.controller.status()["perception"]["source"], "sim")

    def test_no_video_source_is_404(self):
        controller = cs.Controller(seed=1)
        self.assertEqual(controller.status()["video"]["available"], False)
        server = cs.ControlServer(("127.0.0.1", 0), controller, "t")
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
            conn.request("GET", cs.MJPEG_PATH)
            self.assertEqual(conn.getresponse().status, 404)
            conn.close()
        finally:
            server.shutdown()
            server.server_close()


class DeploymentTests(unittest.TestCase):
    """Options used by the HA box service and container. No robot involved."""

    def test_token_file_is_created_private_and_reused(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "sub", "token")
            first = cs.load_token(path)
            self.assertGreaterEqual(len(first), 16)
            self.assertEqual(cs.load_token(path), first)
            if os.name == "posix":
                self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("short\n")  # too short to trust: replaced
            self.assertNotEqual(cs.load_token(path), "short")

    def test_environment_defaults(self):
        old = dict(os.environ)
        try:
            os.environ.update(TIRI_HOST="0.0.0.0", TIRI_PORT="9001", TIRI_VIDEO="demo",
                              TIRI_TOKEN_FILE="/tmp/x", TIRI_UI_DIR="/opt/ui", TIRI_SEED="4")
            args = cs.build_parser().parse_args([])
            self.assertEqual((args.host, args.port, args.video, args.token_file, args.ui_dir, args.seed),
                             ("0.0.0.0", 9001, "demo", "/tmp/x", "/opt/ui", 4))
            self.assertEqual(cs.build_parser().parse_args(["--port", "1"]).port, 1)  # flags win
        finally:
            os.environ.clear()
            os.environ.update(old)

    def test_health_and_custom_ui_dir(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "dist"))
            with open(os.path.join(tmp, "index.html"), "w") as fh:
                fh.write("<p>custom ui</p>")
            with open(os.path.join(tmp, "dist", "main.js"), "w") as fh:
                fh.write("// built")
            server = cs.ControlServer(("127.0.0.1", 0), cs.Controller(), "t", ui_dir=tmp)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
                conn.request("GET", "/api/v1/health")
                self.assertEqual(json.loads(conn.getresponse().read()), {"ok": True, "schema": 1, "source": "simulator"})
                conn.request("GET", "/")
                self.assertEqual(conn.getresponse().read(), b"<p>custom ui</p>")
                conn.close()
            finally:
                server.shutdown()
                server.server_close()

    def test_pwa_files_served_with_the_right_headers(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "dist"))
            files = {"index.html": "<p>ui</p>", "dist/main.js": "//", "dist/sw.js": "// worker",
                     "manifest.webmanifest": '{"name":"Tiri control"}'}
            for name, text in files.items():
                with open(os.path.join(tmp, name), "w") as fh:
                    fh.write(text)
            server = cs.ControlServer(("127.0.0.1", 0), cs.Controller(), "t", ui_dir=tmp)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
                conn.request("GET", "/sw.js")
                res = conn.getresponse()
                self.assertEqual(res.read(), b"// worker")
                self.assertEqual(res.getheader("Content-Type"), "text/javascript")
                self.assertEqual(res.getheader("Service-Worker-Allowed"), "/")
                self.assertEqual(res.getheader("Cache-Control"), "no-cache")
                conn.request("GET", "/manifest.webmanifest")
                res = conn.getresponse()
                self.assertEqual(json.loads(res.read())["name"], "Tiri control")
                self.assertEqual(res.getheader("Content-Type"), "application/manifest+json")
                self.assertEqual(res.getheader("X-Content-Type-Options"), "nosniff")
                conn.request("GET", "/api/v1/status")  # live data is never cacheable
                res = conn.getresponse()
                res.read()
                self.assertEqual(res.getheader("Cache-Control"), "no-store")
                conn.close()
            finally:
                server.shutdown()
                server.server_close()

    def test_version_manifest_and_diagnostics(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "dist"))
            for name, text in {"index.html": "<p>ui</p>", "dist/main.js": "//",
                               "dist/version.json": '{"ui": "9.8.7", "build": "abc123"}'}.items():
                with open(os.path.join(tmp, name), "w") as fh:
                    fh.write(text)
            old = os.environ.get("TIRI_BUILD")
            os.environ["TIRI_BUILD"] = "srv-build.1"
            try:
                server = cs.ControlServer(("127.0.0.1", 0), cs.Controller(), "t", ui_dir=tmp)
            finally:
                if old is None:
                    os.environ.pop("TIRI_BUILD")
                else:
                    os.environ["TIRI_BUILD"] = old
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
                for path in ("/version.json", "/dist/version.json"):
                    conn.request("GET", path + "?_version_check=1")
                    res = conn.getresponse()
                    self.assertEqual(json.loads(res.read()), {"ui": "9.8.7", "build": "abc123"}, path)
                    self.assertEqual(res.getheader("Cache-Control"), "no-store", path)
                conn.request("GET", "/api/v1/version")
                res = conn.getresponse()
                self.assertEqual(json.loads(res.read()), {
                    "server": {"version": tiri_parrot.__version__, "build": "srv-build.1"},
                    "api_schema": 1, "observation_schema": 1, "ui": {"ui": "9.8.7", "build": "abc123"}})
                self.assertEqual(res.getheader("Cache-Control"), "no-store")
                os.remove(os.path.join(tmp, "dist", "version.json"))  # not built: no claim of any version
                conn.request("GET", "/version.json")
                res = conn.getresponse()
                res.read()
                self.assertEqual(res.status, 404)
                conn.request("GET", "/api/v1/version")
                self.assertIsNone(json.loads(conn.getresponse().read())["ui"])
                conn.close()
            finally:
                server.shutdown()
                server.server_close()

    def test_server_build_id(self):
        self.assertEqual(cs.server_build({"TIRI_BUILD": " 0123abcd "}), "0123abcd")
        self.assertEqual(cs.server_build({"TIRI_BUILD": "bad id; rm"}), "dev")
        self.assertRegex(cs.server_build({}), r"^[A-Za-z0-9._-]+$")

    def test_module_versions_are_consistent(self):
        root = Path(__file__).resolve().parent.parent
        self.assertRegex(tiri_parrot.__version__, r"^\d+\.\d+\.\d+$")
        pkg = json.loads((root / "ui" / "package.json").read_text(encoding="utf-8"))
        lock = json.loads((root / "ui" / "package-lock.json").read_text(encoding="utf-8"))
        self.assertRegex(pkg["version"], r"^\d+\.\d+\.\d+$")
        self.assertEqual(lock["version"], pkg["version"])
        self.assertEqual(lock["packages"][""]["version"], pkg["version"])
        releases = (root / "docs" / "RELEASES.md").read_text(encoding="utf-8")
        self.assertIn(f"| Control UI (PWA) | `ui/package.json` | {pkg['version']} |", releases)
        self.assertIn(f"| Python package and control server | `tiri_parrot/__init__.py` | {tiri_parrot.__version__} |", releases)

    def test_repository_manifest_is_installable(self):
        root = Path(__file__).resolve().parent.parent / "ui"
        manifest = json.loads((root / "manifest.webmanifest").read_text(encoding="utf-8"))
        self.assertEqual((manifest["start_url"], manifest["scope"], manifest["display"]), ("/", "/", "standalone"))
        sizes = {icon["sizes"] for icon in manifest["icons"]}
        self.assertTrue({"192x192", "512x512"} <= sizes)
        self.assertIn("maskable", {icon.get("purpose") for icon in manifest["icons"]})
        for icon in manifest["icons"]:
            data = (root / icon["src"].lstrip("/")).read_bytes()
            self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n", icon["src"])
            width, height = struct.unpack(">II", data[16:24])
            self.assertEqual(f"{width}x{height}", icon["sizes"])
        self.assertNotIn("token", json.dumps(manifest))

    @unittest.skipUnless(os.name == "posix", "SIGTERM delivery is POSIX-only")
    def test_sigterm_stops_cleanly(self):
        import signal
        import subprocess
        import sys
        proc = subprocess.Popen([sys.executable, "-m", "tiri_parrot.control_server", "--port", "0", "--token", "t" * 16],
                                stdout=subprocess.PIPE, text=True)
        try:
            self.assertIn("Simulation only", proc.stdout.readline())
            proc.send_signal(signal.SIGTERM)
            out, _ = proc.communicate(timeout=10)
            self.assertEqual(proc.returncode, 0)
            self.assertIn("Stopped (latched emergency-stop)", out)
        finally:
            if proc.poll() is None:
                proc.kill()


class SoundTests(unittest.TestCase):
    """Sound cues follow play decisions; muted by default; never affect motion."""

    def play_session(self, backend, seconds=60.0, unmute=True, seed=5):
        clock = FakeClock()
        ctl = cs.Controller(seed=seed, clock=clock, sound=backend)
        ctl.tick()
        if unmute:
            ctl.set_sound(False)
        ctl.start()
        run_for(ctl, clock, seconds, hold="a")
        return ctl, clock

    def test_muted_by_default_plays_nothing(self):
        from tiri_parrot.sound_cues import MemoryBackend
        backend = MemoryBackend()
        ctl, _ = self.play_session(backend, unmute=False)
        self.assertEqual([c for c in backend.calls if c[0] == "play"], [])
        self.assertTrue(ctl.status()["sound"]["muted"])

    def test_unmuted_plays_allowlisted_clips_and_stop_silences(self):
        from tiri_parrot.sound_cues import MemoryBackend
        backend = MemoryBackend()
        ctl, clock = self.play_session(backend)
        plays = [c for c in backend.calls if c[0] == "play"]
        self.assertTrue(plays, "a minute of unmuted play produced no sound")
        self.assertTrue(all(c[1] in ctl.sound_library and c[2] <= 1.0 for c in plays))
        self.assertLessEqual(len(plays), 6)  # sparse: at most 6 a minute
        before = len(backend.calls)
        ctl.director.playing = True
        ctl.stop("emergency-stop", "test")
        self.assertIn(("stop",), backend.calls[before:])
        self.assertFalse(ctl.status()["sound"]["muted"])  # owner choice unchanged

    def test_sound_never_changes_motion(self):
        from tiri_parrot.sound_cues import MemoryBackend
        a, _ = self.play_session(MemoryBackend(), unmute=True, seconds=30, seed=9)
        b, _ = self.play_session(MemoryBackend(), unmute=False, seconds=30, seed=9)
        self.assertEqual(a.status()["robot"], b.status()["robot"])
        self.assertEqual(a.status()["behavior"], b.status()["behavior"])

    def test_backend_error_fails_quiet(self):
        from tiri_parrot.sound_cues import MemoryBackend
        ctl, _ = self.play_session(MemoryBackend(fail=True))
        s = ctl.status()["sound"]
        self.assertTrue(s["muted"])
        self.assertTrue(s["last_cue"]["reason"].startswith("backend-error"))

    def test_browser_backend_emits_sound_events(self):
        ctl, _ = self.play_session("browser")
        events = [e for e in ctl.recent_events(200) if e["kind"] == "sound"]
        plays = [e["detail"] for e in events if e["detail"]["action"] == "play"]
        self.assertTrue(plays)
        self.assertTrue(all(p["url"] == f"{cs.SOUND_PATH}{p['clip']}.wav" for p in plays))

    def test_set_sound_validates(self):
        ctl = cs.Controller()
        with self.assertRaises(cs.ApiError):
            ctl.set_sound("off")

    def test_wav_endpoint_and_auth(self):
        server = cs.ControlServer(("127.0.0.1", 0), cs.Controller(), "secret-token")
        threading.Thread(target=server.serve_forever, daemon=True).start()
        port = server.server_address[1]
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("GET", cs.SOUND_PATH + "rustle-1.wav")
            res = conn.getresponse()
            body = res.read()
            self.assertEqual((res.status, res.getheader("Content-Type")), (200, "audio/wav"))
            self.assertEqual(body[:4], b"RIFF")
            conn.request("GET", cs.SOUND_PATH + "../core.py.wav")
            r = conn.getresponse(); r.read()
            self.assertEqual(r.status, 404)
            conn.request("POST", "/api/v1/sound", json.dumps({"muted": False}), {"Content-Type": "application/json"})
            r = conn.getresponse(); r.read()
            self.assertEqual(r.status, 401)
            conn.request("POST", "/api/v1/sound", json.dumps({"muted": False}),
                         {"Content-Type": "application/json", "Authorization": "Bearer secret-token"})
            r = conn.getresponse()
            self.assertFalse(json.loads(r.read())["sound"]["muted"])
            conn.close()
        finally:
            server.shutdown()
            server.server_close()
