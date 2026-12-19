"""State-driven sound cues for prey play: which clip, when, and through what.

    python -m tiri_parrot.sound_cues                       # cue timeline for the nominal sim
    python -m tiri_parrot.sound_cues --scenario near-cat --seed 3 --all-states

``SoundDirector.on_decision`` takes each ``play.Decision`` and returns what the
audio side should do: nothing, play one allowlisted clip, or stop. It never
touches motion and is called after the gate, so sound can follow the prey's
state but can never change it. It is pure apart from the backend call.

Rules (docs/SOUND-PLAN.md):
- Muted by default. The owner unmutes explicitly; muting stops playback.
- Only clips in the library allowlist can be played, at gain <= 1.0.
- Sounds are sparse: at least ``min_gap_s`` apart and at most
  ``max_per_minute`` in any 60 s of session time.
- FREEZE, PAUSE, COOLDOWN, IDLE, ENDED and FAULT start no sound. Entering any
  of them except PAUSE also stops playback, so a freezing prey goes quiet at
  once; a short clip that began with a retreat burst may finish in PAUSE.
- A latched gate (fault, ended) stops playback. CAUGHT gets one soft squeak.
- A backend error mutes the director (fail quiet) and is reported in the cue.

Backends: ``NullBackend`` (does nothing), ``MemoryBackend`` (records calls, for
tests) and ``AplayBackend`` (non-blocking ``aplay`` on a Linux host such as the
Home Assistant box). None of them talks to the robot.
"""
import argparse
from dataclasses import dataclass, field
import math
import os
import random
import shutil
import subprocess
import sys
import tempfile
from typing import Protocol, runtime_checkable

from .play import Decision, PreyState
from .sounds import Clip, make_library


@dataclass(frozen=True)
class CueRule:
    kinds: tuple          # clip kinds to choose from
    rate_per_s: float = 0.0   # Poisson chance while in the state
    on_enter: float = 0.0     # chance of one cue on entering the state


SILENT_STATES = frozenset({PreyState.IDLE, PreyState.PAUSE, PreyState.FREEZE,
                           PreyState.COOLDOWN, PreyState.ENDED, PreyState.FAULT})
# PAUSE only blocks new cues; a clip that started with the burst may finish.
STOP_STATES = SILENT_STATES - {PreyState.PAUSE}

DEFAULT_RULES = {
    # Cat far and calm: occasional chirps and rustles from the "hiding" prey.
    PreyState.INVITE: CueRule(("chirp", "trill", "rustle"), rate_per_s=0.08, on_enter=0.5),
    # Watching: rare, very small sounds.
    PreyState.OBSERVE: CueRule(("rustle", "scurry"), rate_per_s=0.02),
    # Running away: feet and leaves, once per burst.
    PreyState.RETREAT: CueRule(("scurry", "rustle"), on_enter=0.6),
    # Caught: one soft squeak, once.
    PreyState.CAUGHT: CueRule(("squeak",), on_enter=1.0),
}


@dataclass(frozen=True)
class Cue:
    t: float
    action: str               # "play" | "stop" | "none"
    clip: str | None = None
    gain: float = 0.0
    state: str = ""
    reason: str = ""


@runtime_checkable
class AudioBackend(Protocol):
    def play(self, clip: Clip, gain: float) -> None: ...  # must not block
    def stop(self) -> None: ...


class NullBackend:
    def play(self, clip, gain):
        pass

    def stop(self):
        pass


@dataclass
class MemoryBackend:
    calls: list = field(default_factory=list)
    fail: bool = False

    def play(self, clip, gain):
        if self.fail:
            raise OSError("backend unavailable")
        self.calls.append(("play", clip.name, gain))

    def stop(self):
        self.calls.append(("stop",))


class AplayBackend:
    """Plays WAVs with ``aplay`` in a child process; a new play or stop kills the old one.

    Gain is applied by rewriting samples, never by raising mixer volume. Untested
    on the Home Assistant box; device selection is aplay's ``-D`` argument.
    """

    def __init__(self, device: str | None = None):
        self.exe = shutil.which("aplay")
        if not self.exe:
            raise OSError("aplay not found")
        self.device = device
        self.proc = None
        self.dir = tempfile.mkdtemp(prefix="tiri-sounds-")

    def play(self, clip, gain):
        self.stop()
        scaled = Clip(clip.name, clip.kind, clip.rate, tuple(s * gain for s in clip.samples))
        path = os.path.join(self.dir, f"{clip.name}.wav")
        with open(path, "wb") as f:
            f.write(scaled.wav_bytes())
        cmd = [self.exe, "-q"] + (["-D", self.device] if self.device else []) + [path]
        self.proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.kill()
        self.proc = None


class SoundDirector:
    def __init__(self, library: dict, backend: AudioBackend, seed: int, *,
                 rules: dict = DEFAULT_RULES, gain: float = 0.5,
                 min_gap_s: float = 6.0, max_per_minute: int = 6):
        if not isinstance(backend, AudioBackend):
            raise TypeError("backend must implement AudioBackend")
        if not (isinstance(gain, (int, float)) and math.isfinite(gain) and 0 <= gain <= 1):
            raise ValueError("gain must be in 0..1")
        if not (math.isfinite(min_gap_s) and min_gap_s >= 1.0):
            raise ValueError("min_gap_s must be >= 1 s")
        if type(max_per_minute) is not int or not 1 <= max_per_minute <= 12:
            raise ValueError("max_per_minute must be an int in 1..12")
        for state, rule in rules.items():
            if state in SILENT_STATES:
                raise ValueError(f"{state.value} must stay silent")
            if not any(c.kind in rule.kinds for c in library.values()):
                raise ValueError(f"no clip for {state.value}")
        self.library = dict(library)  # the allowlist
        self.backend = backend
        self.rng = random.Random(seed)
        self.rules, self.gain = rules, float(gain)
        self.min_gap_s, self.max_per_minute = float(min_gap_s), max_per_minute
        self.muted = True
        self.prev_state = None
        self.prev_t = None
        self.played = []   # session times of plays
        self.playing = False

    # owner controls
    def unmute(self):
        self.muted = False

    def mute(self):
        self.muted = True
        self._stop()

    def _stop(self):
        try:
            self.backend.stop()
        except Exception:
            pass
        self.playing = False

    def _allowed_now(self, t):
        if self.played and t - self.played[-1] < self.min_gap_s:
            return False
        return sum(1 for p in self.played if t - p < 60.0) < self.max_per_minute

    def on_decision(self, d: Decision) -> Cue:
        state, t = d.state, d.t
        entered = state != self.prev_state
        dt = 0.0 if self.prev_t is None or not math.isfinite(t) else max(t - self.prev_t, 0.0)
        self.prev_state, self.prev_t = state, t
        if not math.isfinite(t):
            self._stop()
            return Cue(0.0, "stop", state=state.value, reason="invalid-clock")
        if state in STOP_STATES or (d.latched and state != PreyState.CAUGHT):
            if entered or self.playing:
                self._stop()
                return Cue(t, "stop", state=state.value, reason="silent-state")
            return Cue(t, "none", state=state.value, reason="silent-state")
        if state in SILENT_STATES:
            return Cue(t, "none", state=state.value, reason="silent-state")
        if self.muted:
            return Cue(t, "none", state=state.value, reason="muted")
        rule = self.rules.get(state)
        if rule is None:
            return Cue(t, "none", state=state.value, reason="no-rule")
        chance = rule.on_enter if entered else 1 - math.exp(-rule.rate_per_s * dt)
        if chance <= 0 or self.rng.random() >= chance:
            return Cue(t, "none", state=state.value, reason="not-drawn")
        if not self._allowed_now(t):
            return Cue(t, "none", state=state.value, reason="rate-limited")
        names = sorted(n for n, c in self.library.items() if c.kind in rule.kinds)
        name = self.rng.choice(names)
        try:
            self.backend.play(self.library[name], self.gain)
        except Exception as e:  # fail quiet: mute and report
            self.muted = True
            self._stop()
            return Cue(t, "none", state=state.value, reason=f"backend-error:{type(e).__name__}")
        self.played.append(t)
        self.playing = True
        return Cue(t, "play", name, self.gain, state.value, "entered" if entered else "random")


def cue_timeline(decisions, seed=1, library=None):
    director = SoundDirector(library or make_library(seed), MemoryBackend(), seed)
    director.unmute()
    return [director.on_decision(d) for d in decisions]


def main(argv=None):
    from .play_sim import SCENARIOS, run_scenario
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--scenario", choices=sorted(SCENARIOS), default="nominal")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--all-states", action="store_true", help="also print stop cues")
    args = parser.parse_args(argv)
    cues = cue_timeline(run_scenario(args.scenario, args.seed), args.seed)
    plays = [c for c in cues if c.action == "play"]
    for c in cues:
        if c.action == "play" or (args.all_states and c.action == "stop"):
            print(f"{c.t:6.2f}s {c.state:<9} {c.action:<4} {c.clip or '':<10} {c.reason}")
    print(f"{args.scenario} seed {args.seed}: {len(plays)} plays, "
          f"{sum(c.action == 'stop' for c in cues)} stops over {cues[-1].t:.1f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
