# Current handoff

Updated 2026-12-12 UTC. Next hardware milestone: a supervised settings-only read with a ready battery. The robot's installed firmware, stock volume and theme are still unknown.

## Last physical observations

- **Windows motion session, 2026-12-12 19:40 UTC (see JOURNAL.md).** Settings read succeeded: firmware 1.0.101 (not the analysed 1.99.0), volume 90 %, theme `robot`. Zero-only, a 5 %/0.3 s pulse and two process-kill runs completed in software, but **the wheels never moved** and no SpeedChanged event arrived, so stopping behaviour is still unknown. Battery fell 58 → 38 % in about four minutes; treat the pack as suspect. Next: explain why PCMD did not move the wheels before any further motion test.

- **Windows host.** The BUFFALO WLI-UC-GN (`Wi-Fi 2`) was connected to the operator-selected robot SSID with the Intel AX211 also connected. The corrected wrapper verified the DHCP-derived target and preferred direct route on the BUFFALO adapter using local Windows state. Retry the supervised settings-only command below.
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

## Implementation and evidence

The bench foundation through PR #12 (`b899ac9`) contains the deterministic simulator, read-only state and settings diagnostics, Windows wrapper, offline firmware inventory, and PCM listing summarizer. Tests cover latched safety stops, protocol parsing, request acknowledgments, partial responses, adapter checks and interrupted reports. Raw bench files live in ignored `local/`; older synthetic reports carry a fixture marker.

PR #13 merged the archive cross-check at `a9a3b30`. The mirrored PLF header, extracted version.txt and build properties agree on 1.99.0. The extraction contains 83 theme WAVs and an ALSA/PortAudio speaker route. See [AUDIO.md](AUDIO.md) for provenance, checksums and reproduction commands. The local extraction is in WSL at `/tmp/tiri-a0-199/out/jpsumo_update/filesystem`.

Validation of the earlier bench-only checkout on Windows Python 3.13.1: 28 Python tests passed, one symlink test skipped, PowerShell wrapper checks passed, and the demo ended latched at zero speed. No live query was run during this handoff update. Simulator results do not certify hardware safety.

## Later merged work

Main through PR #23 (`685da53`) also includes offline CI, bench-driver and stop-harness simulations, seeded prey scenarios, a camera pipeline tested on synthetic data, a local simulation control app, host/browser sound, Home Assistant deployment packaging and Linux network preflight. See [PLAY.md](PLAY.md), [VIDEO.md](VIDEO.md), [CONTROL-APP.md](CONTROL-APP.md), [SOUND-PLAN.md](SOUND-PLAN.md), [DEPLOY-HA.md](DEPLOY-HA.md) and [BENCH-DAY.md](BENCH-DAY.md). Those broader runbooks include future experiments. The current Windows session is authorized for read-only diagnostics only. Deployment and physical motion, video delivery and audio playback remain unverified here. Historical validation and implementation details are in [JOURNAL.md](JOURNAL.md).
