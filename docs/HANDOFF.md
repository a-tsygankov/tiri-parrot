# Current handoff

Updated 2026-12-12 UTC. Next hardware milestone: a supervised settings-only read with a ready battery. The robot's installed firmware, stock volume and theme are still unknown. The simulator, offline firmware inventory and read-only diagnostics run on Python 3.11+ with the standard library.

## Live simulator (2026-12-22)

`sim.cmd` updates, rebuilds and restarts the simulator on the laptop. On 2026-12-23 the real robot connected but sent no video (journal); next is a power-cycle, then the Parrot app as a cross-check. `scripts/run-sim.ps1` starts `tiri_parrot/live_sim.py`: a real camera (laptop, iPhone or video file) feeds the unchanged detector, tracker and play logic, and a virtual robot reacts on a page that shows every decision. The robot's own camera can be the source since package 0.20.0 (`robot_camera.py`, tested with the fake robot only); that connection refuses to send commands. See [LIVE-SIM.md](LIVE-SIM.md) and the user guide [SIM-GUIDE.md](SIM-GUIDE.md). The Parrot camera switch imitates the robot's poorer picture and scores it against the clean one; its field of view, blur, light, compression and Wi-Fi values are estimates until the robot records a clip. Recordings keep the original pictures, results, decisions and log in `local/sim/recordings` with expiry per 30 s part. iPhone video is recorded by itself and expires after a day unless kept; other cameras only on request. The player on the page (`ui/src/sim/player.ts`, logic in `player-model.ts`) shows every model's result for every picture; reruns with other models are stored next to the live results (`tiri_parrot/sim_recordings.py`, `sim_replay.py`). The page has four tabs (`ui/src/sim/tabs.ts`); a section names its tabs in `data-on`. **Why?** in the player works out why a model missed the cat (`sim_why.py`); its limits are estimates. Next: Andrey tries it with an iPhone and Tiri; it runs on his laptop since 2026-12-22 and his iPhone delivered pictures; no test with the Parrot camera and play on yet.

## Popup hints (2026-12-23)

Every control, setting, table header and status box of the simulator page has a popup hint in English and Russian. The words are in `ui/src/sim/hints-text.ts`; put `data-hint` on a new control and add its two texts, or the UI tests fail. New recognition rules and their numbers need texts there too.

## Recognition rules (2026-12-22)

`recognition.py` puts pluggable rules between the tracker and the play logic; simulator, reruns and `VideoPerception` run the same code. Default is the fixed 60 %, so nothing changes until rules are switched on. A cat that counts only because of a rule is `likely`: the robot stands still, 5 s at most. Sets are saved in `local/sim/settings/recognition`, and stored finds can be judged again without a model. See [RECOGNITION.md](RECOGNITION.md). The numbers are first guesses. Next: recordings of Tiri in the evening, then tune.

## RF-DETR Nano and Intel graphics (2026-12-23)

`rfdetr-nano` is a fourth recognition model, with its own rule set "Averaged, short (RF-DETR Nano)". It finds about twice as many cats as RT-DETR in dim pictures and is faster ([RECOGNITION.md](RECOGNITION.md#rf-detr-nano-2026-12-23)). The live simulator starts with both since package 0.19.1, on the owner's decision; everything else keeps its defaults. `run-sim.ps1 -IntelGraphics` runs both on Intel graphics ([VIDEO.md](VIDEO.md#intel-graphics)). On the owner's 4 recordings it found 101 of 131 cats without a false one, RT-DETR 79 with 3 false. Next: more recordings, other light.

## Releases (2026-12-20)

UI and Python package are versioned independently; current versions are in [RELEASES.md](RELEASES.md). The installed app checks `/version.json` network-only on launch, foreground, reconnect and every 15 minutes, and offers Reload (held back while the robot may move). `node ui/tools/pwa-update-check.mjs` passed 22/22 browser checks in Chromium. Not yet verified on iOS Safari, an installed phone app or the HA box.

## Control app additions (2026-12-20)

Session logs (`--log-dir`, on in the systemd unit and container) with a Past sessions card and downloads; bench-mode robot reports on the Robot card; UI audit script `ui/tools/ui-audit-check.mjs` passes at phone and desktop sizes. UI 0.3.0, package 0.6.0.

## Cat tracking (2026-12-20)

`tracking.TrackingEstimator` is the default video estimator: track ids, alpha-beta filtered box and distance, 0.4 s coasting, size gating, same-cat grouping of overlapping boxes, closing speed per track; CatObservation schema 1 unchanged. On 128 real cat clips (Hugging Face Evave7/Cat_Videos, local only) the play logic gets a usable cat on 75 % of frames with `--detector rtdetr` (RT-DETRv2 R18, onnxruntime, 155 ms a frame on 4 cores) and 34 % with YOLOX-Nano (24 ms). False "cat" on about 1 % of a zoo film's non-cat frames. Details in [VIDEO.md](VIDEO.md#real-video-2026-12-20). Next: robot footage at floor height, then decide which detector runs where.

## Game modes (2026-12-20)

Simulation only: `tiri_parrot/play_modes.py` adds `nervous`, `skitter` (stop-and-go) and `sleepy` next to the default `mouse`, all inside the same gate limits, plus four cat-play scripts in `play_sim` (`--mode`, `--all` runs every mode). See [PLAY.md](PLAY.md#game-modes-tiri_parrotplay_modespy). The control app does not offer a mode choice yet.

## Bench mode (2026-12-20)

`python -m tiri_parrot.control_server --robot bench --wheels-off-floor --robot-ip 192.168.2.1 --robot-bind 192.168.2.2` drives the real robot from the phone app, wheels up, simulated cat, within the bench limits ([BENCH-ROBOT.md](BENCH-ROBOT.md)). Tested only against the fake robot. First live use: zero-only bench run first, then this mode with the owner watching.

## Wheels did not move (2026-12-12): offline check done 2026-12-20

PCMD encoding matches Parrot's jpsumo.xml and libARNetwork and a working third-party controller; see [PCMD-CHECK.md](PCMD-CHECK.md). Most likely cause: 5 %/0.3 s is too weak. Bench reports now include `posture_last`, `alert_last` and `received_commands`. Next live step: zero-only run to read those, then one 10 %/0.5 s pulse. A higher ceiling needs Andrey's approval.

## Last physical observations

- **Windows host.** After the owner inserted the adapter, Windows enumerated the BUFFALO WLI-UC-GN as `Wi-Fi 2` (disconnected, interface 3). The Intel AX211 was up as `Wi-Fi` (interface 22). Recheck aliases and status before use; the Buffalo route to the robot has yet to be verified.
- **First robot session, 2026-12-12 02:20 UTC.** The built-in adapter completed discovery on both probes. The state read received 12 UDP datagrams, zero malformed, battery 8%, camera streaming state enabled and zero camera fragments. Image delivery and battery capacity remain unverified. The owner had previously observed a green charging LED.
- **Settings read.** Discovery succeeded but zero peer UDP datagrams arrived during the observation window. No live settings or ALSA evidence was obtained. An offline peer that retained the first receive port reproduced the sequence; the actual cause remains open.

## Next supervised check

1. Establish battery readiness. If the robot again reports low charge soon after charging, end the session and investigate the pack or charging path. Keep the cat out of the room, support the chassis with wheels clear, and leave other controllers closed.
2. Keep the built-in adapter on home Wi-Fi and select the robot's known network on **Wi-Fi 2** only. Leave hotspot, sharing and bridging off. From the repository root, use the following as the first query of a fresh session:

   ```powershell
   powershell.exe -NoProfile -File .\scripts\bench-wifi.ps1 -Live -AdapterName 'Wi-Fi 2' -ProbeMode settings
   ```

3. Save the sanitized settings line. Inspect discovery, peer datagram count, `request_ack_observed`, `settings_end_observed`, and each returned value. Missing fields stay unknown. If the adapter or route check fails, retain the error and stop. Record the observed result in [JOURNAL.md](JOURNAL.md). The [Windows bench guide](BENCH-WINDOWS.md) also covers the single-adapter option.
4. If a documented read-only interface provides a device-side PCM listing, summarize a private saved copy with `python -m tiri_parrot.pcm_inventory local/pcm.txt`. Playback, flashing, motor activation and animal trials remain outside this milestone.

## Wheel guards (2026-12-20)

Printable PETG fenders, bridge and optional TPU tire boots are in [hardware/wheel-guards](../hardware/wheel-guards/README.md). Sizes come from tape photos; caliper the wheel diameter and body-top height, then rebuild before printing all parts. The full set adds about 163 g to a 180 g robot, so re-check stop distance and battery on the bench before any cat session.

## Big battery and ESP32 camera (2026-12-28)

A printable holder for one protected 18650 cell and a case for a Seeed XIAO ESP32S3 Sense are in [hardware/power-camera](../hardware/power-camera/README.md). The camera case and the battery tray follow published sizes. The plug for the battery bay is an estimate until the pack, its three contacts and the opening are measured, and the third contact's function is unknown. Nothing is printed, wired or programmed.

## Implementation and evidence

Main through PR #12 (`b899ac9`) contains the deterministic simulator, read-only state and settings diagnostics, Windows wrapper, offline firmware inventory, and PCM listing summarizer. Tests cover latched safety stops, protocol parsing, request acknowledgments, partial responses, adapter checks and interrupted reports. Raw bench files live in ignored `local/`; older synthetic reports carry a fixture marker.

Branch `codex/firmware-version-evidence` adds the archive cross-check at `a9a3b30`. The mirrored PLF header, extracted version.txt and build properties agree on 1.99.0. The extraction contains 83 theme WAVs and an ALSA/PortAudio speaker route. See [AUDIO.md](AUDIO.md) for provenance, checksums and reproduction commands. The local extraction is in WSL at `/tmp/tiri-a0-199/out/jpsumo_update/filesystem`.

Latest offline validation on Windows Python 3.13.1: 28 Python tests passed, one symlink test skipped, PowerShell wrapper checks passed, and the demo ended latched at zero speed. No live query was run during this handoff update. Simulator results do not certify hardware safety.
