# Development journal (append only)
## 2026-12-11 UTC / 2026-12-10 Eastern — bootstrap
- Goal: establish Tiri-Parrot as supervised prey-like play with repeatable agent handoffs.
- Repository initially empty; initialized README and added scenario, architecture, handoff, agent rules and dependency-free simulation/test skeleton.
- Decisions: Python 3.11+ first, stock firmware, external room vision preferred, immutable safety envelope, no real transport in initial code.
- Sources: official Parrot SDK/samples/API and 2013 feline environmental needs guidelines; links in architecture/scenarios.
- Reproduce: python -m unittest discover -s tests -v; python -m tiri_parrot.demo.
- Validation: hardware and deployment not attempted. Local Python execution not yet recorded in this entry; append actual test evidence when available.
- Next: read-only diagnostics, upstream license/revision review, mock protocol, replay schema and hardware bench plan.

### Offline validation evidence
- Tested source revision 304f595cae16d81cd7a739cc2d5da4b641917f61. Direct git clone failed in the execution container (DNS unavailable for github.com); retrieved four Python files through GitHub connector and reconstructed locally. Verified all four with git hash-object against returned blob SHAs (all matched).
- Environment: Python 3.13.5, Linux 6.18.64 x86_64.
- python -m unittest discover -s tests -v: 6 tests passed (including 11 fail-closed subcases), 0 failures, 0.001s.
- python -m tiri_parrot.demo: 0.0s retreat 0.15 m/s; 0.5s observe 0; 4.0s retreat 0.15; 4.2s freeze-for-catch 0; 5.0s latched 0. Simulation only.
- No tests of network, real camera, motors, watchdog, stopping distance, cat or HA. CI not yet configured.

## 2026-12-11 UTC — audio direction approved
- Owner agreed to investigate native custom playback first and consider ESP32 audio/sensor extension.
- Reviewed manual, C# library feature list, vendor v1.99 download listing and community extraction/shell projects; linked sources in AUDIO.md. Arbitrary playback remains unverified. No firmware downloaded or extracted, no hardware or code tests performed; docs-only change. Next: A0 offline firmware inventory, then A1 read-only bench inventory alongside M1.
