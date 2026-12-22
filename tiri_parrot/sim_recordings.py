"""Recordings of the live simulator: storage, expiry and marks. Standard library only.

A recording is a row of clips of about 30 seconds, each in its own folder:

    local/sim/recordings/r-20261222-031500-000/
        clip.json     what it is: times, size, settings, marks, keep
        frames.mjpeg  the original camera pictures (recording.ClipWriter)
        index.jsonl   where each picture is and when it was taken
        trace.jsonl   what the model found and what the robot decided

Expiry works on clips, so a marked moment outlives the dull minutes around it:

    plain clip                       limits["plain_days"] after it was made
    marked by the simulator          limits["marked_days"]
    kept by hand (keep: true)        never, only the owner deletes it

When the folder outgrows limits["max_gb"], the oldest plain clips go first, then
the oldest ones the simulator marked. Clips kept by hand are never removed; when
only those are left, recording stops instead.
"""
import json
import os
import queue
import re
import shutil
import threading
import time
from collections import Counter, deque
from pathlib import Path

from .recording import ClipWriter

SCHEMA = 1
CLIP_SECONDS = 30.0
GAP_SECONDS = 2.0  # a longer pause between pictures starts a new clip
CONTEXT_BEFORE, CONTEXT_AFTER = 10.0, 5.0  # seconds around a mark that must survive with it
MAX_WAITING = 150  # pictures queued for a slow disk before new ones are dropped
MIN_FREE_BYTES = 2 * 1024 ** 3
CLIP_ID = re.compile(r"^(r-\d{8}-\d{6})-(\d{3,})$")
RECORDING_ID = re.compile(r"^r-\d{8}-\d{6}$")
FILES = ("frames.mjpeg", "index.jsonl", "trace.jsonl", "clip.json", "clip.json.tmp")
DEFAULT_LIMITS = {"plain_days": 7.0, "marked_days": 30.0, "max_gb": 20.0}
LIMIT_RANGES = {"plain_days": (0.04, 365.0), "marked_days": (0.04, 3650.0), "max_gb": (0.5, 2000.0)}


def _write_json(path, data):
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def _whole_lines(path, usable=lambda entry: True):
    """Parsed JSON lines up to the first broken one (a crash can cut the last line)."""
    out = []
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    entry = json.loads(line)
                except ValueError:
                    break
                if not isinstance(entry, dict) or not usable(entry):
                    break
                out.append(entry)
    except OSError:
        pass
    return out


class Library:
    """The recordings folder. One process owns it (the simulator); others only read and mark."""

    def __init__(self, folder, *, owner=False, now=time.time):
        self.folder, self.now = Path(folder), now
        self.lock = threading.RLock()
        self.clips = {}  # id -> contents of clip.json
        self.busy = Counter()  # ids in use by a replay: not deleted
        self.revision = 0  # changes whenever the list does
        self.limits = dict(DEFAULT_LIMITS)
        try:
            self.limits |= self._valid_limits(json.loads((self.folder / "limits.json").read_text("utf-8")))
        except (OSError, ValueError):
            pass
        for path in sorted(self.folder.glob("r-*")):
            clip = self._read(path.name)
            if clip and clip.get("open"):
                clip = self._recover(clip) if owner else None
            if clip:
                self.clips[path.name] = clip
        if owner:
            for path in self.folder.glob("trash-r-*"):  # a delete that was interrupted
                self._remove_files(path)

    def path(self, clip_id):
        if not CLIP_ID.match(clip_id):
            raise ValueError("no such clip")
        return self.folder / clip_id

    def _read(self, clip_id):
        if not CLIP_ID.match(clip_id):
            return None
        try:
            clip = json.loads((self.path(clip_id) / "clip.json").read_text("utf-8"))
        except (OSError, ValueError):
            return None
        good = isinstance(clip, dict) and clip.get("kind") == "tiri-sim-clip" and clip.get("schema") == SCHEMA
        return clip if good and clip.get("id") == clip_id else None

    def _recover(self, clip):
        """Close a clip that was still being written when the simulator was killed."""
        folder = self.path(clip["id"])
        try:
            size = (folder / "frames.mjpeg").stat().st_size
        except OSError:
            size = 0
        lines = _whole_lines(folder / "index.jsonl", lambda e: "i" not in e or e["offset"] + e["size"] <= size)
        frames = [e for e in lines if "i" in e]
        (folder / "index.jsonl").write_text("".join(json.dumps(e) + "\n" for e in lines), encoding="utf-8")
        clip |= {"open": False, "frames": len(frames), "bytes": size,
                 "duration_s": frames[-1]["t"] if frames else 0.0}
        _write_json(folder / "clip.json", clip)
        return clip

    # -- writing (the recorder)
    def save(self, clip):
        with self.lock:
            _write_json(self.path(clip["id"]) / "clip.json", clip)
            if not clip["open"]:
                self.clips[clip["id"]] = clip
                self.revision += 1

    def mark(self, clip_id, mark, keep=False):
        """Add a mark; the same reason counts once a clip unless a person set it."""
        with self.lock:
            clip = self._read(clip_id)
            if clip is None:
                raise ValueError("no such clip")
            add_mark(clip, mark, keep)
            self.save(clip)

    def keep(self, any_id, keep):
        """Keep clips until the owner deletes them, or let them expire again."""
        with self.lock:
            for clip_id in self.ids(any_id):
                clip = self._read(clip_id)
                if clip is not None:
                    clip["keep"] = keep
                    self.save(clip)

    # -- expiry
    @staticmethod
    def _valid_limits(changes):
        if not isinstance(changes, dict):
            raise ValueError("limits must be an object")
        clean = {}
        for key, value in changes.items():
            if key not in LIMIT_RANGES:
                raise ValueError(f"unknown limit {key}")
            low, high = LIMIT_RANGES[key]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
                raise ValueError(f"{key} must be between {low:g} and {high:g}")
            clean[key] = float(value)
        return clean

    def set_limits(self, changes):
        clean = self._valid_limits(changes)
        with self.lock:
            self.limits = self.limits | clean
            self.folder.mkdir(parents=True, exist_ok=True)
            _write_json(self.folder / "limits.json", self.limits)
            self.revision += 1

    def expires_at(self, clip):
        if clip["keep"]:
            return None
        return clip["created"] + 86400 * self.limits["marked_days" if clip["marks"] else "plain_days"]

    def used_bytes(self):
        with self.lock:
            return sum(c["bytes"] for c in self.clips.values())

    def expire(self):
        """Delete what is past its time, then the oldest until the folder fits. Returns the ids."""
        with self.lock:
            now = self.now()
            gone = [i for i, c in list(self.clips.items()) if (self.expires_at(c) or now + 1) <= now and self._delete(i)]
            budget = self.limits["max_gb"] * 1e9
            for clip in sorted((c for c in self.clips.values() if not c["keep"]),
                               key=lambda c: (bool(c["marks"]), c["created"], c["id"])):
                if self.used_bytes() <= budget:
                    break
                if self._delete(clip["id"]):
                    gone.append(clip["id"])
            return gone

    def _delete(self, clip_id, even_kept=False):
        with self.lock:
            if self.busy[clip_id] > 0:
                return False
            current = self._read(clip_id)  # the command line may have kept it meanwhile
            if current is not None and current["keep"] and not even_kept:
                self.clips[clip_id] = current
                return False
            path = self.path(clip_id)
            trash = path.with_name("trash-" + clip_id)
            try:
                path.rename(trash)  # all or nothing: Windows refuses while a file is open
            except FileNotFoundError:
                pass
            except OSError:
                return False
            self._remove_files(trash)
            self.clips.pop(clip_id, None)
            self.revision += 1
            return True

    @staticmethod
    def _remove_files(path):
        """Only files this module writes; anything else in there stays."""
        try:
            for name in FILES:
                (path / name).unlink(missing_ok=True)
            path.rmdir()
        except OSError:
            pass

    def delete(self, any_id):
        """The owner's delete: also removes kept clips."""
        with self.lock:
            ids = self.ids(any_id)
            if any(self.busy[i] > 0 for i in ids):
                raise ValueError("it is being replayed or compared; stop that first")
            left = [i for i in ids if not self._delete(i, even_kept=True)]
            if left:
                raise ValueError(f"{len(left)} clips are in use by another program")

    def full(self):
        """Why nothing more can be stored, or None."""
        if self.used_bytes() > self.limits["max_gb"] * 1e9:
            return f"the recordings folder reached {self.limits['max_gb']:g} GB, all of it kept by hand"
        folder = self.folder
        while not folder.exists():
            folder = folder.parent
        if shutil.disk_usage(folder).free < MIN_FREE_BYTES:
            return "less than 2 GB is free on this disk"
        return None

    # -- reading
    def ids(self, any_id):
        """Clip ids of a recording or of a single clip, in order."""
        with self.lock:
            if isinstance(any_id, str) and any_id in self.clips:
                return [any_id]
            if isinstance(any_id, str) and RECORDING_ID.match(any_id):
                found = sorted((c["part"], i) for i, c in self.clips.items() if c["recording"] == any_id)
                if found:
                    return [i for _, i in found]
            raise ValueError("no such recording")

    def get(self, any_id):
        with self.lock:
            return [self.clips[i] for i in self.ids(any_id)]

    def trace(self, clip):
        """Trace lines with times on the recording's own time line."""
        lines = _whole_lines(self.path(clip["id"]) / "trace.jsonl")
        for line in lines:
            for key in ("t", "picture_t"):
                if key in line:
                    line[key] += clip["start_s"]
        return lines

    def listing(self):
        """Recordings newest first, each with its clips."""
        with self.lock:
            groups = {}
            for clip in sorted(self.clips.values(), key=lambda c: (c["recording"], c["part"])):
                groups.setdefault(clip["recording"], []).append(clip)
            return {"limits": self.limits, "used_bytes": self.used_bytes(), "recordings": [
                {"id": name, "created": clips[0]["created"], "bytes": sum(c["bytes"] for c in clips),
                 "duration_s": round(sum(c["duration_s"] for c in clips), 1),
                 "clips": [{"id": c["id"], "start_s": c["start_s"], "duration_s": c["duration_s"], "keep": c["keep"],
                            "marks": c["marks"], "expires_at": self.expires_at(c)} for c in clips]}
                for name, clips in sorted(groups.items(), reverse=True)]}


def add_mark(clip, mark, keep=False):
    if mark["by"] == "hand" or not any(m["reason"] == mark["reason"] for m in clip["marks"]):
        clip["marks"].append(mark)
    clip["keep"] = clip["keep"] or keep


class Interest:
    """Spots moments worth keeping longer from the trace. The thresholds are first guesses."""

    FAST_MPS = 1.0  # closing speed over FAST_RESULTS results in a row
    FAST_RESULTS = 3
    TWO_CATS_RESULTS = 5
    FLICKERS, FLICKER_SECONDS = 4, 10.0  # cat found, not found, found, ...

    def __init__(self):
        self.fast = self.two = 0
        self.found = None
        self.flips = deque()

    def feed(self, kind, t, data):
        """Reasons this trace line is interesting, usually none."""
        if kind == "error":
            return ["recognition-failed"]
        if kind == "decision":
            if data["state"] == "caught":
                return ["caught"]
            return ["lost-cat"] if data["stop_cause"] == "unknown-cat" else []
        if kind != "result":
            return []
        reasons = []
        closing = data["closing_speed_mps"] if data["status"] == "present" else None
        self.fast = self.fast + 1 if closing is not None and closing >= self.FAST_MPS else 0
        if self.fast == self.FAST_RESULTS:
            reasons.append("fast-cat")
        self.two = self.two + 1 if data["tracks"] >= 2 else 0
        if self.two == self.TWO_CATS_RESULTS:
            reasons.append("two-cats")
        if self.found is not None and data["found"] != self.found:
            self.flips.append(t)
        self.found = data["found"]
        while self.flips and self.flips[0] < t - self.FLICKER_SECONDS:
            self.flips.popleft()
        if len(self.flips) >= self.FLICKERS:
            self.flips.clear()
            reasons.append("unsure")
        return reasons


class Recorder:
    """Writes one recording. Callers only fill a queue, so a slow disk never delays play."""

    def __init__(self, library, settings, *, clip_seconds=CLIP_SECONDS):
        problem = library.full()
        if problem:
            library.expire()
            problem = library.full()
        if problem:
            raise ValueError(f"cannot record: {problem}")
        self.library, self.settings, self.clip_seconds = library, dict(settings), clip_seconds
        stamp = library.now()
        while True:
            self.id = time.strftime("r-%Y%m%d-%H%M%S", time.localtime(stamp))
            if not any(library.folder.glob(f"{self.id}-*")):
                break
            stamp += 1
        self.queue = queue.Queue()
        self.interest = Interest()
        self.problem = None  # why it stopped by itself
        self.frames = self.bytes = self.dropped = 0
        self.seconds = 0.0
        self.t0 = self.last_t = None  # clock at the first and newest picture
        self.clip = self.writer = self.trace_file = None
        self.previous = None  # (clip id, end on the recording's time line)
        self.carry = []  # marks so close to a clip's end that the next clip belongs to them
        self.parts = 0
        self.thread = threading.Thread(target=self._run, name="sim-recorder", daemon=True)
        self.thread.start()

    # -- called by the simulator, never blocking
    def frame(self, frame):
        if self.problem is None:
            if self.queue.qsize() > MAX_WAITING:
                self.dropped += 1
            else:
                self.queue.put(("frame", frame))

    def trace(self, kind, t, data):
        if self.problem is None:
            self.queue.put(("trace", kind, t, data))

    def mark(self, t, reason, by="hand", cat=None):
        self.queue.put(("mark", t, reason, by, cat))

    def flush(self):
        self.queue.join()

    def stop(self):
        self.queue.put(None)
        self.thread.join(30)

    # -- the writer thread
    def _run(self):
        while True:
            item = self.queue.get()
            try:
                if item is None:
                    self._close()
                    return
                if self.problem is None:
                    getattr(self, "_" + item[0])(*item[1:])
            except (OSError, ValueError) as exc:
                self.problem = f"could not write: {exc}"
                self._give_up()
            finally:
                self.queue.task_done()

    def _give_up(self):
        try:
            self._close()
        except (OSError, ValueError):
            self.writer = self.clip = None  # closed as far as possible at the next start

    def _frame(self, frame):
        t = frame.captured_at
        if self.writer is not None and (t - self.clip_t0 >= self.clip_seconds or t - self.last_t > GAP_SECONDS):
            self._close()
            self.library.expire()
            full = self.library.full()
            if full:
                self.problem = full
                return
        if self.writer is None:
            self._open(t)
        self.last_t = t
        if self.writer.write(frame):
            self.writer.flush()
            self.frames += 1
            self.bytes += len(frame.jpeg)
            self.seconds = t - self.t0
        else:
            self.dropped += 1

    def _open(self, t):
        if self.t0 is None:
            self.t0 = t
        self.clip_t0 = t
        clip_id = f"{self.id}-{self.parts:03d}"
        folder = self.library.path(clip_id)
        start = round(t - self.t0, 3)
        self.clip = {"schema": SCHEMA, "kind": "tiri-sim-clip", "id": clip_id, "recording": self.id, "part": self.parts,
                     "created": round(self.library.now(), 1), "open": True, "start_s": start, "duration_s": 0.0,
                     "frames": 0, "bytes": 0, "settings": self.settings, "marks": [], "keep": False}
        self.parts += 1
        self.writer = ClipWriter(folder, source="live-sim")
        self.trace_file = open(folder / "trace.jsonl", "w", encoding="utf-8", newline="\n")
        for at, mark, keep in self.carry:
            if start - at <= CONTEXT_AFTER:
                add_mark(self.clip, {**mark, "context": True}, keep)
        self.carry = []
        self.library.save(self.clip)

    def _close(self):
        if self.writer is None:
            return
        writer, self.writer = self.writer, None
        writer.close()
        self.trace_file.close()
        duration = round(self.last_t - self.clip_t0, 3)
        self.clip |= {"open": False, "duration_s": duration, "frames": writer.frames, "bytes": writer.bytes}
        self.library.save(self.clip)
        self.previous = (self.clip["id"], self.clip["start_s"] + duration)
        self.clip = None

    def _trace(self, kind, t, data):
        if kind == "settings":
            self.settings = data
        if self.writer is None:
            return
        line = {"t": round(t - self.clip_t0, 3), "kind": kind, **data}
        if "picture_t" in line:
            line["picture_t"] = round(line["picture_t"] - self.clip_t0, 3)
        self.trace_file.write(json.dumps(line, separators=(",", ":")) + "\n")
        self.trace_file.flush()
        for reason in self.interest.feed(kind, t, data):
            self._mark(t, reason, "simulator", None)

    def _mark(self, t, reason, by, cat):
        if self.clip is None:
            return
        at = round(t - self.t0, 2)  # on the recording's time line
        mark, keep = {"t": at, "reason": reason, "by": by}, by == "hand"
        if cat is not None:
            mark["cat"] = cat  # the owner's word on whether a cat is in that picture
        before = self.clip["start_s"] - at
        if before <= 0:
            add_mark(self.clip, mark, keep)
        else:  # the picture is already in the clip before
            add_mark(self.clip, {**mark, "context": True}, keep)
        self.library.save(self.clip)
        self.carry.append((at, mark, keep))
        if self.previous and at - self.previous[1] <= CONTEXT_BEFORE and self.previous[0] in self.library.clips:
            self.library.mark(self.previous[0], mark if before > 0 else {**mark, "context": True}, keep)
