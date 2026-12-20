"""Session log on disk and its API, with the simulator only."""
import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path

from tiri_parrot import control_server as cs
from tiri_parrot import session_log
from tiri_parrot.session_log import SessionLog, valid_session_id


class FakeClock:
    def __init__(self, t=100.0):
        self.t = t

    def __call__(self):
        return self.t


def run_for(ctl, clock, seconds, hold=None):
    for _ in range(int(round(seconds / cs.TICK_SECONDS))):
        clock.t += cs.TICK_SECONDS
        if hold is not None:
            ctl.set_deadman(hold, True)
        ctl.tick()


class SessionLogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name) / "sessions"
        self.log = SessionLog(self.dir)
        self.clock = FakeClock()
        self.ctl = cs.Controller(seed=1, clock=self.clock, wall=lambda: 1_797_000_000.0 + self.clock.t)
        self.ctl.attach_log(self.log)

    def tearDown(self):
        self.log.close()
        self.tmp.cleanup()

    def test_a_session_is_written_and_summarized(self):
        self.ctl.start()
        run_for(self.ctl, self.clock, 1.0, hold="a")
        self.ctl.set_deadman("a", False)
        run_for(self.ctl, self.clock, 0.2)
        self.ctl.end()
        self.log.flush()
        sid = self.ctl.session_id
        path = self.dir / f"{sid}.jsonl"
        lines = [json.loads(line) for line in path.read_text().splitlines()]
        self.assertEqual(lines[0]["kind"], "session-start")
        self.assertEqual(lines[0]["detail"], {"seed": 1, "source": "simulator", "mode": "mouse"})
        self.assertTrue(all(e["session"] == sid for e in lines))
        self.assertTrue((self.dir / "server.jsonl").is_file())  # server-start has no session
        [summary] = self.log.sessions()
        self.assertEqual(summary["id"], sid)
        self.assertEqual((summary["seed"], summary["source"]), (1, "simulator"))
        self.assertEqual(summary["stops"][0], "interlock")
        self.assertEqual(summary["events"], len(lines))
        self.assertGreater(summary["ended_at"], summary["started_at"])
        self.assertNotIn("token", path.read_text())

    def test_only_the_newest_sessions_are_kept(self):
        small = SessionLog(self.dir / "small", max_files=3)
        try:
            for i in range(5):
                small.on_event({"session": f"s-20261220-1700{i:02d}-abcd", "kind": "session-start", "t": i, "detail": {}})
            small.flush()
            self.assertEqual([s["id"] for s in small.sessions()],
                             ["s-20261220-170004-abcd", "s-20261220-170003-abcd", "s-20261220-170002-abcd"])
        finally:
            small.close()

    def test_lines_per_session_are_capped(self):
        old = session_log.MAX_LINES
        session_log.MAX_LINES = 3
        try:
            for i in range(5):
                self.log.on_event({"session": "s-20261220-170000-abcd", "kind": "x", "t": i, "detail": {}})
            self.log.flush()
            self.assertEqual(len((self.dir / "s-20261220-170000-abcd.jsonl").read_text().splitlines()), 3)
            self.assertEqual(self.log.dropped, 2)
        finally:
            session_log.MAX_LINES = old

    def test_ids_that_could_escape_the_directory_are_refused(self):
        for bad in ("../x", "s-20261220-170000-abcd/../../x", "", None, "server", "s-1-2-3"):
            self.assertFalse(valid_session_id(bad), bad)
            self.assertIsNone(self.log.path_for(bad))
        self.assertTrue(valid_session_id("s-20261220-170000-ab12"))


class SessionApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.log = SessionLog(self.tmp.name)
        self.ctl = cs.Controller(seed=1)
        self.ctl.attach_log(self.log)
        self.server = cs.ControlServer(("127.0.0.1", 0), self.ctl, "t")
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.conn = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=5)

    def tearDown(self):
        self.conn.close()
        self.server.shutdown()
        self.server.server_close()
        self.log.close()
        self.tmp.cleanup()

    def get(self, path):
        self.conn.request("GET", path)
        res = self.conn.getresponse()
        return res, res.read()

    def test_list_and_download(self):
        self.ctl.start()
        self.ctl.stop()
        self.log.flush()
        res, body = self.get("/api/v1/sessions")
        data = json.loads(body)
        self.assertTrue(data["enabled"])
        sid = data["sessions"][0]["id"]
        self.assertEqual(sid, self.ctl.session_id)
        self.assertEqual(res.getheader("Cache-Control"), "no-store")
        res, body = self.get(f"/api/v1/sessions/{sid}.jsonl")
        self.assertEqual(res.status, 200)
        self.assertEqual(res.getheader("Content-Type"), "application/x-ndjson")
        self.assertIn("attachment", res.getheader("Content-Disposition"))
        self.assertEqual(json.loads(body.splitlines()[0])["kind"], "session-start")
        for bad in ("/api/v1/sessions/..%2Fserver.jsonl", "/api/v1/sessions/server.jsonl",
                    "/api/v1/sessions/s-20990101-000000-0000.jsonl"):
            res, _ = self.get(bad)
            self.assertEqual(res.status, 404, bad)

    def test_disabled_without_a_log_dir(self):
        self.ctl.session_log = None
        res, body = self.get("/api/v1/sessions")
        self.assertEqual(json.loads(body), {"enabled": False, "sessions": []})


if __name__ == "__main__":
    unittest.main()
