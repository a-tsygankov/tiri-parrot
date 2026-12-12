# Control app (M3): spec and API contract

Status: first version, simulation only. Schema version 1. Updated 2026-12-12 UTC.

The control app is the owner's local console for a supervised session. It shows what the robot and the safety arbiter are doing and gives the owner one obvious way to stop everything. It is not a remote control: there are no drive, jump, posture or raw-command controls, and there never will be in pet mode.

This version talks only to `tiri_parrot.control_server`, which drives the in-process simulator (`core.Simulator` plus a simulated world). The server has no code path to a real robot. A later bridge on the Home Assistant box (which joins the robot's Wi-Fi) will implement the same contract against `bench.py`; nothing in the UI should need to change.

## Run it

```sh
cd ui && npm ci && npm run build && cd ..
python -m tiri_parrot.control_server            # http://127.0.0.1:8765/
```

The server prints a URL with a one-time token in the fragment (`/#token=...`). Open that URL; the UI keeps the token in session storage and strips it from the address bar. Without the token the page is read-only, but its stop button still works.

Options: `--port`, `--host` (default 127.0.0.1; any other value prints a warning because the app has no TLS), `--seed`, `--token` (fixed token for tests), `--battery` (starting simulated percent).

## Screen

One page, phone and laptop widths, dark theme, large touch targets.

1. **STOP** — full-width red button, always visible (sticky on small screens), never disabled, works without the token and without the WebSocket (it falls back to REST). Keyboard: Space or Escape. A stop latches; only a new session clears it.
2. **Connection strip** — WebSocket state (live / reconnecting / offline), data age in ms, server mode badge `SIMULATION`. Status older than 1 s turns the whole page amber and the strip reads "status stale".
3. **Safety card** — `SAFE (latched)` / `ARMED` / `IDLE`, the stop reason in plain words, and each interlock as a pill: owner hold, link, battery, observation freshness, path clear, cat distance.
4. **Hold-to-play button** — the owner deadman. Pointer or touch held = held; release, pointer leaving, window blur or tab hide = release. Releasing during a session latches a stop (`interlock`).
5. **Session controls** — mode select (Nervous creature, Runaway mouse), Arm session, Rearm after catch (only in `caught`), End session. Arm is only enabled when no session is running.
6. **Robot card** — battery % with bar (red below 30 %), commanded and measured speed, link state.
7. **Behavior card** — behavior state (big label), intent reason, cat distance and observation age, session elapsed / limit.
8. **Video panel** — placeholder until the video thread delivers a stream; shows "No video source" and, when available, overlays detections.
9. **Event log** — last 50 events, newest first.
10. **Simulator faults** (simulation only, collapsed) — toggles to inject link loss, stale camera, cat near, blocked path, low battery. They exist to see the safety logic react.

## Safety rules the server enforces

- Stop needs no token and always succeeds. It can only make things safer.
- Arming needs the token. A new session starts in `preflight` and waits up to 10 s for the deadman. If it is not held in time, the session ends with `deadman-not-engaged`.
- The deadman is a WebSocket heartbeat: `{"type":"deadman","held":true}` at least every 100 ms from an authenticated socket. `owner_held` is true only while the latest heartbeat is under 300 ms old. A release message, a missed heartbeat, or the socket closing all count as release, and release latches `interlock`.
- Every tick (50 ms, monotonic clock) passes through `core.SafetyArbiter`; the first fault latches zero until a new session. There is no auto-restart.
- The server never accepts velocity, turn or raw commands from the client.

## REST

Base path `/api/v1`. JSON in and out. Commands carry `Authorization: Bearer <token>`. Errors are `{"error": "<code>", "detail": "<text>"}` with 400/401/404/409.

| Method | Path | Auth | Body | Result |
|---|---|---|---|---|
| GET | `/status` | no | | `Status` |
| GET | `/events?limit=N` | no | | `{"events": [Event]}` newest last, N ≤ 200 |
| POST | `/stop` | no | `{"source"?: string}` | `Status` (latched) |
| POST | `/session` | yes | `{"mode": "nervous" \| "runaway"}` | `Status`; 409 `session-active` if one is running |
| POST | `/session/end` | yes | | `Status` |
| POST | `/session/rearm` | yes | | `Status`; 409 `not-caught` unless the behavior is in `caught` with the cat clear and the deadman held |
| POST | `/sim/fault` | yes | `{"kind": FaultKind, "active": bool}` | `Status`; 404 when not simulating |
| GET | `/video` | no | | `VideoInfo` |

`FaultKind` = `link-loss` \| `stale-camera` \| `cat-near` \| `blocked-path` \| `low-battery`.

## WebSocket `/api/v1/ws`

Text frames, one JSON object each, always with a `type`.

Server to client:
- `{"type":"status", "status": Status}` — on connect, then every 100 ms.
- `{"type":"event", "event": Event}` — as they happen.
- `{"type":"hello-ack", "authenticated": bool}`
- `{"type":"detection", ...}` — reserved for the video pipeline (below).

Client to server:
- `{"type":"hello", "token": string}` — authenticates this socket for deadman messages.
- `{"type":"deadman", "held": bool}` — ignored from an unauthenticated socket.
- `{"type":"stop"}` — always accepted.

## Status (schema 1)

```jsonc
{
  "schema": 1,
  "server_time": 1765515138.2,      // UTC epoch seconds
  "monotonic": 1234.56,             // server monotonic seconds, for age only
  "source": "simulator",            // later: "bench" (robot on a stand) or "robot"
  "robot": {
    "connected": true,
    "battery_pct": 87.5,            // null when unknown
    "battery_ok": true,             // >= 30 %
    "commanded_speed_mps": 0.15,    // positive = retreat
    "measured_speed_mps": 0.11      // null when unknown
  },
  "safety": {
    "state": "armed",               // "idle" | "armed" | "latched"
    "latched": false,
    "reason": null,                 // first stop reason, see table
    "owner_held": true,
    "interlocks": {"owner": true, "link": true, "battery": true,
                   "fresh_observation": true, "path_clear": true}
  },
  "behavior": {
    "mode": "runaway",              // null when no session
    "state": "retreat",             // see BehaviorState
    "intent_reason": "retreat-burst",
    "proposed": {"speed_mps": 0.15, "reason": "retreat-burst"},  // what behavior wanted
    "allowed": {"speed_mps": 0.15, "reason": "retreat-burst"}    // what the safety gate let through
  },
  "perception": {
    "cat_distance_m": 1.8,          // null when unknown
    "observation_age_s": 0.05,      // null when no observation
    "retreat_clear": true
  },
  "session": {
    "id": "s-20261212-0452-1a2b",   // null when none
    "elapsed_s": 12.3,
    "limit_s": 120.0,
    "preflight_deadline_s": null    // seconds left to engage the deadman
  },
  "video": {"available": false, "url": null},
  "faults": ["cat-near"]            // simulation only, active injected faults
}
```

`BehaviorState` is the contract with the prey behavior work (`tiri_parrot/play.py`, docs/PLAY.md, SCENARIOS.md session flow): `idle`, `invite`, `observe`, `retreat`, `pause`, `freeze`, `caught`, `cooldown`, `ended`, `fault`. The server adds `preflight` while it waits for the deadman. The UI shows any unknown string verbatim, so the behavior engine can add states without a UI change. Until play.py lands, the server wraps `core.Simulator` and derives `observe`, `retreat`, `freeze` and `fault` from its intent reason.

Stop reasons shown with plain words in the UI: `emergency-stop` (owner pressed STOP), `interlock` (deadman released, link lost or low battery), `stale-observation`, `unknown-cat`, `freeze-for-catch`, `catch-envelope`, `blocked-path`, `intent-out-of-bounds`, `timeout`, `clock-regression`, `invalid-clock`, `deadman-not-engaged`, `session-ended`, `latched`. Unknown reasons are shown verbatim.

## Event

```json
{"schema": 1, "seq": 42, "t": 1765515138.2, "mono": 1234.56, "session": "s-...", "kind": "stop", "detail": {"reason": "operator-stop", "source": "ui"}}
```

Kinds: `server-start`, `session-start`, `deadman-engaged`, `state-change`, `stop`, `session-end`, `fault`. This matches the JSONL event shape in ARCHITECTURE.md (schema version, session ID, UTC plus monotonic). Persisting it to disk is a later step.

## Integration points for parallel work

**Behavior engine (prey play logic).** `tiri_parrot/play.py` (separate PR) produces a Decision per tick: `state`, `proposed`, `allowed`, `latched`, `stop_cause`, `cat`, `interlocks`; and accepts `arm`, `emergency_stop`, `rearm_after_catch`, `end`. The Status `behavior`, `safety.reason` and `perception` blocks map one-to-one from that Decision, and `/stop`, `/session`, `/session/rearm`, `/session/end` map to those commands. In PR 16, `arm(now, interlocks)` returns None or a refusal reason (`interlock`, `unknown-cat`, `stale-observation`, `cat-too-close`, `already-armed`) and the play session stays idle. The server will call it when the deadman is first engaged in `preflight` and show a refusal as `safety.reason` with the session still in preflight. Today the server wraps `core.Simulator` behind `control_server.Behavior`; swapping in play.py is a change to that adapter only, planned once both PRs merge. The safety arbiter stays the last gate.

**Video pipeline.** `GET /api/v1/video` returns `{"available": bool, "url": string|null, "format": "mjpeg"|null}`. When a source exists, the UI shows `url` in an `<img>` (MJPEG, same origin). Detections arrive on the WebSocket as `{"type":"detection","t":..., "frame_t":..., "objects":[{"label":"cat","confidence":0.9,"bbox":[x,y,w,h], "distance_m": number|null}]}` with bbox in 0..1 image fractions. The perception block in Status stays the only input to behavior, and an unknown or stale cat position still means stop.

**HA bridge.** The bridge serves this same contract from the Home Assistant box. The UI uses relative URLs, so it can be served by either host. Home Assistant itself gets telemetry and request-to-play only, never start or motion (ARCHITECTURE.md layer 6).

## Out of scope for this version

TLS and real user accounts, persistence of events, config versioning, the real robot, any motion control from the UI, video decoding.
