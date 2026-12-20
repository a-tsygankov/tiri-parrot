"""Named prey game modes: behavior presets inside the same safety envelope.

Each mode is only a ``PlayConfig``. The gate (``GateLimits``) is shared and
cannot be loosened by a mode, and every preset is validated against it at
import time. Modes map to the scenario backlog in docs/SCENARIOS.md:

- ``mouse``: S03 runaway mouse + S04 catchable prey (the original defaults).
- ``nervous``: S02 nervous creature. Freezes early, small slow moves, long
  pauses, freezes when the cat pounces.
- ``skitter``: S06 ambush-style stop-and-go. Each retreat is 2 to 4 short steps
  with still gaps, which reads as a scurrying insect or lizard.
- ``sleepy``: quiet observation. Rare invites, slow short retreats, long
  pauses; a session where little happens still counts as success.

All numbers are simulation defaults, not measured or approved for the cat.
"""
from dataclasses import dataclass

from .play import GateLimits, PlayConfig


@dataclass(frozen=True)
class GameMode:
    name: str
    scenario_ids: tuple[str, ...]  # docs/SCENARIOS.md backlog ids
    summary: str
    config: PlayConfig


MODES = {m.name: m for m in (
    GameMode("mouse", ("S03", "S04"), "Short darting retreats with unpredictable pauses",
             PlayConfig()),
    GameMode("nervous", ("S02",), "Freezes early, tiny slow moves, long pauses, freezes on a pounce",
             PlayConfig(retreat_speed_mps=(0.06, 0.10), invite_speed_mps=0.04,
                        freeze_distance_m=1.5, freeze_release_m=1.9, retreat_trigger_m=2.2,
                        invite_distance_m=2.6, burst_s=(0.25, 0.5), pause_s=(4.0, 10.0),
                        invite_period_s=(6.0, 12.0), pounce_freeze_mps=0.5)),
    GameMode("skitter", ("S06",), "Stop-and-go: each retreat is 2-4 short steps with still gaps",
             PlayConfig(retreat_speed_mps=(0.08, 0.12), burst_s=(0.2, 0.35),
                        pause_s=(3.0, 7.0), skitter_steps=(2, 4), skitter_gap_s=(0.3, 0.8),
                        pounce_freeze_mps=0.6)),
    GameMode("sleepy", ("S09",), "Quiet observation: rare invites, slow short retreats, long pauses",
             PlayConfig(retreat_speed_mps=(0.06, 0.09), invite_speed_mps=0.04,
                        retreat_trigger_m=1.6, invite_distance_m=2.2, burst_s=(0.25, 0.4),
                        pause_s=(5.0, 8.0), invite_period_s=(12.0, 20.0))),
)}
DEFAULT_MODE = "mouse"


def mode_config(name: str, limits: GateLimits = GateLimits()) -> PlayConfig:
    """The validated PlayConfig for a mode name. Unknown names raise KeyError."""
    config = MODES[name].config
    config.validate(limits)
    return config


for _mode in MODES.values():  # fail at import, not mid-session
    _mode.config.validate(GateLimits())
