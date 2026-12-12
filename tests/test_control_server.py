import base64
import http.client
import json
import os
import socket
import struct
import threading
import time
import unittest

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
                                  "behavior", "perception", "session", "video", "faults"})
        self.assertEqual(s["safety"]["state"], "idle")
        self.assertEqual(s["behavior"]["state"], "idle")
        self.assertEqual(set(s["safety"]["interlocks"]), {"owner", "link", "battery", "fresh_observation", "path_clear"})
        self.assertEqual(s["video"], {"available": False, "url": None, "format": None})
        json.dumps(s)  # serialisable

    def test_arm_waits_for_deadman_then_times_out(self):
        ctl, clock = make()
        ctl.start("runaway")
        s = ctl.status()
        self.assertEqual((s["safety"]["state"], s["behavior"]["state"]), ("armed", "preflight"))
        self.assertEqual(s["session"]["preflight_deadline_s"], cs.PREFLIGHT_SECONDS)
        run_for(ctl, clock, cs.PREFLIGHT_SECONDS + 0.1)
        s = ctl.status()
        self.assertTrue(s["safety"]["latched"])
        self.assertEqual(s["safety"]["reason"], "deadman-not-engaged")
        self.assertEqual(s["robot"]["commanded_speed_mps"], 0.0)

    def test_second_arm_is_refused_while_active(self):
        ctl, _ = make()
        ctl.start("nervous")
        with self.assertRaises(cs.ApiError) as err:
            ctl.start("nervous")
        self.assertEqual(err.exception.status, 409)
        with self.assertRaises(cs.ApiError):
            ctl.start("chase")  # unknown modes are rejected even when idle

    def test_deadman_runs_session_and_release_latches_interlock(self):
        ctl, clock = make()
        ctl.start("runaway")
        run_for(ctl, clock, 1.0, hold="a")
        s = ctl.status()
        self.assertFalse(s["safety"]["latched"], s["safety"])
        self.assertIn(s["behavior"]["state"], {"observe", "retreat"})
        self.assertTrue(s["safety"]["owner_held"])
        ctl.set_deadman("a", False)
        run_for(ctl, clock, 0.1)
        s = ctl.status()
        self.assertTrue(s["safety"]["latched"])
        self.assertEqual(s["safety"]["reason"], "interlock")
        self.assertEqual(s["behavior"]["state"], "fault")

    def test_missed_heartbeat_counts_as_release(self):
        ctl, clock = make()
        ctl.start("nervous")
        run_for(ctl, clock, 0.5, hold="a")
        run_for(ctl, clock, cs.DEADMAN_MAX_AGE + 0.1)  # no heartbeats
        self.assertEqual(ctl.status()["safety"]["reason"], "interlock")

    def test_hold_before_arming_does_not_count(self):
        ctl, clock = make()
        ctl.set_deadman("a", True)
        ctl.start("nervous")
        run_for(ctl, clock, 0.1)
        self.assertEqual(ctl.status()["behavior"]["state"], "preflight")

    def test_stop_without_session_or_token_latches(self):
        ctl, _ = make()
        ctl.stop("emergency-stop", "test")
        s = ctl.status()
        self.assertEqual((s["safety"]["state"], s["safety"]["reason"]), ("latched", "emergency-stop"))

    def test_stop_during_session_latches_until_new_session(self):
        ctl, clock = make()
        ctl.start("runaway")
        run_for(ctl, clock, 0.5, hold="a")
        ctl.stop("emergency-stop", "test")
        run_for(ctl, clock, 1.0, hold="a")
        s = ctl.status()
        self.assertEqual(s["safety"]["reason"], "emergency-stop")
        self.assertEqual(s["robot"]["commanded_speed_mps"], 0.0)
        ctl.start("runaway")  # a new session is the only way out
        self.assertFalse(ctl.status()["safety"]["latched"])

    def test_injected_faults_latch_with_their_reason(self):
        cases = {"link-loss": "interlock", "low-battery": "interlock",
                 "stale-camera": "stale-observation", "cat-near": "freeze-for-catch",
                 "blocked-path": "blocked-path"}
        for kind, reason in cases.items():
            with self.subTest(kind=kind):
                ctl, clock = make()
                ctl.start("runaway")
                run_for(ctl, clock, 0.5, hold="a")
                self.assertFalse(ctl.status()["safety"]["latched"])
                ctl.set_fault(kind, True)
                run_for(ctl, clock, 0.6, hold="a")
                s = ctl.status()
                self.assertEqual(s["safety"]["reason"], reason)
                self.assertEqual(s["robot"]["commanded_speed_mps"], 0.0)
                self.assertIn(kind, s["faults"])

    def test_bad_fault_arguments(self):
        ctl, _ = make()
        for kind, active in (("meteor", True), ("cat-near", "yes")):
            with self.assertRaises(cs.ApiError):
                ctl.set_fault(kind, active)

    def test_never_moves_while_latched_or_unarmed(self):
        ctl, clock = make(seed=7)
        for _ in range(200):
            clock.t += cs.TICK_SECONDS
            ctl.set_deadman("a", True)
            ctl.tick()
            self.assertEqual(ctl.commanded, 0.0)
        ctl.start("runaway")
        moved = False
        for _ in range(400):
            clock.t += cs.TICK_SECONDS
            ctl.set_deadman("a", True)
            ctl.tick()
            if ctl.latched:
                self.assertEqual(ctl.commanded, 0.0)
            moved |= ctl.commanded > 0
            self.assertLessEqual(ctl.commanded, cs.Simulator.MAX_SPEED)
        self.assertTrue(moved, "runaway session never produced a retreat")

    def test_session_timeout(self):
        ctl, clock = make()
        ctl.start("nervous")
        ctl.world.cat_distance_m = 3.0
        ctl.world.rng.gauss = lambda *_: 0.0  # keep the cat far away
        run_for(ctl, clock, cs.Simulator.SESSION_SECONDS + 0.2, hold="a")
        self.assertEqual(ctl.status()["safety"]["reason"], "timeout")

    def test_end_and_rearm(self):
        ctl, clock = make()
        ctl.start("nervous")
        run_for(ctl, clock, 0.3, hold="a")
        with self.assertRaises(cs.ApiError) as err:
            ctl.rearm()
        self.assertEqual(err.exception.code, "not-caught")
        ctl.end()
        s = ctl.status()
        self.assertEqual(s["behavior"]["state"], "ended")
        self.assertEqual(s["safety"]["reason"], "session-ended")
        self.assertEqual(s["safety"]["state"], "idle")
        ctl.start("nervous")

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

    def test_rest_contract(self):
        status, body = self.request("GET", "/api/v1/status")
        self.assertEqual((status, body["schema"]), (200, 1))
        self.assertEqual(self.request("POST", "/api/v1/session", {"mode": "nervous"})[0], 401)
        self.assertEqual(self.request("POST", "/api/v1/session", {"mode": "nervous"}, token="wrong")[0], 401)
        status, body = self.request("POST", "/api/v1/session", {"mode": "nervous"}, token="secret-token")
        self.assertEqual((status, body["behavior"]["state"]), (200, "preflight"))
        status, body = self.request("POST", "/api/v1/session", {"mode": "nervous"}, token="secret-token")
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
            self.request("POST", "/api/v1/session", {"mode": "runaway"}, token="secret-token")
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
        self.request("POST", "/api/v1/session", {"mode": "nervous"}, token="secret-token")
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
