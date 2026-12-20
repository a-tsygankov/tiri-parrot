# Control app (M3): spec and API contract

Status: simulation only, wired to the prey play logic (play.py) and the video hub. Schema version 1. Updated 2026-12-12 UTC.

The control app is the owner's local console for a supervised session. It shows what the robot and the safety arbiter are doing and gives the owner one obvious way to stop everything. It is not a remote control: there are no drive, jump, posture or raw-command controls, and there never will be in pet mode.

This version talks only to `tiri_parrot.control_server`. Each session is a `play.PlaySession` (seeded prey behavior behind `play.PlayGate`, which wraps `core.SafetyArbiter`), fed by a simulated world through the `perception.CatPerception` contract (source `sim`). The server has no code path to a real robot. A later bridge on the Home Assistant box (which joins the robot's Wi-Fi) will implement the same contract against `bench.py`; nothing in the UI should need to change.

## Run it

```sh
cd ui && npm ci && npm run build && cd ..
python -m tiri_parrot.control_server            # http://127.0.0.1:8765/
```

The server prints a URL with a one-time token in the fragment (`/#token=...`). Open that URL; the UI keeps the token in session storage and strips it from the address bar. Without the token the page is read-only, but its stop button still works.

Bench mode with the real robot on a stand: [BENCH-ROBOT.md](BENCH-ROBOT.md); in bench mode `robot.bench` in the status carries the robot's own reports (command and motor percent, posture, alert), shown on the Robot card. Deployed UI release: `GET /version.json` (`no-store`). Health check: `GET /api/v1/health` returns `{"ok": true, "schema": 1, "source": "simulator"}`. Deployment on the Home Assistant box: [DEPLOY-HA.md](DEPLOY-HA.md).

Options (each also settable as `TIRI_<NAME>` in the environment): `--log-dir` (keep each session's events as `<id>.jsonl`, newest 200 sessions; the systemd unit and the container turn it on), `--sound browser|aplay|none`, `--token-file` (persistent token, created 0600), `--ui-dir`, `--port`, `--host` (default 127.0.0.1; any other value prints a warning because the app has no TLS), `--seed` (session N uses seed + N), `--token` (fixed token for tests), `--battery` (starting simulated percent), `--access-team` / `--access-aud` (require a valid Cloudflare Access token, checked by `tiri_parrot.cf_access`, on every request except `/api/v1/health`; 403 otherwise), `--access-emails` (optional extra allowlist), `--public-url` (the address printed with the token), `--video demo` (loop a synthetic clip through `video_hub.VideoHub` into the video panel; display only, it never feeds the behavior).

## Screen

One page, phone and laptop widths, dark theme, large touch targets.

1. **STOP** — full-width red button, always visible (sticky at the top on wide screens, pinned to the bottom edge on phones where the thumb reaches it, above the home indicator), never disabled, works without the token and without the WebSocket (it falls back to REST). Keyboard: Space or Escape. A stop latches; only a new session clears it.
2. **Connection strip** — WebSocket state (live / reconnecting / offline), data age in ms, server mode badge `SIMULATION`. Status older than 1 s turns the whole page amber and the strip reads "status stale".
3. **Safety card** — `SAFE (latched)` / `ARMED` / `IDLE`, the stop reason in plain words, and each interlock as a pill: owner hold, link, battery, observation freshness, path clear, cat distance.
4. **Hold-to-play button** — the owner deadman. Pointer or touch held = held; release, pointer cancel, window blur, tab hide, `pagehide` (app closed or switched away) and `freeze` = release. Releasing during a session latches a stop (`interlock`).
5. **Session controls** — Arm session, Rearm after catch (only in `caught`), End session. There is one game: play.py covers nervous creature, runaway mouse and catchable prey in one state machine. Arm is only enabled when no session is running.
6. **Robot card** — battery % with bar (red below 30 %), commanded and measured speed, link state.
7. **Behavior card** — behavior state (big label), intent reason, cat distance and observation age, session elapsed / limit.
8. **Video panel** — MJPEG from the video hub with detection boxes drawn on top and the source named in the header ("synthetic demo clip, display only"). "No video source yet" when the server has none.
9. **Event log** — last 50 events, newest first.
10. **Simulator faults** (simulation only, collapsed) — toggles to inject link loss, stale camera, cat near (0.5 m, inside the catch envelope), cat hidden (detector cannot tell), blocked path, low battery. They exist to see the safety logic react.

## Phones and the installed app (PWA)

- Below 720 px the page is one column in play order: safety, session (with the hold button, 120 px tall), video, behavior, robot, sound, events, faults. No horizontal scrolling at 360 px. Text inputs use 16 px so iOS does not zoom; buttons use `touch-action: manipulation`; the page has `overscroll-behavior: none` so pull-to-refresh cannot fire under a held thumb.
- `ui/manifest.webmanifest` (standalone, start URL `/`, 192/512 and maskable icons from `ui/tools/make_icons.py`). The manifest never carries the token.
- `ui/sw/sw.ts` → `/sw.js` (served from the root with `Service-Worker-Allowed: /`). It caches the static shell only, precached per release at install, network first with a 3 s fallback to that release. New releases wait and are offered with a Reload notice that is held back while the robot may move; see [RELEASES.md](RELEASES.md). Nothing under `/api/` passes through it: status, events, STOP, arming, the WebSocket, video and sounds always hit the server. Launched offline, the shell shows "offline", a red banner, and every control is disabled. Registered only in a secure context.
- Token in an installed app: the app starts at `/` without the fragment, so the Session card shows an Unlock box that accepts the printed link or the bare token. "Remember on this device" (on by default when installed) keeps it in local storage; otherwise it stays in session storage. A token the server rejects is forgotten.
- Screen wake lock while the session is armed, in preflight or waiting for a rearm; released otherwise. Browsers drop it when the page is hidden, and it is requested again on return. Short vibration on hold and release where supported.
- Installing needs HTTPS. Recommended: Cloudflare Tunnel with Cloudflare Access in front (real certificate, works away from home, only the owner's email can sign in; [DEPLOY-HA.md](DEPLOY-HA.md#remote-access-with-cloudflare-tunnel-and-access-recommended-for-the-phone-app)). LAN-only alternative: `deploy/Caddyfile` with a local CA on port 8443 ([DEPLOY-HA.md](DEPLOY-HA.md#lan-only-https-with-caddy)). `http://` keeps working for a browser tab. The manifest link uses `crossorigin="use-credentials"` so it loads behind Access.

## Safety rules the server enforces

- Stop needs no token and always succeeds. It can only make things safer.
- Arming needs the token. A new session starts in `preflight` and waits up to 10 s for the deadman and for play preflight (`PlaySession.arm`: interlocks true, a fresh known cat observation, cat not too close). A refusal is shown in `session.arm_refusal` and retried every tick while the deadman is held. At the deadline the session latches with `deadman-not-engaged` or the last refusal reason.
- After a catch, Rearm records a request that waits up to 10 s (`behavior.rearm_pending_s`) for the deadman to be held and the cat to be at least 1.5 m away, then calls `PlaySession.rearm_after_catch`. Letting go while caught keeps the catch; it does not become a fault. STOP during a catch turns it into a fault that needs a new session.
- The deadman is a WebSocket heartbeat: `{"type":"deadman","held":true}` at least every 100 ms from an authenticated socket. `owner_held` is true only while the latest heartbeat is under 300 ms old. A release message, a missed heartbeat, or the socket closing all count as release, and release latches `interlock`.
- Every tick (50 ms, monotonic clock) passes through `core.SafetyArbiter`; the first fault latches zero until a new session. There is no auto-restart.
- The server never accepts velocity, turn or raw commands from the client.

## REST

Base path `/api/v1`. JSON in and out. Commands carry `Authorization: Bearer <token>`. Errors are `{"error": "<code>", "detail": "<text>"}` with 400/401/404/409.

| Method | Path | Auth | Body | Result |
|---|---|---|---|---|
| GET | `/status` | no | | `Status` |
| GET | `/version` | no | | `{"server": {"version", "build"}, "api_schema", "observation_schema", "ui": {"ui", "build"} \| null}` ([RELEASES.md](RELEASES.md)) |
| GET | `/events?limit=N` | no | | `{"events": [Event]}` newest last, N ≤ 200 |
| GET | `/sessions` | no | | `{"enabled": bool, "sessions": [{"id", "started_at", "ended_at", "end_reason", "stops", "events", "seed", "source"}]}` newest first, ≤ 50; `enabled` is false without `--log-dir` |
| GET | `/sessions/<id>.jsonl` | no | | that session's events, one JSON object per line (download); 404 for unknown ids |
| POST | `/stop` | no | `{"source"?: string}` | `Status` (latched) |
| GET | `/modes` | no | | `{"default": "mouse", "modes": [{"name", "summary", "scenario_ids", "default"}]}` from `play_modes.MODES` |
| POST | `/session` | yes | `{"mode"?: string}` (a `/modes` name; omitted or `"prey"` = the default) | `Status`; 409 `session-active` if one is running |
| POST | `/session/end` | yes | | `Status` |
| POST | `/session/rearm` | yes | | `Status` with `behavior.rearm_pending_s` set; 409 `not-caught` unless the session is in `caught` |
| POST | `/sound` | yes | `{"muted": bool}` | `Status` (owner mute; muted at every server start) |
| GET | `/sounds/<clip>.wav` | no | | allowlisted clip from `sounds.make_library(1)`; 404 otherwise |
| POST | `/sim/fault` | yes | `{"kind": FaultKind, "active": bool}` | `Status`; 404 when not simulating |
| GET | `/video` | no | | `VideoInfo` |
| GET | `/video.mjpeg` | no | | `multipart/x-mixed-replace; boundary=tiriframe` JPEG stream; 404 when there is no source |

`FaultKind` = `link-loss` \| `stale-camera` \| `cat-near` \| `cat-hidden` \| `blocked-path` \| `low-battery`.

## WebSocket `/api/v1/ws`

Text frames, one JSON object each, always with a `type`.

Server to client:
- `{"type":"status", "status": Status}` — on connect, then every 100 ms.
- `{"type":"event", "event": Event}` — as they happen.
- `{"type":"hello-ack", "authenticated": bool}`
- `{"type":"detection", ...}` — the video hub's latest detections, once per new frame (below).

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
    "mode": "mouse",                // game mode name (play_modes); null when no session
    "state": "retreat",             // see BehaviorState
    "intent_reason": "retreat-burst",
    "proposed": {"speed_mps": 0.15, "reason": "retreat-burst"},  // what behavior wanted
    "allowed": {"speed_mps": 0.15, "reason": "retreat-burst"},   // what the safety gate let through
    "can_rearm": false,             // true in caught (not after a STOP)
    "rearm_pending_s": null         // seconds left on a rearm request
  },
  "perception": {
    "cat_status": "present",        // "present" | "absent" | "unknown" (play.py classification)
    "cat_distance_m": 1.8,          // null when unknown
    "closing_speed_mps": 0.1,       // positive = approaching; null when unknown
    "observation_age_s": 0.05,      // null when no observation
    "retreat_clear": true,
    "source": "sim"                 // perception source feeding the behavior
  },
  "session": {
    "id": "s-20261212-0452-1a2b",   // null when none
    "seed": 0,                      // behavior seed; same seed + same observations = same decisions
    "elapsed_s": 12.3,
    "limit_s": 120.0,
    "preflight_deadline_s": null,   // seconds left to engage the deadman
    "arm_refusal": null             // play preflight refusal while in preflight
  },
  "video": {"available": true, "url": "/api/v1/video.mjpeg", "format": "mjpeg", "source": "synthetic-demo"},
  "sound": {"muted": true, "backend": "browser",  // "browser" | "aplay" | "none"
            "last_cue": {"action": "play", "clip": "rustle-1", "state": "retreat", "reason": "entered"}},
  "faults": ["cat-near"]            // simulation only, active injected faults
}
```

`BehaviorState` is the contract with the prey behavior work (`tiri_parrot/play.py`, docs/PLAY.md, SCENARIOS.md session flow): `idle`, `invite`, `observe`, `retreat`, `pause`, `freeze`, `caught`, `cooldown`, `ended`, `fault`. The server adds `preflight` while it waits for the deadman. The UI shows any unknown string verbatim, so the behavior engine can add states without a UI change.

Stop reasons shown with plain words in the UI: `emergency-stop` (owner pressed STOP), `interlock` (deadman released, link lost or low battery), `stale-observation`, `unknown-cat`, `catch-envelope`, `blocked-path`, `motion-without-cat`, `intent-out-of-bounds`, `burst-too-long`, `timeout`, `clock-regression`, `invalid-clock`, `deadman-not-engaged`, `owner-ended`, `session-ended`, plus the preflight refusals `cat-too-close` and `already-armed`. Unknown reasons are shown verbatim.

## Event

```json
{"schema": 1, "seq": 42, "t": 1765515138.2, "mono": 1234.56, "session": "s-...", "kind": "stop", "detail": {"reason": "operator-stop", "source": "ui"}}
```

Kinds: `sound` (`{"action": "play", "clip", "gain", "url"}` or `{"action": "stop"}`), `sound-setting`, `server-start`, `session-start`, `arm-refused`, `deadman-engaged`, `state-change`, `stop`, `rearm-requested`, `rearm`, `rearm-expired`, `session-end`, `fault`. This matches the JSONL event shape in ARCHITECTURE.md (schema version, session ID, UTC plus monotonic). Persisting it to disk is a later step.

## Integration points for parallel work

**Behavior engine (prey play logic).** Wired. `control_server.Controller` owns one `PlaySession` per session and calls `tick(now, Interlocks)` every 50 ms; `decision.allowed` is the only speed it reports as commanded. The Status `behavior`, `safety.reason` and `perception.cat_status` blocks come from the Decision. `/stop`, `/session`, `/session/rearm` and `/session/end` map to `emergency_stop`, `arm`, `rearm_after_catch` and `end`.

**Perception.** The simulated world implements `perception.CatPerception` with source `sim` (whole-room view). A real source will be a room camera (`room-camera`) or `vision.VideoPerception` on the robot's front camera (`front-camera`). A front-camera "no cat" counts as unknown and stops play, per PLAY.md.

**Video.** `GET /api/v1/video` returns `{"available", "url", "format", "source"}`. `/api/v1/video.mjpeg` serves `VideoHub.mjpeg_chunks()`. Detections are `VideoHub.latest_detection_message()` relayed on the WebSocket: `{"type":"detection","t":..., "frame_t":..., "objects":[{"label":"cat","confidence":0.9,"bbox":[x,y,w,h], "distance_m": number|null}]}` with bbox in 0..1 image fractions. With `--video demo` the clip is synthetic and display only; the behavior keeps using the simulated world. Feeding `VideoPerception` into the session is a later step that needs real footage and calibration first.

**Sound.** Each session has a `sound_cues.SoundDirector` (seeded with the session seed) fed every Decision after the gate, so sound follows the prey state and can never change motion (a test compares motion with sound on and off). It is muted at every server start; the owner unmutes from the Sound card. STOP and End stop playback at once without changing the mute choice; a backend error mutes and shows the reason. `--sound browser` (default) plays nothing on the server: cues become `sound` events and a browser tab that ticked "Play on this device" plays the allowlisted WAV at the cue gain (the UI accepts only `/api/v1/sounds/<kind>-<n>.wav` URLs). `--sound aplay` plays on the server's speaker (the HA box), `--sound none` only records cues. The robot's own speaker is never used (AUDIO.md, SOUND-PLAN.md).

**HA bridge.** The bridge serves this same contract from the Home Assistant box. The UI uses relative URLs, so it can be served by either host. Home Assistant itself gets telemetry and request-to-play only, never start or motion (ARCHITECTURE.md layer 6).

## Out of scope for this version

TLS and real user accounts, persistence of events, config versioning, the real robot, any motion control from the UI, video decoding.
