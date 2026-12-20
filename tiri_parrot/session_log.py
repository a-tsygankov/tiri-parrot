"""Session log: every control-app event of a session, one JSON line each, on disk.

Off unless the server gets a log directory (`--log-dir` / TIRI_LOG_DIR). Each
session gets `<dir>/<session id>.jsonl`; events with no session (server start,
idle stops) go to `server.jsonl`. Writes happen on a background thread so a slow
disk never delays a control tick, and every write is flushed so a crash loses at
most the event in flight. Only the newest MAX_FILES session files are kept.

The log holds what the server already shows: states, stop reasons, interlocks,
seeds and sound cues. No video, no audio, no token.
"""
import json
import os
import queue
import re
import threading
from pathlib import Path

MAX_FILES = 200  # session files kept; the oldest are deleted
MAX_LINES = 5000  # per session file; later events are counted, not written
LIST_LIMIT = 50
SESSION_ID_RE = re.compile(r"^s-\d{8}-\d{6}-[0-9a-f]{4}$")
SERVER_FILE = "server.jsonl"


def valid_session_id(value):
    return isinstance(value, str) and SESSION_ID_RE.fullmatch(value) is not None


class SessionLog:
    def __init__(self, directory, max_files=MAX_FILES):
        self.dir = Path(directory)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.max_files = max_files
        self.queue = queue.Queue()
        self.lines = {}  # session id -> lines written this run
        self.dropped = 0
        self.errors = 0
        self._thread = threading.Thread(target=self._run, name="session-log", daemon=True)
        self._thread.start()

    # Called by Controller._emit with the controller lock held: never block here.
    def on_event(self, event):
        self.queue.put(event)

    def flush(self):
        self.queue.join()

    def close(self):
        self.queue.put(None)
        self._thread.join(5)

    def _run(self):
        while True:
            event = self.queue.get()
            try:
                if event is None:
                    return
                self._write(event)
            except (OSError, TypeError, ValueError):
                self.errors += 1
            finally:
                self.queue.task_done()

    def _path(self, session):
        return self.dir / (f"{session}.jsonl" if valid_session_id(session) else SERVER_FILE)

    def _write(self, event):
        session = event.get("session")
        key = session if valid_session_id(session) else None
        path = self._path(session)
        if key is not None and key not in self.lines:
            self.lines[key] = sum(1 for _ in path.open("rb")) if path.exists() else 0
            self._prune(keep=path.name)
        if key is not None and self.lines[key] >= MAX_LINES:
            self.dropped += 1
            return
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(event, separators=(",", ":"), sort_keys=True) + "\n")
            fh.flush()
        if key is not None:
            self.lines[key] += 1

    def _session_files(self):
        return sorted((p for p in self.dir.glob("s-*.jsonl") if valid_session_id(p.stem)),
                      key=lambda p: p.name, reverse=True)  # ids start with a UTC timestamp

    def _prune(self, keep):
        for old in self._session_files()[self.max_files - 1:]:
            if old.name != keep:
                try:
                    old.unlink()
                except OSError:
                    self.errors += 1

    # -- reading (request threads)
    def sessions(self, limit=LIST_LIMIT):
        """Newest first: id, start and end time, end reason, stop reasons, event count."""
        out = []
        for path in self._session_files()[:max(0, min(limit, LIST_LIMIT))]:
            out.append(summarize(path))
        return out

    def path_for(self, session_id):
        if not valid_session_id(session_id):
            return None
        path = self._path(session_id)
        return path if path.is_file() else None


def summarize(path):
    summary = {"id": path.stem, "started_at": None, "ended_at": None, "end_reason": None,
               "stops": [], "events": 0, "seed": None, "source": None, "mode": None}
    try:
        with path.open(encoding="utf-8") as fh:
            for line in fh:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                summary["events"] += 1
                kind, detail = e.get("kind"), e.get("detail") or {}
                if summary["started_at"] is None:
                    summary["started_at"] = e.get("t")
                summary["ended_at"] = e.get("t")
                if kind == "session-start":
                    summary["seed"] = detail.get("seed")
                    summary["source"] = detail.get("source")
                    summary["mode"] = detail.get("mode")
                elif kind == "stop" and len(summary["stops"]) < 10:
                    summary["stops"].append(detail.get("reason"))
                elif kind == "session-end":
                    summary["end_reason"] = detail.get("reason")
    except OSError:
        pass
    return summary


def default_dir(env=None):
    env = os.environ if env is None else env
    return env.get("TIRI_LOG_DIR") or None
