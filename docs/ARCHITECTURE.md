# Architecture and hardware plan
## Target
Original Parrot Jumping Sumo, black/red, visual ID only; confirm product label, firmware, battery and network before claiming exact SKU. Stock firmware first. The previous discussion estimated a 640x480 camera and 7 km/h maximum; verify model-specific specs and real speed. Do not flash firmware or open a loaded spring.
## Layers
1. Driver: discovery, read-only identity/telemetry, camera, motor API, explicit stop; no jump/animation API. Isolated Wi-Fi, Ubuntu host on Ethernet or second adapter. Inspect routes; never bridge legacy robot AP into LAN. Typical 192.168.2.1 and TCP 44444 are hypotheses until checked.
2. Perception: room camera preferred, AprilTag/ArUco robot pose, cat detector and floor calibration, confidence and monotonic freshness. Front camera as secondary. Define observation contract; replay recorded/synthetic data. Unknown = stop.
3. Behavior: deterministic bounded intents, state machine, seeded choices, no direct driver access. Simulation first. Implemented in simulation as `play.PreyBehavior` behind `play.PlayGate`; see [PLAY.md](PLAY.md).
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
M0 simulator and scenario contracts; M1 read-only robot diagnostics; M2 bench driver and fault injection; M3 manual UI ([CONTROL-APP.md](CONTROL-APP.md), simulator-backed first version) and hardware guard review; M4 external vision plus supervised nervous creature and retreat; M5 mapped games, replay and HA; M6 adaptive profiles and siri-tiri. No unattended operation in current scope.

## Pluggable logic
`tiri_parrot/plugins.py` turns small classes with described numbers into settings that can be shown, saved, loaded and replayed. Recognition rules (`recognition.py`, [RECOGNITION.md](RECOGNITION.md)) are the first kind; game logic can become the second with its own registry. Safety limits (`GateLimits`, `SafetyArbiter`) are deliberately not pluggable.
## Camera pipeline (offline)

The front-camera stream, clip recording and cat observations are documented in [VIDEO.md](VIDEO.md). The core is stdlib-only. Pixel detectors (OpenCV 4.x) are optional and isolated in `tiri_parrot/detectors_cv.py`. Observations follow the play-logic `CatObservation` schema 1 with `source="front-camera"`, which the play logic never trusts as a clear path.

## M1 read-only diagnostics

The default `python -m tiri_parrot.diagnostics` reports dry-run without touching a socket. During a supervised bench session, confirm the adapter route leads directly to the robot on its isolated AP. Substitute the actual addresses below; this command does not discover interfaces or hosts.

```sh
python -m tiri_parrot.diagnostics --live --bind <adapter-ipv4> --robot <robot-ipv4> --seconds 3
```

The CLI binds both transports to the supplied local address. It connects to TCP 44444, announces an ephemeral UDP port and checks discovery status. UDP output consists of one Common.AllStates query and acknowledgments for reliable event buffer 126. The observation window is 1–10 seconds, in addition to the bounded connect and discovery timeouts. Reported fields cover discovery acceptance, battery percentage, camera enable state, observed ARStream fragment count and malformed datagram count. Missing battery or camera state appears as null. A positive fragment count indicates incoming stream traffic. Zero is inconclusive. Stream activation, decoded frames, image quality, frame rate and capture latency require a separate bench measurement. The report excludes addresses, camera payloads and device identifiers.

Protocol references inspected were [Parrot JumpingSumoSample, BSD-3-Clause](https://github.com/Parrot-Developers/Samples/tree/6710f3d52efb21fa48a858535e9c8f0f61c367c0/Unix/JumpingSumoSample) and [node-sumo, MIT](https://github.com/alronz/node-sumo/tree/c619bd6e9e523dfa93901fba20977b9cea374aa3). The C sample configures a full controller and enables streaming. This independent implementation uses only the state request and event acknowledgments. No SDK code is vendored.

An optional second bench invocation adds `--settings` to the same bound command. It substitutes the read-only Common.Settings.AllSettings query for AllStates and extracts product software version, master volume percentage and stock audio theme. A missing or unrecognized setting remains null. These fields describe the controller interface. Verifying ALSA device availability requires separate device-side evidence. Without `--live`, both modes use the socket-free dry run.

### Windows route preflight

With the dedicated adapter associated to the robot AP, run the following in PowerShell. Enter the robot's known numeric IPv4 address. These commands display local interface and route records. Keep the output on the bench host.

```powershell
Get-NetAdapter -Physical | Format-Table Name, InterfaceDescription, ifIndex, Status
$benchIf = [uint32](Read-Host 'Dedicated adapter ifIndex')
Get-NetIPAddress -InterfaceIndex $benchIf -AddressFamily IPv4 |
    Format-Table IPAddress, PrefixLength, AddressState
$enteredIp = (Read-Host 'Known robot IPv4 address').Trim()
$robotIp = $null
if (-not [ipaddress]::TryParse($enteredIp, [ref]$robotIp) -or
    $robotIp.AddressFamily -ne 'InterNetwork' -or
    $robotIp.IPAddressToString -ne $enteredIp) {
    throw 'Enter the full dotted-decimal IPv4 address.'
}
Find-NetRoute -RemoteIPAddress $robotIp.IPAddressToString -ErrorAction Stop |
    Format-Table InterfaceIndex, IPAddress, DestinationPrefix, NextHop
```

The lookup returns two rows. The address row identifies the source Windows selected. It should be a preferred IPv4 address assigned to the dedicated adapter and distinct from the robot address. The route row should name the same adapter index, an on-link prefix more specific than the default route, and next hop `0.0.0.0`. If either row is missing or points elsewhere, pause before live discovery. Use the verified source address for `--bind`. Repeat the lookup after changing adapters or routes. The route check cannot identify the robot, verify the SSID or detect Internet Connection Sharing; confirm those separately.

### Interpreting a quiet observation window

After discovery succeeds, `peer_datagrams_received` counts UDP datagrams received from the selected robot IP during the observation window, including malformed or unrecognized traffic. Zero means the host observed no UDP reply from that IP during the window. A positive count with null battery, camera or settings fields means traffic arrived but those readings were unavailable. Neither outcome establishes pack condition or camera operation.

The live report also records `request_ack_observed`. True means a matching ARNetwork acknowledgment for this query arrived from the selected IP. Settings or state values are reported only when their events arrive. False means the host did not observe that acknowledgment within the window; delivery remains uncertain.

## M2 bench driver (simulation-verified only)

`tiri_parrot/bench.py` is the only motor path. It encodes one command, Jumping Sumo `Piloting.PCMD` (project 3, class 0, command 0: flag u8, speed i8, turn i8), as an ARNetwork DATA frame on controller buffer 10. The encoder refuses values beyond ±10 percent speed and turn. No jump, posture, animation or raw-command encoder exists. Every tick passes through `BenchGate`, which calls the same `core.SafetyArbiter` used by the gameplay simulator: invalid or regressing clock, 60 s session timeout, owner/connection/battery interlocks (battery must be reported and at least 30 %), and robot silence over 1 s all latch zero until a new session. The gate also latches on any out-of-bounds command, on a nonzero request in an unarmed session, when wheels-off-floor is not confirmed, and when a nonzero pulse exceeds 0.5 s. One PCMD frame is sent per 50 ms tick; an explicit stop sends three zero frames because the buffer is not acknowledged. The driver answers ARNetwork pings, acknowledges event buffer 126 and reads battery and `PilotingState.SpeedChanged` (motor command percent and real speed in cm/s, -32768 when unavailable). These limits are illustrative bench values, not measured or approved.

`python -m tiri_parrot.bench` runs a fake robot in virtual time and opens no socket. `--allow-tiny-motion --wheels-off-floor` (both required) runs the pulse script in simulation: 1 s zero, a forward pulse, 1 s zero, a turn pulse of the same size, 1 s zero, then stop. The live form below sends zero commands only, unless both motion flags are present and the operator types `WHEELS OFF FLOOR`:

```sh
python -m tiri_parrot.bench --live --bind <adapter-ipv4> --robot <robot-ipv4>
python -m tiri_parrot.bench --live --bind <adapter-ipv4> --robot <robot-ipv4> --allow-tiny-motion --wheels-off-floor --speed 5 --pulse 0.3
```

Live mode waits up to 3 s for a battery report before sending anything. If none arrives it sends no PCMD and reports `ready: false`.

### Stop-latency harness

`python -m tiri_parrot.stop_harness` measures three faults while a tiny forward command is active: explicit stop, total link loss in both directions, and a killed driving process. The fault-free default uses `tiri_parrot/fake_robot.py` in virtual time under two firmware hypotheses: a 0.3 s command watchdog and no watchdog. `--loopback` repeats the cases with real TCP discovery, real UDP and a real child process killed with `Process.kill()`. `--live-process-kill --robot ... --bind ... --wheels-off-floor` kills a real driving process on the bench, waits `--observe-seconds`, then opens a zero-only session, reports the robot's `SpeedChanged` motor speed before and after sending one second of zero commands. Whether the stock firmware has a PCMD watchdog is unknown. If it has none, a killed process or lost link leaves the wheels running until the recovery session or power-off, so the robot must be on a stand with the power switch reachable. A link-drop live case is not automated: a later step may disconnect the bench adapter by hand during a pulse and use the same recovery reading. The illustrative 0.5 s budget is not a pet-safety threshold.

Protocol identifiers were checked against [arsdk-xml jpsumo.xml at legacy-branch 6faa468, BSD-3-Clause, Parrot 2014](https://github.com/Parrot-Developers/arsdk-xml/blob/6faa46898d94fa207fd1b039643d356d14b7db42/xml/jpsumo.xml) and buffer numbers and ping handling against node-sumo at c619bd6 (MIT, linked above). node-sumo writes `flag || 1`, so its stop frames carry flag 1; this driver sends flag 0 with zero values. No upstream code is vendored.
