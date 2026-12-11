# Current agent handoff
Updated: 2026-12-11 UTC (2026-12-10 US Eastern).
## State
Initial project foundation; Python 3.11+ standard library simulation only. No live driver, network access, UI, HA deployment, camera or physical validation. User owns original-looking Parrot Jumping Sumo; hardware availability/firmware/battery unverified. Host target Ubuntu homeassistant.local, preferably isolated second Wi-Fi adapter. Repo public: never commit credentials or home footage.
## Resume checklist
1. git status --short; git log -5 --oneline; read AGENTS.md and scenario/architecture docs.
2. python -m unittest discover -s tests -v; python -m tiri_parrot.demo. Record exact output, Python and OS version in JOURNAL.md.
3. Add reproducible read-only diagnostic CLI (dry-run default), mock transport, fixture-based discovery and telemetry parsing. Research upstream SDK/sample and pin revision/license. Never send movement during discovery.
4. Add replay trace schema, deterministic tick tests and fake-clock cases. Add motor driver only in separate bench-only phase, after inspecting hardware and planning independent stop.
5. Update handoff and append journal before pushing. Record tests as executed or not executed; no implied hardware verification.
## Prompt for next agent
Implement M1 read-only diagnostics and protocol fixtures on a branch. Verify upstream ARSDK3 JumpingSumoSample, discovery handshake and telemetry/video transport; prefer minimal maintained Python adapter or C bridge after comparing dependencies. Support fake transport and explicit interface/IP, no auto-discovery across home LAN, no motion commands, and sanitized JSON reports. Add tests runnable offline. Document exact commands and actual results, open PR, preserve safety constraints. Do not deploy or test with the cat.

## Latest validation
Source revision 304f595cae16d81cd7a739cc2d5da4b641917f61: 6 unit tests passed on Python 3.13.5/Linux from connector-retrieved files with all four blob hashes matching; demo completed with latched stop. Direct clone blocked by container DNS. No CI or real robot testing yet. Next milestone remains M1 read-only diagnostics.

## Approved audio extension (2026-12-11 UTC)
Read [AUDIO.md](AUDIO.md). Run A0 firmware inventory alongside M1 diagnostics. Native speaker reuse first; optional ESP32 mic/speaker/ToF only after evidence. No firmware flash, hardware changes or cat trials. Custom audio playback is unverified; no audio code or tests were added in this documentation change.

## A0 offline progress (2026-12-11 UTC)
Original firmware 1.99.0 OSS disclosure confirms alsa-lib; original audio streaming is not documented, Evo-only support identified. Direct firmware URL and commands in AUDIO.md. Download blocked by DNS; archive hash, rootfs extraction and real sound assets pending. New inventory CLI and four fixture tests in research/audio-inventory; local tests passed, both blob hashes verified. On network-enabled host, obtain firmware, inspect extractor license/revision, sandbox extraction, run inventory, then report exact files and decide if independent playback exists. M1 live diagnostics still pending; no robot contacted.

## 2026-12-11 UTC — A0 extraction milestone
Static inventory complete. See AUDIO.md for image identity, source limitations and playback findings. Local PLF and inventory are in ignored local/firmware. WSL extracted tree is /tmp/tiri-a0-199/out/jpsumo_update/filesystem. M1 diagnostics and supervised read-only bench validation remain.
