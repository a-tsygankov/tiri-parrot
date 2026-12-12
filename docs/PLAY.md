# Prey play logic (simulation only)

`tiri_parrot/play.py` turns cat observations into retreat intents for scenarios S02 (nervous creature), S03 (runaway mouse) and S04 (catchable prey). It runs only in simulation. Nothing here reaches a driver, and no limit has been measured on the robot or approved for use with the cat.

```
CatPerception ──► PreyBehavior ──proposal──► PlayGate ──allowed──► (future driver)
 (perception.py)   seeded state machine      wraps core.SafetyArbiter
```

- **PreyBehavior** decides what a small prey animal does next. It has no access to a driver and no say over safety.
- **PlayGate** is the final gate. It runs the shared `core.SafetyArbiter` (clock, session timeout, owner deadman, connection, battery, observation freshness). It then applies the play checks: unknown cat, catch envelope, speed cap, burst length, and motion only with a known cat and a verified clear retreat path. The first stop latches zero. The gate also latches on behavior bugs, such as an out-of-range speed or motion with no cat. It does not clamp them.
- **PlaySession** is the only object a UI or control loop uses. `decision.allowed` is the only intent that may ever reach a driver.

Speed means retreat speed along a verified clear path. It never means robot-forward. The unit is m/s in simulation only, because m/s has not yet been calibrated against the robot's PCMD percent. The bench driver's ±10 % cap still applies separately.

## States

| State | Motion | Entered when |
|---|---|---|
| `idle` | none | not armed (or arm refused) |
| `invite` | occasional 0.25 s wiggle away at 0.05 m/s, every 4–8 s | cat present, ≥ 2.5 m, not approaching, path clear |
| `observe` | none | cat present in the middle band, or confidently absent |
| `retreat` | one burst, 0.25–0.8 s at 0.09–0.15 m/s | cat approaching (≥ 0.05 m/s) within 2.0 m, path clear |
| `pause` | none, 2–8 s | after every burst (pauses are not cut short) |
| `freeze` | none | cat ≤ 1.2 m (held until > 1.5 m), path blocked, or cat unknown |
| `caught` | none, latched | cat ≤ 0.8 m (catch envelope); owner rearm needed |
| `cooldown` | none, 3 s | cat absent for 20 s, or 4 s before the session limit |
| `ended` | none, latched | cooldown finished or owner ended |
| `fault` | none, latched | any safety stop; needs a NEW session |

Burst length, pause length, speed and invite timing come from `random.Random(seed)`. The same seed with the same observations gives identical decisions, which the tests check. All numbers are illustrative defaults in `PlayConfig` (behavior) and `GateLimits` (safety). `PlayConfig.validate` rejects tuning that would plan beyond the gate: speed above the cap, a burst longer than the gate allows, or a freeze band inside the catch envelope. `HARD_MAX_SPEED_MPS = 0.15` cannot be raised by configuration.

## Stop causes (`stop_cause`)

`timeout`, `interlock` (owner, connection, battery, or a non-boolean path flag), `stale-observation` (older than 0.25 s), `invalid-clock`, `clock-regression`, `unknown-cat`, `catch-envelope`, `blocked-path`, `motion-without-cat`, `intent-out-of-bounds`, `burst-too-long`, `emergency-stop`, `owner-ended`, `session-ended`. `catch-envelope` maps to state `caught`. `owner-ended`, `session-ended` and `timeout` map to `ended`. Everything else maps to `fault`.

## Owner actions

- `arm(now, interlocks) -> None | reason`: preflight. Refused (`interlock`, `unknown-cat`, `stale-observation`, `cat-too-close`, `already-armed`) leaves the session idle.
- `tick(now, interlocks) -> Decision`: one control step. The caller supplies monotonic seconds.
- `emergency_stop()`: latches immediately, even before arming.
- `rearm_after_catch(now, interlocks) -> bool`: only from `caught`. It needs the owner holding, the link and battery OK, and a fresh observation with the cat absent or at least 1.5 m away. It is refused inside the wind-down window and does not reset the session clock. Nothing rearms on its own.
- `end()`: owner ends the session.

## Perception input contract (`tiri_parrot/perception.py`)

A source implements `CatPerception.latest(now) -> CatObservation | None`. The call must not block. It returns an old observation with its original timestamp and never refreshes it.

| Field | Meaning |
|---|---|
| `observed_at` | monotonic seconds when the frame was **captured** (detector latency counts against freshness) |
| `detected` | `True` cat seen, `False` confident no cat in view, `None` cannot tell |
| `distance_m` | floor distance cat to robot's nearest point; required when detected |
| `closing_speed_mps` | positive when the cat approaches; optional (treated as 0) |
| `bearing_deg` | relative to the retreat axis, 0 = cat behind the retreat path, ±180 = cat blocking it; advisory for now |
| `confidence` | 0–1; below `GateLimits.min_confidence` (0.6) the cat is unknown |
| `source` | sensor name, e.g. `sim`, `front-camera`, `room-camera` |

`to_dict()` / `from_dict()` give the JSON form with `"schema": 1`. `detected=False` counts as "no cat" only from a source that sees the whole play area (`WIDE_VIEW_SOURCES`: `sim`, `room-camera`). The robot's front camera sees a narrow forward cone, so a front-camera "no cat" counts as unknown and stops play. Monocular distance from the front camera is expected to be off by 30–50 % until calibrated. The catch envelope must include that error before any real use.

## Decision JSON (for the control app)

`Decision.to_dict()` (one per tick, schema 1):

```json
{"schema": 1, "session_id": "nominal-1", "seq": 344, "t": 17.15, "state": "retreat",
 "proposed": {"speed_mps": 0.136, "reason": "burst"},
 "allowed":  {"speed_mps": 0.136, "reason": "burst"},
 "latched": false, "stop_cause": null,
 "cat": {"status": "present", "distance_m": 2.0, "closing_speed_mps": 0.25, "age_s": 0.1},
 "interlocks": {"connected": true, "owner_held": true, "battery_ok": true, "retreat_clear": true}}
```

Interlock values that are not booleans are reported as `null`.

## Scenarios

`python -m tiri_parrot.play_sim [--scenario NAME] [--seed N] [--all] [--check] [--jsonl FILE]` runs the real `PlaySession` in a 1-D room. A scripted cat drives it, frames arrive 0.1 s late, and a wall makes the retreat path blocked within 0.4 m. The robot moves only by `allowed`. Scenarios cover the SCENARIOS.md acceptance list: nominal, stale camera, occlusion, low confidence, lost connection, owner release, battery, near cat, blocked path, session expiration, emergency stop and disengagement. `--check` verifies the following and exits 1 otherwise: no motion while latched, after a fault, without a known cat beyond the envelope, or on a blocked path; speed within the cap; and every run ends latched at zero. CI runs `--all --check`.

## Not covered yet

The scripted cat does not model a real cat. Bearing is not used for path choice, there is no turning, and the room is 1-D. Real distances, stop latency, braking distance and camera delay are unmeasured, and the m/s to PCMD mapping is uncalibrated. None of this is safety certification. Cat-facing use still needs the hardware gates in ARCHITECTURE.md and the owner's explicit approval.
