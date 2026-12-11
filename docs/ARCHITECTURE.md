# Architecture and hardware plan
## Target
Original Parrot Jumping Sumo, black/red, visual ID only; confirm product label, firmware, battery and network before claiming exact SKU. Stock firmware first. The previous discussion estimated a 640x480 camera and 7 km/h maximum; verify model-specific specs and real speed. Do not flash firmware or open a loaded spring.
## Layers
1. Driver: discovery, read-only identity/telemetry, camera, motor API, explicit stop; no jump/animation API. Isolated Wi-Fi, Ubuntu host on Ethernet or second adapter. Inspect routes; never bridge legacy robot AP into LAN. Typical 192.168.2.1 and TCP 44444 are hypotheses until checked.
2. Perception: room camera preferred, AprilTag/ArUco robot pose, cat detector and floor calibration, confidence and monotonic freshness. Front camera as secondary. Define observation contract; replay recorded/synthetic data. Unknown = stop.
3. Behavior: deterministic bounded intents, state machine, seeded choices, no direct driver access. Simulation first. 
4. Safety arbiter: separate from gameplay, cap linear/angular speed, check fresh observation, owner deadman, connection, battery, approved retreat path, proximity and deadline; latch faults and stop. Hardware watchdog, measured stop time and physical protections are required beyond this software prototype.
5. Supervisor: monotonic control loop and deadline independent of UI; driver fail-safe verified on Wi-Fi loss, crash and power loss; no stale queued moves. If stock firmware cannot stop on disconnect in acceptable measured time, prohibit cat operation until an independent hardware stop is available.
6. API/UI: local REST + WebSocket for status and video, authenticated commands, explicit arming and deadman, emergency stop, config versioning and session history. Home Assistant MQTT discovery, telemetry and request-to-play only; no autonomous HA start. Integrate siri-tiri via debounced meow event, owner approval.
7. Storage: JSONL events with schema version, git SHA, session ID, seed, config hash and UTC plus monotonic offsets. Local SQLite later. Keep raw video off by default; redact any exported captures.
## Bench steps (no animal present)
- Inspect battery for swelling/damage, charge with appropriate equipment, record label/firmware. Secure wheels clear of floor; keep fingers clear; spring deactivation/guards by competent person before pet tests.
- Join robot AP on isolated adapter; check IP/routes; ping and TCP discovery if available. Start read-only; capture SDK handshake, battery, camera FPS and latency; save sanitized logs.
- Compare official C sample versus independent libraries; pin revisions, inspect licenses and commands. Test zero command, bounded forward/turn, connection drop, process kill, watchdog, stop latency on actual floor without cat. Never execute jump/animation calls.
- Gate for supervised pet trials: physical spring disabled, wheel gaps guarded, no loose lure, measured speed/braking and link-loss stopping, independent emergency stop, clear area without stairs/cables, all fault-injection tests pass. Owner explicitly approves. If any gate fails, keep simulator/bench only.
## Sources / verification
Official SDK https://github.com/Parrot-Developers/arsdk_manifests (ARSDK3_version_3_13_1 listed); samples https://github.com/Parrot-Developers/Samples (JumpingSumoSample); API https://developer.parrot.com/docs/bebop/index.html. Community candidates from earlier discussion (not yet verified against hardware): https://github.com/alronz/node-sumo and https://github.com/faturita/python-sumo. Inspect API/license/build compatibility before reuse. No upstream code vendored.
## Milestones
M0 simulator and scenario contracts; M1 read-only robot diagnostics; M2 bench driver and fault injection; M3 manual UI and hardware guard review; M4 external vision plus supervised nervous creature and retreat; M5 mapped games, replay and HA; M6 adaptive profiles and siri-tiri. No unattended operation in current scope.
