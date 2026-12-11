# Development journal (append only)
## 2026-12-11 UTC / 2026-12-10 Eastern — bootstrap
- Goal: establish Tiri-Parrot as supervised prey-like play with repeatable agent handoffs.
- Repository initially empty; initialized README and added scenario, architecture, handoff, agent rules and dependency-free simulation/test skeleton.
- Decisions: Python 3.11+ first, stock firmware, external room vision preferred, immutable safety envelope, no real transport in initial code.
- Sources: official Parrot SDK/samples/API and 2013 feline environmental needs guidelines; links in architecture/scenarios.
- Reproduce: python -m unittest discover -s tests -v; python -m tiri_parrot.demo.
- Validation: hardware and deployment not attempted. Local Python execution not yet recorded in this entry; append actual test evidence when available.
- Next: read-only diagnostics, upstream license/revision review, mock protocol, replay schema and hardware bench plan.
