# Current handoff

Updated 2026-12-12 UTC. The simulator, offline firmware inventory and read-only diagnostics run on Python 3.11+ with the standard library.

## Firmware and audio

The mirrored original-model PLF reports 1.99.0. Extraction found 83 WAVs, the native sound driver, ALSA, PortAudio and stock application references. [AUDIO.md](AUDIO.md) records the archive digest and its provenance. Ignored local/firmware contains the PLF and inventory.json. The WSL extraction is in /tmp/tiri-a0-199/out/jpsumo_update/filesystem. Independent custom playback remains unverified.

## Diagnostics and next bench milestone

Run `python -m tiri_parrot.diagnostics` for a socket-free dry run. See [ARCHITECTURE.md](ARCHITECTURE.md) for the opt-in bench command, its wire behavior and reporting limits. A loopback peer exercises discovery, battery and camera metadata. No physical robot has been contacted.

Next, during a supervised bench session with the cat absent, verify model, firmware, battery condition and the route on an isolated adapter. Compare the diagnostic battery and camera state with an independent observation. Missing telemetry or fragments remain unknown. Record sanitized results in JOURNAL.md. Verify native audio device availability through a documented read-only interface before seeking approval for any playback experiment.

## Verification

Run `python -m unittest discover -s tests -v` and `python -m tiri_parrot.demo`. Windows and Linux each ran 16 tests, 15 passed and one platform-specific skip. Every test passed on at least one platform. Demo ended latched at zero speed. Motor control, firmware flashing, pet experiments and unattended operation remain outside this milestone.

PR #1 merged at 8f47cc0. The post-merge Windows suite and simulator demo passed with the platform skip documented in JOURNAL.md.

## Charging-time bench preparation

Branch codex/bench-settings adds optional `--settings` diagnostics for the reported firmware version, volume and audio theme. Loopback verification is complete. Next supervised bench session uses separate state and settings reads once the robot is ready and the dedicated adapter route is verified. Live battery, camera, firmware and native PCM availability remain unknown.

## Latest merge and offline audio preparation

Bench settings PR #2 merged at 0ae6bf3. Local branch codex/native-audio-evidence documents the stock prompt route and adds a host-side parser for a saved PCM listing. Both Windows and Linux ran 21 tests with one platform-specific skip each. Next bench dependency is a supervised robot session on the isolated adapter. A live PCM listing is optional and requires an existing documented read-only source.

## PR #3 review
Saved PCM rows with conflicting counts for the same direction are now excluded and mark the report incomplete. Windows ran 22 tests, one platform skip. The next bench dependency remains a documented read-only source for a robot listing.

## Offline simulator interlocks

Native audio evidence PR #3 merged at 9fa3c32. Local branch codex/simulator-interlocks requires explicit boolean true for owner hold, connection, battery and clear path. A malformed flag latches zero speed in both simulation modes. Windows and Linux each ran 23 tests with one platform-specific skip. Hardware validation remains pending.

## Latest simulator verification

PR #4 merged at 8279d08. Local branch codex/simulator-numeric-inputs also validates session start time, observation clocks and distance. Malformed observations latch a zero-speed intent. Windows and Linux each ran 25 tests with one platform-specific skip. The next hardware milestone still requires supervised setup.

## Windows bench preflight

PR #5 merged at 28e9e2a. A local follow-up on codex/bench-route-preflight adds the PowerShell route check to ARCHITECTURE.md. Its two-row output was verified on loopback. The real adapter route and physical readiness remain unverified.

PR #6 publishes the preflight. Review verified the local route display on loopback and added validation of the full dotted-decimal IPv4 input. The supervised robot route has yet to be checked.

## Offline diagnostics follow-up

PR #6 merged at 5f28f0e. Branch codex/diagnostic-silence adds a received UDP datagram count. Silent loopback peers in state and settings modes left all readings unknown. Supervised adapter and robot checks remain pending.

## PR #7 review

The read-only diagnostic report counts UDP datagrams from the selected IP. A mock transport verified unknown data, a short datagram, and an unrelated sender in the same observation. Battery and camera remained unknown. The next bench milestone is still supervised route and device verification.

## Built-in Wi-Fi bench procedure
The owner reports the charging LED is green. The [Windows bench guide](BENCH-WINDOWS.md) and scripts/bench-wifi.ps1 are ready locally on codex/single-wifi-bench. The user can run two supervised read-only probes while this chat is offline. Actual charge percentage, firmware, camera state and audio settings await those results.

The single-adapter wrapper accepts a custom robot Wi-Fi name. The first user attempt stopped at the former factory-prefix check, before discovery. Next: repeat the supervised command using the exact robot network name.

## First supervised bench result — 2026-12-12 02:20 UTC

Discovery succeeded on both reads. The state read received 12 peer UDP datagrams and reported 8% battery and camera streaming state enabled. It saw zero camera fragments and zero malformed datagrams. The settings read received zero UDP datagrams, so firmware version, stock volume and theme remain unknown. No live ALSA evidence was collected. The earlier green charging indicator and this one low reading do not establish pack capacity. Pause live checks at this charge level. Next offline task: examine the settings request/session sequence before a future supervised retry.

## Settings silence investigation
The default wrapper opens two discovery sessions with independently bound UDP sockets. A synthetic peer retaining the first receive port reproduced a silent second session; this behavior has not been observed directly on the robot. A first-query settings-only option is documented in BENCH-WINDOWS.md. Battery readiness and operator supervision remain prerequisites for another live session.

PR #8 review added a fail-closed check for ambiguous Windows adapter output. The single-adapter wrapper and route checks passed offline verification.

## Single Wi-Fi bench merge and acknowledgment reporting

PR #8 merged at 70683c3. Local branch codex/diagnostic-request-ack adds a passive request acknowledgment field. A loopback peer acknowledged a settings query without sending any values; the fields remained unknown. Live settings, firmware, and native PCM remain unverified.

## Latest offline settings work
PR #9 merged at daff468. Local branch codex/settings-end-event tracks the settings end event independently of the request acknowledgment and individual values. Loopback verification passed. Firmware and native audio availability on the owned robot remain unverified.

## Latest merge and bench report isolation

PR #10 merged at 56b6ddc. Local branch codex/isolate-bench-test-reports keeps wrapper-test JSON lines in memory. Older local/bench-*.jsonl files include synthetic reports; check the result mode or fixture marker before interpreting them. The physical robot was last observed at 8% charge.

## Interrupted bench observations

PR #11 merged at a408d9a. On local branch codex/bench-partial-reports, mock Windows runs verify that a route change between reads preserves the state record and prevents the settings query. A settings process returning an error report preserves both lines. These are offline test observations only.

## Verified offline image metadata

PR #12 merged at b899ac9. PR #13 (codex/firmware-version-evidence) merged at 63aa62f; it records two extracted files that agree with the 1.99.0 PLF header. The first hardware session supplied no firmware reading. A fresh supervised settings-only read remains the next hardware step after battery readiness is established.

## Continuous integration

Branch claude/project-thread-jrkteb adds .github/workflows/ci.yml. On pushes to main, pull requests and manual dispatch it runs the unit tests and the simulator demo on ubuntu-latest and windows-latest with Python 3.11 and 3.13. The demo step fails unless the last line is latched at 0.00 m/s. Windows jobs also run the mocked tests/bench-wifi-name.ps1. CI is offline only: no robot contact, no live diagnostics. Hosted runner results are not a substitute for the owner's laptop bench checks.

## M2 bench driver in simulation

Branch claude/project-thread-1pq5kq adds `tiri_parrot/bench.py`, `fake_robot.py` and `stop_harness.py`. `core.SafetyArbiter` now holds the latched interlock, clock, timeout and freshness checks. The gameplay simulator and the bench gate both use it, and simulator behavior is unchanged. The motor path encodes PCMD only, at most ±10 percent, in pulses of up to 0.5 s. It sends zero unless motion is armed with both flags, and live motion also needs a typed confirmation. All motion evidence so far comes from the fake robot: virtual time and loopback sockets with a real killed process. No frame has been sent to the physical robot. Next hardware step, after charging and a successful settings-only read: put the robot on a stand with the wheels clear and the cat absent. Run the zero-only live bench session, then one tiny pulse script, then `--live-process-kill`. Record whether the firmware stops on command silence and its latency in JOURNAL.md. If it does not stop, cat operation stays prohibited until an independent hardware stop exists.

## Prey play logic in simulation

Branch claude/project-thread-plzex7 adds `tiri_parrot/perception.py` (the `CatPerception` / `CatObservation` input contract), `tiri_parrot/play.py` (seeded `PreyBehavior` state machine, `PlayGate` final gate around `core.SafetyArbiter`, `PlaySession` owner API and `Decision` JSON) and `tiri_parrot/play_sim.py` (1-D room, scripted cat, 12 scenarios, invariant checker). [PLAY.md](PLAY.md) documents states, stop causes, owner actions and both JSON shapes. The video pipeline thread emits `CatObservation`; the control app thread consumes `Decision.to_dict()`. A front-camera "no cat" counts as unknown because the camera sees only a forward cone. `core.Simulator` and the demo are unchanged. CI now also runs `python -m tiri_parrot.play_sim --all --check`. Nothing is wired to the bench driver. That needs a measured m/s-to-PCMD calibration and the M2 hardware gates first.

## Camera pipeline in simulation

Branch claude/project-thread-pc8tea adds ARStream v1 reassembly with stream acknowledgments (`arstream.py`), clip recording (`recording.py`), the cat observation estimator (`vision.py`), a control-app frame hub (`video_hub.py`) and the `python -m tiri_parrot.video` CLI. See [VIDEO.md](VIDEO.md). Evidence is synthetic: a stdlib JPEG encoder, a fake camera over SimLink and real loopback UDP, with seeded fragment loss. Optional OpenCV detectors: Haar cat face (bundled) and YOLOX-Nano (pinned weights, local/models). A local check found the cat in three public sample photos with YOLOX. No robot frame has been received. Next hardware step, in the same supervised session as the bench checks: `video record --live` for 10 s, then again with `--enable-stream` if zero frames arrive. Record frame rate, resolution, fragment size and gaps in JOURNAL.md. Calibrate the field of view and the cat-height assumption before trusting distances.

## M3 control app, first version (simulation only)

Branch claude/project-thread-72lfgp adds `tiri_parrot/control_server.py` (stdlib REST + WebSocket on 127.0.0.1:8765) and a TypeScript UI in `ui/` (no runtime dependencies; TypeScript and @types/node as dev dependencies). The spec and API contract are in [CONTROL-APP.md](CONTROL-APP.md). The server drives `core.Simulator` and a seeded simulated world; it has no code path to the robot and no velocity or raw command endpoint. STOP needs no token and latches. Arming needs the printed token, and the hold-to-play deadman is a WebSocket heartbeat; release, a missed heartbeat or a closed socket latches `interlock`. Simulator fault toggles (link loss, stale camera, cat near, blocked path, low battery) exercise the safety display. CI gains a UI job (type check, node tests, build). Next: swap the behavior adapter to play.py (PR 16) and plug in the video hub (video thread) once both merge, then serve the same contract from the HA bridge against bench.py with the robot on a stand.

## Control app wired to play logic and video (simulation only)

PR 17 merged at fade7ad. Branch claude/project-thread-72lfgp (restarted from that merge) replaces the control server's `core.Simulator` adapter with `play.PlaySession`: one seeded session per arm, fed by the simulated world through `perception.CatPerception` (source `sim`). Play preflight refusals show in the UI and retry while hold-to-play is held. After a catch, Rearm waits up to 10 s for the deadman and a clear cat. `--video demo` loops a synthetic clip through `video_hub.VideoHub` to `/api/v1/video.mjpeg` and relays detections on the WebSocket; it is display only and never feeds the behavior. Next: feed `vision.VideoPerception` or a room camera into the session once real footage and distance calibration exist, then the HA bridge against bench.py with the robot on a stand.

## Cat-tuned sounds (2026-12-12)

Branch claude/project-thread-5i3q3a adds procedural prey sounds (`python -m tiri_parrot.sounds`), a state-driven cue director (`python -m tiri_parrot.sound_cues`) and [SOUND-PLAN.md](SOUND-PLAN.md). Recommended route: a small wired/USB speaker on the HA box at the play area; an existing HA smart speaker for owner listening tests. Nothing has played near the cat. Robot custom playback remains unverified.

## Control app packaged for the Home Assistant box (simulation only)

PR 19 merged at 3c91008. Branch claude/project-thread-72lfgp adds `deploy/tiri-control.service` (recommended on HA Supervised, which flags unmanaged containers as unsupported), a Dockerfile plus `deploy/compose.yaml`, and [DEPLOY-HA.md](DEPLOY-HA.md). The server gains `--token-file` (persistent, 0600), `--ui-dir`, `TIRI_*` environment defaults, `GET /api/v1/health` and a latched stop on SIGTERM. Nothing has been installed on the HA box; that is the owner's step. Next: owner installs the service and checks it from a phone; later the USB Wi-Fi adapter and the bench-backed bridge.

## Bench day prepared

PR 21 (HA packaging) merged at 26bcc5c with the owner's OK. Branch claude/bench-day-179705459317316 adds [BENCH-DAY.md](BENCH-DAY.md), a single runbook for the first robot session from the HA box with the new USB Wi-Fi adapter, and `python -m tiri_parrot.netcheck`, a read-only Linux check of the adapter address, the on-link route to the robot and the absence of a default route through the adapter (exports BIND and ROBOT). Order: offline checks, battery, adapter, join robot AP with never-default, netcheck, settings then state read, 10 s recording, zero-only, one tiny pulse, process-kill stop test, sound check (no robot playback), teardown. Nothing has touched the robot or the HA box.

## Sound cues in the control app (simulation only)

Branch claude/sound-ui-1797054785 (PR 23) feeds each play Decision to `sound_cues.SoundDirector`. Muted at every server start; Sound card unmutes. `--sound browser` (default) sends cues as events and an opted-in browser tab plays the allowlisted WAV; `--sound aplay` plays on the host speaker; `--sound none` records only. STOP and End stop playback. The robot speaker is never used. Next: on bench day, calibrate the chosen speaker (BENCH-DAY.md step 9) before unmuting near the cat, which still needs the owner's approval and the hardware gates.

## Control app on phones and as an installed app (simulation only)

PRs 21, 22 and 23 merged (26bcc5c, e07a551, 685da53) with the owner's OK. Branch claude/project-thread-72lfgp makes the console phone-first below 720 px (one column, STOP pinned to the bottom edge, 120 px hold button, no pull-to-refresh) and installable: `ui/manifest.webmanifest`, icons from `ui/tools/make_icons.py`, and a service worker (`ui/sw/sw.ts` → `/sw.js`) that caches only the static shell and never touches `/api/`. The installed app has an Unlock box for the token (optional "remember on this device"), keeps the screen awake while a session may move, and releases the hold on blur, hide, pagehide and freeze. Installing needs HTTPS: `deploy/Caddyfile` (Caddy local CA on 8443, root certificate download on 8081) with the app moved to 127.0.0.1, steps in DEPLOY-HA.md. Nothing installed on the HA box or any phone yet. Next: owner installs Caddy, trusts the root on the phone, installs the app; then bench day per BENCH-DAY.md.

## Remote access through Cloudflare Tunnel and Access (prepared, not set up)

Owner approved Tunnel plus Access for the phone app. Branch claude/cloudflare-access-1797056891 (stacked on PR 24) adds `tiri_parrot/cf_access.py` (stdlib RS256 check of the `Cf-Access-Jwt-Assertion` token: team keys from `/cdn-cgi/access/certs`, issuer, AUD tag, expiry, optional email allowlist, fails closed), server options `--access-team`, `--access-aud`, `--access-emails`, `--public-url` (403 on every request but health without a valid token; STOP needs Access but no arming token), `deploy/cloudflared/tiri.yml` (ingress with `originRequest.access`) and `tiri-cloudflared.service`, the DEPLOY-HA.md setup section, and BENCH-DAY.md step 0b. No Cloudflare resources created, nothing installed, no Cloudflare credentials used. Next: owner creates the Access app and tunnel per DEPLOY-HA.md.

