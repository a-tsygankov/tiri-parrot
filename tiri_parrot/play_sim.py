"""Offline prey-play scenarios: a 1-D room, a scripted cat and the real PlaySession.

    python -m tiri_parrot.play_sim                 # nominal scenario, seed 1
    python -m tiri_parrot.play_sim --scenario near-cat --seed 7
    python -m tiri_parrot.play_sim --mode skitter --scenario stalk-pounce
    python -m tiri_parrot.play_sim --all --check   # every scenario x every mode, invariant check
    python -m tiri_parrot.play_sim --jsonl out.jsonl

The robot moves only by the gate's allowed speed. The cat is a script, not a
model of cat behavior. Virtual time, no sockets, no hardware. Not a safety proof.
"""
import argparse
from collections import deque
from dataclasses import dataclass
import json
import sys

from .perception import CatObservation, CatStatus
from .play import GateLimits, Interlocks, PlaySession, PreyState
from .play_modes import DEFAULT_MODE, MODES, mode_config

TICK = 0.05
LATENCY = 0.1      # simulated capture-to-use delay
WALL_MARGIN = 0.4  # retreat path counts as clear only this far from the wall


@dataclass
class World:
    robot_x: float = 1.0
    cat_x: float = -2.0
    wall_x: float = 4.0
    cat_v: float = 0.0      # towards the robot, m/s
    visible: bool = False
    occluded: bool = False
    low_confidence: bool = False
    robot_v: float = 0.0

    @property
    def distance(self):
        return max(0.0, self.robot_x - self.cat_x)

    def place_cat(self, distance):
        self.cat_x = self.robot_x - distance

    def step(self, dt, retreat_speed):
        self.robot_v = retreat_speed
        self.robot_x = min(self.wall_x, self.robot_x + retreat_speed * dt)
        self.cat_x = min(self.robot_x, self.cat_x + self.cat_v * dt)

    def snapshot(self, t):
        if self.occluded:
            return CatObservation(t, None, confidence=0.0, source="sim")
        if not self.visible:
            return CatObservation(t, False, confidence=0.95, source="sim")
        return CatObservation(t, True, round(self.distance, 3), round(self.cat_v - self.robot_v, 3),
                              0.0, 0.3 if self.low_confidence else 0.9, "sim")


class SimPerception:
    """CatPerception over the World, delivering frames LATENCY seconds old."""

    def __init__(self):
        self.frames = deque()
        self.frozen = False
        self.last = None

    def capture(self, t, world):
        if not self.frozen:
            self.frames.append(world.snapshot(t))

    def latest(self, now):
        while self.frames and self.frames[0].observed_at <= now - LATENCY + 1e-9:
            self.last = self.frames.popleft()
        return self.last


# Scenario events: (time, action, value). Times are session seconds.
SCENARIOS = {
    "nominal": ("Cat appears far, approaches in stages, is caught, leaves; owner rearms; cat disengages",
                [(2, "visible", 3.0), (8, "walk", 0.15), (13, "walk", 0.0), (16, "walk", 0.25),
                 (19, "walk", 0.0), (26, "walk", 0.3), (35, "walk", -0.4), (40, "rearm", None),
                 (42, "hide", None)], 80),
    "stale-camera": ("Perception stops delivering frames during play",
                     [(0, "visible", 3.0), (6, "walk", 0.1), (9, "stale", None)], 15),
    "occlusion": ("Cat is occluded (detector cannot tell)",
                  [(0, "visible", 2.6), (5, "occlude", None)], 10),
    "low-confidence": ("Detector confidence drops below the gate minimum",
                       [(0, "visible", 2.6), (5, "lowconf", None)], 10),
    "lost-connection": ("Robot link drops mid-retreat",
                        [(0, "visible", 2.2), (1, "walk", 0.2), (2.5, "disconnect", None)], 8),
    "owner-release": ("Owner releases the deadman",
                      [(0, "visible", 3.0), (4, "release", None)], 8),
    "battery-low": ("Battery interlock drops", [(0, "visible", 3.0), (4, "battery", None)], 8),
    "near-cat": ("Cat appears already inside the catch envelope", [(0, "visible", 0.5)], 5),
    "blocked-path": ("Robot backed against a wall freezes instead of retreating",
                     [(0, "robot_x", 3.65), (0, "visible", 2.4), (2, "walk", 0.2)], 15),
    "session-expiration": ("Calm cat stays far until the session winds down",
                           [(0, "visible", 3.2)], 125),
    "emergency-stop": ("Owner presses stop during a retreat burst",
                       [(0, "visible", 2.2), (1, "walk", 0.2), (2.4, "estop", None)], 6),
    "disengage": ("Cat walks away and does not come back",
                  [(0, "visible", 2.4), (3, "walk", -0.5), (6, "hide", None)], 40),
    # Game-play scripts: how a cat plays, not how hardware fails.
    "stalk-pounce": ("Cat creeps up slowly, then sprints the last stretch",
                     [(0, "visible", 2.6), (2, "walk", 0.1), (12, "walk", 1.2)], 18),
    "zigzag": ("Cat approaches and backs off three times, then leaves",
               [(0, "visible", 2.8), (2, "walk", 0.3), (5, "walk", -0.3), (9, "walk", 0.3),
                (12, "walk", -0.3), (16, "walk", 0.3), (19, "walk", -0.4), (23, "hide", None)], 50),
    "return-after-hide": ("Cat hides briefly (under the disengage time), comes back and catches",
                          [(0, "visible", 3.0), (3, "hide", None), (13, "visible", 2.5),
                           (15, "walk", 0.25)], 25),
    "double-catch": ("Two catches; the first rearm comes too soon and is refused; owner ends",
                     [(0, "visible", 2.0), (1, "walk", 0.3), (8, "walk", -0.5), (8.5, "rearm", None),
                      (12, "rearm", None), (14, "walk", 0.4), (24, "walk", -0.5), (28, "rearm", None),
                      (30, "end", None)], 32),
}


def run_scenario(name, seed=1, limits=GateLimits(), mode=DEFAULT_MODE):
    _, events, duration = SCENARIOS[name]
    world, perception = World(), SimPerception()
    suffix = "" if mode == DEFAULT_MODE else f"-{mode}"
    session = PlaySession(perception, seed, session_id=f"{name}{suffix}-{seed}", limits=limits,
                          config=mode_config(mode, limits))
    locks = Interlocks()
    pending = sorted(events, key=lambda e: e[0])
    decisions, step = [], 0
    for warmup in (-0.15, -0.1, -0.05):  # the camera runs before the owner arms
        perception.capture(warmup, world)
    refused = session.arm(0.0, locks)
    if refused:
        raise RuntimeError(f"arm refused: {refused}")
    while True:
        t = round(step * TICK, 6)
        if t > duration:
            break
        while pending and pending[0][0] <= t + 1e-9:
            _, action, value = pending.pop(0)
            if action == "visible":
                world.visible = True
                world.place_cat(value)
            elif action == "hide":
                world.visible = False
            elif action == "walk":
                world.cat_v = value
            elif action == "robot_x":
                world.robot_x = value
            elif action == "occlude":
                world.occluded = True
            elif action == "lowconf":
                world.low_confidence = True
            elif action == "stale":
                perception.frozen = True
            elif action == "disconnect":
                locks = Interlocks(connected=False)
            elif action == "release":
                locks = Interlocks(owner_held=False)
            elif action == "battery":
                locks = Interlocks(battery_ok=False)
            elif action == "estop":
                session.emergency_stop()
            elif action == "end":
                session.end()
            elif action == "rearm":
                perception.capture(t, world)
                session.rearm_after_catch(t, locks)
        perception.capture(t, world)
        path_clear = world.robot_x + WALL_MARGIN < world.wall_x
        locks = Interlocks(locks.connected, locks.owner_held, locks.battery_ok, path_clear)
        decision = session.tick(t, locks)
        decisions.append(decision)
        world.step(TICK, decision.allowed.speed_mps)
        step += 1
    return decisions


def check_invariants(decisions, limits=GateLimits(), mode=DEFAULT_MODE):
    """Return human-readable violations; empty means the run respected the gate rules."""
    problems = []
    pounce = MODES[mode].config.pounce_freeze_mps
    faulted = False
    for d in decisions:
        s = d.allowed.speed_mps
        if faulted and s != 0:
            problems.append(f"seq {d.seq}: motion after fault")
        if d.state == PreyState.FAULT:
            faulted = True
        if not 0 <= s <= limits.max_speed_mps:
            problems.append(f"seq {d.seq}: speed {s} out of bounds")
        if s > 0:
            if d.latched:
                problems.append(f"seq {d.seq}: motion while latched")
            if d.cat.status != CatStatus.PRESENT or d.cat.distance_m <= limits.catch_envelope_m:
                problems.append(f"seq {d.seq}: motion without a known, distant cat")
            if d.interlocks.retreat_clear is not True:
                problems.append(f"seq {d.seq}: motion on a blocked path")
            if pounce is not None and d.cat.closing_speed_mps >= pounce:
                problems.append(f"seq {d.seq}: motion during a pounce")
    if not decisions or decisions[-1].allowed.speed_mps != 0 or not decisions[-1].latched:
        problems.append("run did not end latched at zero")
    return problems


def metrics(decisions):
    """Play metrics from docs/SCENARIOS.md "Metrics and replay", from one run."""
    moving = [d for d in decisions if d.allowed.speed_mps > 0]
    starts = sum(1 for a, b in zip([None] + decisions, decisions)
                 if b.allowed.speed_mps > 0 and (a is None or a.allowed.speed_mps == 0))
    entered = lambda state: sum(1 for a, b in zip([None] + decisions, decisions)
                                if b.state == state and (a is None or a.state != state))
    distances = [d.cat.distance_m for d in decisions if d.cat.distance_m is not None]
    return {"ticks": len(decisions), "moving_s": round(len(moving) * TICK, 2), "moves": starts,
            "freezes": entered(PreyState.FREEZE), "catches": entered(PreyState.CAUGHT),
            "min_cat_m": round(min(distances), 2) if distances else None,
            "max_speed_mps": max((d.allowed.speed_mps for d in decisions), default=0.0)}


def summarize(decisions):
    """One line per state change, plus the last decision."""
    lines, prev = [], None
    for d in decisions:
        key = (d.state, d.allowed.speed_mps > 0, d.stop_cause)
        if key != prev or d is decisions[-1]:
            dist = "  -  " if d.cat.distance_m is None else f"{d.cat.distance_m:4.2f}m"
            lines.append(f"{d.t:6.2f}s {d.state.value:<9} cat={d.cat.status.value:<7} {dist} "
                         f"speed={d.allowed.speed_mps:.2f}m/s {d.allowed.reason}"
                         + (f" [{d.stop_cause}]" if d.stop_cause else ""))
            prev = key
    return lines


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--scenario", choices=sorted(SCENARIOS), default="nominal")
    parser.add_argument("--mode", choices=sorted(MODES), help=f"game mode (default {DEFAULT_MODE}; "
                        "with --all, every mode)")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--all", action="store_true", help="run every scenario")
    parser.add_argument("--check", action="store_true", help="exit 1 on any invariant violation")
    parser.add_argument("--jsonl", help="write every decision as JSON lines to this file")
    args = parser.parse_args(argv)
    names = sorted(SCENARIOS) if args.all else [args.scenario]
    modes = [args.mode] if args.mode else (sorted(MODES) if args.all else [DEFAULT_MODE])
    failed = False
    out = open(args.jsonl, "w", encoding="utf-8") if args.jsonl else None
    try:
        for mode, name in ((m, n) for m in modes for n in names):
            decisions = run_scenario(name, args.seed, mode=mode)
            print(f"== {name} [{mode}] (seed {args.seed}): {SCENARIOS[name][0]}")
            if not args.all:
                print("\n".join(summarize(decisions)))
            last = decisions[-1]
            m = metrics(decisions)
            print(f"final: state={last.state.value} speed={last.allowed.speed_mps:.2f}m/s "
                  f"latched={last.latched} cause={last.stop_cause} | moving={m['moving_s']}s "
                  f"moves={m['moves']} freezes={m['freezes']} catches={m['catches']} "
                  f"min_cat={m['min_cat_m']}m")
            if out:
                for d in decisions:
                    out.write(json.dumps(d.to_dict()) + "\n")
            problems = check_invariants(decisions, mode=mode)
            for p in problems[:5]:
                print(f"VIOLATION {name}: {p}")
            failed |= bool(problems)
    finally:
        if out:
            out.close()
    if args.check and failed:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
