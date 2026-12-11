# Tiri-Parrot

Supervised interactive prey-like play for Tiri using the original Parrot Jumping Sumo. Start with simulation, then bench-test stock firmware over isolated Wi-Fi. No live motor control until hardware safety gates pass.

## Start here
- [Agent instructions](AGENTS.md)
- [Gameplay scenarios](docs/SCENARIOS.md)
- [Architecture and hardware plan](docs/ARCHITECTURE.md)
- [Handoff](docs/HANDOFF.md)
- [Development journal](docs/JOURNAL.md)

## Simulator (Python 3.11+; no dependencies)

```sh
python -m unittest discover -s tests -v
python -m tiri_parrot.demo
```

The initial code produces simulated intentions only. It cannot connect to or move a physical robot. No pet-facing safety certification is implied.

Audio research and extension: [AUDIO.md](docs/AUDIO.md).
