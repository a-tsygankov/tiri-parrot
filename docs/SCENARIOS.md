# Gameplay and product scenarios
## Purpose
Tiri-Parrot imitates prey, never pursues Tiri. The cat can choose to approach, leave, or catch a stationary guarded lure. Favor short supervised sessions, quiet starts, clear escape paths and varied movement rather than continuous motion. A successful session can be quiet observation; do not optimize solely for chasing. Feline environmental needs guidelines support predatory play and opportunities to catch toys: https://pmc.ncbi.nlm.nih.gov/articles/PMC11383066/ (2013). These guidelines do not validate this robot's safety.
## Scenario backlog
| ID | Scenario | Trigger | Behavior and exit | Dependencies | Priority |
|---|---|---|---|---|---|
| S01 | Manual play | Human holds deadman | Bounded velocity; release immediately stops | Driver, watchdog, guards | P0 |
| S02 | Nervous creature | Human arms session | Pause, tiny movement away, freeze; end on disengagement | Clear-zone observation | P0 |
| S03 | Runaway mouse | Cat approaches from safe distance | Short retreat along verified clear path, unpredictable pauses, stationary catch | Cat and robot localization, guards | P0 |
| S04 | Catchable prey | Cat approaches stop envelope | Stop before contact; hold still until clear plus manual rearm initially | Protected wheels, stationary soft lure, spring disabled | P0 |
| S05 | Hide and seek | Human selects hiding points | Move between mapped zones; wait and emerge only if clear | Calibrated external camera, route planning | P1 |
| S06 | Ambush | Human selects route | Slow stop-and-go passage away from cat, freeze before contact | Map and localization | P1 |
| S07 | Exploration | Human selects safe stations | Short moves between stations, optional human-delivered treat at end | Map, human | P2 |
| S08 | Meow request | siri-tiri event | Notify owner; start only after explicit supervised approval | MQTT, debounce/cooldown | P2 |
| S09 | Personality and novelty | Owner chooses a profile | Change pauses and route choices within fixed safety envelope | Event history | P2 |
Simulation status (2026-12-20): S02, S03, S04, S06 (as stop-and-go retreats in a 1-D room, no route or map) and S09 (as owner-selectable modes `mouse`, `nervous`, `skitter`, `sleepy`) run in `play_sim`; see [PLAY.md](PLAY.md). None is bench- or cat-tested.
## Session flow
Idle -> preflight -> armed by present owner -> invite -> observe -> retreat or pause -> freeze for catch -> cooldown -> end. Fault, stale input, lost connection, timeout, proximity, uncertain path, distress or human stop overrides every game. A fault requires manual rearm; no auto-restart. No motion when cat location or clearance is unknown. Cat-facing activity waits for mechanical and electrical safety validation, even in manual mode.
## Candidate play parameters (simulation only; not certified)
- Session: 2–5 minutes initially; short bursts 0.25–0.8 s, pauses 2–8 s. Begin below 0.15–0.25 m/s after measuring actual speed and stopping distance on the floor. No direct mapping from SDK percentages to m/s without calibration.
- Close-contact stop envelope must include measured worst-case braking distance, vision delay, localization error, wheel exposure and plausible fast cat approach. Start conservatively; values in demo are illustrative.
- A stationary catch is a deliberate reward, not a collision. Use no strings/loose parts near wheels; removable soft lure securely mounted away from moving parts. No movement while cat is touching or very close.
- Quiet by default. Stop on avoidance, sustained hiding, flattened ears, tail lashing or owner concern; never infer emotional state confidently from one cue.
## Sensing tiers
T0 simulator; T1 supervised manual with direct line of sight and deadman, no cat; T2 fixed room camera + calibrated floor coordinates + robot tag + cat detection; T3 independent proximity sensors and protective hardware. Robot's forward-facing camera is useful for debugging and engagement but cannot cover behind/side or paws. Camera occlusion means stop, not blind exploration. Pet use requires independent review of safety gates.
## Metrics and replay
Record session ID, config/version, seed, monotonic timestamp, observation freshness, confidence, relative pose, clear-path status, intended/allowed action, stop cause, mode, and owner annotation. Track voluntary approach, stalking, chase duration, stationary catch, disengagement, avoidances, stop latency and near misses. Do not equate movement with enjoyment. No reward for chasing a retreating cat. Optimize preference only inside immutable safety caps; no live RL exploration.
## Acceptance
Each game must have scripted nominal, stale camera, lost connection, owner release, near cat, obstacle, blocked path, session expiration and emergency stop cases. Same seed + same recorded observations yields identical decisions. Report simulator vs bench vs real supervised evidence separately.
